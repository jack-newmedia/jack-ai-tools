"""离线核对调用登记。用法：python3 api_calls_check.py 输入.json 报告.md"""

import argparse
import html
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path


PROVIDERS = (
    'pirten', 'gemini', 'groq', 'zhipu', 'cloudflare',
    'requesty', 'keenable', 'agnes', 'deepseek',
)
STATUSES = ('running', 'success', 'failed')
DEFAULT_TIMEOUT = 30
TOLERANCE_MS = 100
# 明确限定到秒，允许 1–6 位小数；避免解析器默默截断或补齐时区。
STAMP = re.compile(
    r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}'
    r'(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])'
)


def parse_time(value, field):
    """校验完整时间戳；归一到 UTC，比较和查重不依赖机器时区。"""
    if not isinstance(value, str) or not STAMP.fullmatch(value):
        raise ValueError(f'{field} 缺失或格式非法，须为带时区的 ISO 8601 时间')
    try:
        body = value[:-1] + '+00:00' if value.endswith('Z') else value
        # 兼容只支持 3 或 6 位秒小数的 Python 版本。
        if '.' in body:
            prefix, tail = body.split('.')
            body = prefix + '.' + tail[:-6].ljust(6, '0') + tail[-6:]
        return datetime.fromisoformat(body).astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ValueError(f'{field} 日期或时间非法') from exc


def enum_error(call, field):
    """区分字段缺失和非法值，不展开容器或完整长文本。"""
    if field not in call:
        return f'{field} 缺失'
    value = call[field]
    if isinstance(value, str):
        short = value if len(value) <= 40 else value[:40] + '…'
        return f'{field} 枚举非法：{json.dumps(short, ensure_ascii=False)}'
    return f'{field} 必须为枚举字符串'


def check_fields(call):
    """枚举严格匹配，既不修剪空格也不自动把未知值归到其他模型。"""
    errors = []
    if call.get('provider') not in PROVIDERS:
        errors.append(enum_error(call, 'provider'))
    if call.get('status') not in STATUSES:
        errors.append(enum_error(call, 'status'))
    task = call.get('task')
    if not isinstance(task, str) or not task.strip():
        errors.append('task 必须为非空字符串')
    return errors


def check_times(call, now, errors):
    """分别解析起止时间；一端出错不跳过另一端的检查。"""
    status = call.get('status')
    raw_end = call.get('finished_at')
    start = end = None
    try:
        start = parse_time(call.get('started_at'), 'started_at')
    except ValueError as exc:
        errors.append(str(exc))
    if raw_end is not None:
        try:
            end = parse_time(raw_end, 'finished_at')
        except ValueError as exc:
            errors.append(str(exc))
        if status == 'running':
            errors.append('running 不应填写 finished_at')
    elif status in ('success', 'failed'):
        errors.append('已结束调用缺少 finished_at')

    if start is not None and start > now:
        errors.append('started_at 晚于快照 now')
    if end is not None and end > now:
        errors.append('finished_at 晚于快照 now')
    if start is not None and end is not None and end < start:
        errors.append('时间倒挂：finished_at 早于 started_at')
    return start, end


def check_timeout(call, start, now, limit, errors):
    """只报警，不将陈旧记录改写为失败或空闲。"""
    if call.get('status') != 'running' or start is None:
        return
    if call.get('finished_at') is not None:
        return  # 起止检查已报告状态矛盾，不能断言未结束。
    age = now - start
    if age > limit:
        minutes = limit // timedelta(minutes=1)
        extra_us = (age - limit) // timedelta(microseconds=1)
        ms, fraction = divmod(extra_us, 1000)
        extra = f'{ms}.{fraction:03d}'.rstrip('0').rstrip('.')
        errors.append(f'running 超时未收尾：超出 {minutes} 分钟阈值 {extra} ms')


def check_duration(call, start, end, errors):
    """容差为绝对偏差 ≤100 ms；用整数微秒比较，避免舍入掩盖越界。"""
    value = call.get('duration_ms')
    status = call.get('status')
    if status == 'running' and value is not None:
        errors.append('running 不应填写 duration_ms')
    if value is None and status not in ('success', 'failed'):
        return
    # JSON 的 true/false 在 Python 中是 int 的子类，不能当作耗时。
    if type(value) is not int or value < 0:
        errors.append('duration_ms 缺失或不是非负整数毫秒')
        return
    if start is None or end is None or end < start:
        return  # 不根据无效起止差派生二次报警。
    actual_us = (end - start) // timedelta(microseconds=1)
    if abs(value * 1000 - actual_us) > TOLERANCE_MS * 1000:
        ms, fraction = divmod(actual_us, 1000)
        actual = f'{ms}.{fraction:03d}'.rstrip('0').rstrip('.')
        errors.append(
            f'duration_ms 偏差超限：登记 {value} ms，起止差 {actual} ms'
        )


def check_duplicate(call, start, label, seen, errors):
    """查重键只使用可比较的字段；缺起点或缺任务不推测重复。"""
    provider, task = call.get('provider'), call.get('task')
    if not isinstance(provider, str) or not provider.strip():
        return
    if not isinstance(task, str) or not task.strip() or start is None:
        return
    key = (provider, task, start)
    if key in seen:
        errors.append(f'疑似重复登记：与 {seen[key]} 的 provider、task、started_at 相同')
    else:
        seen[key] = label


def check_calls(data, timeout_minutes=DEFAULT_TIMEOUT):
    """返回 [(行标识, 原因列表), ...]；快照或配置不可用时拒绝得出结论。"""
    if type(timeout_minutes) is not int or timeout_minutes <= 0:
        raise ValueError('超时阈值必须是正整数分钟')
    try:
        limit = timedelta(minutes=timeout_minutes)
    except OverflowError as exc:
        raise ValueError('超时阈值超出可表示范围') from exc
    if not isinstance(data, dict) or not isinstance(data.get('calls'), list):
        raise ValueError('顶层必须是含 calls 数组的对象')
    now = parse_time(data.get('now'), 'now')
    issues = []
    seen, ids = {}, {}
    for index, call in enumerate(data['calls'], 1):
        if not isinstance(call, dict):
            issues.append((f'第 {index} 条（无 id）', ['登记必须是 JSON 对象']))
            continue
        errors = check_fields(call)
        row_id = call.get('id')
        if type(row_id) is int or (isinstance(row_id, str) and row_id.strip()):
            label = f'id={row_id}（第 {index} 条）'
            if row_id in ids:
                errors.append(f'id 重复：首次出现于第 {ids[row_id]} 条')
            else:
                ids[row_id] = index
        else:
            label = f'第 {index} 条（无有效 id）'
            errors.append('id 必须是整数或非空字符串')
        start, end = check_times(call, now, errors)
        check_timeout(call, start, now, limit, errors)
        check_duration(call, start, end, errors)
        check_duplicate(call, start, label, seen, errors)
        if errors:
            issues.append((label, errors))
    return issues


def markdown_text(value):
    """按单行文本显示标识，防止换行及 Markdown 符号破坏清单。"""
    text = html.escape(' '.join(value.splitlines()), quote=False)
    return re.sub(r'([\\`*{}\[\]()|~])', r'\\\1', text)


def make_report(data, timeout_minutes=DEFAULT_TIMEOUT):
    """组装报告，不输出任务正文。通过只说明所给登记符合规则。"""
    issues = check_calls(data, timeout_minutes)
    return render_report(data, timeout_minutes, issues)


def render_report(data, timeout_minutes, issues):
    """渲染已校验的结果，不用文案反推退出码。"""
    count = len(data['calls'])
    result = '未通过' if issues else '通过'
    lines = [
        f'# 登记校验结论：{result}', '',
        f'共 {count} 条登记，异常 {len(issues)} 条，问题 {sum(len(e) for _, e in issues)} 项。',
        '', f"快照：`{data['now']}`。检查所给全部登记，不按今日筛选。",
        f'running 严格超过 {timeout_minutes} 分钟才报警；耗时绝对偏差 ≤ {TOLERANCE_MS} ms 合格。',
        '同一 provider、task、开始时刻重复时标记后续行，保留首次登记作对照。',
        '', '## 异常清单', '',
    ]
    for label, errors in issues:
        lines.append(f'- **{markdown_text(label)}**：' + '；'.join(map(markdown_text, errors)))
    if not issues:
        lines.append('无异常。' if count else '无可核对的记录，不能据此确认是否发生调用。')
    lines.extend(['', '本结论只解释登记质量，不等于调用成功率，也不能证明不存在漏登。'])
    return '\n'.join(lines) + '\n'


def main(argv=None):
    """退出码：0 通过，1 有异常，2 输入、配置或读写错误。"""
    parser = argparse.ArgumentParser(
        description='按 JSON 快照 now 离线核验 API 调用登记，输出 Markdown。',
        epilog='退出码：0 通过，1 发现异常，2 无法完成校验。',
    )
    parser.add_argument('source', type=Path, help='输入 JSON 路径')
    parser.add_argument('output', type=Path, help='输出 Markdown 路径')
    parser.add_argument('--timeout-minutes', type=int, default=DEFAULT_TIMEOUT,
                        help='超时阈值，正整数分钟（默认 30）')
    args = parser.parse_args(argv)
    try:
        if args.output.exists() and args.source.samefile(args.output):
            raise ValueError('报告路径不能与输入文件相同')
        data = json.loads(args.source.read_text(encoding='utf-8'))
        issues = check_calls(data, args.timeout_minutes)
        report = render_report(data, args.timeout_minutes, issues)
        args.output.write_text(report, encoding='utf-8')
    except (OSError, ValueError, RecursionError) as exc:
        print(f'无法完成校验：{exc}', file=sys.stderr)
        return 2
    print(f'{report.splitlines()[0][2:]}，报告已写入 {args.output}')
    return 1 if issues else 0


if __name__ == '__main__':
    sys.exit(main())
