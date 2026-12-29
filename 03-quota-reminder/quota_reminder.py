#!/usr/bin/env python3
"""读取额度清单并生成免费额度提醒 Markdown 报告。"""

import json
import sys
from datetime import date
from pathlib import Path
from typing import Any


STATUS_ORDER = {
    "已过期": 0,
    "紧急": 1,
    "注意": 2,
    "正常": 3,
}
REQUIRED_FIELDS = ("model", "provider", "quota_total", "quota_used", "renew_date")


def parse_date(value: Any, field_name: str) -> date:
    """解析 ISO 日期，失败时给出字段名和原始值。"""
    if not isinstance(value, str):
        raise ValueError(f"字段 {field_name} 必须是 YYYY-MM-DD 日期字符串")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(
            f"字段 {field_name} 日期格式无效：{value!r}，应为 YYYY-MM-DD"
        ) from exc


def validate_quota_item(item: Any, index: int) -> None:
    """校验一条额度记录的字段和数值范围。"""
    if not isinstance(item, dict):
        raise ValueError(f"quotas[{index}] 必须是 JSON 对象")

    missing = [field for field in REQUIRED_FIELDS if field not in item]
    if missing:
        raise ValueError(f"quotas[{index}] 缺少字段：{', '.join(missing)}")

    for field in ("model", "provider"):
        if not isinstance(item[field], str) or not item[field].strip():
            raise ValueError(f"quotas[{index}].{field} 必须是非空字符串")

    for field in ("quota_total", "quota_used"):
        value = item[field]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"quotas[{index}].{field} 必须是数字")
        if value < 0 or (field == "quota_total" and value == 0):
            raise ValueError(f"quotas[{index}].{field} 数值范围无效")

    parse_date(item["renew_date"], f"quotas[{index}].renew_date")


def load_quota_data(input_path: str) -> tuple[date, list[dict[str, Any]]]:
    """读取并校验额度 JSON，返回基准日和额度记录。"""
    path = Path(input_path)
    try:
        with path.open("r", encoding="utf-8") as file:
            data = json.load(file)
    except FileNotFoundError as exc:
        raise ValueError(f"找不到输入文件：{input_path}") from exc
    except PermissionError as exc:
        raise ValueError(f"没有权限读取输入文件：{input_path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"输入文件不是有效 JSON：第 {exc.lineno} 行") from exc

    if not isinstance(data, dict):
        raise ValueError("JSON 顶层必须是对象")
    today = parse_date(data.get("today"), "today")
    quotas = data.get("quotas")
    if not isinstance(quotas, list):
        raise ValueError("字段 quotas 必须是数组")

    for index, item in enumerate(quotas):
        validate_quota_item(item, index)
    return today, quotas


def calculate_usage_percentage(quota_total: float, quota_used: float) -> int:
    """计算已用额度百分比，并四舍五入为整数。"""
    if quota_total <= 0:
        raise ValueError("quota_total 必须大于 0")
    return int(round(quota_used / quota_total * 100))


def format_progress(percentage: int, width: int = 10) -> str:
    """将百分比格式化为文本块进度条，例如 ██████░░░░ 60%。"""
    if width <= 0:
        raise ValueError("进度条宽度必须大于 0")
    bounded = max(0, min(100, percentage))
    filled = int(round(bounded / 100 * width))
    return f"{'█' * filled}{'░' * (width - filled)} {percentage}%"


def determine_status(days_remaining: int, usage_percentage: int) -> str:
    """根据剩余天数和用量百分比确定提醒状态。"""
    if days_remaining < 0:
        return "已过期"
    if days_remaining <= 3 or usage_percentage >= 90:
        return "紧急"
    if days_remaining <= 7 or usage_percentage >= 75:
        return "注意"
    return "正常"


def build_quota_record(item: dict[str, Any], today: date) -> dict[str, Any]:
    """为一条额度记录补充剩余天数、百分比和状态。"""
    renew_date = parse_date(item["renew_date"], "renew_date")
    days_remaining = (renew_date - today).days
    usage_percentage = calculate_usage_percentage(
        item["quota_total"], item["quota_used"]
    )
    return {
        "model": item["model"],
        "provider": item["provider"],
        "quota_total": item["quota_total"],
        "quota_used": item["quota_used"],
        "renew_date": renew_date.isoformat(),
        "days_remaining": days_remaining,
        "usage_percentage": usage_percentage,
        "status": determine_status(days_remaining, usage_percentage),
    }


def sort_quota_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按状态紧急程度、剩余天数和用量排序，不修改原列表。"""
    return sorted(
        records,
        key=lambda record: (
            STATUS_ORDER[record["status"]],
            record["days_remaining"],
            -record["usage_percentage"],
            record["model"],
        ),
    )


def render_report(records: list[dict[str, Any]], today: date) -> str:
    """渲染包含总览、表格和提醒清单的 Markdown 报告。"""
    urgent_count = sum(record["status"] == "紧急" for record in records)
    expired_count = sum(record["status"] == "已过期" for record in records)
    lines = [
        f"总览：当前有 {urgent_count} 条紧急额度，{expired_count} 条已过期额度。",
        "",
        "# 免费额度到期提醒",
        "",
        f"> 计算基准日：{today.isoformat()}",
        "",
        "## 额度明细",
        "",
        "| 状态 | 模型 | 提供方 | 续期日 | 剩余天数 | 用量 | 进度 |",
        "| --- | --- | --- | --- | ---: | --- | --- |",
    ]
    for record in records:
        lines.append(
            "| {status} | {model} | {provider} | {renew_date} | "
            "{days_remaining} | {used} / {total} ({percentage}%) | {progress} |".format(
                status=record["status"],
                model=record["model"],
                provider=record["provider"],
                renew_date=record["renew_date"],
                days_remaining=record["days_remaining"],
                used=record["quota_used"],
                total=record["quota_total"],
                percentage=record["usage_percentage"],
                progress=format_progress(record["usage_percentage"]),
            )
        )

    lines.extend(["", "## 提醒清单", ""])
    reminders = [record for record in records if record["status"] != "正常"]
    if not reminders:
        lines.append("- 暂无需要关注的额度。")
    else:
        for record in reminders:
            lines.append(
                f"- **{record['status']}**：{record['provider']} / "
                f"{record['model']}，续期日 {record['renew_date']}，"
                f"剩余 {record['days_remaining']} 天，用量 {record['usage_percentage']}%。"
            )
    return "\n".join(lines) + "\n"


def write_report(output_path: str, content: str) -> None:
    """以 UTF-8 写入 Markdown 报告。"""
    path = Path(output_path)
    try:
        with path.open("w", encoding="utf-8") as file:
            file.write(content)
    except OSError as exc:
        raise ValueError(f"无法写入报告文件：{output_path}（{exc}）") from exc


def main(argv: list[str] | None = None) -> int:
    """执行命令行流程，成功返回 0，失败返回 1。"""
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print("用法：python3 quota_reminder.py 输入JSON路径 输出报告路径", file=sys.stderr)
        return 1

    input_path, output_path = args
    try:
        today, items = load_quota_data(input_path)
        records = sort_quota_records(
            [build_quota_record(item, today) for item in items]
        )
        write_report(output_path, render_report(records, today))
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    print(f"报告已生成：{output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
