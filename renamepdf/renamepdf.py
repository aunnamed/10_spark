#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
renamepdf.py —— 按 PDF 页面指定坐标区域的文字批量重命名 PDF 文件

规则：
    file_name = 原文件名（不含扩展名）
    prefix    = 页面指定坐标矩形内的文字
    suffix    = 页面另一处指定坐标矩形内的文字
    新文件名  = prefix + file_name + "-" + suffix + .pdf
    -m 模式：新文件名 = 从 file_name 中删掉第一处 prefix（从前往后找）、
                        第一处 suffix（从后往前找）；匹配忽略大小写，都没找到则不改名
    --prefix / --suffix：只处理前缀或后缀；两个都不写时默认同时处理。

输出约定：
    运行中显示单行刷新的进度条；正常结束后输出 "Done！"，
    若存在 prefix 与 suffix 都为空而跳过的文件，再列出这些文件名。
    目录里没有任何 PDF 时，直接输出 "No pdf was found!" 并结束。

坐标说明（单位 point，1 point = 1/72 英寸）：
    先读取页面尺寸 width = page.width，height = page.height，
    再按相对偏移计算两个矩形：
        prefix 区域：(width-257, height-54)  -> (width-235, height-25)
        suffix 区域：(width-54,  height-54)  -> (width-28,  height-25)
    默认原点为页面左上角、y 轴向下（pdfplumber 坐标系），即这两个框位于页面右下角。
    若你的参考坐标来自"左下角为原点、y 向上"的工具（如 PDF 原生坐标系），
    加 --origin bottom-left 即可按那个方向取。

用法示例（Typer CLI）：
    python renamepdf.py                          # 处理当前目录，文件名全小写
    python renamepdf.py /path/to/dir             # 处理指定目录里的全部 PDF
    python renamepdf.py a.pdf b.pdf /path/to/dir # 可一次给多个 PDF / 文件夹
    python renamepdf.py /path/to/dir --dry-run   # 只打印改名计划，不动文件
    python renamepdf.py /path/to/dir -r          # 连子目录一起处理（--recursive 的短写）
    python renamepdf.py . -u                     # 新文件名中的字母全部大写
    python renamepdf.py . -l                     # 新文件名中的字母全部小写（同默认）
    python renamepdf.py . -m                     # 从文件名里删掉 prefix / suffix 片段
    python renamepdf.py . --prefix               # 只处理前缀（加前缀或删除前缀）
    python renamepdf.py . --suffix               # 只处理后缀（加后缀或删除后缀）
    python renamepdf.py . --origin bottom-left   # 改为按左下角原点解读偏移
    python renamepdf.py . --prefix-rect 0,0,100,40 --suffix-rect 0,60,100,100
    python renamepdf.py -h                       # 查看全部参数
    python renamepdf.py -v                       # 查看版本号

版本：v1.2.0（新增 --prefix / --suffix，2026-12-07）

依赖：pip install pdfplumber typer
"""

from __future__ import annotations

__version__ = "1.2.0"        # 支持 --prefix / --suffix 单独控制前缀或后缀

import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

import typer

try:
    import pdfplumber
except ImportError:
    sys.stderr.write("错误：缺少依赖 pdfplumber，请先执行  pip install pdfplumber\n")
    sys.exit(1)

# 相对页面右下角的偏移矩形：(dx0, dy0, dx1, dy1)
PREFIX_OFFSETS = (-257.0, -54.0, -235.0, -25.0)
SUFFIX_OFFSETS = (-54.0, -54.0, -28.0, -25.0)

ORIGIN_CHOICES = ("top-left", "bottom-left")


@dataclass
class RenameOptions:
    """CLI 参数集合（内部传递用）"""
    paths: tuple = ()          # 原样保存的 CLI 参数（PDF 路径或文件夹）
    origin: str = "top-left"
    prefix_rect: Optional[tuple] = None
    suffix_rect: Optional[tuple] = None
    page: int = 1
    sep: str = "-"
    recursive: bool = False
    dry_run: bool = False
    no_progress: bool = False
    remove: bool = False
    use_prefix: bool = True       # 是否处理前缀
    use_suffix: bool = True       # 是否处理后缀
    case_mode: str = "lower"      # upper / lower，仅用于正常拼名模式
    case_explicit: bool = False   # -m 模式下只有显式给了 -u / -l 才改大小写


# ---------------------------------------------------------------- 参数解析
def parse_rect(text: str) -> tuple:
    """把 'x0,y0,x1,y1' 解析成四元组，并校验范围。"""
    parts = [p.strip() for p in text.split(",")]
    if len(parts) != 4:
        raise ValueError(f"坐标格式应为 x0,y0,x1,y1，收到：{text}")
    try:
        x0, y0, x1, y1 = (float(p) for p in parts)
    except ValueError:
        raise ValueError(f"坐标必须是数字，收到：{text}")
    if x1 <= x0 or y1 <= y0:
        raise ValueError(f"要求 x1>x0 且 y1>y0，收到：{text}")
    return (x0, y0, x1, y1)


# ---------------------------------------------------------------- 坐标计算
def offsets_to_rect(width: float, height: float, offsets: tuple, origin: str) -> tuple:
    """把相对右下角的偏移矩形换算成 top-left 原点的绝对矩形。"""
    dx0, dy0, dx1, dy1 = offsets
    x0, y0, x1, y1 = width + dx0, height + dy0, width + dx1, height + dy1
    if origin == "bottom-left":
        # y 向上 -> y 向下：上下边界互换后翻转
        y0, y1 = height - y1, height - y0
    return (x0, y0, x1, y1)


def rect_of(absolute, offsets, width, height, origin) -> tuple:
    """优先用手动绝对矩形；否则用相对偏移，统一换算成 top-left 坐标。"""
    if absolute:
        r = absolute
        if origin == "bottom-left":
            r = (r[0], height - r[3], r[2], height - r[1])
        return r
    return offsets_to_rect(width, height, offsets, origin)


# ---------------------------------------------------------------- 进度条
class ProgressBar:
    """单行进度条（三个脚本共用同一份实现，改样式时三处一起改）

    样式： [################--------] 12/34  35%  文件名  备注
      · 只在交互终端里绘制，并且写到 stderr；输出被重定向到文件时自动静默，不污染日志
      · 非交互环境可设环境变量 NO_PROGRESS=1 关掉
      · close() 会把这一行擦干净，之后打印的 Done! / 报告路径不会和它挤在一起
    """

    def __init__(self, total: int = 1, enabled: bool = True,
                 bar_width: int = 24, stream=None) -> None:
        self.total = max(1, int(total))
        self.done = 0
        self.name = ""
        self.bar_width = bar_width
        self.stream = stream if stream is not None else sys.stderr
        self.on = (bool(enabled) and not os.environ.get("NO_PROGRESS")
                   and hasattr(self.stream, "isatty") and self.stream.isatty())
        self.line_len = 0

    def _term_width(self) -> int:
        try:
            return shutil.get_terminal_size((110, 20)).columns
        except Exception:
            return 110

    @staticmethod
    def _clip(text: str, width: int) -> str:
        if width <= 0:
            return ""
        return text if len(text) <= width else text[: width - 1] + "…"

    def update(self, done: int = 0, label: str = "", note: str = "",
               fraction: float = 0.0, total: Optional[int] = None) -> None:
        """done=已完成项数，fraction=当前项内部进度(0-1)，note=附加说明（如「页 2/5」）"""
        if total:
            self.total = max(1, int(total))
        if not self.on:
            return
        done = max(0, min(int(done), self.total))
        frac = (done + max(0.0, min(1.0, float(fraction)))) / self.total
        frac = max(0.0, min(1.0, frac))
        filled = int(self.bar_width * frac)
        bar = "#" * filled + "-" * (self.bar_width - filled)
        line = "[%s] %d/%d %3.0f%%" % (bar, done, self.total, frac * 100)
        tail = "  ".join(part for part in (label, note) if part)
        if tail:
            line += "  " + self._clip(tail, self._term_width() - len(line) - 2)
        self.stream.write("\r" + line + " " * max(0, self.line_len - len(line)))
        self.stream.flush()
        self.line_len = len(line)

    # ---- 便捷方法：一个文件一套（diffpdf 直接用这三个）
    def file_start(self, name: str) -> None:
        self.name = name
        self.update(self.done, label=name)

    def page(self, index: int, count: int) -> None:
        frac = (index / count) if count else 0.0
        self.update(self.done, label=self.name, note="页 %d/%d" % (index, count),
                    fraction=frac)

    def file_end(self) -> None:
        self.done = min(self.done + 1, self.total)
        self.update(self.done, label=self.name)

    def close(self) -> None:
        if self.line_len:
            self.stream.write("\r" + " " * self.line_len + "\r")
            self.stream.flush()
            self.line_len = 0

    def finish(self) -> None:
        self.close()


# ---------------------------------------------------------------- 文字提取
def text_in_rect(page, rect) -> str:
    """提取矩形范围内的文字，按阅读顺序（先上后下、先左后右）拼接。"""
    x0, y0, x1, y1 = rect
    try:
        words = page.extract_words(
            use_text_flow=False, keep_blank_chars=False, extra_attrs=[]
        )
    except TypeError:                      # 兼容旧版本签名
        words = page.extract_words()

    picked = []
    for w in words:
        cx = (w["x0"] + w["x1"]) / 2.0
        cy = (w["top"] + w["bottom"]) / 2.0
        # 用词的中心点判断是否落在矩形内，避免跨边界的长词被整体误收
        if x0 <= cx <= x1 and y0 <= cy <= y1:
            picked.append(w)

    if not picked:
        return ""

    picked.sort(key=lambda w: (round(w["top"], 1), w["x0"]))

    out, prev = [], None
    for w in picked:
        if prev is not None:
            same_line = abs(w["top"] - prev["top"]) < 3.0
            gap = w["x0"] - prev["x1"]
            if not same_line:
                out.append(" ")             # 换行：用空格分隔
            elif gap > 1.0:
                out.append(" ")             # 同一行但词间有明显空隙
        out.append(w["text"])
        prev = w
    return "".join(out)


# ---------------------------------------------------------------- 文件名处理
_ILLEGAL = re.compile(r'[\\/:*?"<>|]')
_CTRL = re.compile(r"[\x00-\x1f\x7f]")


def sanitize(name: str, max_len: int = 180) -> str:
    """清洗成合法文件名：去掉控制字符与非法字符，折叠空白，限制长度。"""
    name = _CTRL.sub(" ", name)
    name = name.replace("\u3000", " ")
    name = _ILLEGAL.sub("", name)
    name = re.sub(r"\s+", " ", name).strip()
    name = name.strip(".")                  # Windows 不允许以点结尾
    if len(name) > max_len:
        name = name[:max_len].strip()
    return name


def find_ignore_case(name: str, frag: str, from_end: bool = False) -> int:
    """忽略大小写查找 frag 在 name 中的位置，返回原字符串下标，找不到返回 -1。

    用 re.IGNORECASE 而不是先 casefold() 再查找，这样返回的下标始终对应
    原字符串（某些字符大小写转换后会改变长度，直接下标会错位）。
    """
    if not frag:
        return -1
    hits = [m.start() for m in re.finditer(re.escape(frag), name, re.IGNORECASE)]
    if not hits:
        return -1
    return hits[-1] if from_end else hits[0]


def strip_fragments(name: str, prefix: str, suffix: str, sep: str = "-") -> str:
    """-m 模式：从前往后删掉第一处 prefix，再从后往前删掉第一处 suffix。

    匹配忽略大小写（PDF 里的 NO12 与文件名里的 no12 视为同一个）；
    只删找到的第一处，删完即停，不再继续搜索；没找到的部分保持原样。
    删除 suffix 时，紧贴它前面的连字符（sep，默认 "-"）一并删掉；
    prefix 后面紧跟的连字符同样一并删掉。sep 不是常见连接符时，
    再尝试删掉一个紧邻的 "-" / "_" / 空格。
    """
    FALLBACK_SEPS = ("-", "_", " ")

    def _split_sep(text: str, at: int, before: bool):
        """在 at 处找紧邻的连接符，返回要额外删掉的长度。"""
        if sep and len(sep) <= (at if before else len(text) - at):
            chunk = text[at - len(sep):at] if before else text[at:at + len(sep)]
            if chunk == sep:
                return len(sep)
        if before and at >= 1 and text[at - 1] in FALLBACK_SEPS:
            return 1
        if not before and at < len(text) and text[at] in FALLBACK_SEPS:
            return 1
        return 0

    if prefix:
        i = find_ignore_case(name, prefix)             # 从前往后
        if i != -1:
            end = i + len(prefix)
            end += _split_sep(name, end, before=False)  # 连带前缀后的连字符
            name = name[:i] + name[end:]
    if suffix:
        i = find_ignore_case(name, suffix, from_end=True)   # 从后往前
        if i != -1:
            start = i - _split_sep(name, i, before=True)    # 连带后缀前的连字符
            name = name[:start] + name[i + len(suffix):]
    return name


def unique_target(target: Path) -> Path:
    """目标文件已存在时追加 _1、_2 … 避免覆盖。"""
    if not target.exists():
        return target
    stem, ext = target.stem, target.suffix
    i = 1
    while True:
        candidate = target.with_name(f"{stem}_{i}{ext}")
        if not candidate.exists():
            return candidate
        i += 1


# ---------------------------------------------------------------- 参数展开
def collect_targets(raws, recursive):
    """把命令行参数解析成待处理的 PDF 列表。

    每个参数按下面三种情况处理：
      · PDF 文件  → 直接处理这个文件
      · 文件夹    → 处理它（含子文件夹，按 recursive）里的 .pdf
      · 其他      → 记进“非法参数”，处理结束后统一列印
    同一个文件（按绝对路径、忽略大小写）只处理一次。
    """
    pdfs, invalid, seen = [], [], set()

    def add(path: Path) -> None:
        key = str(path.resolve()).lower()
        if key not in seen:
            seen.add(key)
            pdfs.append(path)

    for raw in raws:
        p = Path(raw).expanduser()
        if p.is_dir():
            it = p.rglob("*") if recursive else p.glob("*")
            for f in sorted(it):
                if f.is_file() and f.suffix.lower() == ".pdf":
                    add(f)
        elif p.is_file() and p.suffix.lower() == ".pdf":
            add(p)
        else:
            invalid.append(raw)
    return pdfs, invalid


def print_invalid(invalid) -> None:
    """处理结束后列印非法参数（原样回显，方便改命令）"""
    for raw in invalid:
        print(f"Invalid argument: {raw}")


# ---------------------------------------------------------------- 主流程
def run(opts: RenameOptions, records=None) -> int:
    # 1) 参数逐个展开：PDF 文件直接收；文件夹扫其中的 .pdf；其余记为非法参数
    pdf_files, invalid = collect_targets(opts.paths or (".",), opts.recursive)

    abs_prefix = opts.prefix_rect
    abs_suffix = opts.suffix_rect

    # 没有 PDF，直接结束（非法参数仍然要报出来）
    if not pdf_files:
        print("No pdf was found!")
        print_invalid(invalid)
        return 2 if invalid else 0

    unprocessed = []          # prefix 与 suffix 都为空、跳过的文件
    failed_files = []         # 读取失败/改名失败的文件及原因
    renamed = failed = 0

    def handle_one(pdf_path: Path):
        """处理单个 PDF，返回 (状态, 附加信息)；状态为 renamed / skipped / failed / none。"""
        file_name = pdf_path.stem

        try:
            with pdfplumber.open(str(pdf_path)) as pdf:
                if len(pdf.pages) < opts.page:
                    return "failed", f"没有第 {opts.page} 页"

                page = pdf.pages[opts.page - 1]
                width, height = float(page.width), float(page.height)

                # 3) 先取页面尺寸，再算两个矩形
                prect = rect_of(abs_prefix, PREFIX_OFFSETS, width, height, opts.origin)
                srect = rect_of(abs_suffix, SUFFIX_OFFSETS, width, height, opts.origin)

                prefix = text_in_rect(page, prect).strip() if opts.use_prefix else ""
                suffix = text_in_rect(page, srect).strip() if opts.use_suffix else ""

        except Exception as exc:                       # 加密、损坏、扫描件等
            return "failed", f"读取出错 —— {exc}"

        # 启用的部分都为空：跳过，不处理
        if not prefix and not suffix:
            return "skipped", pdf_path.name

        if opts.remove:
            # -m：在文件名里删除 prefix（从前往后找第一处）和 suffix（从后往前找第一处）
            new_stem = strip_fragments(file_name, prefix, suffix, opts.sep)
            if new_stem == file_name:                  # 两处都没找到，什么都不做
                return "none", None
            if opts.case_explicit:                     # 只有显式给了 -u / -l 才改大小写
                new_stem = new_stem.upper() if opts.case_mode == "upper" else new_stem.lower()
            new_stem = sanitize(new_stem)
            # 整名被删空、或只剩标点符号，无法安全改名，保持原样
            if not new_stem or not any(ch.isalnum() for ch in new_stem):
                return "none", None
        else:
            # 新文件名 = prefix + file_name + "-" + suffix；未启用的部分不参与拼接
            new_stem = prefix + file_name
            if suffix:
                new_stem += opts.sep + suffix
            # 大小写处理：-u 全大写，-l 或默认全小写；中文字符不受影响
            new_stem = new_stem.upper() if opts.case_mode == "upper" else new_stem.lower()
            new_stem = sanitize(new_stem)

            if not new_stem:
                return "skipped", pdf_path.name

        new_name = new_stem + pdf_path.suffix.lower()
        if new_name == pdf_path.name:                  # 名字没变，无需处理
            return "none", None

        target = unique_target(pdf_path.with_name(new_name))

        if opts.dry_run:                               # 预览：只打印计划
            print(f"{pdf_path.name} -> {target.name}")
            return "renamed", target.name

        try:
            pdf_path.rename(target)
        except OSError as exc:
            return "failed", f"重命名失败 —— {exc}"
        return "renamed", target.name

    # 进度条：仅在终端显示；--dry-run 时改用逐条打印计划
    progress = ProgressBar(len(pdf_files),
                           enabled=not opts.no_progress and not opts.dry_run)

    for idx, pdf_path in enumerate(pdf_files, 1):
        progress.update(idx - 1, pdf_path.name)
        status, info = handle_one(pdf_path)

        if status == "renamed":
            renamed += 1
        elif status == "skipped":
            unprocessed.append(info)
        elif status == "failed":
            failed += 1
            failed_files.append((pdf_path.name, info))

        if records is not None:
            records.append({
                "status": status,
                "old": pdf_path.name,
                "new": info if status == "renamed" else None,
                "reason": info if status == "failed" else None,
            })

        progress.update(idx, pdf_path.name)

    progress.close()

    # 结束汇总
    print("Done!")
    print_invalid(invalid)
    if unprocessed:
        print(f"\n未处理的 PDF（prefix 与 suffix 均为空，共 {len(unprocessed)} 个）：")
        for name in unprocessed:
            print(f"  {name}")
    if failed_files:
        sys.stdout.flush()                             # 保证与 stdout 的输出顺序一致
        sys.stderr.write(f"\n处理失败（共 {len(failed_files)} 个）：\n")
        for name, reason in failed_files:
            sys.stderr.write(f"  {name}：{reason}\n")

    return 2 if (failed or invalid) else 0


# ---------------------------------------------------------------- CLI（Typer）
def _show_version(value: bool) -> None:
    """-v / --version：打印版本号后直接退出（is_eager，优先于其他参数校验）"""
    if value:
        print(f"renamepdf v{__version__}")
        raise typer.Exit(code=0)


app = typer.Typer(
    add_completion=False,
    rich_markup_mode=None,
    context_settings={"help_option_names": ["-h", "--help"]},
    help="按 PDF 指定坐标区域的文字批量重命名 PDF 文件。",
)


@app.command(no_args_is_help=False)
def cli(
    paths: Optional[List[str]] = typer.Argument(
        None, help="PDF 文件或文件夹，可写多个；一个都不写则处理当前目录"),
    origin: str = typer.Option(
        "top-left", "--origin", metavar="MODE",
        help="坐标原点方向：top-left = 左上角为原点、y 向下（pdfplumber 默认）；"
             "bottom-left = 左下角为原点、y 向上（PDF 原生坐标系）"),
    prefix_rect: Optional[str] = typer.Option(
        None, "--prefix-rect", metavar="x0,y0,x1,y1",
        help="手动指定 prefix 的绝对矩形，给了就不再用相对偏移"),
    suffix_rect: Optional[str] = typer.Option(
        None, "--suffix-rect", metavar="x0,y0,x1,y1",
        help="手动指定 suffix 的绝对矩形，给了就不再用相对偏移"),
    page: int = typer.Option(1, "--page", min=1, metavar="N",
                             help="读取文字所用的页码（从 1 开始）"),
    sep: str = typer.Option("-", "--sep", metavar="TEXT",
                            help="file_name 与 suffix 之间的连接符（传空串则直接相连）"),
    recursive: bool = typer.Option(False, "-r", "--recursive/--no-recursive",
                                   help="递归处理子目录中的 PDF"),
    dry_run: bool = typer.Option(False, "--dry-run/--no-dry-run",
                                 help="只打印改名计划，不实际重命名"),
    no_progress: bool = typer.Option(False, "--no-progress/--progress",
                                     help="不显示进度条（也可用环境变量 NO_PROGRESS=1）"),
    remove: bool = typer.Option(
        False, "-m", "--remove",
        help="删除模式：忽略大小写，在文件名中从前往后删掉第一处 prefix、"
             "从后往前删掉第一处 suffix；都没找到则不改名"),
    prefix_flag: bool = typer.Option(
        False, "--prefix",
        help="只处理前缀；--prefix 与 --suffix 都不写时两者都处理"),
    suffix_flag: bool = typer.Option(
        False, "--suffix",
        help="只处理后缀；--prefix 与 --suffix 都不写时两者都处理"),
    upper: bool = typer.Option(False, "-u", "--upper",
                               help="新文件名中的字母全部转成大写"),
    lower: bool = typer.Option(False, "-l", "--lower",
                               help="新文件名中的字母全部转成小写（这也是默认行为）"),
    version: bool = typer.Option(
        False, "-v", "--version", is_eager=True, callback=_show_version,
        help="显示版本号并退出",
    ),
) -> None:
    """按 PDF 指定坐标区域的文字批量重命名 PDF 文件。"""
    if origin not in ORIGIN_CHOICES:
        raise typer.BadParameter(f"只能是 {' 或 '.join(ORIGIN_CHOICES)}", param_hint="--origin")
    if upper and lower:
        raise typer.BadParameter("-u 与 -l 只能选一个", param_hint="-u/--upper 与 -l/--lower")

    abs_prefix = abs_suffix = None
    for label, raw in (("--prefix-rect", prefix_rect), ("--suffix-rect", suffix_rect)):
        if raw is None:
            continue
        try:
            parsed = parse_rect(raw)
        except ValueError as exc:
            raise typer.BadParameter(str(exc), param_hint=label)
        if label == "--prefix-rect":
            abs_prefix = parsed
        else:
            abs_suffix = parsed

    opts = RenameOptions(
        paths=tuple(paths or ()),
        origin=origin,
        prefix_rect=abs_prefix,
        suffix_rect=abs_suffix,
        page=page,
        sep=sep,
        recursive=recursive,
        dry_run=dry_run,
        no_progress=no_progress,
        remove=remove,
        use_prefix=prefix_flag or not suffix_flag,
        use_suffix=suffix_flag or not prefix_flag,
        case_mode="upper" if upper else "lower",
        case_explicit=bool(upper or lower),
    )
    raise typer.Exit(code=run(opts))


if __name__ == "__main__":
    app()
#（注：内容由AI生成）
