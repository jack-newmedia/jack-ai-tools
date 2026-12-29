"""离线比较待查选题与已发标题，生成 Markdown 报告。"""

import argparse
import html
import re
import sys
import unicodedata
from pathlib import Path
from typing import Iterable, List, Optional, Set, Tuple


HIGH_THRESHOLD = 0.85
NEAR_THRESHOLD = 0.60


def normalize(title: str) -> str:
    """统一宽度、大小写，忽略空白和标点，不修改原始标题。"""
    text = unicodedata.normalize("NFKC", title).casefold()
    return "".join(
        char for char in text
        if not char.isspace() and not unicodedata.category(char).startswith("P")
    )


def split_cells(line: str) -> List[str]:
    """按未转义的竖线拆列，允许省略表格外框。"""
    line = line.strip()
    cells = re.split(r"(?<!\\)\|", line)
    if line.startswith("|"):
        cells = cells[1:]
    if cells and not cells[-1]:
        cells.pop()
    return [cell.strip().replace(r"\|", "|") for cell in cells]


def title_column(header: str, separator: str) -> Optional[int]:
    """同时检查表头和下一行的对齐标记，避免把普通段落当成表头。"""
    names = [cell.strip("* ") for cell in split_cells(header)]
    marks = split_cells(separator)
    if len(names) != len(marks) or "标题" not in names:
        return None
    if not all(re.fullmatch(r":?-+:?", mark) for mark in marks):
        return None
    return names.index("标题")


def parse_published(markdown: str) -> List[str]:
    """按原顺序读取表格和列表，跳过空标题、表外段落及小节标题。"""
    lines = markdown.splitlines()
    titles = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        i += 1
        if not line:
            continue
        column = title_column(line, lines[i]) if i < len(lines) else None
        if column is not None:
            i += 1  # 跳过对齐行
            while i < len(lines) and "|" in lines[i]:
                cells = split_cells(lines[i])
                if column < len(cells) and normalize(cells[column]):
                    titles.append(cells[column])
                i += 1
            continue

        item = re.match(r"(?:[-+*]|\d+[.)])\s+(.+)", line)
        if item:
            # 带元数据的列表按“日期 | 组别 | 标题”处理。
            fields = split_cells(item.group(1))
            if fields and normalize(fields[-1]):
                titles.append(fields[-1])
    return titles


def parse_topics(text: str) -> List[str]:
    """逐行读入，不去重，便于和待查文件核对。"""
    return [line.strip() for line in text.splitlines() if normalize(line)]


def bigrams(text: str) -> Set[str]:
    """按相邻两个字符切分，重复出现的片段只计一次。"""
    return {text[i:i + 2] for i in range(len(text) - 1)}


def jaccard(left: Set[str], right: Set[str]) -> float:
    """交集大小除以并集大小；没有二元组时交给编辑距离判断。"""
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def edit_distance(left: str, right: str) -> int:
    """计算单字符插入、删除、替换的最少总次数。"""
    if len(left) < len(right):
        left, right = right, left
    previous = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        current = [i]
        for j, b in enumerate(right, 1):
            current.append(min(
                previous[j] + 1,           # 删除
                current[j - 1] + 1,        # 插入
                previous[j - 1] + (a != b)  # 替换或保留
            ))
        previous = current
    return previous[-1]


class Title:
    """保留原文供展示，比较时只使用清洗后的特征。"""

    def __init__(self, raw: str) -> None:
        self.raw = raw
        self.text = normalize(raw)
        self.pairs = bigrams(self.text)

    def similarity(self, other: 'Title') -> float:
        """取二元组 Jaccard 和归一化编辑相似度的较高值。"""
        if not self.text or not other.text:
            return 0.0
        if self.text == other.text:
            return 1.0
        length = max(len(self.text), len(other.text))
        distance = edit_distance(self.text, other.text)
        return max(jaccard(self.pairs, other.pairs), (length - distance) / length)


RISK_ORDER = ("高风险重复", "疑似相近", "安全", "无可比数据")


def risk_level(score: Optional[float]) -> str:
    """先按完整分数判级，显示时再舍入。"""
    if score is None:
        return RISK_ORDER[3]
    if score >= HIGH_THRESHOLD:
        return RISK_ORDER[0]
    if score >= NEAR_THRESHOLD:
        return RISK_ORDER[1]
    return RISK_ORDER[2]


def best_match(topic: Title, published: Iterable[Title]) -> Tuple[str, Optional[float]]:
    """扫描全部已发标题，只有严格更高的分数才替换当前结果。"""
    best_title = "—"
    best_score = None
    for candidate in published:
        score = topic.similarity(candidate)
        if best_score is None or score > best_score:
            best_title = candidate.raw
            best_score = score
    return best_title, best_score


def escape_cell(text: str) -> str:
    """转义可能破坏表格结构或改变标题显示的 Markdown 字符。"""
    safe = html.escape(text, quote=False)
    return re.sub(r"([\\|`*_\[\]~])", r"\\\1", safe)


def report_rows(topics: List[str], published: List[Title]) -> List[str]:
    """按风险档位分组，组内按待查顺序追加。"""
    groups = {level: [] for level in RISK_ORDER}
    for index, raw in enumerate(topics, 1):
        nearest, score = best_match(Title(raw), published)
        level = risk_level(score)
        percent = "—" if score is None else f"{score:.2%}"
        groups[level].append(
            f"| {index} | {escape_cell(raw)} | {escape_cell(nearest)} "
            f"| {percent} | {level} |"
        )
    return [row for level in RISK_ORDER for row in groups[level]]


def build_report(markdown: str, topics_text: str) -> str:
    """从两个输入文件的内容生成完整 Markdown 报告。"""
    published = [Title(raw) for raw in parse_published(markdown)]
    topics = parse_topics(topics_text)
    lines = [
        "# 选题查重报告", "",
        f"有效已发标题：{len(published)} 条；有效待查选题：{len(topics)} 条。", "",
    ]
    if not published:
        lines.extend(["**未找到有效已发标题，请检查清单格式或补充数据。**", ""])
    if not topics:
        lines.append("没有有效的待查选题。")
        return "\n".join(lines) + "\n"

    lines.extend([
        "| 待查序号 | 新选题 | 最像的已发标题 | 相似度 | 风险等级 |",
        "| ---: | --- | --- | ---: | --- |",
        *report_rows(topics, published), "",
        "待查序号按有效选题编号。高风险优先，同级按待查序号排列。", "",
        "标题统一宽度和大小写、去除标点和空白后，取字符二元组 Jaccard 与编辑相似度的较高值。",
        f"原始得分 ≥ {HIGH_THRESHOLD:.0%} 为高风险重复，"
        f"≥ {NEAR_THRESHOLD:.0%} 且 < {HIGH_THRESHOLD:.0%} 为疑似相近，"
        f"低于 {NEAR_THRESHOLD:.0%} 为安全。仅衡量文字相似度，请人工复核。",
    ])
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("published", type=Path, help="已发清单 Markdown 文件")
    parser.add_argument("topics", type=Path, help="每行一条的待查选题文件")
    parser.add_argument("output", type=Path, help="输出报告路径")
    args = parser.parse_args()
    try:
        if args.output.exists() and any(
            args.output.samefile(source) for source in (args.published, args.topics)
        ):
            parser.error("报告路径不能与输入文件相同。")
        markdown = args.published.read_text(encoding="utf-8-sig")
        topics = args.topics.read_text(encoding="utf-8-sig")
        report = build_report(markdown, topics)
        args.output.write_text(report, encoding="utf-8")
    except UnicodeDecodeError as exc:
        print(f"输入文件不是有效的 UTF-8 文本：{exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"文件读写失败：{exc}", file=sys.stderr)
        return 1
    print(f"已生成报告：{args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
