"""递归查找内容相同的文件，只生成报告，绝不自动删除。"""

import argparse
import hashlib
import os
import stat
import sys
import tempfile
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path


BLOCK_SIZE = 1024 * 1024
REPORT_MARK = "<!-- duplicate_finder.py:report:v1 -->\n"
USAGE = "python3 duplicate_finder.py 扫描目录 报告路径 [--min-size 字节数]"


class ChineseParser(argparse.ArgumentParser):
    """用中文说明用法和参数错误，不依赖系统语言包。"""

    def format_usage(self):
        return "用法：" + USAGE + "\n"

    def format_help(self):
        return (
            self.format_usage()
            + "递归检查重复文件，只写报告，不自动删除。\n"
            + "  扫描目录     已存在的文件夹\n"
            + "  报告路径     新文件或本工具生成的旧报告\n"
            + "  --min-size   最小字节数（非负整数，默认 1），空文件始终单列\n"
            + "  -h, --help   显示本说明\n"
        )

    def error(self, message):
        self.exit(2, self.format_usage() + "参数错误：请提供扫描目录、报告路径，"
                  "可选参数为 --min-size 字节数。\n")


def parse_args(argv=None):
    """解析两个路径和大小门槛。"""
    parser = ChineseParser(allow_abbrev=False)
    parser.add_argument("root", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--min-size", default="1")
    args = parser.parse_args(argv)
    try:
        if not args.min_size.isdecimal():
            raise ValueError
        args.min_size = int(args.min_size)
    except ValueError:
        parser.exit(2, "参数错误：--min-size 必须是非负整数字节数。\n")
    return args


def scan_root(path):
    """使用绝对目录做内部比较，报告中再转回相对路径。"""
    try:
        root = path.resolve(strict=True)
        if root.is_dir():
            return root
    except (OSError, RuntimeError):
        pass
    raise ValueError(f"扫描目录不存在、不是目录或无法访问：{path}")


def check_report(path):
    """只解析父目录，不跟随报告文件本身的符号链接。"""
    try:
        target = path.parent.resolve(strict=True) / path.name
    except (OSError, RuntimeError) as exc:
        raise OSError(f"报告的上级目录不存在或无法访问：{path.parent}") from exc
    if not target.parent.is_dir():
        raise OSError(f"报告的上级路径不是文件夹：{target.parent}")
    try:
        info = target.lstat()
    except FileNotFoundError:
        return target
    if not stat.S_ISREG(info.st_mode):
        raise OSError(f"报告不能写入目录、符号链接或特殊文件：{target}")
    marker = REPORT_MARK.encode("utf-8")
    if info.st_size >= len(marker):
        with target.open("rb") as stream:
            stream.seek(-len(marker), 2)
            if stream.read() == marker:
                return target
    raise OSError(f"拒绝覆盖非本工具生成的文件，请另选报告路径：{target}")


@dataclass
class Scan:
    """扫描到的普通文件总量和各类明细，路径在内部均为绝对路径。"""

    root: Path
    min_size: int
    count: int = 0
    total: int = 0
    empty: list[Path] = field(default_factory=list)
    skipped: list[tuple[Path, str]] = field(default_factory=list)
    sizes: dict[int, list[tuple[Path, os.stat_result]]] = field(
        default_factory=lambda: defaultdict(list)
    )

    def add_file(self, path, info):
        """只对普通文件计数。空文件优先单列，不受大小门槛影响。"""
        size = info.st_size
        self.count += 1
        self.total += size
        if size == 0:
            self.empty.append(path)
        elif size < self.min_size:
            self.skipped.append((path, f"{size} 字节，低于大小门槛"))
        else:
            self.sizes[size].append((path, info))


@dataclass
class Group:
    """一组重复文件，保留完整指纹到生成报告时再截短。"""

    size: int
    digest: str
    paths: list[Path]

    @property
    def saving(self):
        return (len(self.paths) - 1) * self.size


def scan_directory(root, report, min_size):
    """用待查目录栈遍历，不受 Python 递归深度限制。"""
    result = Scan(root, min_size)
    pending = [root]
    while pending:
        folder = pending.pop()
        try:
            entries = sorted(folder.iterdir())
        except OSError:
            result.skipped.append((folder, "无法列出目录"))
            continue
        for path in entries:
            if path == report:
                continue
            try:
                info = path.lstat()
            except OSError:
                result.skipped.append((path, "无法获取文件信息"))
                continue
            mode = info.st_mode
            if stat.S_ISLNK(mode):
                result.skipped.append((path, "不跟随符号链接"))
            elif stat.S_ISDIR(mode):
                pending.append(path)
            elif stat.S_ISREG(mode):
                result.add_file(path, info)
            else:
                result.skipped.append((path, "不是普通文件"))
    return result


def file_snapshot(info):
    """比较文件身份、大小和修改时间，不比较读取动作可能改变的访问时间。"""
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def sha256_file(path, original):
    """每次最多读取 1 MiB；发现文件被替换或改动时返回 None。"""
    expected = file_snapshot(original)
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        if file_snapshot(os.fstat(stream.fileno())) != expected:
            return None
        while True:
            block = stream.read(BLOCK_SIZE)
            if not block:
                break
            digest.update(block)
        if file_snapshot(os.fstat(stream.fileno())) != expected:
            return None
    if file_snapshot(path.lstat()) != expected:
        return None
    return digest.hexdigest()


def find_groups(scan):
    """先排除大小唯一的文件，再在每个大小桶内按完整 SHA-256 分组。"""
    groups = []
    for size, candidates in scan.sizes.items():
        if len(candidates) < 2:
            continue
        matches = defaultdict(list)
        for path, info in candidates:
            try:
                digest = sha256_file(path, info)
            except OSError:
                scan.skipped.append((path, "无法读取文件或文件已移走"))
                continue
            if digest is None:
                scan.skipped.append((path, "扫描期间文件发生变化"))
            else:
                matches[digest].append(path)
        for digest, paths in matches.items():
            if len(paths) > 1:
                groups.append(Group(size, digest, sorted(paths)))
    return sorted(groups, key=lambda group: (-group.saving, group.paths[0]))


def path_label(root, path):
    """用相对路径显示文件；转义控制字符，避免文件名生成额外的报告行。"""
    text = path.relative_to(root).as_posix()
    text = text.encode("utf-8", "backslashreplace").decode("utf-8")
    text = text.replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t")
    if "`" in text:
        # 代码围栏比文件名中所有连续反引号都长，两侧留空以免合并。
        fence = "`" * (text.count("`") + 1)
        return f"{fence} {text} {fence}"
    return f"`{text}`"


def group_lines(root, groups):
    """第一行直接给结论；不把排序靠前的文件视为应该保留的文件。"""
    files = sum(len(group.paths) for group in groups)
    saving = sum(group.saving for group in groups)
    lines = [
        f"发现 {len(groups)} 组重复文件，共涉及 {files} 个文件，"
        f"按每组保留一份估算可释放 {saving:,} 字节。",
        "",
        "**本工具只写报告，绝不自动删除文件。是否删除、删除哪一份由你决定。**",
        "",
        "路径均相对于扫描目录。实际可释放空间会受硬链接、压缩等因素影响。",
        "",
        "## 重复文件",
        "",
    ]
    if not groups:
        lines.extend(["未发现符合条件的重复文件。", ""])
    for number, group in enumerate(groups, 1):
        lines.extend([
            f"### 第 {number} 组（{len(group.paths)} 个文件）",
            "",
            f"单个大小：{group.size:,} 字节；SHA-256 前 12 位：`{group.digest[:12]}`；"
            f"估算可释放：{group.saving:,} 字节。",
            "",
        ])
        lines.extend(f"- {path_label(root, path)}" for path in group.paths)
        lines.append("")
    return lines


def render_report(scan, groups):
    """汇总扫描范围和例外项；生成标记放在末尾，不遮挡第一句结论。"""
    lines = group_lines(scan.root, groups)
    lines.extend([f"## 空文件（{len(scan.empty)} 个，不计入重复组）", ""])
    if scan.empty:
        for path in sorted(scan.empty):
            lines.append(f"- {path_label(scan.root, path)}")
    else:
        lines.append("无。")
    lines.extend([
        "",
        "## 扫描统计",
        "",
        f"- 文件总数：{scan.count:,} 个（含空文件和低于门槛的普通文件）",
        f"- 总大小：{scan.total:,} 字节",
        f"- 比较门槛：至少 {scan.min_size:,} 字节（非空文件）",
        f"- 跳过项：{len(scan.skipped):,} 项",
        "",
    ])
    if scan.skipped:
        lines.extend(["### 跳过明细", ""])
        for path, reason in sorted(scan.skipped):
            lines.append(f"- {path_label(scan.root, path)}：{reason}")
        lines.append("")
    return "\n".join(lines) + "\n" + REPORT_MARK


def write_report(target, text):
    """新建时不覆盖已有文件；更新时只替换已核验的旧报告。"""
    data = text.encode("utf-8")
    try:
        with target.open("xb") as stream:
            stream.write(data)
        return
    except FileExistsError:
        pass

    before = file_snapshot(target.lstat())
    check_report(target)
    # 和报告在同一文件系统，替换时不必跨盘复制。
    with tempfile.TemporaryDirectory(dir=target.parent) as work:
        pending = Path(work) / "report.tmp"
        pending.write_bytes(data)
        if before != file_snapshot(target.lstat()):
            raise OSError("写入前报告路径发生变化，已停止更新")
        pending.replace(target)


def main(argv=None):
    """命令行入口，返回供终端或其他脚本判断的退出码。"""
    args = parse_args(argv)
    try:
        root = scan_root(args.root)
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    try:
        report = check_report(args.report)
        scan = scan_directory(root, report, args.min_size)
        groups = find_groups(scan)
        write_report(report, render_report(scan, groups))
    except OSError as exc:
        print(f"错误：无法写入报告：{exc}", file=sys.stderr)
        return 1

    print(f"报告已生成：{args.report}（{len(groups)} 组重复，跳过 {len(scan.skipped)} 项）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
