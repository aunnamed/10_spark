#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
diffpdf.py —— 比较两个 PDF 文件的视觉差异

只做一层比较：把每一页渲染成位图，逐像素比对。适合图纸、版式文件、扫描件这类
“文字层不可靠、标注细碎”的材料——不依赖 PDF 里的文字，也不做逐行文字 diff。

功能：
  · 两个参数都是目录时，自动比较两边同名/同相对路径的 PDF，找不到对应的文件跳过并列出
  · --left / --right / --both 允许某一侧（或两侧）缺少对应文件：该侧独有文件单独成报告，
    缺失的一侧显示 Not Found，中间的对比图显示实际存在的那一页
  · 用 -f 指定 CSV 清单时批量比较：第一行是两个子目录名（相对 CSV 所在目录或当前目录），
    之后每行是两边对应的文件名；CSV 编码自动识别 UTF-8 / GB18030 / UTF-16
  · 逐页对齐：用页面尺寸 + 缩略图 + 文字指纹做加权相似度，再做保序动态规划配对，
    版面相近的页不会被随意错配；--no-align 可退化为按页码配对，--debug-align 可打印配对明细
  · 逐像素差异统计 + 差异标注图（红=只在左侧，绿=只在右侧）；--blur 可容忍抗锯齿/亚像素偏移
  · 页面尺寸变化会单独列出；文档属性（metadata）不参与比较，也不会影响退出码
  · 执行时在终端显示进度条（--no-progress 可关闭；重定向输出时自动静默）
  · 单文件 HTML 报告：摘要、页面尺寸差异、每页三张图（A / 差异标注 / B）与像素差比例；
    点击图片打开灯箱，滚轮缩放、← → 换图、↑ ↓ 换结果；
    灯箱内可加批注（方框 / 圆 / 铅笔 / 箭头 / 文字，可调线宽、字号、线色、文字色、底色与底色透明度），
    按住 Shift：方框 / 圆画成正方形 / 正圆，铅笔吸附到水平、竖直或 45° 直线；
    双击已落盘的文字可改字（双击空白结束编辑），Ctrl+C / Ctrl+V 可复制粘贴选中的批注，
    批注可选中拖动、缩放手柄调整，
    Delete 键或工具条删除按钮删掉选中的那一条，
    下拉菜单可删本页全部 / 全部页面；改动自动记入浏览器本地草稿，重开报告自动恢复，
    报告缩略图同步显示；有未导出的批注时，关闭页面前浏览器会提示一次（导出或放弃）；
    导出一律另存新文件，不改原文件
  · 退出码：0=相同，1=有差异，2=出错（任何异常都返回 2，可放进 CI）
  · 控制台编码自适应：符号不会在 GBK 终端上抛 UnicodeEncodeError

用法：
    python diffpdf.py old.pdf new.pdf
    python diffpdf.py old.pdf new.pdf --dpi 150 --threshold 20
    python diffpdf.py 旧图纸目录/ 新图纸目录/ --out diff.html
    python diffpdf.py old.pdf new.pdf --out report.html --json summary.json --save-images
    python diffpdf.py -f pairs.csv --out report.html
    python diffpdf.py 旧图纸目录/ 新图纸目录/ --left      # 左侧独有文件也出报告，右侧标 Not Found
    python diffpdf.py 旧图纸目录/ 新图纸目录/ --both      # 左右任一侧独有都出报告
    python diffpdf.py old.pdf new.pdf --blur 1.2 --min-ratio 0.0002   # 容忍导出器抗锯齿差异
    python diffpdf.py old.pdf new.pdf --debug-align       # 打印逐页配对明细
    python diffpdf.py -h            # 查看全部参数（CLI 由 Typer 生成，短参数 -f 保留）
    python diffpdf.py -v            # 查看版本号

版本：v1.1.0（2026-11-27）：修复控制台编码崩溃、页对齐错配、内存随页数膨胀、CSV 编码/路径、
    元数据差异不展示、--json/--save-images 路径与命名、--dpi 语义、灯箱若干交互问题

依赖：pymupdf  pillow  numpy  typer
    pip install pymupdf pillow numpy typer
"""

from __future__ import annotations

__version__ = "1.1.0"

import base64
import csv
import io
import json
import os
import re
import shutil
import sys
import threading
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import typer

try:
    import pymupdf
except ImportError:  # 旧版本只有 fitz
    import fitz as pymupdf

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

# 报告页样式与灯箱放在仓库根目录的 common/，与 commentpdf 共用同一份
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
from common.lightbox import CSS, LIGHTBOX  # noqa: E402

# ---------------------------------------------------------------- 控制台编码

# GBK(cp936) 里没有 ⚠ ✓ ⇄ 这些符号，直接 print 会抛 UnicodeEncodeError 并在写报告前中断。
# 这里按当前 stdout 能编码的字符选择符号，并给流加 errors="replace"，文件名里的怪字符也不会炸。


def _tune_streams() -> None:
    """让 stdout/stderr 遇到无法编码的字符时替换而不是抛异常"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError, io.UnsupportedOperation):
            pass


def _encode_ok(text: str) -> bool:
    enc = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        text.encode(enc)
        return True
    except (UnicodeEncodeError, LookupError):
        return False


def _symbol(utf8: str, ascii_fallback: str) -> str:
    return utf8 if _encode_ok(utf8) else ascii_fallback


SYM_WARN = _symbol("⚠", "[!]")
SYM_OK = _symbol("✓", "OK")
SYM_SWAP = _symbol("⇄", "<->")
SYM_ARROW = _symbol("→", "->")

# ---------------------------------------------------------------- 数据结构


@dataclass
class PageDiff:
    """一对页面的比较结果（任一侧可为 None，代表该页缺失）

    图片一律以 base64 字符串保存：逐页渲染出的 numpy 数组每页约 6.5MB（A4@150dpi），
    如果留到最后再编码，几百页就会把内存吃光。这里算完立刻编码、立刻丢弃数组。
    """
    page_a: Optional[int] = None          # A 文档页序号（从 1 开始）
    page_b: Optional[int] = None
    changed_ratio: Optional[float] = None  # 像素差异比例 0~1
    thumb_a: Optional[str] = None          # 缩略图 data URI（PNG，报告排版用）
    thumb_b: Optional[str] = None
    thumb_o: Optional[str] = None          # 差异标注图缩略图
    big_a: Optional[str] = None            # 灯箱大图 data URI（JPEG；差异图是 PNG）
    big_b: Optional[str] = None
    big_o: Optional[str] = None
    width: Optional[int] = None            # 渲染后的像素宽高（占位框比例用）
    height: Optional[int] = None
    size_a: Optional[tuple[int, int]] = None   # 页面尺寸（pt）
    size_b: Optional[tuple[int, int]] = None
    diff_pixels: Optional[int] = None
    error: Optional[str] = None


@dataclass
class Report:
    file_a: str
    file_b: str
    pages_a: int = 0
    pages_b: int = 0
    pages: list[PageDiff] = field(default_factory=list)
    rel_a: Optional[str] = None           # 目录模式下相对根目录的路径
    rel_b: Optional[str] = None
    min_pixels: int = 8                   # 少于此像素数视为抗锯齿噪声
    min_ratio: float = 0.0                # 差异比例下限（与 min_pixels 同时满足才算差异）
    meta_changes: list[tuple[str, str, str]] = field(default_factory=list)
    size_changes: list[tuple[int, str, str]] = field(default_factory=list)  # 页面尺寸变化
    meta_ignored: bool = True             # 文档属性始终不参与比较；字段仅为 JSON 兼容保留
    size_a: int = 0
    size_b: int = 0
    dir_a: Optional[str] = None           # CSV 模式：这一行两列所对应的目录
    dir_b: Optional[str] = None
    single_side: Optional[str] = None     # 'a'/'b'：这一侧有文件、另一侧缺失（Not Found）
    align_note: Optional[str] = None      # --debug-align：配对明细

    def page_changed(self, p: PageDiff) -> bool:
        if p.page_a is None or p.page_b is None or p.error:
            return True
        if (p.diff_pixels or 0) <= self.min_pixels:
            return False
        if self.min_ratio and (p.changed_ratio or 0.0) < self.min_ratio:
            return False
        return True

    @property
    def identical(self) -> bool:
        return (
            self.pages_a == self.pages_b
            and not self.size_changes      # 页面尺寸是内容差异；文档属性不参与判定
            and all(
                p.page_a is not None
                and p.page_b is not None
                and not self.page_changed(p)
                for p in self.pages
            )
        )

    @property
    def changed_pages(self) -> list[PageDiff]:
        return [p for p in self.pages if self.page_changed(p)]

    @property
    def changed_slots(self) -> int:
        """统计用的“差异页数”，不超过文档页数

        两边完全不匹配时每条缺失都会占一行（8 页对 8 页会得到 16 条），
        直接拿条目数当页数会显示成 “16/8 页”，对不上直觉。
        """
        return min(len(self.changed_pages), max(self.pages_a, self.pages_b))


# ---------------------------------------------------------------- 运行参数


@dataclass
class DiffOptions:
    """CLI 参数集合（内部传递用，替代原来临时拼的 SimpleNamespace）"""
    a: Optional[str] = None                   # 左侧 PDF 或目录
    b: Optional[str] = None                   # 右侧 PDF 或目录
    files: Optional[str] = None               # -f 批量 CSV 清单
    out: str = "diffpdf_report.html"
    json: Optional[str] = None
    dpi: int = 150
    threshold: int = 24
    min_pixels: int = 8
    min_ratio: float = 0.0
    blur: float = 0.0
    img_width: int = 520
    zoom_width: int = 1600
    save_images: bool = False
    no_progress: bool = False
    password: Optional[str] = None
    password_file: Optional[str] = None
    password_a: Optional[str] = None
    password_b: Optional[str] = None
    allow_left: bool = False                  # 允许左侧缺少对应文件（显示单侧）
    allow_right: bool = False                 # 允许右侧缺少对应文件（显示单侧）
    ignore_meta: bool = True                  # 文档属性始终忽略；CLI 参数仅为兼容保留
    align: bool = True                        # 逐页内容对齐（关闭则按页码配对）
    debug_align: bool = False                 # 打印逐页配对明细
    basename_only: bool = False               # 报告/终端只显示文件名，不显示目录
    progress: Optional["Progress"] = None     # 运行时由 make_progress() 填


# ---------------------------------------------------------------- 页面指纹与对齐

SIG_SIDE = 48                 # 指纹缩略图边长
ALIGN_MIN_SIM = 0.80          # 低于这个相似度就不认为两页是同一页
ALIGN_GAP = 0.55              # 一页配不上的代价（完全相同的匹配得 1.0）
ALIGN_MAX_CELLS = 4_000_000   # 动态规划规模上限；超过后退化为按页码配对


@dataclass(frozen=True)
class PageSig:
    """一页的比对指纹：尺寸 + 缩略灰度 + 文字词集（有文字层时）"""
    width: int
    height: int
    gray: np.ndarray
    text: str = ""
    words: frozenset[str] = frozenset()
    ok: bool = True


def _normalize_text(text: str) -> str:
    return " ".join((text or "").split())[:2000]


_TEXT_TOKEN = re.compile(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]")


def _text_words(text: str) -> frozenset[str]:
    """文字指纹：英文按词、中文按字，最多 400 个 token

    用词集而不是完整字符串：改过正文的页仍然和原页共享大部分词，
    而“版式相同、内容无关”的页共享得很少——这正是对齐需要的信号。
    """
    if not text:
        return frozenset()
    return frozenset(_TEXT_TOKEN.findall(text.lower())[:400])


def page_signature(page) -> PageSig:
    """低分辨率灰度指纹 + 文字词集，用于按内容对齐两边的页码

    原实现只用 24×24、16 级灰的字符串做“精确相等”匹配：版面相近的两页会得到完全
    相同的指纹，difflib 于是把它们当成可互换的项，配对整体错位（实测 30 页同模板文档
    能配出 48 对、p.1 配到 p.2）。现在改成 48×48 灰度 + 页面尺寸 + 文字词集，
    再用加权相似度做保序对齐。
    """
    blank = np.zeros((SIG_SIDE, SIG_SIDE), np.uint8)
    try:
        pix = page.get_pixmap(matrix=pymupdf.Matrix(0.5, 0.5), colorspace=pymupdf.csGRAY,
                              alpha=False)
        arr = np.frombuffer(pix.samples, dtype=np.uint8)
        if arr.size == 0:
            return PageSig(0, 0, blank, ok=False)
        arr = arr.reshape(pix.height, pix.width)
        img = Image.fromarray(arr).resize((SIG_SIDE, SIG_SIDE), Image.BOX)
        try:
            text = _normalize_text(page.get_text())
        except Exception:
            text = ""
        return PageSig(pix.width, pix.height, np.asarray(img, dtype=np.uint8),
                       text, _text_words(text))
    except Exception:
        return PageSig(0, 0, blank, ok=False)


def text_overlap(a: PageSig, b: PageSig) -> float:
    """两页文字词集的包含度 0~1（改过正文的页仍与原页高度重叠）"""
    if not a.words or not b.words:
        return 0.0
    inter = len(a.words & b.words)
    if not inter:
        return 0.0
    return inter / min(len(a.words), len(b.words))


def align_by_index(n: int, m: int) -> list[tuple[Optional[int], Optional[int]]]:
    """按页码顺序配对（不判断内容），缺失的页补在末尾"""
    pairs: list[tuple[Optional[int], Optional[int]]] = [(i, i) for i in range(min(n, m))]
    pairs += [(i, None) for i in range(m, n)]
    pairs += [(None, j) for j in range(n, m)]
    return pairs


def align_pages(sig_a: list[PageSig],
                sig_b: list[PageSig]) -> list[tuple[Optional[int], Optional[int]]]:
    """按内容做保序对齐，返回 (A 页 index, B 页 index) 列表（0 基，None 表示缺失）

    用 Needleman–Wunsch 动态规划：配对的收益 = 相似度，配不上的代价 = ALIGN_GAP。
    相比原来的 difflib 精确相等匹配，好处是
      · 单调（不会出现 p.1 配 p.2 这种倒挂），重复页面也只会沿对角线配对；
      · 改动过的页仍能靠相似度配上，而不是落到“整段 replace 按位置硬配”。
    """
    n, m = len(sig_a), len(sig_b)
    if not n or not m:
        return align_by_index(n, m)
    if n * m > ALIGN_MAX_CELLS:
        print(f"{SYM_WARN} 页数较多（{n}×{m}），已退化为按页码配对", file=sys.stderr)
        return align_by_index(n, m)

    # ---- 相似度矩阵（逐行向量化，避免 n*m 次 Python 调用）
    gray_b = np.stack([s.gray if s.ok else np.zeros((SIG_SIDE, SIG_SIDE), np.uint8)
                       for s in sig_b])
    sim = np.zeros((n, m), dtype=np.float32)
    for i, a in enumerate(sig_a):
        if not a.ok:
            continue
        diff = np.abs(a.gray.astype(np.int16)[None, :, :].astype(np.float32)
                      - gray_b.astype(np.float32)).mean(axis=(1, 2)) / 255.0
        sim[i, :] = (1.0 - diff).astype(np.float32)

    wa = np.array([s.width for s in sig_a], dtype=np.int32)[:, None]
    ha = np.array([s.height for s in sig_a], dtype=np.int32)[:, None]
    wb = np.array([s.width for s in sig_b], dtype=np.int32)[None, :]
    hb = np.array([s.height for s in sig_b], dtype=np.int32)[None, :]
    sim -= 0.10 * ((np.abs(wa - wb) > 2) | (np.abs(ha - hb) > 2)).astype(np.float32)

    # 文字词集重叠：按包含度加分（改过正文的页与原页仍高度重叠，内容无关的页几乎不重叠）
    # 逐对计算 O(n*m)，但每对只是两个小集合求交，比逐对比较整段文本便宜得多。
    for i, a in enumerate(sig_a):
        if not a.words:
            continue
        ai = a.words
        for j, b in enumerate(sig_b):
            if not b.words:
                continue
            inter = len(ai & b.words)
            if inter:
                sim[i, j] += 0.04 * inter / min(len(ai), len(b.words))
    sim = np.maximum(sim, 0.0)

    # ---- 保序动态规划（列表比 numpy 标量循环快很多）
    NEG = -1e9
    ptr = np.zeros((n + 1, m + 1), dtype=np.int8)   # 1=配对 2=A 缺页 3=B 缺页 0=边界
    ptr[0, 1:] = 3
    ptr[1:, 0] = 2
    # 第 0 行必须按“B 前面全部缺页”初始化：否则 B 开头插入一页时代价是 NEG，
    # 那一页永远配不上，整段对齐会错位。
    prev = [-ALIGN_GAP * j for j in range(m + 1)]
    for i in range(1, n + 1):
        cur = [NEG] * (m + 1)
        cur[0] = -ALIGN_GAP * i
        row = sim[i - 1].tolist()
        for j in range(1, m + 1):
            best = cur[j - 1] - ALIGN_GAP
            how = 3
            v = prev[j] - ALIGN_GAP
            if v > best:
                best, how = v, 2
            s = row[j - 1]
            if s >= ALIGN_MIN_SIM:
                v = prev[j - 1] + s
                if v >= best:
                    best, how = v, 1
            cur[j] = best
            ptr[i, j] = how
        prev = cur

    pairs: list[tuple[Optional[int], Optional[int]]] = []
    i, j = n, m
    while i > 0 or j > 0:
        how = int(ptr[i, j])
        if how == 1:
            pairs.append((i - 1, j - 1))
            i -= 1
            j -= 1
        elif how == 2:
            pairs.append((i - 1, None))
            i -= 1
        elif how == 3:
            pairs.append((None, j - 1))
            j -= 1
        else:                                   # 防御：边界指针缺失时按缺页收尾
            if i > 0:
                pairs.append((i - 1, None))
                i -= 1
            else:
                pairs.append((None, j - 1))
                j -= 1
    pairs.reverse()
    # 按“左边页号、没有左边页号时按右边页号”排序：两边完全不匹配时，回溯顺序会把
    # 删除页和新增页交叉穿插，看着很乱；排序后是 A1、B1、A2、B2… 的自然顺序。
    pairs.sort(key=lambda ij: (ij[0] if ij[0] is not None else ij[1],
                               ij[1] if ij[1] is not None else -1))
    return pairs


def describe_alignment(pairs: list[tuple[Optional[int], Optional[int]]]) -> list[str]:
    """把配对里“页码不一致/缺页”的部分整理成可打印的短句"""
    out: list[str] = []
    for i, j in pairs:
        if i is None or j is None or i != j:
            a = "-" if i is None else f"p.{i + 1}"
            b = "-" if j is None else f"p.{j + 1}"
            out.append(f"{a}{SYM_SWAP}{b}")
    return out


# ---------------------------------------------------------------- 渲染与像素比较


def render_page(page, dpi: int) -> np.ndarray:
    """把一页渲染成 RGB numpy 数组"""
    pix = page.get_pixmap(matrix=pymupdf.Matrix(dpi / 72, dpi / 72), colorspace=pymupdf.csRGB, alpha=False)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3).copy()


def page_size(page) -> tuple[int, int]:
    """页面尺寸（pt，四舍五入），用于报告“A4→A3”这类变化"""
    try:
        r = page.rect
        return (round(r.width), round(r.height))
    except Exception:
        return (0, 0)


def fmt_size(size: tuple[int, int]) -> str:
    return f"{size[0]}×{size[1]}pt"


def pad_to(arr: np.ndarray, h: int, w: int) -> np.ndarray:
    """页面尺寸不同时补白边，便于逐像素对齐"""
    out = np.full((h, w, 3), 255, dtype=np.uint8)
    out[: arr.shape[0], : arr.shape[1]] = arr
    return out


def _gray(arr: np.ndarray) -> np.ndarray:
    return np.asarray(Image.fromarray(arr).convert("L"), dtype=np.int16)


def compare_pixels(a: np.ndarray, b: np.ndarray, threshold: int,
                   blur: float = 0.0) -> tuple[np.ndarray, np.ndarray, float]:
    """逐像素比较：返回 (差异掩码, 叠加图, 差异比例)

    blur > 0 时用“互相模糊后取最小差”的方式容忍抗锯齿与亚像素位移：
        delta = min(|a-b|, |blur(a)-b|, |a-blur(b)|)
    只把两边都模糊再直接相减是没用的——位移造成的边缘差异反而被摊得更宽
    （实测 0.6pt 位移：不模糊 0.86%，模糊后 1.46%）。取最小差才能容忍一个
    半径以内的错位。差异图仍然基于未模糊的原图绘制。
    """
    h, w = max(a.shape[0], b.shape[0]), max(a.shape[1], b.shape[1])
    a2, b2 = pad_to(a, h, w), pad_to(b, h, w)
    a16 = a2.astype(np.int16)
    b16 = b2.astype(np.int16)
    delta = np.abs(a16 - b16).max(axis=2)
    if blur and blur > 0:
        radius = float(blur)
        bla = np.asarray(Image.fromarray(a2).filter(
            ImageFilter.GaussianBlur(radius))).astype(np.int16)
        blb = np.asarray(Image.fromarray(b2).filter(
            ImageFilter.GaussianBlur(radius))).astype(np.int16)
        delta = np.minimum(delta, np.abs(bla - b16).max(axis=2))
        delta = np.minimum(delta, np.abs(a16 - blb).max(axis=2))
    mask = delta > threshold
    ratio = float(mask.sum()) / float(h * w)

    # 以 A 的灰度图作底，红色=只在 A 里有的内容，绿色=只在 B 里有的内容
    g_a = _gray(a2)
    g_b = _gray(b2)
    base = np.clip(g_a * 0.82 + 255 * 0.18, 0, 255).astype(np.uint8)
    overlay = np.stack([base, base, base], axis=2)

    def paint(sel: np.ndarray, color: tuple[int, int, int], alpha: float) -> None:
        """半透明着色，保留底下的笔画，便于定位改动"""
        if not sel.any():
            return
        cur = overlay[sel].astype(np.float32)
        overlay[sel] = (cur * (1 - alpha) + np.array(color, np.float32) * alpha).astype(np.uint8)

    removed = mask & (g_a < g_b - 8)   # A 更黑 → 这里有内容被删掉
    added = mask & (g_b < g_a - 8)     # B 更黑 → 这里有内容被加上
    paint(removed, (220, 40, 40), 0.62)
    paint(added, (20, 150, 70), 0.55)
    return mask, overlay, ratio


def _resize_for(arr: np.ndarray, max_width: int,
                resample: int = Image.LANCZOS) -> Image.Image:
    img = Image.fromarray(arr)
    if max_width and img.width > max_width:
        h = round(img.height * max_width / img.width)
        img = img.resize((max_width, max(h, 1)), resample)
    return img


def to_b64_jpeg(arr: np.ndarray, max_width: int, quality: int = 90) -> str:
    """数组转 base64 JPEG，用于灯箱里的高清大图（体积比 PNG 小很多）

    subsampling=0（4:4:4）：默认的 4:2:0 会把细红线糊成粉色，差异图不能这么压。
    不用 progressive：实测同一张 1240×1755 的图，progressive 让编码从 21ms 涨到
    38ms，体积只小 2KB。
    """
    img = _resize_for(arr, max_width)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=True, subsampling=0)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def to_b64(arr: np.ndarray, max_width: int) -> str:
    """数组转 base64 PNG（缩小到指定宽度，控制报告体积）

    缩略图用 BOX 重采样：实测 520px 缩略图 LANCZOS 要 37ms、BOX 只要 13ms，
    体积还更小（9.8KB vs 12.4KB）；缩略图只用于排版，不需要 LANCZOS 的锐度。
    不传 optimize=True：实测优化后编码从 33ms 涨到 88ms，体积几乎不变。
    """
    img = _resize_for(arr, max_width, Image.BOX)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def encode_image(arr: np.ndarray, args: DiffOptions,
                 lossless: bool = False) -> tuple[str, str]:
    """一张图编成 (缩略图 data URI, 灯箱大图 data URI)

    差异标注图用无损 PNG：细红线用 JPEG 压会糊，而且实测 PNG 更小也更快
    （1240×1755：PNG 20ms/20KB，JPEG q90 35ms/48KB）。
    MIME 必须和真实格式一致，所以直接把 data URI 前缀一起拼好，不再由 HTML 端写死。
    """
    thumb = "data:image/png;base64," + to_b64(arr, args.img_width)
    if lossless:
        big = "data:image/png;base64," + to_b64(arr, args.zoom_width)
    else:
        big = "data:image/jpeg;base64," + to_b64_jpeg(arr, args.zoom_width)
    return thumb, big


_BAD_FS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_stem(text: str) -> str:
    """把任意文件名压成可以用作目录名的片段"""
    out = _BAD_FS.sub("_", text).strip(" .")
    return out[:60] or "page"


def save_page_images(image_dir: Path, pd: PageDiff,
                     img_a: Optional[np.ndarray], img_b: Optional[np.ndarray],
                     overlay: Optional[np.ndarray]) -> None:
    """把这一对页面的原图/差异图落盘

    文件名同时带两边页码：p.3 ⇄ p.5 存成 pair003-005_*，不会和 p.5 ⇄ p.3 撞车。
    """
    image_dir.mkdir(parents=True, exist_ok=True)
    a = pd.page_a or 0
    b = pd.page_b or 0
    for suffix, arr in (("A", img_a), ("B", img_b), ("diff", overlay)):
        if arr is None:
            continue
        Image.fromarray(arr).save(image_dir / f"pair{a:03d}-{b:03d}_{suffix}.png")


# ---------------------------------------------------------------- 主比较流程


def open_pdf(path: Path, password: Optional[str]) -> pymupdf.Document:
    doc = pymupdf.open(path)
    if doc.needs_pass:
        if not password or not doc.authenticate(password):
            raise RuntimeError(f"{path} 已加密，需要提供正确密码（--password 或 --password-a/--password-b）")
    return doc


def _display_width(text: str) -> int:
    """终端显示宽度：全角/宽字符算 2 列"""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _midcut(text: str, limit: int) -> str:
    """按显示宽度从中间省略，保留头尾"""
    if _display_width(text) <= limit:
        return text
    head_budget = max(limit // 2 - 1, 4)
    tail_budget = max(limit - head_budget - 1, 4)
    head: list[str] = []
    used = 0
    for ch in text:
        w = _display_width(ch)
        if used + w > head_budget:
            break
        head.append(ch)
        used += w
    tail: list[str] = []
    used = 0
    for ch in reversed(text):
        w = _display_width(ch)
        if used + w > tail_budget:
            break
        tail.append(ch)
        used += w
    return "".join(head) + "…" + "".join(reversed(tail))


def shorten_dir(path: str, limit: int = 44) -> str:
    """目录太长时中间省略，保留盘符/首级和最后两级目录

    原实现只在 “/” 上找断点（Windows 的 “\\” 完全没处理），且尾部预算按字符数扣，
    常把有辨识度的 “dirA/dirB” 切掉、两边显示成同一个串。现在统一把分隔符规范化成
    “/”，末尾至少保留两级目录；实在放不下才按显示宽度中间省略。
    """
    p = path.replace("\\", "/").rstrip("/")
    if not p or _display_width(p) <= limit:
        return p
    parts = [s for s in p.split("/") if s]
    root = ""
    if parts and re.match(r"^[A-Za-z]:$", parts[0]):
        root = parts[0] + "/"
        parts = parts[1:]
    if not parts:
        return root.rstrip("/") or p
    if len(parts) >= 3:
        candidate = root + parts[0] + "/…/" + "/".join(parts[-2:])
        if _display_width(candidate) <= limit:
            return candidate
    return _midcut(p, limit)


def missing_groups(root: Path, rels: list[str], limit: int = 54) -> list[tuple[str, list[str]]]:
    """未找到对应文件按目录归组：[(目录, [文件名...])]；目录过长按显示宽度缩写"""
    groups: dict[str, list[str]] = {}
    for rel in rels:
        path = Path(rel)
        parent = path.parent.as_posix()
        disp_dir = root.name if parent in ("", ".") else f"{root.name}/{parent}"
        files = groups.setdefault(shorten_dir(disp_dir, limit), [])
        if path.name not in files:
            files.append(path.name)
    return [(d, sorted(names)) for d, names in sorted(groups.items())]


def collect_pdfs(root: Path) -> dict[str, Path]:
    """递归收集目录下的 PDF，键为相对路径（用于配对，也用于显示）"""
    found: dict[str, Path] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix.lower() == ".pdf":
            found[p.relative_to(root).as_posix()] = p
    return found


def match_dirs(dir_a: Path, dir_b: Path) -> tuple[list[tuple[Path, Path, str, str]], list[str], list[str]]:
    """配对两个目录里的 PDF：先按相对路径，再按唯一的文件名补配，剩下算未找到"""
    fa, fb = collect_pdfs(dir_a), collect_pdfs(dir_b)
    pairs: list[tuple[Path, Path, str, str]] = []
    used_a: set[str] = set()
    used_b: set[str] = set()

    def ci_index(files: dict[str, Path]) -> dict[str, list[str]]:
        idx: dict[str, list[str]] = {}
        for rel in sorted(files):
            idx.setdefault(rel.casefold(), []).append(rel)
        return idx

    ia, ib = ci_index(fa), ci_index(fb)
    for key in sorted(set(ia) & set(ib)):       # 相对路径，不区分大小写
        ra, rb = ia[key], ib[key]
        if len(ra) == 1 and len(rb) == 1:
            pairs.append((fa[ra[0]], fb[rb[0]], ra[0], rb[0]))
            used_a.add(ra[0])
            used_b.add(rb[0])

    # 子目录不同但文件名相同、且两边各只有一个 → 按文件名配对
    left_a: dict[str, list[str]] = {}
    left_b: dict[str, list[str]] = {}
    for rel in sorted(fa):
        if rel not in used_a:
            left_a.setdefault(Path(rel).name.casefold(), []).append(rel)
    for rel in sorted(fb):
        if rel not in used_b:
            left_b.setdefault(Path(rel).name.casefold(), []).append(rel)
    for name, ra in sorted(left_a.items()):
        rb = left_b.get(name, [])
        if len(ra) == 1 and len(rb) == 1:
            pairs.append((fa[ra[0]], fb[rb[0]], ra[0], rb[0]))
            used_a.add(ra[0])
            used_b.add(rb[0])

    only_a = [rel for rel in sorted(fa) if rel not in used_a]
    only_b = [rel for rel in sorted(fb) if rel not in used_b]
    return pairs, only_a, only_b


def run_pair(path_a: Path, path_b: Path, args: DiffOptions,
             rel_a: Optional[str] = None, rel_b: Optional[str] = None,
             image_dir: Optional[Path] = None) -> Report:
    """比较一对 PDF，返回这一对的结果

    每页渲染完立刻编码成 base64 并丢弃 numpy 数组：原来把整份文档的图都留到最后，
    30 页就要 500MB 以上，目录批量几乎必然 OOM。
    """
    path_a, path_b = Path(path_a), Path(path_b)
    for pth in (path_a, path_b):
        if not pth.is_file():
            raise RuntimeError(f"文件不存在：{pth}")

    rep = Report(file_a=str(path_a), file_b=str(path_b), rel_a=rel_a, rel_b=rel_b,
                 min_pixels=args.min_pixels, min_ratio=args.min_ratio)
    doc_a = doc_b = None
    try:
        doc_a = open_pdf(path_a, args.password_a or args.password)
        doc_b = open_pdf(path_b, args.password_b or args.password)
        rep.pages_a, rep.pages_b = doc_a.page_count, doc_b.page_count
        rep.size_a, rep.size_b = path_a.stat().st_size, path_b.stat().st_size

        # 文档属性（metadata）不读取、不比较：仅内容/页面尺寸影响差异与退出码。

        # 逐页对齐（相似度 + 保序 DP，版面相近的页不会互相错配）
        if args.align:
            pairs = align_pages([page_signature(p) for p in doc_a],
                                [page_signature(p) for p in doc_b])
        else:
            pairs = align_by_index(doc_a.page_count, doc_b.page_count)
        if args.debug_align:
            detail = describe_alignment(pairs)
            rep.align_note = (f"对齐 {len(pairs)} 对" +
                              (("：" + " ".join(detail[:12]) + (" …" if len(detail) > 12 else ""))
                               if detail else "（页码一一对应）"))

        prog = getattr(args, "progress", None)
        for nth, (ia, ib) in enumerate(pairs, 1):
            if prog:
                prog.page(nth, len(pairs))
            pd = PageDiff(
                page_a=None if ia is None else ia + 1,
                page_b=None if ib is None else ib + 1,
            )
            img_a = img_b = overlay = None
            try:
                if ia is not None:
                    page = doc_a[ia]
                    img_a = render_page(page, args.dpi)
                    pd.size_a = page_size(page)
                if ib is not None:
                    page = doc_b[ib]
                    img_b = render_page(page, args.dpi)
                    pd.size_b = page_size(page)

                if img_a is not None and img_b is not None:
                    mask, overlay, pd.changed_ratio = compare_pixels(
                        img_a, img_b, args.threshold, args.blur)
                    pd.diff_pixels = int(mask.sum())
                    mask = None
                    if pd.size_a and pd.size_b and pd.size_a != pd.size_b:
                        rep.size_changes.append((pd.page_a, fmt_size(pd.size_a),
                                                 fmt_size(pd.size_b)))
                else:
                    pd.changed_ratio = 1.0

                ref = img_a if img_a is not None else img_b
                if ref is not None:
                    pd.width, pd.height = int(ref.shape[1]), int(ref.shape[0])
                if image_dir is not None:
                    save_page_images(image_dir, pd, img_a, img_b, overlay)
                if img_a is not None:
                    pd.thumb_a, pd.big_a = encode_image(img_a, args)
                if img_b is not None:
                    pd.thumb_b, pd.big_b = encode_image(img_b, args)
                if overlay is not None:
                    pd.thumb_o, pd.big_o = encode_image(overlay, args, lossless=True)
            except Exception as exc:  # 单页渲染失败不影响整体
                pd.error = f"渲染失败：{exc}"
            finally:
                img_a = img_b = overlay = None
            rep.pages.append(pd)
    finally:
        for doc in (doc_a, doc_b):
            if doc is not None:
                try:
                    doc.close()
                except Exception:
                    pass
    return rep


_NF_CACHE: dict[tuple[int, int], np.ndarray] = {}


def not_found_image(h: int, w: int, label: str = "Not Found") -> np.ndarray:
    """生成一张白底、居中写 Not Found 的占位图（尺寸跟随对侧页面）"""
    key = (int(w), int(h))
    if key in _NF_CACHE:
        return _NF_CACHE[key].copy()
    canvas = Image.new("RGB", (int(w), int(h)), (255, 255, 255))
    d = ImageDraw.Draw(canvas)
    size = max(16, min(72, int(h / 14)))
    font = None
    for cand in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                 "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"):
        if Path(cand).is_file():
            try:
                font = ImageFont.truetype(cand, size)
                break
            except Exception:
                pass
    if font is None:
        try:
            font = ImageFont.load_default(size=size)
        except TypeError:
            font = ImageFont.load_default()
    d.text((w / 2, h / 2), label, fill=(150, 156, 166), anchor="mm", font=font)
    arr = np.array(canvas)
    _NF_CACHE[key] = arr
    return arr.copy()


_NF_URI_CACHE: dict[tuple[int, int, int, int], tuple[str, str]] = {}


def not_found_uris(h: int, w: int, args: DiffOptions) -> tuple[str, str]:
    """Not Found 占位图的缩略图/大图 data URI；同尺寸同参数只编码一次"""
    key = (int(h), int(w), args.img_width, args.zoom_width)
    cached = _NF_URI_CACHE.get(key)
    if cached is None:
        cached = encode_image(not_found_image(h, w), args)
        _NF_URI_CACHE[key] = cached
    return cached


def run_single(path: Path, side: str, args: DiffOptions,
               rel_a: Optional[str] = None, rel_b: Optional[str] = None,
               dir_a: Optional[str] = None, dir_b: Optional[str] = None,
               image_dir: Optional[Path] = None) -> Report:
    """只比较一侧（另一侧缺失）：每页配一张 Not Found 占位图"""
    path = Path(path)
    rep = Report(file_a=str(path) if side == "a" else "",
                 file_b=str(path) if side == "b" else "",
                 rel_a=rel_a, rel_b=rel_b, min_pixels=args.min_pixels,
                 min_ratio=args.min_ratio,
                 dir_a=dir_a, dir_b=dir_b, single_side=side)
    doc = None
    try:
        doc = open_pdf(path, (args.password_a if side == "a" else args.password_b)
                       or args.password)
        if side == "a":
            rep.pages_a = doc.page_count
            rep.size_a = path.stat().st_size
        else:
            rep.pages_b = doc.page_count
            rep.size_b = path.stat().st_size

        prog = getattr(args, "progress", None)
        for i in range(doc.page_count):
            if prog:
                prog.page(i + 1, doc.page_count)
            pd = PageDiff(page_a=i + 1 if side == "a" else None,
                          page_b=i + 1 if side == "b" else None)
            img = None
            try:
                page = doc[i]
                img = render_page(page, args.dpi)
                size = page_size(page)
                if side == "a":
                    pd.size_a = size
                else:
                    pd.size_b = size
                pd.width, pd.height = int(img.shape[1]), int(img.shape[0])
                if image_dir is not None:
                    save_page_images(image_dir, pd,
                                     img if side == "a" else None,
                                     img if side == "b" else None, None)
                nf_thumb, nf_big = not_found_uris(img.shape[0], img.shape[1], args)
                if side == "a":
                    pd.thumb_a, pd.big_a = encode_image(img, args)
                    pd.thumb_b, pd.big_b = nf_thumb, nf_big
                    pd.thumb_o, pd.big_o = pd.thumb_a, pd.big_a   # 中间也显示实际存在的页图，复用字符串
                else:
                    pd.thumb_b, pd.big_b = encode_image(img, args)
                    pd.thumb_a, pd.big_a = nf_thumb, nf_big
                    pd.thumb_o, pd.big_o = pd.thumb_b, pd.big_b
            except Exception as exc:
                pd.error = f"渲染失败：{exc}"
            finally:
                img = None
            rep.pages.append(pd)
    finally:
        if doc is not None:
            try:
                doc.close()
            except Exception:
                pass
    return rep


def ci_resolve(path: Path) -> Path:
    """按不区分大小写的方式解析路径（逐段匹配真实存在的项），解析不了就原样返回"""
    parts = list(path.parts)
    if path.is_absolute():
        cur = Path(parts.pop(0))
    else:
        cur = Path(".")
    for part in parts:
        if part in ("", "."):
            continue
        cand = cur / part
        if cand.exists():
            cur = cand
            continue
        try:
            entries = [e.name for e in cur.iterdir()]
        except OSError:
            return path
        hit = [e for e in entries if e.casefold() == part.casefold()]
        if not hit:
            return path
        cur = cur / sorted(hit)[0]
    return cur


def csv_file_index(base: Path) -> dict[str, Optional[Path]]:
    """目录下的 PDF 索引：相对路径与文件名（都不区分大小写、都带/不带 .pdf），
    同名文件出现在多个子目录里时记为 None（有歧义，不猜）"""
    idx: dict[str, Optional[Path]] = {}

    def put(key: str, path: Path) -> None:
        if key in idx and idx[key] != path:
            idx[key] = None                     # 撞名 → 歧义
        else:
            idx.setdefault(key, path)

    for p in sorted(base.rglob("*")):
        if not p.is_file() or p.suffix.lower() != ".pdf":
            continue
        rel = p.relative_to(base).as_posix()
        for key in (rel.casefold(), rel[:-4].casefold()):
            put(key, p)                         # 完整相对路径
        for key in (p.name.casefold(), p.stem.casefold()):
            put(key, p)                         # 只写文件名也能命中
    return idx


def find_csv_file(base: Optional[Path], name: str,
                  cache: dict[str, dict[str, Optional[Path]]]) -> Optional[Path]:
    """按 CSV 里写的名字找文件：允许不写 .pdf，且不区分大小写"""
    name = (name or "").strip()
    if base is None or not name:
        return None
    name = name.replace("\\", "/")
    while name.startswith("./"):
        name = name[2:]
    exact = base / name
    if exact.is_file():
        return exact
    key = base.as_posix()
    idx = cache.get(key)
    if idx is None:
        idx = csv_file_index(base)
        cache[key] = idx
    return idx.get(name.casefold())


def _decode_csv_bytes(raw: bytes, path: Path) -> str:
    """CSV 编码自动识别：Excel 中文版默认存 GB18030，而不是 UTF-8

    GBK 的中文字节（如“图纸一”的 CD BC D6 BD D2 BB）恰好也是合法 UTF-8 序列，
    直接按 UTF-8 读不会报错，只会得到一串乱码、然后所有文件都“未找到”。所以这里
    解码后按“常见字符占比”打分，挑得分最高的那种编码，而不是谁先成功就用谁。
    """
    def score(text: str) -> float:
        if not text:
            return 0.0
        good = 0
        for ch in text:
            o = ord(ch)
            if o < 0x20 and ch not in "\t\r\n":
                continue                                  # 控制字符/NUL：多半是猜错了
            if (o < 0x80 or 0x4E00 <= o <= 0x9FFF or 0x3000 <= o <= 0x303F
                    or 0xFF00 <= o <= 0xFFEF or 0x2010 <= o <= 0x203A):
                good += 1
        return good / len(text)

    best: Optional[tuple[float, str]] = None
    for enc in ("utf-8-sig", "gb18030", "utf-16"):
        try:
            text = raw.decode(enc)
        except (UnicodeDecodeError, UnicodeError):
            continue
        if "\ufffd" in text:
            continue
        sc = score(text)
        if best is None or sc > best[0]:                  # 同分优先 UTF-8
            best = (sc, text)
    if best is None:
        raise RuntimeError(f"无法识别 CSV 编码（已尝试 UTF-8 / GB18030 / UTF-16）：{path}")
    return best[1]


def read_csv_pairs(path: Path) -> tuple[tuple[str, str], list[tuple[str, str]]]:
    """读批量清单：第一行是两个子目录名，之后每行是两个对应的 PDF 文件名"""
    text = _decode_csv_bytes(path.read_bytes(), path)
    sample = "\n".join(text.splitlines()[:5])
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel

    dirs: Optional[tuple[str, str]] = None
    rows: list[tuple[str, str]] = []
    for raw in csv.reader(io.StringIO(text), dialect):
        cells = [(c or "").strip() for c in raw]
        if not any(cells):
            continue
        if dirs is None:
            if len(cells) < 2:
                raise RuntimeError("CSV 第一行需要两个子目录名称（两列）")
            dirs = (cells[0], cells[1])
            continue
        a = cells[0] if cells else ""
        b = cells[1] if len(cells) > 1 else ""
        if not a and not b:
            continue
        rows.append((a, b))
    if dirs is None:
        raise RuntimeError("CSV 是空的：第一行应为两个子目录名称")
    if not rows:
        raise RuntimeError("CSV 里没有需要比较的文件名")
    return dirs, rows


def resolve_csv_base(name: str, csv_dir: Path) -> Optional[Path]:
    """CSV 里的目录名：先按 CSV 所在目录解析，再按当前目录解析"""
    if not name:
        return None
    raw = Path(name)
    if raw.is_absolute():
        return ci_resolve(raw)
    for base in (csv_dir, Path.cwd()):
        cand = ci_resolve(base / raw)
        if cand.is_dir():
            return cand
    return None


def make_progress(args: DiffOptions, total: int) -> Optional[Progress]:
    """按参数决定是否画进度条（--no-progress 或非交互终端时关闭）"""
    if getattr(args, "no_progress", False):
        return None
    return Progress(total)


def image_root(args: DiffOptions) -> Optional[Path]:
    """--save-images 的根目录：<报告主名>_images/（清掉上次留下的图片与空子目录）"""
    if not args.save_images:
        return None
    out = Path(args.out)
    root = out.with_name(out.stem + "_images")
    root.mkdir(parents=True, exist_ok=True)
    # 同一个 --out 换了比较对象再跑时，旧的 pair*.png 会混在新结果里，先清掉
    for old in root.rglob("pair*.png"):
        try:
            old.unlink()
        except OSError:
            pass
    # 上次批量运行留下的 001_xxx/ 等目录若已空则一并移除；非空目录不递归删除。
    for old_dir in root.iterdir():
        if old_dir.is_dir() and re.match(r"^\d+_", old_dir.name):
            try:
                old_dir.rmdir()
            except OSError:
                pass
    return root


def image_dir_for(root: Optional[Path], index: int, total: int, stem: str) -> Optional[Path]:
    """每份 PDF 一个子目录；只有一份时就直接放在根目录"""
    if root is None:
        return None
    if total <= 1:
        return root
    return root / f"{index:03d}_{safe_stem(stem)}"


def _rel_or(path: Path, base: Optional[Path]) -> Optional[str]:
    """相对路径；CSV 里写了 ../ 或绝对路径时退化为 None，由调用方用原始名字"""
    if not base:
        return None
    try:
        return path.relative_to(base).as_posix()
    except ValueError:
        return None


def run_csv(args: DiffOptions) -> tuple[list[Report], list[tuple[str, str]], str]:
    """按 CSV 清单逐行比较，返回 (结果, 未找到的文件, 模式)"""
    csv_path = ci_resolve(Path(args.files))
    if not csv_path.is_file():
        raise RuntimeError(f"CSV 文件不存在：{csv_path}")
    (dir_a, dir_b), rows = read_csv_pairs(csv_path)
    csv_dir = csv_path.parent
    base_a = resolve_csv_base(dir_a, csv_dir)
    base_b = resolve_csv_base(dir_b, csv_dir)
    if dir_a and base_a is None:
        raise RuntimeError(f"CSV 第一行的目录不存在：{dir_a}（已按 CSV 所在目录和当前目录查找）")
    if dir_b and base_b is None:
        raise RuntimeError(f"CSV 第一行的目录不存在：{dir_b}（已按 CSV 所在目录和当前目录查找）")
    cache: dict[str, dict[str, Optional[Path]]] = {}

    jobs: list[tuple[Path, Path, str, str]] = []
    singles: list[tuple[Path, str, str]] = []      # 只有一侧：路径、侧别、文件名
    missing: list[tuple[str, str]] = []
    for name_a, name_b in rows:
        path_a = find_csv_file(base_a, name_a, cache) if name_a else None
        path_b = find_csv_file(base_b, name_b, cache) if name_b else None
        ok_a = path_a is not None and path_a.is_file()
        ok_b = path_b is not None and path_b.is_file()
        if ok_a and ok_b:
            jobs.append((path_a, path_b, name_a, name_b))   # type: ignore[arg-type]
            continue
        if ok_a and args.allow_left:            # 左侧独有，允许缺右侧
            singles.append((path_a, "a", name_a))           # type: ignore[arg-type]
            continue
        if ok_b and args.allow_right:           # 右侧独有，允许缺左侧
            singles.append((path_b, "b", name_b))           # type: ignore[arg-type]
            continue
        if not ok_a and name_a:
            missing.append((dir_a, name_a))     # 名字写了但文件不在
        if not ok_b and name_b:
            missing.append((dir_b, name_b))
        if ok_a and not name_b:
            # 不能把已找到的左侧文件报成“未找到”；记录缺失的右侧及其目录。
            missing.append((dir_b, f"{name_a}（右侧未填写文件名）"))
        if ok_b and not name_a:
            missing.append((dir_a, f"{name_b}（左侧未填写文件名）"))

    uniq: list[tuple[str, str]] = []
    for item in missing:                        # 同一文件在多行出现时只列一次
        if item not in uniq:
            uniq.append(item)

    total = len(jobs) + len(singles)
    if rows and not total:
        print(f"{SYM_WARN} CSV 里的 {len(rows)} 行文件一个都没匹配到，"
              f"请检查 CSV 编码、第一行目录名和文件名", file=sys.stderr)

    reports: list[Report] = []
    root = image_root(args)
    prog = make_progress(args, total)
    args.progress = prog
    done = 0
    try:
        for path_a, path_b, name_a, name_b in jobs:
            done += 1
            if prog:
                prog.file_start(f"{dir_a}/{name_a}")
            rep = run_pair(path_a, path_b, args,
                           image_dir=image_dir_for(root, done, total, path_a.stem))
            rep.dir_a, rep.dir_b = dir_a, dir_b
            rep.rel_a = _rel_or(path_a, base_a) or name_a
            rep.rel_b = _rel_or(path_b, base_b) or name_b
            reports.append(rep)
            if prog:
                prog.file_end()
        for path, side, name in singles:
            done += 1
            if prog:
                prog.file_start(f"{dir_a if side == 'a' else dir_b}/{name}")
            rep = run_single(path, side, args, dir_a=dir_a, dir_b=dir_b,
                             image_dir=image_dir_for(root, done, total, path.stem))
            rep.rel_a = _rel_or(path, base_a) if side == "a" else None
            rep.rel_b = _rel_or(path, base_b) if side == "b" else None
            if side == "a" and not rep.rel_a:
                rep.rel_a = name
            if side == "b" and not rep.rel_b:
                rep.rel_b = name
            reports.append(rep)
            if prog:
                prog.file_end()
    finally:
        if prog:
            prog.finish()
    return reports, uniq, "csv"


def run(args: DiffOptions) -> tuple[list[Report], list[tuple[str, str]], str]:
    """返回 (逐个文件的比较结果, 未找到对应的文件, 模式)"""
    csv_file = getattr(args, "files", None)
    if csv_file:
        if args.a or args.b:
            raise RuntimeError("用 -f 指定 CSV 时，不要再给两个 PDF 参数")
        return run_csv(args)

    if not args.a or not args.b:
        raise RuntimeError("需要两个 PDF 参数（文件或目录），或用 -f 指定批量 CSV")

    pa, pb = ci_resolve(Path(args.a)), ci_resolve(Path(args.b))   # 参数也忽略大小写
    for pth in (pa, pb):
        if not pth.exists():
            raise RuntimeError(f"路径不存在：{pth}")
    args.a, args.b = str(pa), str(pb)        # 用真实大小写显示
    if pa.is_dir() != pb.is_dir():
        raise RuntimeError("两个参数必须同为文件或同为目录")

    if pa.is_file():
        prog = make_progress(args, 1)
        args.progress = prog
        try:
            if prog:
                prog.file_start(pa.name)
            rep = run_pair(pa, pb, args,
                           image_dir=image_dir_for(image_root(args), 1, 1, pa.stem))
            if prog:
                prog.file_end()
        finally:
            if prog:
                prog.finish()
        return [rep], [], "files"

    pairs, only_a, only_b = match_dirs(pa, pb)
    if not pairs and not only_a and not only_b:
        raise RuntimeError("两个目录里都没有 PDF 文件")

    singles = []
    if args.allow_left:
        singles += [(pa / rel, "a", rel) for rel in only_a]
        only_a = []
    if args.allow_right:
        singles += [(pb / rel, "b", rel) for rel in only_b]
        only_b = []

    total = len(pairs) + len(singles)
    root = image_root(args)
    reports = []
    prog = make_progress(args, total)
    args.progress = prog
    done = 0
    try:
        for pa_path, pb_path, rel_a, rel_b in pairs:
            done += 1
            if prog:
                prog.file_start(f"{pa.name}/{rel_a}" if rel_a else pa_path.name)
            reports.append(run_pair(pa_path, pb_path, args, rel_a=rel_a, rel_b=rel_b,
                                    image_dir=image_dir_for(root, done, total, pa_path.stem)))
            if prog:
                prog.file_end()
        for path, side, rel in singles:
            done += 1
            if prog:
                prog.file_start(f"{pa.name if side == 'a' else pb.name}/{rel}")
            reports.append(run_single(path, side, args,
                                      rel_a=rel if side == "a" else None,
                                      rel_b=rel if side == "b" else None,
                                      image_dir=image_dir_for(root, done, total, path.stem)))
            if prog:
                prog.file_end()
    finally:
        if prog:
            prog.finish()
    missing: list[tuple[str, str]] = []
    for root_dir, rels in ((pa, only_a), (pb, only_b)):
        for folder, names in missing_groups(root_dir, rels):
            for name in names:
                missing.append((folder, name))
    return reports, missing, "dirs"


# ---------------------------------------------------------------- 终端输出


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


Progress = ProgressBar          # 沿用原有名字，内部实现已统一


class DotSpinner:
    """「报告生成中…」的点点递增动画；只在交互终端里动，非交互终端只打一行静态提示。

    只用 \r 回车 + 补空格重画，不用 \x1b[2K 这类清行控制码：Windows 的 cmd 默认不解析，
    会把 ←[2K 原样留在屏幕上、和汉字挤在一起，看起来就像乱码。
    汉字按 2 列宽计算，补空格时不会留下上一帧的半截笔画。

    动画期间把光标藏起来（不然点点点后面一直有个方块在闪）：Windows 走控制台 API
    SetConsoleCursorInfo，不写 \x1b[?25l ——同一个道理，cmd 不认会留下 ←[?25l 的乱码；
    其它系统才发 ANSI 序列。停止时按隐藏前的状态还原，报告打印完光标照常出现。
    """

    def __init__(self, prefix: str = "报告生成中", interval: float = 0.3) -> None:
        self.stream = sys.stdout
        self.on = hasattr(self.stream, "isatty") and self.stream.isatty()
        self.interval = interval
        self.prefix = prefix
        self._prefix = prefix
        enc = getattr(self.stream, "encoding", None) or "utf-8"
        try:
            prefix.encode(enc)
        except (UnicodeEncodeError, LookupError):
            self._prefix = "Generating report"      # 终端装不下中文就退成英文，别变成乱码
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.line_len = 0          # 上一帧占的显示列数
        self.drawn = False
        self._cursor_visible: Optional[bool] = None   # 隐藏前的光标状态，None=还没动过
        self._cursor_hidden = False

    @staticmethod
    def _width(text: str) -> int:
        return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)

    def _set_cursor(self, visible: bool) -> bool:
        """显示 / 隐藏光标，成功返回 True；拿不到控制台就悄声放弃，绝不影响报告生成"""
        if os.name != "nt":
            if not self.on:
                return False
            self.stream.write("\x1b[?25h" if visible else "\x1b[?25l")
            self.stream.flush()
            return True
        try:
            import ctypes

            class _CursorInfo(ctypes.Structure):
                _fields_ = [("dwSize", ctypes.c_uint), ("bVisible", ctypes.c_int)]

            k32 = ctypes.windll.kernel32
            handle = k32.GetStdHandle(-11)                 # STD_OUTPUT_HANDLE
            info = _CursorInfo()
            if not k32.GetConsoleCursorInfo(handle, ctypes.byref(info)):
                return False          # 输出被重定向到文件/管道，或者根本没有控制台
            if self._cursor_visible is None:
                self._cursor_visible = bool(info.bVisible)  # 记住原始状态，停止时还原
            info.bVisible = 1 if visible else 0
            return bool(k32.SetConsoleCursorInfo(handle, ctypes.byref(info)))
        except Exception:
            return False

    def start(self) -> None:
        if not self.on:
            self.stream.write(self._prefix + "...\n")
            self.stream.flush()
            return
        self._cursor_hidden = self._set_cursor(False)
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        i = 0
        while not self._stop.is_set():
            i = i % 3 + 1
            text = self._prefix + "." * i
            pad = max(0, self.line_len - self._width(text))
            self.stream.write("\r" + text + " " * pad)
            self.stream.flush()
            self.line_len = self._width(text)
            self.drawn = True
            self._stop.wait(self.interval)          # 收到停止信号立即退出，不用等满一拍

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=0.6)
        if self.on and self.line_len:
            self.stream.write("\r" + " " * self.line_len + "\r")   # 擦掉这一行
            self.stream.flush()
            self.line_len = 0
        if self._cursor_hidden:
            self._set_cursor(True if self._cursor_visible is None else self._cursor_visible)
            self._cursor_hidden = False


def print_meta(rep: Report, indent: str = "  ") -> None:
    """打印文档属性/页面尺寸变化（原来这些差异完全不显示，但退出码会因此变成 1）"""
    if rep.meta_changes:
        shown = rep.meta_changes[:12]
        for key, va, vb in shown:
            fa = va if va else "（空）"
            fb = vb if vb else "（空）"
            if len(fa) > 60:
                fa = fa[:57] + "…"
            if len(fb) > 60:
                fb = fb[:57] + "…"
            print(f"{indent}{key}：{fa} {SYM_ARROW} {fb}")
        if len(rep.meta_changes) > len(shown):
            print(f"{indent}… 另有 {len(rep.meta_changes) - len(shown)} 项属性变化，详见 HTML/JSON")
        if rep.meta_ignored:
            print(f"{indent}（--ignore-meta：以上变化不计入差异）")
    if rep.size_changes:
        for page, sa, sb in rep.size_changes[:12]:
            print(f"{indent}页面尺寸 p.{page}：{sa} {SYM_ARROW} {sb}")
        if len(rep.size_changes) > 12:
            print(f"{indent}… 另有 {len(rep.size_changes) - 12} 页尺寸变化，详见 HTML/JSON")


def print_console(rep: Report, labels: Optional[tuple[str, str]] = None,
                  header: bool = True) -> None:
    la, lb = labels if labels else (rep.file_a, rep.file_b)
    if header:
        print(f"{la}  ({rep.pages_a} 页, {rep.size_a / 1024:.0f} KB)")
        print(f"{lb}  ({rep.pages_b} 页, {rep.size_b / 1024:.0f} KB)")
        if rep.pages_a != rep.pages_b:
            print(f"{SYM_WARN} 页数不同：{la} {rep.pages_a} 页 / {lb} {rep.pages_b} 页")
    if rep.align_note:
        print(f"  {rep.align_note}")
    changed = rep.changed_pages
    if not changed:
        print(f"  {SYM_OK} 画面一致")
        print_meta(rep)
        return

    if header:
        extra = ""
        if len(changed) != rep.changed_slots:
            extra = f"（{len(changed)} 项，含新增/删除页）"
        print(f"\n共 {rep.changed_slots} 页存在差异{extra}：\n")
    for pd in changed:
        if rep.single_side:
            tag = "另一侧 Not Found"
        elif pd.page_a is None:
            tag = "右侧新增页"
        elif pd.page_b is None:
            tag = "左侧独有页"
        elif pd.changed_ratio is not None:
            tag = f"像素差 {pd.changed_ratio * 100:.2f}%"
        else:
            tag = ""
        if pd.error:
            tag = pd.error
        miss = "Not Found" if rep.single_side else "无此页"
        a = f"{la} p.{pd.page_a}" if pd.page_a else (miss if rep.single_side else f"{la} 无此页")
        b = f"{lb} p.{pd.page_b}" if pd.page_b else (miss if rep.single_side else f"{lb} 无此页")
        print(f"  {a} {SYM_SWAP} {b}  {tag}")

    print_meta(rep)

    if header:
        print(f"\n结论：存在差异（{rep.changed_slots}/{max(rep.pages_a, rep.pages_b)} 页）")


# ---------------------------------------------------------------- HTML 报告


# 灯箱：滚轮 / ← → 在同一页的几张图之间切换，Esc 关闭


def esc(s: str) -> str:
    """HTML 转义（含引号：以后若把值放进属性里也不会破标签）"""
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&#39;"))


def file_label(display: str) -> str:
    """报告里显示“目录/文件名”，目录过长时中间省略"""
    p = Path(display)
    parent = str(p.parent)
    if parent in ("", "."):
        return f"<span class='fl'><b>{esc(p.name)}</b></span>"
    return (f"<span class='fl'><span class='dir'>{esc(parent)}/</span>"
            f"<b>{esc(p.name)}</b></span>")


def side_labels(args: DiffOptions, rep: Report, mode: str) -> tuple[str, str]:
    """指代两侧文件的显示名：缩略目录/文件名；同目录的两个不同文件只写文件名"""
    na = Path(rep.file_a).name if rep.file_a else "Not Found"
    nb = Path(rep.file_b).name if rep.file_b else "Not Found"
    if args.basename_only:                        # 对外发报告时不想暴露目录结构
        la, lb = na, nb
        if rep.single_side == "a":
            lb = "Not Found"
        elif rep.single_side == "b":
            la = "Not Found"
        return la, lb
    pa = Path(rep.file_a).parent if rep.file_a else Path(".")
    pb = Path(rep.file_b).parent if rep.file_b else Path(".")

    def join(root: str, rel: Optional[str]) -> str:
        sub = Path(rel).parent.as_posix() if rel else ""
        return root if sub in ("", ".") else f"{root}/{sub}"

    if mode == "dirs":
        base_a, base_b = join(Path(args.a).name, rep.rel_a), join(Path(args.b).name, rep.rel_b)
    elif mode == "csv":
        base_a, base_b = join(rep.dir_a or "", rep.rel_a), join(rep.dir_b or "", rep.rel_b)
    else:
        base_a, base_b = str(pa), str(pb)
    same_dir = pa.resolve() == pb.resolve()
    if same_dir:                                 # 同文件夹下的两个文件 → 只写文件名
        return na, nb

    da = shorten_dir(base_a) if base_a else ""
    db = shorten_dir(base_b) if base_b else ""
    if da == db:                                 # 缩写后撞车：把头部放宽到能看见不同的那一段
        cp = 0
        while cp < min(len(base_a), len(base_b)) and base_a[cp] == base_b[cp]:
            cp += 1
        cpw = _display_width(base_a[:cp])
        lim = min(96, max(44, 4 * (cpw + 8)))
        da = shorten_dir(base_a, lim) if base_a else ""
        db = shorten_dir(base_b, lim) if base_b else ""
    if da == db:                                 # 仍相同 → 完整路径
        da, db = base_a, base_b
    la = f"{da}/{na}" if da else na
    lb = f"{db}/{nb}" if db else nb
    if rep.single_side == "a":
        lb = "Not Found"
    elif rep.single_side == "b":
        la = "Not Found"
    return la, lb


def _page_stats(reports: list[Report]) -> tuple[int, int]:
    """返回与 HTML 报告口径一致的总页数和差异页数。"""
    total_pages = sum(max(r.pages_a, r.pages_b) for r in reports)
    diff_pages = sum(r.changed_slots for r in reports)
    return total_pages, diff_pages


# 报告骨架：样式与灯箱在渲染时内联进去，输出仍是可单独拷走的单文件
_REPORT_TEMPLATE = (Path(__file__).resolve().parent / "report.html").read_text(encoding="utf-8")


def _render_report(title: str, content: str) -> str:
    """把页面片段填进报告模板；__CONTENT__ 最后替换，避免正文里的同名文字被二次替换。"""
    return (_REPORT_TEMPLATE
            .replace("__TITLE__", esc(title))
            .replace("__CSS__", CSS)
            .replace("__LIGHTBOX__", LIGHTBOX)
            .replace("__CONTENT__", content))


def build_html(reports: list[Report], args: DiffOptions,
               missing: list[tuple[str, str]], mode: str) -> str:
    if mode == "files" and not reports:      # 单文件模式必然有一条结果，防御性检查
        raise RuntimeError("没有可比较的文件")
    grouped = mode in ("dirs", "csv")        # 每个文件单独一组，组内已有文件名
    parts: list[str] = []
    if mode == "dirs":
        title = ("PDF 视觉对比" if args.basename_only
                 else f"{Path(args.a).name} ⇄ {Path(args.b).name}")
    elif mode == "csv":
        title = f"批量对比 {Path(args.files).name}"
    else:
        title = f"{Path(reports[0].file_a).name} ⇄ {Path(reports[0].file_b).name}"

    # 顶部：目录对（目录模式）或文件对（单文件模式）；basename-only 不显示目录名
    if mode == "dirs":
        if not args.basename_only:
            head_a = shorten_dir(str(Path(args.a)))
            head_b = shorten_dir(str(Path(args.b)))
            parts.append(
                f"<div class='files'><span class='dir'>{esc(head_a)}</span>"
                f"<span class='to'>⇄</span>"
                f"<span class='dir'>{esc(head_b)}</span></div>"
            )
    elif mode == "csv":
        if args.basename_only or not reports:
            parts.append(f"<div class='files'>{esc(Path(args.files).name)}</div>")
        else:
            da0, db0 = reports[0].dir_a or "", reports[0].dir_b or ""
            parts.append(
                f"<div class='files'><span class='dir'>{esc(shorten_dir(da0))}</span>"
                f"<span class='to'>⇄</span>"
                f"<span class='dir'>{esc(shorten_dir(db0))}</span></div>"
            )
    else:
        la0, lb0 = side_labels(args, reports[0], mode)
        parts.append(f"<div class='files'>{file_label(la0)}"
                     f"<span class='to'>⇄</span>{file_label(lb0)}</div>")

    # 摘要：只统计画面/页面尺寸差异；文档属性差异不在报告中显示
    total_pages, diff_pages = _page_stats(reports)
    diff_files = sum(1 for r in reports if r.changed_pages or r.size_changes)
    size_files = sum(1 for r in reports if r.size_changes)
    summary = (f"<b>{len(reports)}</b> 个文件 · 共比较 <b>{total_pages}</b> 页 · "
               f"有差异 <b>{diff_pages}</b> 页（<b>{diff_files}</b> 个文件）")
    if size_files:
        summary += f" · 页面尺寸变化 <b>{size_files}</b> 个文件"
    if missing:
        summary += f" · 未找到文件 <b>{len(missing)}</b> 个"
    parts.append(f"<div class='sum'>{summary}</div>")
    if args.basename_only:
        parts.append("<div class='sumsub'>报告只显示文件名（--basename-only）</div>")

    def img_tag(thumb: str, big: str, img_id: str, galaxy: str,
                w: Optional[int], h: Optional[int], title: str = "") -> str:
        """一图两档：PNG 缩略图用于排版，大图（JPEG/PNG）用于灯箱"""
        t = f" title='{esc(title)}'" if title else ""
        size = f" data-w='{w}' data-h='{h}'" if w and h else ""
        return (
            f"<img class='zm' id='{img_id}' data-gal='{galaxy}' loading='lazy'{t}{size} "
            f"src='{thumb}' data-big='{big}'>"
        )

    def shot(thumb: Optional[str], big: Optional[str], caption: str, img_id: str,
             galaxy: str, miss_text: str = "无此页", aspect: Optional[str] = None,
             caption_html: Optional[str] = None, title: str = "",
             w: Optional[int] = None, h: Optional[int] = None) -> str:
        cap_html = caption_html if caption_html is not None else esc(caption)
        if thumb is None or big is None:
            style = f" style='aspect-ratio:{aspect}'" if aspect else " style='aspect-ratio:595/842'"
            return (f"<figure class='shot'><div class='miss'{style}>{miss_text}</div>"
                    f"<figcaption>{cap_html}</figcaption></figure>")
        return (f"<figure class='shot'><div class='shotbox'>"
                f"{img_tag(thumb, big, img_id, galaxy, w, h, title)}"
                f"<canvas class='thanno' aria-hidden='true'></canvas>"
                f"<i class='badge'></i></div>"
                f"<figcaption>{cap_html}</figcaption></figure>")

    def meta_block(rep: Report) -> str:
        """只列页面尺寸变化；文档属性（metadata）不写进报告"""
        rows = []
        for page, sa, sb in rep.size_changes:
            rows.append(
                f"<tr><th>页面尺寸 p.{page}</th>"
                f"<td class='ma'>{esc(sa)}</td>"
                f"<td class='to'>→</td>"
                f"<td class='mb'>{esc(sb)}</td></tr>")
        if not rows:
            return ""
        return (f"<div class='metabox'><div class='metatitle'>页面尺寸变化</div>"
                "<table>" + "".join(rows) + "</table></div>")

    rendered = 0
    for fi, rep in enumerate(reports):
        changed = rep.changed_pages
        if not changed and not rep.size_changes:
            continue
        la, lb = side_labels(args, rep, mode)
        if grouped:                             # 每个文件一组，标出“缩略目录/文件名”
            parts.append("<div class='fhead'>"
                         + file_label(la)
                         + "<span class='to'>⇄</span>"
                         + file_label(lb)
                         + "</div>")
        parts.append(meta_block(rep))
        if not changed:
            continue
        miss = "Not Found" if rep.single_side else "无此页"
        for pi, pd in enumerate(changed):
            pid = f"f{fi}-pg{pi}"
            if grouped:                         # 组内已有文件名，页头只标页码
                a_no = f"p.{pd.page_a}" if pd.page_a else miss
                b_no = f"p.{pd.page_b}" if pd.page_b else miss
            else:
                a_no = f"{la} p.{pd.page_a}" if pd.page_a else f"{la} {miss}"
                b_no = f"{lb} p.{pd.page_b}" if pd.page_b else f"{lb} {miss}"
            ratio = "—" if pd.changed_ratio is None else f"{pd.changed_ratio * 100:.2f}%"
            rendered += 1

            parts.append("<div class='pg'>")
            if grouped:
                pgh_names = f"<span>{a_no} ⇄ {b_no}</span>"
            else:
                left_no = (f" p.{pd.page_a}" if pd.page_a else " 无此页")
                right_no = (f" p.{pd.page_b}" if pd.page_b else " 无此页")
                pgh_names = (f"<span><span class='cl'>{esc(la)}</span>{left_no}"
                             f"<span class='ar'> ⇄ </span>"
                             f"<span class='cr'>{esc(lb)}</span>{right_no}</span>")
            size_note = ""
            if pd.size_a and pd.size_b and pd.size_a != pd.size_b:
                size_note = (f"<span class='sz'>{fmt_size(pd.size_a)} → "
                             f"{fmt_size(pd.size_b)}</span>")
            parts.append(f"<div class='pgh'>{pgh_names}{size_note}"
                         f"<span class='ratio'>{ratio}</span></div>")
            parts.append("<div class='shots'>")
            aspect = f"{pd.width}/{pd.height}" if pd.width and pd.height else None
            cap_a = (f"<span class='cl'>{esc(la)} · p.{pd.page_a}</span>" if pd.page_a
                     else (f"<span class='cl'>{miss}</span>" if rep.single_side
                           else f"<span class='cl'>{esc(la)} · 无此页</span>"))
            parts.append(shot(pd.thumb_a, pd.big_a, "", f"ia-{pid}", pid, aspect=aspect,
                              caption_html=cap_a, w=pd.width, h=pd.height))
            # 单侧文件：中间复用实际存在的页面图，不显示 Not Found；
            # 普通配对里的新增/删除页没有差异图，中间留空框。
            if rep.single_side:                 # 对比视图只显示那张唯一的页图
                only = la if rep.single_side == "a" else lb
                mid_cap = f"<span class='cl'>{esc(only)}</span>"
            else:
                mid_cap = (f"<span class='cl'>{esc(la)}</span>"
                           f"<span class='ar'> ⇄ </span>"
                           f"<span class='cr'>{esc(lb)}</span>")
            parts.append(shot(pd.thumb_o, pd.big_o, "", f"io-{pid}", pid, miss_text="",
                              aspect=aspect,
                              title="" if rep.single_side else "红=只在左侧有 / 绿=只在右侧有",
                              caption_html=mid_cap, w=pd.width, h=pd.height))
            cap_b = (f"<span class='cr'>{esc(lb)} · p.{pd.page_b}</span>" if pd.page_b
                     else (f"<span class='cr'>{miss}</span>" if rep.single_side
                           else f"<span class='cr'>{esc(lb)} · 无此页</span>"))
            parts.append(shot(pd.thumb_b, pd.big_b, "", f"ib-{pid}", pid, aspect=aspect,
                              caption_html=cap_b, w=pd.width, h=pd.height))
            parts.append("</div>")
            if pd.error:
                parts.append(f"<div class='pgh'><span class='err'>{esc(pd.error)}</span></div>")
            parts.append("</div>")

    if not rendered and not missing and not any(r.size_changes for r in reports):
        parts.append("<div class='none'>无差异</div>")

    # 未找到的文件只列出、不比较；通常显示目录 + 文件名，basename-only 只显示文件名
    if missing:
        parts.append("<div class='misslist'>未找到文件:")
        for d, name in missing:
            if args.basename_only:
                parts.append(f"<div class='mi'><b>{esc(name)}</b></div>")
                continue
            head = shorten_dir(d) if d else ""
            parts.append("<div class='mi'>"
                         + (f"<span class='dir'>{esc(head)}/</span>" if head else "")
                         + f"<b>{esc(name)}</b></div>")
        parts.append("</div>")

    return _render_report(title, "".join(parts))


def build_json(reports: list[Report], args: DiffOptions,
               missing: list[tuple[str, str]], mode: str) -> dict:
    def one(rep: Report) -> dict:
        return {
            "file_a": rep.file_a,
            "file_b": rep.file_b,
            "rel_a": rep.rel_a,
            "rel_b": rep.rel_b,
            "pages_a": rep.pages_a,
            "pages_b": rep.pages_b,
            "single_side": rep.single_side,
            "identical": rep.identical,
            "meta_ignored": rep.meta_ignored,
            "meta_changes": [{"key": k, "a": a, "b": b} for k, a, b in rep.meta_changes],
            "size_changes": [{"page_a": p, "a": a, "b": b} for p, a, b in rep.size_changes],
            "changed_page_count": len(rep.changed_pages),
            "total_page_count": len(rep.pages),
            "pages": [
                {
                    "page_a": p.page_a,
                    "page_b": p.page_b,
                    "pixel_diff_ratio": None if p.changed_ratio is None else round(p.changed_ratio, 6),
                    "diff_pixels": p.diff_pixels,
                    "size_a": list(p.size_a) if p.size_a else None,
                    "size_b": list(p.size_b) if p.size_b else None,
                    "error": p.error,
                }
                for p in rep.changed_pages
            ],
        }

    comps = [one(r) for r in reports]
    total_pages, diff_pages = _page_stats(reports)
    out = {
        "mode": mode,
        "a": str(args.a) if args.a else "",
        "b": str(args.b) if args.b else "",
        "file_count": len(reports),
        "total_pages": total_pages,
        "diff_pages": diff_pages,
        "changed_file_count": sum(1 for r in reports if not r.identical),
        "missing": [{"dir": d, "file": n} for d, n in missing],
        "comparisons": comps,
        "identical": all(r.identical for r in reports) and not missing,
        "options": {
            "dpi": args.dpi,
            "threshold": args.threshold,
            "min_pixels": args.min_pixels,
            "min_ratio": args.min_ratio,
            "blur": args.blur,
            "align": args.align,
            "ignore_meta": args.ignore_meta,
        },
    }
    if mode == "csv":
        out["csv"] = str(args.files)
    if len(comps) == 1 and mode == "files":   # 单文件模式保持原有字段
        out.update(comps[0])
    return out


# ---------------------------------------------------------------- CLI（Typer）


def _show_version(value: bool) -> None:
    """-v / --version：打印版本号后直接退出（is_eager，优先于其他参数校验）"""
    if value:
        print(f"diffpdf v{__version__}")
        raise typer.Exit(code=0)


app = typer.Typer(
    add_completion=False,
    rich_markup_mode=None,
    context_settings={"help_option_names": ["-h", "--help"]},
    help="比较两个 PDF 的视觉差异（逐页渲染后逐像素比对）；两个参数都是目录时，自动比较两边同名的 PDF。",
)


@app.command(no_args_is_help=True)
def cli(
    left: Optional[str] = typer.Argument(None, help="左侧 PDF，或左侧 PDF 所在目录"),
    right: Optional[str] = typer.Argument(None, help="右侧 PDF，或右侧 PDF 所在目录"),
    csv_list: Optional[str] = typer.Option(
        None, "-f", "--files", metavar="CSV",
        help="批量对比清单（CSV）：第一行是两个子目录名称（相对 CSV 所在目录或当前目录），"
             "之后每行是两边对应的 PDF 文件名；编码自动识别 UTF-8 / GB18030 / UTF-16"),
    out: str = typer.Option("diffpdf_report.html", "--out", metavar="PATH",
                            help="HTML 报告输出路径（父目录会自动创建）"),
    json_path: Optional[str] = typer.Option(None, "--json", metavar="PATH",
                                            help="同时输出机器可读的 JSON 摘要（父目录会自动创建）"),
    dpi: int = typer.Option(150, "--dpi", min=24, metavar="N",
                            help="渲染分辨率（默认 150）；调低更快，但灯箱放大后会糊"),
    threshold: int = typer.Option(24, "--threshold", min=0, max=255, metavar="N",
                                  help="像素差异阈值（0-255），越大越宽松"),
    min_pixels: int = typer.Option(8, "--min-pixels", min=0, metavar="N",
                                   help="一页至少要有这么多不同像素才算有差异（滤掉零星噪点）"),
    min_ratio: float = typer.Option(0.0, "--min-ratio", min=0.0, max=1.0, metavar="R",
                                    help="差异比例下限（0~1），与 --min-pixels 同时满足才算差异，"
                                         "例如 0.0002 表示 0.02%"),
    blur: float = typer.Option(0.0, "--blur", min=0.0, metavar="R",
                               help="比对前先做半径 R 的高斯模糊，容忍抗锯齿/亚像素偏移（0=不模糊）"),
    img_width: int = typer.Option(520, "--img-width", min=50, metavar="N",
                                  help="报告中页面缩略图宽度（px）"),
    zoom_width: int = typer.Option(1600, "--zoom-width", min=50, metavar="N",
                                   help="灯箱大图的最大宽度（px）"),
    save_images: bool = typer.Option(False, "--save-images/--no-save-images",
                                     help="额外保存逐页 PNG 到 <报告主名>_images/（文件名带两边页码）"),
    allow_left_opt: bool = typer.Option(
        False, "--left", help="允许右侧缺失：左侧独有的文件单独成报告，右侧显示 Not Found"),
    allow_right_opt: bool = typer.Option(
        False, "--right", help="允许左侧缺失：右侧独有的文件单独成报告，左侧显示 Not Found"),
    both_opt: bool = typer.Option(
        False, "--both", help="左右两侧都允许缺少对应文件（等价于同时给 --left 和 --right）"),
    ignore_meta: bool = typer.Option(
        False, "--ignore-meta", help="兼容参数：文档属性始终不参与比较，也不会影响退出码"),
    align_opt: bool = typer.Option(
        True, "--align/--no-align",
        help="按页面内容对齐页码（默认）；--no-align 按页码顺序硬配"),
    debug_align: bool = typer.Option(
        False, "--debug-align", help="打印逐页配对明细，便于核对对齐结果"),
    basename_only: bool = typer.Option(
        False, "--basename-only", help="报告与终端只显示文件名，不显示目录（对外发送时更安全）"),
    no_progress: bool = typer.Option(False, "--no-progress/--progress",
                                     help="关闭终端进度条"),
    password: Optional[str] = typer.Option(None, "--password", metavar="TEXT",
                                           help="所有文件共用的密码"),
    password_file: Optional[str] = typer.Option(
        None, "--password-file", metavar="PATH",
        help="从文件读取密码（避免密码留在命令行历史/进程列表里）"),
    password_left: Optional[str] = typer.Option(None, "--password-a", "--password-left",
                                                metavar="TEXT", help="左侧文件的密码"),
    password_right: Optional[str] = typer.Option(None, "--password-b", "--password-right",
                                                 metavar="TEXT", help="右侧文件的密码"),
    version: bool = typer.Option(
        False, "-v", "--version", is_eager=True, callback=_show_version,
        help="显示版本号并退出",
    ),
) -> None:
    """比较两个 PDF（或两个目录、一份 CSV 清单）的视觉差异，生成单文件 HTML 报告。"""
    opts = DiffOptions(
        a=left, b=right, files=csv_list, out=out, json=json_path,
        dpi=dpi, threshold=threshold, min_pixels=min_pixels, min_ratio=min_ratio,
        blur=blur, img_width=img_width, zoom_width=zoom_width,
        save_images=save_images, no_progress=no_progress,
        password=password, password_file=password_file,
        password_a=password_left, password_b=password_right,
        allow_left=allow_left_opt or both_opt, allow_right=allow_right_opt or both_opt,
        align=align_opt, debug_align=debug_align,
        basename_only=basename_only,
    )
    raise typer.Exit(code=execute(opts))


def execute(args: DiffOptions) -> int:
    """统一入口：任何异常都返回 2

    原实现只把 run() 包在 try 里，写 JSON/图片时出错会打 traceback、退出码还是 1，
    和“1=有差异”撞车。现在整个流程兜底，出错一定是 2。
    """
    _tune_streams()
    try:
        return _execute(args)
    except BrokenPipeError:                  # 输出被 head/less 提前关闭
        return 0
    except KeyboardInterrupt:
        print("\n已取消", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def _execute(args: DiffOptions) -> int:
    if args.password_file and not args.password:
        pf = Path(args.password_file)
        if not pf.is_file():
            raise RuntimeError(f"密码文件不存在：{pf}")
        raw = pf.read_bytes()
        text: Optional[str] = None
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):      # UTF-16 BOM
            try:
                text = raw.decode("utf-16")
            except UnicodeDecodeError:
                text = None
        if text is None:
            try:
                text = raw.decode("utf-8-sig")               # 去掉记事本的 BOM
            except UnicodeDecodeError:
                text = raw.decode("gb18030", errors="replace")
        args.password = text.strip()                          # 末尾换行不算密码
        if not args.password:
            raise RuntimeError(f"密码文件是空的：{pf}")
    args.min_ratio = max(0.0, min(1.0, args.min_ratio))

    reports, missing, mode = run(args)

    # ---------------- 终端输出
    tail = f"，{len(missing)} 个文件未找到" if missing else ""

    def each_report(two_sides: bool) -> None:
        """分组打印每一对文件的逐页结果；two_sides=False 时只打左侧名"""
        for i, rep in enumerate(reports, 1):
            la, lb = side_labels(args, rep, mode)
            one = la if rep.single_side != "b" else lb
            head = f"\n[{i}/{len(reports)}] " + (f"{la} {SYM_SWAP} {lb}" if two_sides else one)
            print(head)
            print_console(rep, labels=(la, lb), header=False)

    def conclusion(unit: str) -> None:
        """结论行：unit 为「个文件」或「组」"""
        if not reports:
            print("\n结论：没有可比对的文件")
            return
        diff_files = sum(1 for r in reports if not r.identical)
        print(f"\n结论：{diff_files}/{len(reports)} {unit}存在差异" + tail)

    if mode == "dirs":
        if not args.basename_only:
            print(shorten_dir(str(Path(args.a))))
            print(shorten_dir(str(Path(args.b))))
        if reports:
            n_pair = sum(1 for r in reports if not r.single_side)
            n_single = len(reports) - n_pair
            extra = (f"，单侧 {n_single} 个" if n_single else "") \
                + (f"（未找到文件 {len(missing)} 个）" if missing else "")
            print(f"配对 {n_pair} 个 PDF 进行比较{extra}")
        else:
            print(f"没有可以配对的文件（{len(missing)} 个文件未找到）")
        each_report(two_sides=False)
        conclusion("个文件")
    elif mode == "csv":
        if reports:
            print(f"CSV：{Path(args.files).name}")
            print(f"比较 {len(reports)} 组"
                  + (f"（未找到文件 {len(missing)} 个）" if missing else ""))
        each_report(two_sides=True)
        conclusion("组")
    else:
        print_console(reports[0], labels=side_labels(args, reports[0], mode))

    if missing:
        print("\n未找到文件:")
        for d, name in missing:
            if args.basename_only:
                print(f"  {name}")
                continue
            head = shorten_dir(d) if d else ""
            print(f"  {head}/{name}" if head else f"  {name}")

    # ---------------- 报告
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    spinner = DotSpinner()
    spinner.start()
    try:
        out.write_text(build_html(reports, args, missing, mode), encoding="utf-8")
    finally:
        spinner.stop()
    print(f"\n报告已生成：{out.resolve()}")

    if args.json:
        jp = Path(args.json)
        jp.parent.mkdir(parents=True, exist_ok=True)
        data = build_json(reports, args, missing, mode)
        jp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"JSON 摘要：{jp.resolve()}")

    if args.save_images:
        # 只算路径来打印，不能再调 image_root()——那里会清空目录
        out_dir = Path(args.out)
        print(f"逐页图片：{(out_dir.with_name(out_dir.stem + '_images')).resolve()}")

    identical = all(r.identical for r in reports) and not missing
    return 0 if identical else 1


if __name__ == "__main__":
    # 输出被 head / less 等提前关闭时安静退出，不打印 BrokenPipeError 堆栈
    try:
        import signal
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    except (ImportError, AttributeError, ValueError):  # Windows 无 SIGPIPE
        pass
    app()
#（注：内容由AI生成）
