"""运行方式：python3 test_todo_checker.py。每个测试函数算一项。"""

import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

import todo_checker as checker


TODAY = date(2026, 1, 1)
SCRIPT = Path(__file__).resolve().with_name("todo_checker.py")


def category(line):
    item = checker.parse_todo(line)
    assert item is not None, line
    return checker.classify(item, TODAY)


def test_overdue():
    assert category("- [ ] 跨年 @2025-12-31") == "已逾期"


def test_today():
    assert category("- [ ] 当天 @2026-01-01") == "今天到期"


def test_soon():
    for day in (2, 3, 4):
        assert category(f"- [ ] 近期 @2026-01-{day:02d}") == "3天内到期"


def test_later():
    assert category("- [ ] 第四天 @2026-01-05") == "以后"
    assert category("- [ ] 下月 @2026-02-01") == "以后"


def test_no_date():
    assert category("- [ ] 整理笔记") == "无日期"
    assert checker.parse_todo("- 不是复选框 @2025-12-31") is None
    assert checker.parse_todo("  - [ ]  ") is None


def test_invalid_dates():
    for marker in ("@2026-02-29", "@2026-1-05", "@2026/01/05", "@", "@明天"):
        line = f"- [ ] 检查日期 {marker}"
        assert category(line) == "日期格式错误"
        item = checker.parse_todo(line)
        assert item.bad_marker == marker
        assert marker in checker.table_row(item, TODAY)
    assert category("- [x] 日期也要修正 @2026-13-01") == "日期格式错误"
    assert category("- [ ] 闰日 @2024-02-29") == "已逾期"


def test_done_not_overdue():
    assert category("- [X] 已归档 @2024-12-01") == "已完成"
    assert category("- [x] 已清理") == "已完成"
    lines = [
        "- [x] 已归档 @2024-12-01",
        "- [ ] 近期 @2026-01-03",
        "- [ ] 当天 @2026-01-01",
        "- [ ] 待补交 @2025-12-30",
    ]
    report = checker.build_report(map(checker.parse_todo, lines), TODAY)
    assert report.splitlines()[0] == "已逾期 1 条，今天到期 1 条，3天内到期 1 条。"
    first_group = report.split("\n## ")[1]
    assert first_group.startswith("已逾期（1 条）")
    assert "待补交 | 2025-12-30 | 逾期 2 天" in first_group
    assert "已归档" not in first_group
    assert "| 已归档 | 2024-12-01 | — |" in report


def test_empty_report():
    report = checker.build_report([], TODAY)
    assert report.startswith("已逾期 0 条，今天到期 0 条，3天内到期 0 条。\n")
    assert report.count("（0 条）") == 7


def run_cli(directory, *args):
    """在测试专用目录运行独立进程，不触碰项目里的清单和报告。"""
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), *args],
        cwd=directory, capture_output=True, encoding="utf-8", timeout=10
    )


def test_override_today():
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "输入 清单.md"
        output = Path(directory) / "结果.md"
        source.write_text("\ntoday: 2026-01-01\n- [ ] 整理 @2026-01-02\n", encoding="utf-8-sig")
        original = source.read_bytes()
        result = run_cli(directory, source.name, output.name)
        assert result.returncode == 0, result.stderr
        assert "3天内到期 1 条" in output.read_text(encoding="utf-8")
        result = run_cli(directory, source.name, output.name, "--today", "2026-01-02")
        assert result.returncode == 0, result.stderr
        report = output.read_text(encoding="utf-8")
        assert "今天到期 1 条" in report.splitlines()[0]
        assert "基准日：2026-01-02" in report
        assert source.read_bytes() == original


def test_missing_file():
    with tempfile.TemporaryDirectory() as directory:
        result = run_cli(directory, "不存在.md", "报告.md")
        assert result.returncode == 2
        assert "找不到待办文件" in result.stderr
        assert not (Path(directory) / "报告.md").exists()


def test_bad_arguments():
    with tempfile.TemporaryDirectory() as directory:
        for args in [(), ("单个参数",), ("a", "b", "--错误选项"), ("a", "b", "--today")]:
            result = run_cli(directory, *args)
            assert result.returncode == 2
            assert "错误" in result.stderr and "用法" in result.stderr


def test_same_file():
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "清单.md"
        original = b"- [ ] item @2026-01-03\n"
        source.write_bytes(original)
        result = run_cli(directory, source.name, str(source))
        assert result.returncode == 2
        assert "不能覆盖" in result.stderr
        assert source.read_bytes() == original


def test_bad_reference_date():
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "清单.md"
        output = Path(directory) / "报告.md"
        source.write_text("today: 2025-02-29\n", encoding="utf-8")
        output.write_bytes(b"previous report")
        for options in [(), ("--today", "20260101")]:
            result = run_cli(directory, source.name, output.name, *options)
            assert result.returncode == 2
            assert "基准日无效" in result.stderr
            assert output.read_bytes() == b"previous report"


def main():
    if not __debug__:
        sys.exit("请不要使用 -O，它会关闭 assert 断言。")
    tests = [obj for name, obj in globals().items() if name.startswith("test_") and callable(obj)]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
    print(f"PASS：{len(tests)}/{len(tests)} 项测试通过")


if __name__ == "__main__":
    main()
