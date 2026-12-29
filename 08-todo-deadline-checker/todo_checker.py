"""读取 Markdown 待办清单，按截止日生成独立的 Markdown 报告。"""

import argparse
import re
import sys
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable, List, Optional, Sequence


CHECKBOX = re.compile(r"-\s+\[([ xX])\]\s+(.+)")
DATE_MARKER = re.compile(r"(?<!\S)@")
DATE_FORMAT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
GROUPS = ("已逾期", "今天到期", "3天内到期", "以后", "无日期", "已完成", "日期格式错误")


@dataclass(frozen=True)
class Todo:
    """只有错误日期需要保存原标记，避免与没写日期混淆。"""

    title: str
    done: bool
    due: Optional[date] = None
    bad_marker: Optional[str] = None


def parse_date(text: str) -> date:
    """固定使用带连字符的十位日期，不接受其他 ISO 格式。"""
    if not DATE_FORMAT.fullmatch(text):
        raise ValueError("日期格式应为 YYYY-MM-DD")
    return date.fromisoformat(text)


def choose_today(lines: Iterable[str], override: Optional[str]) -> date:
    """命令行优先于文件首个非空行，最后才使用本地日期。"""
    if override is not None:
        value = override
        source = "--today"
    else:
        first = next((line.strip() for line in lines if line.strip()), "")
        if not first.startswith("today:"):
            return date.today()
        value = first[len("today:"):].strip()
        source = "清单开头的 today:"

    try:
        return parse_date(value)
    except ValueError:
        raise ValueError(
            f"{source} 基准日无效：{value!r}。请填写真实日期，格式为 YYYY-MM-DD。"
        ) from None


def parse_todo(line: str) -> Optional[Todo]:
    """解析一行复选框，忽略标题、普通列表和空行。"""
    match = CHECKBOX.fullmatch(line.strip())
    if not match:
        return None

    done = match.group(1).lower() == "x"
    body = match.group(2)
    # 只认前面有空白（或位于正文开头）的最后一个 @，不拆开正文中的单词。
    marker_start = None
    for marker in DATE_MARKER.finditer(body):
        marker_start = marker.start()
    if marker_start is None:
        return Todo(body, done)

    title = body[:marker_start].rstrip() or "（未填写事项）"
    raw = body[marker_start:]
    try:
        due = parse_date(raw[1:])
    except ValueError:
        return Todo(title, done, bad_marker=raw)
    return Todo(title, done, due=due)


def classify(todo: Todo, today: date) -> str:
    """每条待办只进一个组，已完成的事项不参与到期统计。"""
    if todo.bad_marker is not None:
        return "日期格式错误"
    if todo.done:
        return "已完成"
    if todo.due is None:
        return "无日期"

    days = (todo.due - today).days
    if days < 0:
        return "已逾期"
    if days == 0:
        return "今天到期"
    if days <= 3:
        return "3天内到期"
    return "以后"


def table_cell(text: str) -> str:
    """转义会拆分表格或被当作 HTML 的字符。"""
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace("\\", "\\\\").replace("|", "\\|"))


def table_row(todo: Todo, today: date) -> str:
    """展示原始错误标记；已完成或缺少有效日期时不再倒计时。"""
    deadline = todo.bad_marker or "—"
    remaining = "—"
    if todo.due is not None:
        deadline = todo.due.isoformat()
        if not todo.done:
            days = (todo.due - today).days
            remaining = f"逾期 {-days} 天" if days < 0 else f"{days} 天"
    return f"| {table_cell(todo.title)} | {table_cell(deadline)} | {remaining} |"


def build_report(todos: Iterable[Todo], today: date) -> str:
    """先分组再统计，总览和表格共用同一批数据。"""
    groups = {name: [] for name in GROUPS}
    for todo in todos:
        groups[classify(todo, today)].append(todo)

    overview = (
        f"已逾期 {len(groups['已逾期'])} 条，今天到期 {len(groups['今天到期'])} 条，"
        f"3天内到期 {len(groups['3天内到期'])} 条。"
    )
    result = [overview, "", f"基准日：{today.isoformat()}", ""]
    for name in GROUPS:
        items = groups[name]
        result.extend([f"## {name}（{len(items)} 条）", ""])
        if not items:
            continue
        if name == "日期格式错误":
            result.extend(["请在原清单中改为有效的 @YYYY-MM-DD 日期后重跑。", ""])
        result.extend(["| 事项 | 截止日 | 剩余天数 |", "| --- | --- | ---: |"])
        items.sort(key=lambda item: item.due or date.max)
        result.extend(table_row(item, today) for item in items)
        result.append("")
    return "\n".join(result)


def read_todos(source: Path) -> List[str]:
    """只读打开清单，也兼容带 BOM 的 UTF-8 文件。"""
    try:
        return source.read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        raise ValueError(f"找不到待办文件：{source}") from None
    except UnicodeDecodeError:
        raise ValueError(f"待办文件不是有效的 UTF-8 文本：{source}") from None
    except OSError:
        raise ValueError(f"无法读取待办文件：{source}，请检查文件路径和权限。") from None


def check_output(source: Path, target: Path) -> None:
    """拒绝同一文件的不同路径、硬链接，以及不适合作为报告的目标。"""
    if target.exists() and source.samefile(target):
        raise ValueError("报告不能覆盖原待办文件，请换一个输出路径。")
    if target.is_symlink() or (target.exists() and not target.is_file()):
        raise ValueError(f"报告路径不能是目录、符号链接或特殊文件：{target}")
    if not target.parent.is_dir():
        raise ValueError(f"报告目录不存在：{target.parent}")


def write_report(source: Path, target: Path, report: str) -> None:
    """先写到同一目录，再一次性替换目标，避免中途截断旧报告。"""
    temporary = None
    try:
        check_output(source, target)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=target.parent,
            prefix=".todo-", suffix=".tmp", delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write(report)
        temporary.replace(target)
    except OSError:
        raise ValueError(f"无法写入报告：{target}，请检查路径、权限和磁盘空间。") from None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class TodoParser(argparse.ArgumentParser):
    """使用中文帮助与错误提示，保留 argparse 的标准退出码。"""

    def format_help(self) -> str:
        return (
            "用法：python3 todo_checker.py 输入清单 输出报告 [--today YYYY-MM-DD]\n"
            "读取 Markdown 复选框，按到期时间生成报告。请使用不同的输入和输出文件。\n"
            "  --today YYYY-MM-DD   覆盖清单中的基准日，例如 2026-01-01\n"
            "  -h, --help           显示本说明\n"
        )

    def error(self, message: str) -> None:
        self.exit(2, "错误：命令行参数有误，请检查文件名、选项和参数数量。\n" + self.format_help())


def parse_args(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    parser = TodoParser(allow_abbrev=False)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--today", metavar="YYYY-MM-DD")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    try:
        lines = read_todos(args.source)
        today = choose_today(lines, args.today)
        todos = [item for line in lines if (item := parse_todo(line)) is not None]
        report = build_report(todos, today)
        write_report(args.source, args.target, report)
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    except OSError:
        print("错误：文件操作失败，请检查文件路径和权限。", file=sys.stderr)
        return 2

    print(f"报告已生成：{args.target}（共 {len(todos)} 条待办）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
