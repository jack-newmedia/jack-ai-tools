"""批量重命名：默认只预览；显式执行并保留撤销清单。"""
import argparse
from collections import Counter
import html
import json
import os
from pathlib import Path
import stat
import sys


MANIFEST = 'undo_manifest.json'


class PlannerError(Exception):
    """可以直接展示给使用者的操作错误。"""


class ChineseParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse 自带提示受系统语言影响，统一在入口报中文错误。
        if 'expected one argument' in message:
            option = message.split(':', 1)[0].split()[-1]
            raise PlannerError(f'参数 {option} 缺少取值，请查看 --help。')
        raise PlannerError('参数有误，请检查选项和目录数量，或查看 --help。')


def parse_args(argv):
    parser = ChineseParser(
        usage='%(prog)s 目录 [选项] [--apply]  或  %(prog)s --undo 清单路径',
        description='默认只生成预览计划，不改动源文件。',
        allow_abbrev=False, add_help=False,
    )
    group = parser.add_argument_group('参数')
    group.add_argument('folder', nargs='?', metavar='目录', help='待整理的文件夹')
    group.add_argument('--prefix', metavar='前缀', help='新文件名前缀，默认：资料')
    group.add_argument('--start', metavar='序号', help='起始非负整数，默认：1')
    group.add_argument('--digits', metavar='位数', help='序号最少位数，默认：3')
    group.add_argument('--plan', metavar='路径', help='预览计划，默认：plan.md')
    group.add_argument('--apply', action='store_true', help='执行改名并创建撤销清单')
    group.add_argument('--undo', metavar='清单路径', help='单独使用，按清单撤销改名')
    group.add_argument('-h', '--help', action='help', help='查看此帮助')
    args = parser.parse_args(argv)
    if args.undo is not None:
        others = (args.folder, args.prefix, args.start, args.digits, args.plan)
        if not args.undo.strip() or args.apply or any(v is not None for v in others):
            raise PlannerError('--undo 需要清单路径，不能和目录或其他选项一起使用。')
    elif not args.folder or not args.folder.strip():
        raise PlannerError('请指定待整理目录，或用 --undo 指定撤销清单。')
    return args


def number(value, default, option, minimum, maximum=None):
    """只接受十进制非负整数，限制宽度以免意外申请过多内存。"""
    if value is None:
        return default
    if not value.isascii() or not value.isdecimal() or len(value) > 255:
        raise PlannerError(f'{option} 请填写非负整数（最多 255 位）。')
    result = int(value)
    if result < minimum or (maximum is not None and result > maximum):
        raise PlannerError(f'{option} 必须是 {minimum} 到 {maximum} 之间的整数。')
    return result


def valid_name(name):
    """只接受单个文件名，清单中不能含路径跳转。"""
    return (isinstance(name, str) and name not in ('', '.', '..')
            and '\x00' not in name and Path(name).name == name
            and (os.name != 'nt' or ':' not in name))


def naming_options(args):
    prefix = '资料' if args.prefix is None else args.prefix
    if (not prefix.strip() or not valid_name(prefix) or '\\' in prefix
            or not prefix.isprintable()):
        raise PlannerError('--prefix 需要非空的普通前缀，不能含路径或控制字符。')
    start = number(args.start, 1, '--start', 0)
    digits = number(args.digits, 3, '--digits', 1, 255)
    return prefix, start, digits


def directory(value):
    folder = Path(value)
    if not folder.is_dir():
        raise PlannerError(f'目录不存在、不可访问或不是目录：{folder}')
    return folder.resolve(strict=True)


def file_path(value):
    path = Path(value)
    if not value.strip() or not valid_name(path.name) or value.endswith(('/', os.sep)):
        raise PlannerError(f'请指定文件路径而不是目录：{value!r}')
    return directory(path.parent) / path.name


def occupied(path):
    """失效链接也占用文件名；权限等其他错误必须向上报告。"""
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def build_renames(folder, prefix, start, digits, reserved):
    """按原名排序，返回有序的旧名到新名映射。"""
    names = []
    for entry in folder.iterdir():
        if entry not in reserved and stat.S_ISREG(entry.lstat().st_mode):
            names.append(entry.name)
    renames = {}
    for index, name in enumerate(sorted(names), start):
        extension = Path(name).suffix
        renames[name] = f'{prefix}-{index:0{digits}d}{extension}'
    return renames


def file_identity(path):
    """记录文件身份，执行和撤销前用来核对源文件。"""
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise PlannerError(f'源文件不是普通文件：{path}')
    return [info.st_dev, info.st_ino]


def check_source(path, expected):
    try:
        current = file_identity(path)
    except FileNotFoundError as exc:
        raise PlannerError(f'源文件不存在：{path}') from exc
    if current != expected:
        raise PlannerError(f'文件已被替换，不能继续：{path}')


def find_conflicts(folder, renames, reserved=()):
    """不允许借用其他源文件的名字，整批操作前一次查清冲突。"""
    totals = Counter(os.path.normcase(name) for name in renames.values())
    conflicts = {}
    for old, new in renames.items():
        target = folder / new
        reasons = []
        if totals[os.path.normcase(new)] > 1:
            reasons.append('多个文件的新名重复')
        if target in reserved:
            reasons.append('与计划或清单路径冲突')
        if occupied(target):
            if old == new:
                reasons.append('新旧同名，目标已存在')
            else:
                reasons.append('目标已存在（文件、目录或链接）')
        if reasons:
            conflicts[old] = '；'.join(reasons)
    return conflicts


def reject_conflicts(conflicts):
    if conflicts:
        old = next(iter(conflicts))
        raise PlannerError(f'发现 {len(conflicts)} 项冲突，不执行改名。'
                           f'例如 {old!r}：{conflicts[old]}。')


def cell(value):
    text = ''.join(ch if ch.isprintable() else ascii(ch)[1:-1] for ch in value)
    text = html.escape(text).replace('|', '&#124;').replace('`', '&#96;')
    return f'<code>{text}</code>'


def render_plan(folder_label, renames, conflicts):
    lines = [
        '# 批量重命名预览计划', '',
        f'目录：{cell(folder_label)}', '',
        f'共 **{len(renames)}** 个文件，**{len(conflicts)}** 项冲突。', '',
    ]
    if conflicts:
        lines.extend(['**🔴 存在冲突，整批禁止执行。** 请解决冲突后重新预览。', ''])
    elif renames:
        lines.extend(['请逐行核对。只有显式添加 `--apply` 才会执行改名。', ''])
    else:
        lines.extend(['没有可整理的普通文件。', ''])
    lines.extend(['| 原文件名 | 新文件名 | 状态 |', '| --- | --- | --- |'])
    for old, new in renames.items():
        status = '可执行'
        if old in conflicts:
            reason = html.escape(conflicts[old])
            status = f'🔴 <span style="color:red">冲突：{reason}</span>'
        lines.append(f'| {cell(old)} | {cell(new)} | {status} |')
    return '\n'.join(lines) + '\n'


def save_plan(path, text):
    """独占创建；已有文件只读比对，绝不截断或覆盖。"""
    data = text.encode('utf-8')
    try:
        with path.open('xb') as output:
            output.write(data)
    except FileExistsError:
        if stat.S_ISREG(path.lstat().st_mode):
            with path.open('rb') as previous:
                if previous.read(len(data) + 1) == data:
                    return '复用已有计划'
        raise PlannerError(f'计划路径已占用且无法复用：{path}。'
                           '请换一个 --plan 路径重新预览，不会覆盖旧文件。') from None
    return '已生成计划'


def roll_back(folder, renames, identities, linked, removed):
    """只清理本次创建的链接，确认源文件恢复后才移除临时的新名。"""
    failures = []
    for old in reversed(linked):
        source, target = folder / old, folder / renames[old]
        try:
            check_source(target, identities[old])
            if old in removed:
                os.link(target, source, follow_symlinks=False)
            check_source(source, identities[old])
            target.unlink()
        except (OSError, PlannerError) as exc:
            failures.append(f'{old!r}：{exc}')
    return failures


def move_all(folder, renames, identities):
    """两阶段操作：先保留所有源文件，目标全部创建成功才开始删除旧名。"""
    linked = []
    removed = set()
    try:
        for old, new in renames.items():
            source = folder / old
            check_source(source, identities[old])
            # 目标若被抢先占用，link 会原子地失败，而非替换该文件。
            os.link(source, folder / new, follow_symlinks=False)
            linked.append(old)
        for old, new in renames.items():
            check_source(folder / new, identities[old])
            check_source(folder / old, identities[old])
            (folder / old).unlink()
            removed.add(old)
    except (OSError, PlannerError) as exc:
        failures = roll_back(folder, renames, identities, linked, removed)
        if failures:
            status = '回退未完成，请对照清单核实：' + '；'.join(failures)
        else:
            status = '本次改动已回退。'
        raise PlannerError(f'创建硬链接或移除旧名失败：{exc}。{status}') from exc


def apply_plan(folder, renames, manifest):
    identities = {old: file_identity(folder / old) for old in renames}
    payload = {
        'version': 1,
        'directory': str(folder),
        'renames': renames,
        'identities': identities,
    }
    try:
        with manifest.open('x', encoding='utf-8') as output:
            json.dump(payload, output, ensure_ascii=False, indent=2)
            output.write('\n')
            output.flush()
            os.fsync(output.fileno())
    except FileExistsError:
        raise PlannerError(f'撤销清单已存在：{manifest}，请先另行保存旧清单。') from None
    except OSError as exc:
        raise PlannerError(f'撤销清单写入失败，未改名：{exc}') from exc
    move_all(folder, renames, identities)
    print(f'已改名 {len(renames)} 个文件。撤销清单：{manifest}')


def unique_keys(pairs):
    """JSON 默认会静默保留最后一个同名键，撤销清单不允许这样。"""
    result = {}
    for key, value in pairs:
        if key in result:
            raise PlannerError('撤销清单中存在重复的字段或文件名。')
        result[key] = value
    return result


def read_manifest(path):
    if not occupied(path) or not stat.S_ISREG(path.lstat().st_mode):
        raise PlannerError(f'撤销清单不存在或不是普通文件：{path}')
    try:
        with path.open('r', encoding='utf-8') as stream:
            data = json.load(stream, object_pairs_hook=unique_keys)
    except (ValueError, RecursionError) as exc:
        raise PlannerError('撤销清单不是有效的 UTF-8 JSON 文件。') from exc
    if not isinstance(data, dict) or data.get('version') != 1:
        raise PlannerError('撤销清单格式或版本有误。')
    location = data.get('directory')
    renames = data.get('renames')
    identities = data.get('identities')
    if not isinstance(location, str) or not Path(location).is_absolute():
        raise PlannerError('撤销清单缺少有效的目录绝对路径。')
    if (not isinstance(renames, dict) or not renames
            or not isinstance(identities, dict) or renames.keys() != identities.keys()):
        raise PlannerError('撤销清单缺少完整的改名记录。')
    reverse, expected = {}, {}
    for old, new in renames.items():
        identity = identities[old]
        if not valid_name(old) or not valid_name(new) or new in reverse:
            raise PlannerError('撤销清单包含无效文件名、路径或重复新名。')
        if (not isinstance(identity, list) or len(identity) != 2
                or not all(type(part) is int for part in identity)):
            raise PlannerError('撤销清单中的文件身份信息有误。')
        reverse[new] = old
        expected[new] = identity
    return directory(location), reverse, expected


def undo(path):
    folder, reverse, expected = read_manifest(path)
    reject_conflicts(find_conflicts(folder, reverse, {path}))
    for new, identity in expected.items():
        if folder / new == path:
            raise PlannerError('不能将清单本身作为撤销对象。')
        check_source(folder / new, identity)
    move_all(folder, reverse, expected)
    print(f'已撤销 {len(reverse)} 个文件的改名。清单已保留：{path}')


def preview_or_apply(args):
    folder = directory(args.folder)
    prefix, start, digits = naming_options(args)
    plan = file_path('plan.md' if args.plan is None else args.plan)
    manifest = file_path(MANIFEST)
    if plan == manifest:
        raise PlannerError('计划与撤销清单不能使用同一路径。')
    reserved = {plan, manifest}
    renames = build_renames(folder, prefix, start, digits, reserved)
    conflicts = find_conflicts(folder, renames, reserved)
    report = render_plan(str(Path(args.folder)), renames, conflicts)
    try:
        action = save_plan(plan, report)
    except PlannerError as exc:
        if not conflicts:
            raise
        first = next(iter(conflicts))
        raise PlannerError(f'🔴 当前有 {len(conflicts)} 项冲突，例如 '
                           f'{first!r} → {renames[first]!r}：{conflicts[first]}。'
                           f'{exc}') from exc
    print(f'{action}：{plan}（{len(renames)} 个文件，{len(conflicts)} 项冲突）')
    if not args.apply:
        print('仅预览，未改名。' + ('请先解决冲突。' if conflicts else '请核对计划。'))
        return
    reject_conflicts(conflicts)
    if not renames:
        print('没有可改名的文件，未创建撤销清单。')
        return
    apply_plan(folder, renames, manifest)


def main(argv=None):
    try:
        args = parse_args(argv)
        if args.undo is not None:
            undo(file_path(args.undo))
        else:
            preview_or_apply(args)
    except PlannerError as exc:
        print(f'错误：{exc}', file=sys.stderr)
        return 2
    except (OSError, ValueError, RuntimeError) as exc:
        print(f'错误：文件操作失败，请检查路径、权限及文件名：{exc}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
