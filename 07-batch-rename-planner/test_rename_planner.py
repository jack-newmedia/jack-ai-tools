"""自检：每个场景单独使用一个临时工作目录。"""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

import rename_planner as planner


FOLDER = Path('输入')
PLAN = Path('plan.md')
MANIFEST = Path('undo_manifest.json')


def run(*args, code=0):
    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        result = planner.main([str(value) for value in args])
    assert result == code, (args, result, out.getvalue(), err.getvalue())
    if code == 2:
        assert '错误：' in err.getvalue(), err.getvalue()
    else:
        assert not err.getvalue(), err.getvalue()
    return out.getvalue() + err.getvalue()


def seed(*names):
    for name in names:
        with (FOLDER / name).open('x', encoding='utf-8') as stream:
            stream.write('文件内容：' + name)


def snapshot():
    return {path.name: path.read_bytes() for path in FOLDER.iterdir() if path.is_file()}


def test_preview():
    seed('照片-final.md', 'IMG_0001.txt', 'alpha.v2.JSON', '无后缀')
    nested = FOLDER / '子目录'
    nested.mkdir()
    (nested / 'skip.txt').touch()
    before = snapshot()
    assert '仅预览' in run(FOLDER)
    report = PLAN.read_text(encoding='utf-8')
    assert snapshot() == before and not MANIFEST.exists()
    assert 'skip.txt' not in report and '子目录' not in report
    targets = ['资料-001.txt', '资料-002.JSON', '资料-003', '资料-004.md']
    rows = [line for line in report.splitlines() if '可执行' in line]
    assert len(rows) == 4
    for old, new, line in zip(sorted(before), targets, rows):
        assert old in line and f'<code>{new}</code>' in line, line


def test_custom_numbering():
    seed('A.txt', 'B.txt')
    run(FOLDER, '--prefix', '图 集', '--start', '9', '--digits', '2', '--plan', '另存.md')
    text = Path('另存.md').read_text(encoding='utf-8')
    assert '图 集-09.txt' in text and '图 集-10.txt' in text
    assert not PLAN.exists()


def test_existing_file():
    seed('A.txt', '资料-001.txt')
    before = snapshot()
    run(FOLDER)
    report = PLAN.read_text(encoding='utf-8')
    assert '🔴' in report and 'color:red' in report and '目标已存在' in report
    assert '整批禁止执行' in report
    assert '冲突' in run(FOLDER, '--apply', code=2)
    assert snapshot() == before and not MANIFEST.exists()


def test_directory_target():
    seed('A.md', 'B.md')
    target = FOLDER / '资料-002.md'
    target.mkdir()
    before = snapshot()
    run(FOLDER, '--apply', code=2)
    assert target.is_dir() and snapshot() == before and not MANIFEST.exists()


def test_duplicate_targets():
    # 正常编号不会重复，直接构造两行重复新名验证防线。
    renames = {'a.txt': '同名.txt', 'b.txt': '同名.txt'}
    conflicts = planner.find_conflicts(FOLDER, renames)
    assert set(conflicts) == set(renames)
    assert all('新名重复' in value for value in conflicts.values())
    assert planner.render_plan('目录', renames, conflicts).count('新名重复') == 2


def test_link_target():
    seed('A.txt')
    target = FOLDER / '资料-001.txt'
    try:
        target.symlink_to('不存在.txt')
    except (OSError, NotImplementedError):
        raise SkipCase('环境不允许创建符号链接')
    run(FOLDER, '--apply', code=2)
    assert target.is_symlink() and (FOLDER / 'A.txt').is_file()
    assert not MANIFEST.exists()


def test_apply_and_undo():
    seed('b.txt', 'a.md', '说明')
    before = snapshot()
    run(FOLDER)
    original_plan = PLAN.stat().st_mtime_ns
    assert '复用已有计划' in run(FOLDER, '--apply')
    assert PLAN.stat().st_mtime_ns == original_plan
    record = json.loads(MANIFEST.read_text(encoding='utf-8'))
    expected = {'a.md': '资料-001.md', 'b.txt': '资料-002.txt', '说明': '资料-003'}
    assert record['renames'] == expected
    assert Path(record['directory']) == FOLDER.resolve()
    assert snapshot() == {new: before[old] for old, new in expected.items()}
    run('--undo', MANIFEST)
    assert snapshot() == before and MANIFEST.exists()
    run('--undo', MANIFEST, code=2)
    assert snapshot() == before


def test_undo_occupied():
    seed('A.md', 'B.md')
    initial = snapshot()
    run(FOLDER, '--apply')
    original = FOLDER / 'B.md'
    with original.open('xb') as output:
        output.write(b'occupied')
    before = snapshot()
    assert '目标已存在' in run('--undo', MANIFEST, code=2)
    assert snapshot() == before
    original.unlink()
    run('--undo', MANIFEST)
    assert snapshot() == initial


def test_bad_manifest():
    seed('a.md')
    run(FOLDER, '--apply')
    before = snapshot()
    data = json.loads(MANIFEST.read_text(encoding='utf-8'))
    for key in ('renames', 'identities'):
        data[key]['../outside.md'] = data[key].pop('a.md')
    bad = Path('bad.json')
    bad.write_text(json.dumps(data), encoding='utf-8')
    run('--undo', bad, code=2)
    assert snapshot() == before and not Path('outside.md').exists()


def test_stale_plan():
    seed('a.txt')
    run(FOLDER)
    report = PLAN.read_bytes()
    seed('b.txt')
    before = snapshot()
    run(FOLDER, '--apply', code=2)
    assert snapshot() == before and PLAN.read_bytes() == report
    assert not MANIFEST.exists()


def test_manifest_occupied():
    seed('A.md')
    before = snapshot()
    MANIFEST.write_bytes(b'old manifest')
    run(FOLDER, '--apply', code=2)
    assert snapshot() == before and MANIFEST.read_bytes() == b'old manifest'


def test_bad_arguments():
    cases = [(), ('不存在',), (FOLDER, '--digits', '0'), (FOLDER, '--start', '-1'),
             (FOLDER, '--digits', '很多'), (FOLDER, '--prefix', '../越界'),
             (FOLDER, '--prefix', ''), (FOLDER, '--plan', MANIFEST),
             (FOLDER, '--undo', MANIFEST), (FOLDER, '--unknown'),
             (FOLDER, '--start'), ('--undo', '不存在.json')]
    for args in cases:
        run(*args, code=2)
    assert not PLAN.exists() and not MANIFEST.exists()


def test_rollback():
    seed('a.txt', 'b.txt')
    before = snapshot()
    unlink = Path.unlink

    def fail_on_second(path, *args, **kwargs):
        if path.name == 'b.txt':
            raise PermissionError('模拟移除失败')
        return unlink(path, *args, **kwargs)

    with patch.object(Path, 'unlink', fail_on_second):
        assert '已回退' in run(FOLDER, '--apply', code=2)
    assert snapshot() == before


def test_conflict_banner():
    seed('资料-001.txt')
    run(FOLDER)
    report = PLAN.read_text(encoding='utf-8')
    heading, table = report.split('| 原文件名 |', 1)
    assert '🔴' in heading and '整批禁止执行' in heading
    assert '🔴' in table and '新旧同名' in table


def test_new_conflict_after_preview():
    seed('A.md')
    run(FOLDER)
    old_plan = PLAN.read_bytes()
    seed('资料-001.md')
    before = snapshot()
    message = run(FOLDER, '--apply', code=2)
    assert '目标已存在' in message and '--plan' in message, message
    assert PLAN.read_bytes() == old_plan and snapshot() == before
    assert not MANIFEST.exists()


def test_target_taken_during_apply():
    seed('a.txt', 'b.txt')
    before = snapshot()
    original_link = os.link

    def link_after_competitor(source, target, **options):
        if target.name == '资料-002.txt':
            with target.open('xb') as stream:
                stream.write(b'other')
        return original_link(source, target, **options)

    with patch.object(os, 'link', link_after_competitor):
        run(FOLDER, '--apply', code=2)
    assert snapshot() == {**before, '资料-002.txt': b'other'}
    assert MANIFEST.is_file()


class SkipCase(Exception):
    """当前平台不支持测试依赖的文件系统功能。"""


def main():
    if not __debug__:
        raise SystemExit('请不要用 -O 禁用断言。')
    passed = skipped = 0
    for name, case in sorted(globals().items()):
        if not name.startswith('test_') or not callable(case):
            continue
        with tempfile.TemporaryDirectory() as work:
            previous = Path.cwd()
            try:
                os.chdir(work)
                FOLDER.mkdir()
                case()
            except SkipCase as exc:
                skipped += 1
                print(f'SKIP {name}：{exc}')
            else:
                passed += 1
                print('PASS', name)
            finally:
                os.chdir(previous)
    print(f'PASS {passed}，跳过 {skipped}，总计 {passed + skipped} 项')


if __name__ == '__main__':
    main()
