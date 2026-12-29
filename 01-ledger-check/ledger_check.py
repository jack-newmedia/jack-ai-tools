"""校验公众号四组数据快照，生成 Markdown 台账报告。"""

import argparse
import json
import math
import sys
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Dict, List, Optional


GROUP_COUNT = 4
COUNTS = ("reads", "shares", "followers")
LABELS = {"reads": "阅读", "shares": "分享", "followers": "关注", "income": "收入"}
MISSING = object()  # 区分缺少键和显式的 JSON null


@dataclass
class GroupRow:
    name: str
    counts: Dict[str, Optional[int]]
    income: str


@dataclass
class Comparison:
    calculated: Optional[int]
    declared: Optional[int]

    @property
    def status(self) -> str:
        if self.calculated is None or self.declared is None:
            return "无法核对"
        return "一致" if self.calculated == self.declared else "不一致"


@dataclass
class Result:
    day: str
    groups: List[GroupRow]
    comparisons: Dict[str, Comparison]
    issues: List[str]

    @property
    def conclusion(self) -> str:
        return f"有异常 {len(self.issues)} 处" if self.issues else "校验通过"


def load_snapshot(path: Path) -> object:
    """保留 JSON 小数的十进制精度，文件与解析错误由命令行统一处理。"""
    with path.open(encoding="utf-8-sig") as source:
        return json.load(source, parse_float=Decimal)


def check_date(value: object, issues: List[str]) -> str:
    if value is MISSING:
        issues.append("快照日期（date）：缺少字段")
        return "缺失"
    if isinstance(value, str):
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            pass
        else:
            if parsed.isoformat() == value:
                return value
    issues.append("快照日期（date）：应为有效日期（YYYY-MM-DD）")
    return "异常"


def number_error(value: object, *, integer: bool) -> Optional[str]:
    """返回异常原因；计数字段必须是整数，收入允许小数。"""
    if value is MISSING:
        return "缺少字段"
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return "非数字"
    if isinstance(value, Decimal) and not value.is_finite():
        return "非有限数字"
    if isinstance(value, float) and not math.isfinite(value):
        return "非有限数字"
    if value < 0:
        return "不能为负数"
    if integer and not isinstance(value, int):
        return "应为整数"
    return None


def read_count(record: dict, field: str, owner: str, issues: List[str]) -> Optional[int]:
    value = record.get(field, MISSING)
    error = number_error(value, integer=True)
    if error:
        issues.append(f"{owner}的{LABELS[field]}（{field}）：{error}")
        return None
    return value


def read_income(record: dict, owner: str, issues: List[str]) -> str:
    value = record.get("income", MISSING)
    if value is None:
        return "未获取"
    error = number_error(value, integer=False)
    if error:
        issues.append(f"{owner}的收入（income）：{error}")
        return "异常"
    return str(value)


def check_groups(value: object, issues: List[str]) -> List[GroupRow]:
    if not isinstance(value, list):
        reason = "缺少字段" if value is MISSING else "应为数组"
        issues.append(f"分组明细（groups）：{reason}")
        return []
    if len(value) != GROUP_COUNT:
        issues.append(f"分组明细（groups）：应有 {GROUP_COUNT} 组，实际 {len(value)} 组")

    rows = []
    for index, group in enumerate(value):
        position = f"第 {index + 1} 组"
        if not isinstance(group, dict):
            issues.append(f"{position}（groups[{index}]）：组记录应为对象")
            rows.append(GroupRow(position, dict.fromkeys(COUNTS), "异常"))
            continue

        name = group.get("name", MISSING)
        if not isinstance(name, str) or not name.strip():
            reason = "缺少字段" if name is MISSING else "应为非空字符串"
            issues.append(f"{position}的组名（groups[{index}].name）：{reason}")
            name = position
        else:
            name = name.strip()
        counts = {key: read_count(group, key, name, issues) for key in COUNTS}
        income = read_income(group, name, issues)
        rows.append(GroupRow(name, counts, income))
    return rows


def compare_totals(rows: List[GroupRow], totals: object,
                   issues: List[str]) -> Dict[str, Comparison]:
    if not isinstance(totals, dict):
        reason = "缺少字段" if totals is MISSING else "应为对象"
        issues.append(f"台账合计（totals）：{reason}")

    comparisons = {}
    for key in COUNTS:
        # 必须收齐四个有效数值，不能把部分和当作全组总数。
        values = [row.counts[key] for row in rows]
        valid = [v for v in values if v is not None]
        calculated = None
        if len(rows) == len(valid) == GROUP_COUNT:
            calculated = sum(valid)
        declared = None
        if isinstance(totals, dict):
            declared = read_count(totals, key, "台账合计（totals）", issues)
        comparison = Comparison(calculated, declared)
        comparisons[key] = comparison
        if comparison.status == "不一致":
            issues.append(f"{LABELS[key]}合计不一致：四组相加为 {calculated}，"
                          f"台账填写为 {declared}（totals.{key}）")
    return comparisons


def validate(snapshot: object) -> Result:
    """核对整份快照，不修改输入；结构错误只在出错层级记录一次。"""
    issues: List[str] = []
    if not isinstance(snapshot, dict):
        issues.append("快照：最外层应为 JSON 对象")
        empty = {key: Comparison(None, None) for key in COUNTS}
        return Result("未知", [], empty, issues)

    day = check_date(snapshot.get("date", MISSING), issues)
    groups = check_groups(snapshot.get("groups", MISSING), issues)
    comparisons = compare_totals(groups, snapshot.get("totals", MISSING), issues)
    return Result(day, groups, comparisons, issues)


def summary_lines(result: Result) -> List[str]:
    lines = [
        f"# {result.conclusion}｜公众号数据台账",
        "",
        f"数据日期：{result.day}",
        "",
        "## 合计核对",
        "",
        "| 项目 | 四组相加 | 台账填写 | 核对结果 |",
        "| --- | ---: | ---: | --- |",
    ]
    for key, item in result.comparisons.items():
        total = item.calculated if item.calculated is not None else "—"
        given = item.declared if item.declared is not None else "—"
        lines.append(f"| {LABELS[key]} | {total} | {given} | {item.status} |")
    return lines


def markdown_text(text: str) -> str:
    """让外部输入的组名留在同一个表格单元格中。"""
    text = " ".join(text.splitlines())
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    for char in "\\|`*_[]":
        text = text.replace(char, "\\" + char)
    return text


def detail_lines(rows: List[GroupRow]) -> List[str]:
    lines = ["## 分组明细", ""]
    if not rows:
        return lines + ["没有可展示的分组数据。"]
    lines.extend([
        "| 组名 | 阅读 | 分享 | 关注 | 收入 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ])
    for row in rows:
        cells = [markdown_text(row.name)]
        for field in COUNTS:
            count = row.counts[field]
            cells.append(str(count) if count is not None else "异常")
        cells.append(row.income)
        lines.append("| " + " | ".join(cells) + " |")
    lines.extend(["", "收入说明：「未获取」表示尚无数据，0 表示已确认收入为零。"])
    return lines


def render_report(result: Result) -> str:
    lines = summary_lines(result)
    if any(item.status == "无法核对" for item in result.comparisons.values()):
        lines.extend(["", "「—」表示数据不完整或有误，无法给出可靠的数值。"])
    if result.issues:
        lines.extend(["", "## 异常清单", ""])
        for index, issue in enumerate(result.issues, start=1):
            lines.append(f"{index}. {markdown_text(issue)}")
    lines.append("")
    lines.extend(detail_lines(result.groups))
    if not result.issues:
        lines.extend(["", "## 异常清单", "", "无异常。"])
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="核对公众号台账，生成 Markdown 报告")
    parser.add_argument("snapshot", type=Path, help="输入快照 JSON")
    parser.add_argument("report", type=Path, help="输出报告 Markdown")
    args = parser.parse_args(argv)
    try:
        if args.report.exists() and args.snapshot.samefile(args.report):
            print("处理失败：报告不能覆盖输入快照。", file=sys.stderr)
            return 2
        snapshot = load_snapshot(args.snapshot)
        result = validate(snapshot)
        args.report.write_text(render_report(result), encoding="utf-8")
    except json.JSONDecodeError as exc:
        print(f"JSON 格式错误：第 {exc.lineno} 行，第 {exc.colno} 列。", file=sys.stderr)
        return 2
    except (OSError, ValueError, InvalidOperation, RecursionError) as exc:
        print(f"处理失败：{exc}", file=sys.stderr)
        return 2

    print(f"{result.conclusion}，报告已写入 {args.report}")
    return 1 if result.issues else 0


if __name__ == "__main__":
    sys.exit(main())
