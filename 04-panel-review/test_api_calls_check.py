"""运行 python3 test_api_calls_check.py，断言失败时中止并定位。"""

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

import api_calls_check as checker


NOW = '2026-01-01T15:00:00+08:00'


def running(row_id=1, start='2026-01-01T14:55:00+08:00', **changes):
    row = dict(id=row_id, provider='gemini', task='核对摘要',
               started_at=start, status='running')
    row.update(changes)
    return row


def done(**changes):
    row = running(status='success', finished_at='2026-01-01T14:55:03.200+08:00',
                  duration_ms=3200)
    row.update(changes)
    return row


def snapshot(*rows):
    return {'now': NOW, 'calls': list(rows)}


def reasons(row):
    issues = checker.check_calls(snapshot(row))
    return '；'.join(msg for _, errors in issues for msg in errors)


def test_valid_report():
    data = snapshot(done(), done(id=2, status='failed', provider='pirten'),
                    running(3, provider='groq', finished_at=None, duration_ms=None))
    report = checker.make_report(data)
    assert report.startswith('# 登记校验结论：通过')
    assert '异常 0 条' in report and '无异常' in report


def test_invalid_enums():
    errors = reasons(running(provider='其他', status='waiting'))
    assert 'provider' in errors and 'status' in errors
    assert 'provider' in reasons(running(provider=[]))
    assert 'status' in reasons(running(status=None))
    for provider in checker.PROVIDERS:
        assert not reasons(running(provider=provider))


def test_empty():
    report = checker.make_report(snapshot())
    assert '共 0 条' in report and '不能据此确认' in report


def test_timeout_boundary():
    exact = running(start='2026-01-01T14:30:00+08:00')
    late = running(start='2026-01-01T14:29:59.999+08:00')
    assert not reasons(exact)
    assert '超时未收尾' in reasons(late)
    assert checker.check_calls(snapshot(exact), 29)
    assert not checker.check_calls(snapshot(late), 31)


def test_duplicate():
    # 第二行是同一时刻的另一种写法。换任务、模型或时间不应撞键。
    data = snapshot(running(), running(2, start='2026-01-01T06:55:00Z'),
                    running(3, task='复核标题'), running(4, provider='agnes'),
                    running(5, start='2026-01-01T14:55:00.001+08:00'))
    issues = checker.check_calls(data)
    assert len(issues) == 1
    label, errors = issues[0]
    assert 'id=2' in label and '重复登记' in errors[0] and 'id=1' in errors[0]


def test_inverted():
    errors = reasons(done(finished_at='2026-01-01T14:54:59+08:00'))
    assert '时间倒挂' in errors and '偏差' not in errors


def test_timestamps():
    for start in [None, 1, '2026-02-30T14:00:00+08:00', '2026-01-01T14:00:00',
                  '2026-01-01T14:00:00+08:60', '2026-01-01T15:00:01+08:00']:
        assert 'started_at' in reasons(running(start=start))
    assert 'finished_at' in reasons(done(finished_at=None))
    assert '晚于快照' in reasons(done(finished_at='2026-01-01T07:00:01Z'))
    assert '不应填写 finished_at' in reasons(running(finished_at=NOW))


def test_duration():
    for value in (3100, 3300):
        assert not reasons(done(duration_ms=value))
    for value in (3099, 3301):
        assert '偏差超限' in reasons(done(duration_ms=value))
    for value in (-1, True, None, 3200.0):
        assert '非负整数' in reasons(done(duration_ms=value))
    assert '不应填写 duration_ms' in reasons(running(duration_ms=0))


def test_bad_rows():
    issues = checker.check_calls(snapshot(None, running(), running(task='新任务'),
                                          running(3, status='unknown')))
    assert len(issues) == 3
    assert '第 1 条' in issues[0][0]
    assert 'id 重复' in issues[1][1][0]
    assert 'status' in issues[2][1][0]


def test_bad_input():
    for data, limit in [([], 30), ({'calls': []}, 30), ({'calls': {}}, 30),
                        (snapshot(), -1), (snapshot(), 0)]:
        try:
            checker.check_calls(data, limit)
        except ValueError:
            continue
        raise AssertionError('错误的输入或阈值竟然通过校验')


def test_cli():
    with TemporaryDirectory() as directory, redirect_stdout(io.StringIO()), \
            redirect_stderr(io.StringIO()):
        source = Path(directory) / 'calls.json'
        output = Path(directory) / 'report.md'
        args = [str(source), str(output)]
        source.write_text('{', encoding='utf-8')
        assert checker.main(args) == 2 and not output.exists()
        text = json.dumps(snapshot(running()))
        source.write_text(text, encoding='utf-8')
        assert checker.main([str(source)] * 2) == 2
        assert source.read_text(encoding='utf-8') == text
        assert checker.main(args) == 0
        assert '结论：通过' in output.read_text(encoding='utf-8')
        assert checker.main(args + ['--timeout-minutes', '4']) == 1
        assert '超时未收尾' in output.read_text(encoding='utf-8')


def test_sample():
    source = Path(__file__).with_name('sample_api_calls.json')
    data = json.loads(source.read_text(encoding='utf-8'))
    issues = checker.check_calls(data)
    assert len(data['calls']) == 13
    report = checker.make_report(data)
    assert '超出 30 分钟阈值 1 ms' in report
    assert '"unknown"' in report and '"queued"' in report
    assert 'finished_at 早于 started_at' in report
    assert 'duration_ms 偏差超限' in report
    expected = [5, 7, 8, 9, 10, 11, 12]
    assert len(issues) == len(expected)
    for (label, errors), row_id in zip(issues, expected):
        assert label.startswith(f'id={row_id}（'), label
        assert len(errors) == 1, errors


def run_tests():
    if not __debug__:
        raise SystemExit('请勿使用 -O，测试依赖 assert。')
    tests = [test_valid_report, test_invalid_enums, test_empty, test_timeout_boundary,
             test_duplicate, test_inverted, test_timestamps, test_duration,
             test_bad_rows, test_bad_input, test_cli, test_sample]
    for index, test in enumerate(tests, 1):
        test()
        print(f'PASS {index:02d} {test.__name__}')
    print(f'PASS 总计：{len(tests)}/{len(tests)}')


if __name__ == '__main__':
    run_tests()
