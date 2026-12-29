"""quota_reminder.py 的自检测试。"""

from datetime import date

from quota_reminder import (
    build_quota_record,
    calculate_usage_percentage,
    determine_status,
    format_progress,
    render_report,
    sort_quota_records,
)


passed = 0


def check(name: str, condition: bool) -> None:
    """断言测试条件并记录通过数量。"""
    global passed
    assert condition, f"测试失败：{name}"
    passed += 1
    print(f"PASS {name}")


check("已过期状态", determine_status(-1, 20) == "已过期")
check("3天内紧急状态", determine_status(3, 20) == "紧急")
check("90%用量紧急状态", determine_status(20, 90) == "紧急")
check("正常状态", determine_status(8, 74) == "正常")
check("百分比计算", calculate_usage_percentage(1000, 600) == 60)
check("文本进度条", format_progress(60) == "██████░░░░ 60%")

records_for_sorting = [
    {"model": "normal", "status": "正常", "days_remaining": 30, "usage_percentage": 10},
    {"model": "urgent", "status": "紧急", "days_remaining": 2, "usage_percentage": 20},
    {"model": "expired", "status": "已过期", "days_remaining": -1, "usage_percentage": 20},
    {"model": "notice", "status": "注意", "days_remaining": 7, "usage_percentage": 75},
]
ordered_models = [item["model"] for item in sort_quota_records(records_for_sorting)]
check("排序顺序", ordered_models == ["expired", "urgent", "notice", "normal"])

sample_records = [
    build_quota_record(
        {
            "model": "expired-model",
            "provider": "示例云甲",
            "quota_total": 100,
            "quota_used": 20,
            "renew_date": "2025-02-28",
        },
        date(2025, 3, 1),
    ),
    build_quota_record(
        {
            "model": "urgent-model",
            "provider": "示例云乙",
            "quota_total": 100,
            "quota_used": 90,
            "renew_date": "2025-03-20",
        },
        date(2025, 3, 1),
    ),
]
report_text = render_report(sort_quota_records(sample_records), date(2025, 3, 1))
check(
    "报告总览",
    report_text.splitlines()[0] == "总览：当前有 1 条紧急额度，1 条已过期额度。",
)
check("报告首行总览", report_text.startswith("总览：当前有 1 条紧急额度，1 条已过期额度。"))
check("报告包含进度块", "█████████░ 90%" in report_text)

print(f"PASS 计数：{passed}")
