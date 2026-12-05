#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
addtrialmark.py —— 批量给 PDF 加盖「试做图纸」印章（红字、红框、底色透明）

用法（Typer CLI）：
    python addtrialmark.py                         # 处理当前文件夹下的 PDF（不含子文件夹）
    python addtrialmark.py "D:\\图纸"                # 处理指定文件夹（同样不含子文件夹）
    python addtrialmark.py "D:\\图纸" -r            # 连子文件夹一起处理（--recursive 的短写）
    python addtrialmark.py "D:\\图纸" --backup       # 覆盖前保留一份 .bak 备份
    python addtrialmark.py a.pdf b.pdf "D:\\图纸"   # 可一次给多个 PDF / 文件夹
    python addtrialmark.py --stamp-width 140        # 印章大小（红框宽度，单位 pt）
    python addtrialmark.py --margin-right 465 --margin-bottom 108
    python addtrialmark.py --font C:/Windows/Fonts/STZHONGS.TTF   # 换字体（文件会变大）
    python addtrialmark.py "D:\\图纸" -m             # 把已盖的印章删掉（恢复未盖章状态）
    python addtrialmark.py -h                       # 查看全部参数
    python addtrialmark.py -v                       # 查看版本号

输出：盖章后的 PDF 原名不变，直接覆盖原文件；处理过程中显示进度条，
      正常跑完打印 Done!；目录里没有 PDF 时打印 No pdf was found!
      -m 模式删完打印 Removed stamp: N page(s) / M file(s)，没有印章打印 No stamp was found!

印章样式取自附件图片（框 255×65、框线 4、文字墨迹 246×54，按像素量取），
用矢量方式重绘：红色线条 + 红色文字，没有任何白底，任意放大不虚、不遮挡图纸。

位置规则：
    印章红框左上角 = (页面宽 - 465, 页面高 - 108)
    每页都按自己的宽高计算：红框左边缘距页面右边 465 pt、红框上边缘距页面底边 108 pt。
    红框宽默认 140 pt，高按 255:65 比例（约 35.7 pt）。
    页面装不下时自动等比缩小并留 6 pt 安全边距。

版本：v1.1.0（参数可给多个 PDF 文件或文件夹，2026-11-23）

依赖：pip install pymupdf typer
"""

from __future__ import annotations

__version__ = "1.1.0"        # 支持多个 PDF / 文件夹参数

import os
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

import typer

try:
    import pymupdf as fitz
except ImportError:  # 兼容老版本包名
    import fitz


# ----------------------------------------------------------------------------
# 印章几何比例（按附件图片量取，改这里即可整体换比例）
# ----------------------------------------------------------------------------
FRAME_H_RATIO = 65 / 255      # 框高 / 框宽
STROKE_RATIO = 4 / 65         # 框线宽 / 框高
INK_H_RATIO = 54 / 65         # 文字墨迹高 / 框高
INK_W_RATIO = 246 / 255       # 文字墨迹宽 / 框宽
LEFT_BEARING_EM = 0.05        # 首字左侧留白 / 字号

# 内置中文字体（Droid Sans Fallback）：墨迹高 0.895 em，顶边距基线 0.81 em
BUILTIN_FONT = "china-ss"
INK_H_EM_BUILTIN = 0.895
INK_TOP_EM_BUILTIN = 0.810
# 外部字体（按 Noto Sans CJK 实测，仅近似）
INK_H_EM_FILE = 0.945
INK_TOP_EM_FILE = 0.855

BOLD_WIDTH_EM = 0.022         # 内置字体描边宽度（相对字号），还原附件笔画粗细
RED = (1.0, 0.0, 0.0)         # 纯红
DEFAULT_TEXT = "试做图纸"
EDGE_GAP = 6.0                # 页面边缘最小留白（pt）


@dataclass
class StampOptions:
    """CLI 参数集合（内部传递用，避免在函数之间传一大串参数）"""
    paths: tuple = ()          # 原样保存的 CLI 参数（PDF 路径或文件夹）
    backup: bool = False
    recursive: bool = False
    stamp_width: float = 140.0
    margin_right: float = 465.0
    margin_bottom: float = 108.0
    text: str = DEFAULT_TEXT
    font: Optional[str] = None
    remove_stamp: bool = False


def load_font(explicit=None):
    """返回 (fitz.Font, 是否内置字体)。"""
    if explicit:
        if not os.path.exists(explicit):
            raise SystemExit(f"指定的字体文件不存在：{explicit}")
        return fitz.Font(fontfile=explicit), False
    return fitz.Font(fontname=BUILTIN_FONT), True


ERRORS = []

# -m 删除模式的统计（最后一个文件处理完统一打印）
STATS = {"removed_pages": 0, "removed_files": 0, "skipped_pages": 0}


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

    # ---- 便捷方法：一个文件一套（pdf_diff 直接用这三个）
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


def _flip_rotation(m):
    """旋转矩阵取转置 = 反方向旋转，用来抵消页面 /Rotate，让印章在屏幕上始终是正的。"""
    return fitz.Matrix(m.a, m.c, m.b, m.d, 0, 0)


def stamp_page(page, font, text, stamp_width, margin_right,
               margin_bottom, builtin=True):
    """给单页盖章。返回 True 表示已盖，False 表示页面太小跳过。"""
    page_w, page_h = page.rect.width, page.rect.height      # 视觉尺寸（含旋转效果）

    frame_w = float(stamp_width)
    frame_h = frame_w * FRAME_H_RATIO
    stroke = frame_h * STROKE_RATIO

    # ---- 位置：红框左上角 = (页面宽 - 465, 页面高 - 108)
    x0 = page_w - float(margin_right)
    y0 = page_h - float(margin_bottom)            # 框顶边（从页顶往下量）
    if x0 < EDGE_GAP:
        x0 = EDGE_GAP
    if y0 < EDGE_GAP:
        y0 = EDGE_GAP
    avail_w = page_w - EDGE_GAP - x0
    avail_h = page_h - EDGE_GAP - y0
    if avail_w <= 1 or avail_h <= 1:
        return False
    scale = min(1.0, avail_w / frame_w, avail_h / frame_h)
    if scale <= 0:
        return False
    frame_w *= scale
    frame_h *= scale
    stroke *= scale

    x1, y1 = x0 + frame_w, y0 + frame_h

    rot = page.rotation
    m = page.derotation_matrix if rot else fitz.Identity    # 视觉坐标 -> 内容坐标
    if rot:
        page.set_rotation(0)                # 临时摆正坐标系，盖完再恢复

    # ---- 红框：线以路径为中心，内缩半个线宽，使外沿正好等于规定尺寸
    page.draw_rect(fitz.Rect(x0 + stroke / 2, y0 + stroke / 2,
                             x1 - stroke / 2, y1 - stroke / 2) * m,
                   color=RED, width=stroke)

    # ---- 红字
    if builtin:
        ink_h_em, ink_top_em = INK_H_EM_BUILTIN, INK_TOP_EM_BUILTIN
    else:
        ink_h_em, ink_top_em = INK_H_EM_FILE, INK_TOP_EM_FILE

    fs = INK_H_RATIO * frame_h / ink_h_em
    natural_w = font.text_length(text, fontsize=fs) or 1.0
    stretch = (INK_W_RATIO * frame_w) / natural_w
    ink_w = natural_w * stretch

    x_start = x0 + (frame_w - ink_w) / 2 - LEFT_BEARING_EM * fs
    baseline = (y0 + y1) / 2 + (ink_top_em - ink_h_em / 2) * fs

    pivot = fitz.Point(x_start, baseline)
    if rot:
        pivot = pivot * m
    morph = (pivot, fitz.Matrix(stretch, 1) * _flip_rotation(m))
    if builtin:
        # 内置字体笔画偏细，用描边（render_mode=2）把笔画加粗到接近附件；
        # 这样字体只嵌极小一部分，PDF 体积几乎不涨。
        page.insert_text(pivot, text, fontsize=fs, fontname=BUILTIN_FONT,
                         color=RED, fill=RED, render_mode=2,
                         border_width=BOLD_WIDTH_EM, morph=morph)
    else:
        tw = fitz.TextWriter(page.rect)
        tw.append(pivot, text, font=font, fontsize=fs)
        tw.write_text(page, color=RED, morph=morph)

    if rot:
        page.set_rotation(rot)
    return True


# ----------------------------------------------------------------------------
# 删除已盖的印章（-m）
#   印章是本脚本自己加的两条独立内容流：一条只画红框，一条只写红字。
#   这里只清空“整条流里除了红色印章什么都没画”的小内容流，
#   页面原有的大内容流（图纸线条、标题栏文字）一个字节都不碰，
#   所以删完印章后，它下面的 AUTHOR / REVIEWER / APPROVER 等文字完好无损。
# ----------------------------------------------------------------------------
STAMP_STREAM_MAX = 900        # 我们写的印章流只有 70 / 154 字节，留足余量


def _is_red(color) -> bool:
    """颜色是不是纯红"""
    if color is None:
        return False
    try:
        return tuple(round(float(c), 2) for c in color[:3]) == (1.0, 0.0, 0.0)
    except (TypeError, ValueError):
        return False


def _has_other_color(raw: bytes) -> bool:
    """内容流里是否出现过红色以外的填充/描边颜色"""
    if b"0 0 0 rg" in raw or b"0 0 0 RG" in raw:
        return True
    for m in re.finditer(rb"([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+r[gG]", raw):
        if tuple(float(x) for x in m.groups()) != (1.0, 0.0, 0.0):
            return True
    # 灰度颜色（0 g / .5 G 之类）
    if re.search(rb"(?<![\d.])[-\d.]+\s+[gG](?![\w])", raw):
        return True
    return False


def _stamp_stream_kind(raw: bytes):
    """这条内容流是不是本脚本盖的印章：'frame'（红框）/ 'text'（红字）/ None"""
    if not raw or len(raw) > STAMP_STREAM_MAX:
        return None
    if b"1 0 0 rg" not in raw and b"1 0 0 RG" not in raw:
        return None
    if b"Do" in raw or b"/OC" in raw:          # 图片、可选内容组：不是印章
        return None
    if _has_other_color(raw):
        return None
    has_rect = b" re" in raw
    has_text = b"TJ" in raw or b"Tj" in raw
    if has_rect and not has_text:
        return "frame"
    if has_text and not has_rect:
        return "text"
    return None


def remove_stamps(page, doc):
    """删掉这一页上的印章，返回 (删掉的红框流数, 删掉的文字流数)。

    · (0, 0)：页面上没有本脚本的印章（正常情况，不动它）
    · None  ：看得见红色印章、但定位不到整条内容流，交给上层计入“跳过”

    宁可不动也不误删：本脚本的印章必然是“红框 + 红字”成对出现，
    所以只有两者都在页面上、并且都能定位到整条内容流时才删；
    缺一样就认定不是我们的印章（例如图纸自带的红色批注），这一页原样不动。
    """
    frames = [d for d in page.get_drawings()
              if d.get("type") in ("s", "fs") and _is_red(d.get("color"))]
    texts = [s for s in page.get_texttrace() if _is_red(s.get("color"))]
    if not frames or not texts:
        return 0, 0

    found = {"frame": [], "text": []}
    for xref in page.get_contents():
        try:
            raw = doc.xref_stream(xref) or b""
        except Exception:
            continue
        kind = _stamp_stream_kind(raw)
        if kind:
            found[kind].append(xref)

    if not found["frame"] or not found["text"]:
        return None                              # 看得见印章却定位不到，交给上层统计

    for xref in found["frame"] + found["text"]:
        doc.update_stream(xref, b" ")          # 只清空印章那一条流
    return len(found["frame"]), len(found["text"])


def collect_targets(raws, recursive):
    """把命令行参数解析成待处理的 PDF 列表。

    每个参数按下面三种情况处理：
      · PDF 文件  → 直接处理这个文件
      · 文件夹    → 处理它（含子文件夹，按 recursive）里的 .pdf
      · 其他      → 记进“非法参数”，处理结束后统一列印
    同一个文件（按绝对路径、忽略大小写）只处理一次；~$ 开头的 Word/Excel 临时件跳过。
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
                if (f.is_file() and f.suffix.lower() == ".pdf"
                        and not f.name.startswith("~$")):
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


def process(path, opts: StampOptions, font, builtin):
    """原地覆盖处理单个 PDF。成功返回 True；失败/未处理返回 False（只报错，不报过程）。"""
    try:
        doc = fitz.open(path)
    except Exception as e:
        ERRORS.append(f"× 打开失败 {path}: {e}")
        return False

    try:
        if doc.needs_pass or len(doc) == 0:
            return False

        touched = False
        if opts.remove_stamp:                    # -m：只删已有的印章，不盖新章
            for page in doc:
                result = remove_stamps(page, doc)
                if result is None:               # 有印章但定位失败：这一页不动，单独报数
                    STATS["skipped_pages"] += 1
                    continue
                frames, text_runs = result
                if frames or text_runs:
                    touched = True
                    STATS["removed_pages"] += 1
        else:
            mark = opts.text
            for page in doc:
                if mark in page.get_text():      # 已盖过的不重复盖
                    continue
                if stamp_page(page, font, mark, opts.stamp_width,
                              opts.margin_right, opts.margin_bottom, builtin):
                    touched = True
        if not touched:
            return False
        if opts.remove_stamp:
            STATS["removed_files"] += 1

        # 先写临时文件，再原子替换，避免写一半把原文件弄坏
        fd, tmp = tempfile.mkstemp(suffix=".pdf", dir=str(path.parent))
        os.close(fd)
        try:
            doc.save(tmp, garbage=3, deflate=True)
            doc.close()
            if opts.backup:
                bak = path.with_suffix(path.suffix + ".bak")
                if not bak.exists():
                    shutil.copy2(path, bak)
            os.replace(tmp, path)
            tmp = None
        finally:
            if tmp and os.path.exists(tmp):
                os.remove(tmp)
        return True
    except Exception as e:
        ERRORS.append(f"× 处理失败 {path}: {e}")
        return False
    finally:
        if not doc.is_closed:
            doc.close()


# ----------------------------------------------------------------------------
# CLI（Typer）
# ----------------------------------------------------------------------------
def _show_version(value: bool) -> None:
    """-v / --version：打印版本号后直接退出（is_eager，优先于其他参数校验）"""
    if value:
        print(f"addtrialmark v{__version__}")
        raise typer.Exit(code=0)


app = typer.Typer(
    add_completion=False,
    rich_markup_mode=None,
    context_settings={"help_option_names": ["-h", "--help"]},
    help="给 PDF 批量加盖「试做图纸」印章（红字红框、底色透明），原地覆盖原文件；-m 则删除已有印章。",
)


@app.command(no_args_is_help=False)
def cli(
    paths: Optional[List[str]] = typer.Argument(
        None, help="PDF 文件或文件夹，可写多个；一个都不写则处理当前目录"),
    backup: bool = typer.Option(False, "--backup/--no-backup",
                                help="覆盖前保留 .bak 备份"),
    remove_stamp: bool = typer.Option(False, "-m", "--remove-stamp",
                                      help="删除模式：把已经盖上的印章去掉（不再盖新章，按红色识别，与 --text 无关）"),
    recursive: bool = typer.Option(False, "-r", "--recursive/--no-recursive",
                                   help="是否递归处理子文件夹，默认只处理当前层"),
    stamp_width: float = typer.Option(140.0, "--stamp-width", metavar="PT",
                                      help="红框宽度(pt)，高度按 255:65 自动换算"),
    margin_right: float = typer.Option(465.0, "--margin-right", metavar="PT",
                                       help="红框左边缘距页面右边(pt)"),
    margin_bottom: float = typer.Option(108.0, "--margin-bottom", metavar="PT",
                                        help="红框上边缘距页面底边(pt)"),
    text: str = typer.Option(DEFAULT_TEXT, "--text", metavar="TEXT",
                             help="印章文字"),
    no_progress: bool = typer.Option(False, "--no-progress/--progress",
                                     help="不显示进度条（也可用环境变量 NO_PROGRESS=1）"),
    font: Optional[str] = typer.Option(None, "--font", metavar="PATH",
                                       help="指定中文字体文件(.ttf/.ttc/.otf)，默认用 PDF 内置中文字体"),
    version: bool = typer.Option(
        False, "-v", "--version", is_eager=True, callback=_show_version,
        help="显示版本号并退出",
    ),
) -> None:
    """批量给 PDF 盖章：印章红框左上角 = (页面宽-465, 页面高-108)，即左边缘距右 465pt、上边缘距底 108pt。"""
    opts = StampOptions(
        paths=tuple(paths or ()),
        backup=backup,
        recursive=recursive,
        stamp_width=stamp_width,
        margin_right=margin_right,
        margin_bottom=margin_bottom,
        text=text,
        font=font,
        remove_stamp=remove_stamp,
    )
    try:
        font_obj, builtin = load_font(opts.font)
    except SystemExit as exc:                  # 字体问题：沿用原来的提示与退出码
        print(exc, file=sys.stderr)
        raise typer.Exit(code=1)

    pdfs, invalid = collect_targets(opts.paths or (".",), opts.recursive)

    if not pdfs:
        print("No pdf was found!")
        print_invalid(invalid)
        raise typer.Exit(code=2 if invalid else 0)

    progress = ProgressBar(len(pdfs), enabled=not no_progress)
    for i, pdf in enumerate(pdfs, 1):
        progress.update(i - 1, pdf.name)
        process(pdf, opts, font_obj, builtin)
        progress.update(i, pdf.name)

    progress.close()
    for msg in ERRORS:
        print(msg)
    if opts.remove_stamp:
        if STATS["skipped_pages"]:
            print(f"Skipped {STATS['skipped_pages']} page(s): "
                  "stamp seen but its content stream was not found")
        if not STATS["removed_pages"]:
            print("No stamp was found!")
            print_invalid(invalid)
            raise typer.Exit(code=2 if invalid else 0)
        print(f"Removed stamp: {STATS['removed_pages']} page(s) / "
              f"{STATS['removed_files']} file(s)")
    print("Done!")
    print_invalid(invalid)
    raise typer.Exit(code=2 if invalid else 0)


if __name__ == "__main__":
    app()
#（注：内容由AI生成）
