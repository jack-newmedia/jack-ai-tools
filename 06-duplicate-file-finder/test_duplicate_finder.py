"""运行 python3 test_duplicate_finder.py，在独立临时目录中自检。"""

import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import duplicate_finder as finder


SCRIPT = Path(finder.__file__).resolve()


def run_cli(root, report, *args, code=0):
    """直接调用主脚本，检查真实退出码及标准错误。"""
    process = subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), str(root), str(report), *args],
        capture_output=True, encoding="utf-8", timeout=20,
    )
    assert process.returncode == code, (process.returncode, process.stderr, process.stdout)
    if code != 0:
        assert "错误" in process.stderr and "Traceback" not in process.stderr
        return process.stderr
    assert report.is_file() and not process.stderr, process.stderr
    return report.read_text(encoding="utf-8")


def test_identical(root, report):
    content = b"abc"
    for name in ("a.txt", "b.txt", "c.txt"):
        (root / name).write_bytes(content)
    text = run_cli(root, report)
    assert text.splitlines()[0] == "发现 1 组重复文件，共涉及 3 个文件，按每组保留一份估算可释放 6 字节。"
    assert "绝不自动删除" in text and "删除哪一份由你决定" in text
    assert text.count("### 第 ") == 1 and "单个大小：3 字节" in text
    assert f"`{hashlib.sha256(content).hexdigest()[:12]}`" in text
    assert all(f"- `{name}.txt`" in text for name in "abc")
    assert str(root) not in text
    assert sorted(p.read_bytes() for p in root.iterdir()) == [content] * 3


def test_same_size_different(root, report):
    (root / "a.bin").write_bytes(b"\x00\x01")
    (root / "b.bin").write_bytes(b"\x01\x00")
    text = run_cli(root, report)
    assert text.startswith("发现 0 组重复文件") and "### 第 " not in text
    assert "文件总数：2 个" in text and "总大小：4 字节" in text


def test_empty(root, report):
    for name in ("a", "b"):
        (root / name).touch()
    for args in ((), ("--min-size", "0")):
        text = run_cli(root, report, *args)
        assert text.startswith("发现 0 组重复文件")
        assert "空文件（2 个，不计入重复组）" in text
        assert "- `a`\n- `b`" in text and "跳过项：0 项" in text


def test_min_size(root, report):
    for index in (1, 2):
        (root / f"small{index}").write_bytes(b"ab")
        (root / f"large{index}").write_bytes(b"abc")
    (root / "empty").touch()
    assert run_cli(root, report).startswith("发现 2 组重复文件")
    text = run_cli(root, report, "--min-size", "3")
    assert text.startswith("发现 1 组重复文件，共涉及 2 个文件")
    assert "估算可释放 3 字节" in text
    assert "文件总数：5 个" in text and "总大小：10 字节" in text
    assert "跳过项：2 项" in text and "空文件（1 个" in text
    groups, _, skipped = text.partition("### 跳过明细")
    assert "small" not in groups and "large1" in groups and "large2" in groups
    assert "small1" in skipped and "small2" in skipped


def test_recursive(root, report):
    folder = root / "子目录" / "有 空格"
    folder.mkdir(parents=True)
    content = b"x" * finder.BLOCK_SIZE
    (root / "a").write_bytes(content + b"1")
    (folder / "b").write_bytes(content + b"1")
    (folder / "c").write_bytes(content + b"2")
    text = run_cli(root, report)
    assert text.startswith("发现 1 组重复文件，共涉及 2 个文件")
    assert "`子目录/有 空格/b`" in text and "有 空格/c" not in text
    assert str(root) not in text


def test_bad_root(root, report):
    error = run_cli(root / "不存在", report, code=2)
    assert "扫描目录不存在" in error and not report.exists()
    regular = root / "file.txt"
    regular.touch()
    assert "不是目录" in run_cli(regular, report, code=2)
    assert not report.exists()


def test_bad_args(root, report):
    for args in (("--min-size", "-1"), ("--min-size", "abc"),
                 ("--min-size",), ("--unknown",)):
        assert "参数错误" in run_cli(root, report, *args, code=2)
    assert not report.exists()


def test_report_inside(root, report):
    folder = root / "archive"
    folder.mkdir()
    inside = folder / report.name
    (root / "a").write_bytes(b"a")
    (folder / "b").write_bytes(b"a")
    first = run_cli(root, inside)
    second = run_cli(root, inside)
    assert first == second
    assert "文件总数：2 个" in second and "总大小：2 字节" in second
    assert report.name not in second


def test_no_overwrite(root, report):
    existing = root / report.name
    existing.write_bytes(b"keep this file")
    error = run_cli(root, existing, code=1)
    assert "拒绝覆盖" in error and existing.read_bytes() == b"keep this file"
    assert "无法写入报告" in run_cli(root, root, code=1)
    assert "上级目录" in run_cli(root, root / "missing" / "x.md", code=1)


def test_hash_candidates_only(root, report):
    (root / "a").write_bytes(b"a")
    (root / "b").write_bytes(b"b")
    (root / "unique").write_bytes(b"longer")
    scan = finder.scan_directory(root, report, 1)
    with patch.object(finder, "sha256_file", wraps=finder.sha256_file) as hashes:
        assert finder.find_groups(scan) == []
    assert [call.args[0].name for call in hashes.call_args_list] == ["a", "b"]


def test_read_failure(root, report):
    for name in "abcd":
        (root / name).write_bytes(b"x")
    scan = finder.scan_directory(root, report, 1)
    # 模拟前两份分别无法读取、读取期间变化，剩余两份应当仍能匹配。
    digest = hashlib.sha256(b"x").hexdigest()
    with patch.object(finder, "sha256_file", side_effect=[PermissionError(), None, digest, digest]):
        groups = finder.find_groups(scan)
    assert len(groups) == 1 and groups[0].paths == [root / "c", root / "d"]
    text = finder.render_report(scan, groups)
    assert "跳过项：2 项" in text and "无法读取" in text and "发生变化" in text


def main():
    if not __debug__:
        sys.exit("请去掉 -O 选项后运行，确保 assert 断言生效。")
    tests = [
        test_identical, test_same_size_different, test_empty, test_min_size,
        test_recursive, test_bad_root, test_bad_args, test_report_inside,
        test_no_overwrite, test_hash_candidates_only, test_read_failure,
    ]
    for test in tests:
        with tempfile.TemporaryDirectory() as work:
            base = Path(work).resolve()
            root = base / "样例"
            root.mkdir()
            test(root, base / "report.md")
        print(f"PASS {test.__name__}")
    print(f"自检通过：{len(tests)} 项 PASS")


if __name__ == "__main__":
    main()
