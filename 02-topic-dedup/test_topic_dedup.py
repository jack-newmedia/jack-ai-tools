"""用标准库和 assert 自检选题查重工具。"""

import topic_dedup as dedup


def score(left, right):
    return dedup.Title(left).similarity(dedup.Title(right))


def test_identical():
    value = score("城市屋顶花园养护指南", "城市屋顶花园养护指南")
    assert value == 1.0
    assert dedup.risk_level(value) == "高风险重复"


def test_similar():
    value = score("雨天骑行的七个安全细节", "雨天骑行的十个安全细节")
    assert dedup.risk_level(value) == "高风险重复", value
    value = score("新手怎样在阳台种植小番茄", "新手如何在阳台种植小番茄")
    assert dedup.risk_level(value) == "疑似相近", value


def test_unrelated():
    value = score("陶瓷烧制工艺", "天文观测日记")
    assert value == 0.0
    assert dedup.risk_level(value) == "安全"


def test_normalization():
    assert score("旧衣物回收后去了哪里？", " 旧衣物，回收 后\t去了哪里! ") == 1.0
    assert score("ＡＩ：选题　查重。", "ai选题查重") == 1.0
    assert dedup.parse_topics("\n？？\n  甲  \n甲\n") == ["甲", "甲"]


def test_thresholds():
    assert dedup.risk_level(0.85) == "高风险重复"
    assert dedup.risk_level(0.849999) == "疑似相近"
    assert dedup.risk_level(0.60) == "疑似相近"
    assert dedup.risk_level(0.599999) == "安全"
    assert score("甲乙丙丁戊", "甲乙丙己庚") == 0.60


def test_algorithms():
    assert score("甲", "甲") == 1.0
    assert score("甲", "乙") == 0.0
    assert dedup.edit_distance("", "乙丙") == 2
    assert dedup.edit_distance("甲乙丙", "甲丁乙") == 2
    assert dedup.bigrams("甲乙甲乙") == {"甲乙", "乙甲"}
    # 重复片段的二元组集合相同，Jaccard 在这里高于编辑相似度。
    assert score("甲乙甲乙", "甲乙甲乙甲乙") == 1.0
    assert score("甲乙丙", "甲丁丙") == 2 / 3


def test_empty_input():
    report = dedup.build_report("", "阳台园艺")
    assert "| 1 | 阳台园艺 | — | — | 无可比数据 |" in report
    assert "未找到有效已发标题" in report
    assert "没有有效的待查选题" in dedup.build_report("- 阳台园艺", " \n。")
    assert "有效待查选题：0 条" in dedup.build_report("", "")


def test_markdown():
    text = (
        "# 五月选题\n\n"
        "| 组别 | 标题 | 日期 |\n"
        "| :--- | :---: | ---: |\n"
        "| 生活 | 厨房\\|收纳 | 2025-05-08 |\n"
        "| 科普 |  | 2025-05-09 |\n\n"
        "- 城市散步\n"
        "1. 2025-05-10 | 阅读 | 书架整理\n"
    )
    assert dedup.parse_published(text) == ["厨房|收纳", "城市散步", "书架整理"]
    report = dedup.build_report(text, "厨房|收纳")
    assert r"厨房\|收纳 | 厨房\|收纳 | 100.00%" in report


def test_risk_order():
    report = dedup.build_report(
        "- 甲乙丙丁戊\n- 天气预报",
        "学习编程\n甲乙丙己庚\n天气 预报!\n甲乙丙丁戊\n山水画",
    )
    rows = [line for line in report.splitlines() if line.startswith("| ")][2:]
    assert [row.split("|")[1].strip() for row in rows] == ["3", "4", "2", "1", "5"], rows
    assert "天气 预报! | 天气预报 | 100.00% | 高风险重复" in rows[0]
    assert "60.00% | 疑似相近" in rows[2]


def test_ties():
    best = dedup.best_match(dedup.Title("晨跑"), [dedup.Title("晨跑!"), dedup.Title("晨跑")])
    assert best == ("晨跑!", 1.0)


def test_cli():
    import subprocess
    import sys
    from pathlib import Path
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as folder:
        published = Path(folder) / "published.md"
        topics = Path(folder) / "topics.txt"
        output = Path(folder) / "report.md"
        published.write_text("- 蝴蝶迁徙", encoding="utf-8-sig")
        topics.write_text("蝴蝶 迁徙。", encoding="utf-8-sig")
        command = [sys.executable, dedup.__file__, str(published), str(topics)]
        result = subprocess.run(command + [str(output)], capture_output=True)
        assert result.returncode == 0, result.stderr
        assert "蝴蝶迁徙 | 100.00% | 高风险重复" in output.read_text(encoding="utf-8")
        original = published.read_bytes()
        result = subprocess.run(command + [str(published)], capture_output=True)
        assert result.returncode != 0
        assert published.read_bytes() == original


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("请去掉 -O 选项后再运行，确保断言生效。")
    tests = [
        test_identical, test_similar, test_unrelated, test_normalization,
        test_thresholds, test_algorithms, test_empty_input, test_markdown,
        test_risk_order, test_ties, test_cli,
    ]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
    print(f"PASS：{len(tests)} 项测试全部通过")
