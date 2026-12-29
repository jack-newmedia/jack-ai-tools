"""运行：python3 test_ledger_check.py。只修改内存中的副本和临时文件。"""

import io
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

import ledger_check as ledger


ROOT = Path(__file__).resolve().parent
GOOD = ROOT / "sample_snapshot.json"
BAD = ROOT / "sample_bad.json"
TESTS = []


def case(func):
    TESTS.append(func)
    return func


@case
def test_correct_totals():
    result = ledger.validate(ledger.load_snapshot(GOOD))
    assert result.issues == []
    for field, expected in {"reads": 463, "shares": 2, "followers": 14}.items():
        item = result.comparisons[field]
        assert item.calculated == item.declared == expected
        assert item.status == "一致"
    report = ledger.render_report(result)
    assert report.startswith("# 校验通过")
    assert "| 阅读 | 463 | 463 | 一致 |" in report


@case
def test_totals_mismatch():
    result = ledger.validate(ledger.load_snapshot(BAD))
    assert len(result.issues) == 1
    assert "totals.reads" in result.issues[0]
    report = ledger.render_report(result)
    assert report.startswith("# 有异常 1 处")
    assert "| 阅读 | 463 | 464 | 不一致 |" in report
    assert "| 分享 | 2 | 2 | 一致 |" in report


@case
def test_unknown_income_is_not_zero():
    report = ledger.render_report(ledger.validate(ledger.load_snapshot(GOOD)))
    assert "| 一组 | 85 | 0 | 4 | 未获取 |" in report.splitlines()
    assert "| 二组 | 137 | 1 | 3 | 0 |" in report.splitlines()
    assert "| 三组 | 96 | 0 | 2 | 6.25 |" in report.splitlines()


@case
def test_negative_values():
    data = ledger.load_snapshot(GOOD)
    data["groups"][0]["shares"] = -1
    data["groups"][2]["income"] = -0.5
    result = ledger.validate(data)
    assert len(result.issues) == 2
    assert any("一组" in s and "shares" in s and "负数" in s for s in result.issues)
    assert any("三组" in s and "income" in s and "负数" in s for s in result.issues)
    assert result.comparisons["shares"].calculated is None
    assert result.comparisons["reads"].status == "一致"
    report = ledger.render_report(result)
    assert report.startswith("# 有异常 2 处")
    assert "| 分享 | — | 2 | 无法核对 |" in report


@case
def test_missing_fields():
    data = ledger.load_snapshot(GOOD)
    del data["groups"][0]["income"]
    del data["groups"][1]["reads"]
    del data["totals"]["followers"]
    result = ledger.validate(data)
    assert len(result.issues) == 3
    for name, field in [("一组", "income"), ("二组", "reads"), ("totals", "followers")]:
        assert any(name in s and field in s and "缺少字段" in s for s in result.issues)
    assert result.groups[0].income == "异常"
    assert result.comparisons["reads"].status == "无法核对"
    assert result.comparisons["followers"].declared is None


@case
def test_invalid_numbers():
    for value in ["85", True, None, {}, [], 1.5, float("nan"), float("inf")]:
        data = ledger.load_snapshot(GOOD)
        data["groups"][0]["reads"] = value
        result = ledger.validate(data)
        assert len(result.issues) == 1, value
        assert "一组" in result.issues[0] and "reads" in result.issues[0]
        assert result.comparisons["reads"].status == "无法核对"


@case
def test_group_count():
    for size in (0, 3, 5):
        data = ledger.load_snapshot(GOOD)
        data["groups"] = (data["groups"] * 2)[:size]
        result = ledger.validate(data)
        assert len(result.issues) == 1
        assert f"实际 {size} 组" in result.issues[0]
        assert all(item.calculated is None for item in result.comparisons.values())


@case
def test_invalid_structure():
    data = ledger.load_snapshot(GOOD)
    data["date"] = "2026-02-29"
    data["groups"][0] = None
    del data["groups"][1]["name"]
    data["totals"] = [463, 2, 14]
    result = ledger.validate(data)
    assert len(result.issues) == 4
    assert any("groups[0]" in issue for issue in result.issues)
    assert any("groups[1].name" in issue for issue in result.issues)
    assert ledger.render_report(result).startswith("# 有异常 4 处")
    assert len(ledger.validate(None).issues) == 1


@case
def test_name_in_markdown():
    data = ledger.load_snapshot(GOOD)
    data["groups"][0]["name"] = "甲|乙\n<丙>"
    report = ledger.render_report(ledger.validate(data))
    assert r"| 甲\|乙 &lt;丙&gt; | 85 | 0 | 4 | 未获取 |" in report.splitlines()


@case
def test_command_line():
    with TemporaryDirectory() as folder, redirect_stdout(io.StringIO()):
        report = Path(folder) / "report.md"
        for path, status, title in [(GOOD, 0, "校验通过"), (BAD, 1, "有异常 1 处")]:
            code = ledger.main([str(path), str(report)])
            assert code == status
            assert report.read_text(encoding="utf-8").startswith(f"# {title}")


@case
def test_file_errors():
    with TemporaryDirectory() as folder, redirect_stderr(io.StringIO()) as errors:
        source = Path(folder) / "input.json"
        report = Path(folder) / "report.md"
        args = [str(source), str(report)]
        assert ledger.main(args) == 2
        source.write_text("{!}", encoding="utf-8")
        assert ledger.main(args) == 2
        assert "JSON 格式错误" in errors.getvalue()
        assert not report.exists()
        source.write_bytes(GOOD.read_bytes())
        assert ledger.main([str(source), str(source)]) == 2
        assert source.read_bytes() == GOOD.read_bytes()
        assert "不能覆盖" in errors.getvalue()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("请关闭 -O 优化后运行断言测试。")
    for test in TESTS:
        test()
    print(f"PASS {len(TESTS)}/{len(TESTS)}")
