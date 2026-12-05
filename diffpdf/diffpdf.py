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

CSS = """
*{box-sizing:border-box}
body{min-height:100vh;margin:0;padding:30px 24px 60px;background:#fff;color:#1d2129;
 font:14px/1.5 -apple-system,"PingFang SC","Microsoft YaHei",Segoe UI,sans-serif}
.deck{max-width:1080px;margin:0 auto}
.files{display:grid;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr);
 align-items:center;gap:10px;padding-bottom:14px;
 margin-bottom:24px;border-bottom:1px solid #e8eaef;font-size:13px;color:#4e5969}
.files b{font-weight:600;color:#1d2129;word-break:break-all}
.files>.dir{min-width:0;overflow-wrap:anywhere}
.files>.fl{white-space:normal;overflow-wrap:anywhere}
.files>.dir:last-child,.files>.fl:last-child{justify-self:end;text-align:right}
.files .to{color:#a8adb8;font-size:18px;line-height:1;text-align:center}
.sum{display:flex;flex-wrap:wrap;gap:6px 16px;align-items:baseline;padding:10px 14px;
 margin:-8px 0 22px;border-radius:8px;background:#f6f7fa;color:#4e5969;font-size:12.5px}
.sum b{color:#1d2129;font-weight:600}
.sumsub{color:#8f959e;font-size:11.5px}
.metabox{margin:0 0 22px;padding:10px 14px;border:1px solid #e8eaef;border-left:3px solid #f0a020;
 border-radius:6px;background:#fffdf7;font-size:12px}
.metatitle{margin-bottom:6px;color:#a8874a;font-weight:600;font-size:11.5px}
.metabox table{border-collapse:collapse;width:100%}
.metabox th{width:1%;white-space:nowrap;text-align:left;padding:2px 10px 2px 0;
 color:#8f959e;font-weight:500;vertical-align:top}
.metabox td{padding:2px 0;color:#3d4249;word-break:break-all;vertical-align:top}
.metabox td.ma{color:#c82828}
.metabox td.mb{color:#1a8b4a}
.metabox td.to{width:1%;padding:2px 8px;color:#c2c7d0}
.pgh .sz{flex:0 0 auto;color:#a8874a;font-size:11.5px}
.pgh .err{color:#c82828}
.pg{margin-bottom:32px}
.pgh{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:7px;
 font-size:12px;color:#8f959e;gap:12px;flex-wrap:wrap}
.pgh span:first-child{overflow-wrap:anywhere;min-width:0}
.pgh .cl{color:#c82828}
.pgh .cr{color:#1a8b4a}
.pgh .ar{color:#b9bec7}
.pgh .ratio{flex:0 0 auto}
.pgh .ratio{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
 font-size:12.5px;font-weight:600;color:#c0392b}
#lb .anno{position:absolute;inset:0;z-index:2;pointer-events:none;
 touch-action:none;-ms-touch-action:none}
#lb .anno.draw{pointer-events:auto;cursor:crosshair}
#lb .bar{position:absolute;z-index:6;left:50%;top:12px;transform:translateX(-50%);
 display:flex;align-items:center;gap:6px;width:max-content;max-width:calc(100% - 210px);
 padding:5px 8px;border-radius:12px;background:var(--lb-fill);
 border:1px solid var(--lb-line);box-shadow:0 8px 30px rgba(0,0,0,.4)}
#lb .tb{height:30px;min-width:34px;padding:0 8px;display:inline-flex;align-items:center;
 justify-content:center;gap:5px;border:1px solid var(--lb-line);border-radius:7px;
 background:var(--lb-ctl);color:#eef0f4;font-size:12.5px;line-height:1;cursor:pointer}
#lb .tb:hover{background:var(--lb-hover)}
#lb .tb.act{background:#2f6cf6;border-color:#2f6cf6;color:#fff}
#lb .tb i{font-style:normal;font-size:10px;opacity:.75}
#lb .tb svg{width:16px;height:16px;display:block;pointer-events:none}
#lb .sep{width:1px;height:20px;background:var(--lb-line);margin:0 1px}
#lb .fly{position:absolute;z-index:7;left:50%;top:54px;transform:translateX(-50%);
 display:none;align-items:center;gap:8px;width:max-content;max-width:calc(100% - 190px);
 padding:6px 9px;border-radius:10px;background:var(--lb-fill);
 border:1px solid var(--lb-line);box-shadow:0 10px 34px rgba(0,0,0,.5)}
#lb .fly.on{display:flex}
#lb .efly{flex-direction:column;align-items:stretch;gap:4px;padding:5px 6px}
#lb .efly .tb{height:32px;justify-content:flex-start;padding:0 10px}
#lb .fly .tb{height:28px;min-width:30px}
#lb .fg{display:flex;align-items:center;gap:5px;color:#aeb5c1;font-size:11.5px;white-space:nowrap}
#lb .num{width:46px;height:22px;padding:0 5px;border:1px solid var(--lb-line);
 border-radius:5px;background:var(--lb-ctl);color:#f0f2f6;font-size:12px;
 font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;text-align:center;outline:none}
#lb .sws{display:inline-flex;align-items:center;gap:4px}
#lb .sw{width:18px;height:18px;padding:0;border:1px solid rgba(255,255,255,.3);
 border-radius:50%;cursor:pointer;box-shadow:inset 0 0 0 1px rgba(0,0,0,.32);
 transition:transform .12s,box-shadow .12s}
#lb .sw:hover{transform:scale(1.1)}
/* 选中圈用固定中性灰：#8d949e，比面板(#101217)亮得多，又比白/彩色块暗一档 */
#lb .sw.act{transform:scale(1.06);
 box-shadow:inset 0 0 0 1px rgba(0,0,0,.32),0 0 0 2px #8d949e}
#lb .cw.act{color:#ffd400;border-color:#ffd400;border-style:solid}
#lb .cw{width:26px;height:22px;padding:0;border:1px dashed var(--lb-line);border-radius:5px;
 background:var(--lb-ctl);display:inline-flex;align-items:center;justify-content:center;cursor:pointer}
#lb .cw:hover{background:var(--lb-hover)}
#lb .dr{width:14px;height:14px;border-radius:50%;display:block;
 background:conic-gradient(#e8352e,#f0a020,#e8c93a,#3fa844,#2aa7c4,#2f6cf6,#8a4bd6,#e8352e);
 box-shadow:inset 0 0 0 1px rgba(0,0,0,.3)}
#lb .rng{width:70px;height:16px;accent-color:#2f6cf6;background:none}
#lb .fg i{font-style:normal;min-width:20px;padding:1px 4px;text-align:center;color:#e6e9ef;
 background:var(--lb-ctl);border-radius:4px;font-size:11px}
#lb .wheel{position:absolute;z-index:9;left:50%;top:96px;transform:translateX(-50%);
 display:none;flex-direction:column;gap:7px;padding:10px;border-radius:11px;
 background:var(--lb-fill);border:1px solid var(--lb-line);
 box-shadow:0 14px 40px rgba(0,0,0,.55)}
#lb .wheel.on{display:flex}
#lb .wheel canvas{width:150px;height:150px;border-radius:8px;cursor:crosshair;display:block}
#lb .wbot{display:flex;align-items:center;gap:8px;justify-content:center}
#lb .wbot input{width:104px;accent-color:#2f6cf6}
#lb .wbot button{height:22px;padding:0 9px;border:1px solid var(--lb-line);
 border-radius:5px;background:#2f6cf6;color:#fff;font-size:11.5px;cursor:pointer}
#lb .prev-c{width:22px;height:22px;border-radius:5px;border:1px solid var(--lb-line);
 box-shadow:inset 0 0 0 1px rgba(0,0,0,.35)}
#lb .txtin{position:absolute;z-index:8;display:none;width:120px;height:18px;padding:0 1px;
 border:1px dashed #e8352e;border-radius:3px;background:var(--lb-fill);color:#fff;
 outline:none;box-sizing:border-box;line-height:1.16;font-weight:600;
 font-family:-apple-system,"PingFang SC","Microsoft YaHei",Segoe UI,sans-serif}
#lb .txtin::placeholder{color:transparent}
#lb .caret{min-width:16px;padding:0 2px}
#lb .cf{position:absolute;inset:0;z-index:10;display:none;align-items:center;justify-content:center;
 background:rgba(8,10,14,.55)}
#lb .cf.on{display:flex}
.fab{position:fixed;right:22px;bottom:22px;z-index:40;display:none;height:38px;padding:0 16px;
 border-radius:19px;border:1px solid rgba(0,0,0,.08);background:#2f6cf6;color:#fff;font-size:13px;
 cursor:pointer;box-shadow:0 8px 24px rgba(47,108,246,.35);font-family:inherit}
.fab:hover{background:#255ee0}
.fab.on{display:block}
/* 用 ~ 而不是 +：提示条 .toast 插在 #lb 和 .fab 之间，相邻兄弟选择器会失效，
   灯箱打开时右下角会残留一个被遮住的蓝色按钮。 */
#lb.on ~ .fab{display:none}
/* 主视图左下角：带批注图片导航，与右下角导出按钮对称 */
.annav{position:fixed;left:22px;bottom:22px;z-index:40;display:none;align-items:center;gap:2px;
 height:38px;padding:0 4px;border-radius:19px;border:1px solid rgba(0,0,0,.08);
 background:#2f6cf6;color:#fff;box-shadow:0 8px 24px rgba(47,108,246,.35)}
.annav.on{display:flex}
#lb.on ~ .annav{display:none}
.annav button{width:30px;height:30px;padding:0;border:0;border-radius:15px;background:transparent;
 color:#fff;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;font-family:inherit}
.annav button:hover:not(:disabled){background:rgba(255,255,255,.18)}
.annav button:disabled{opacity:.45;cursor:default}
.annav button svg{width:16px;height:16px;display:block;pointer-events:none}
.annav .annum{width:auto;min-width:46px;height:30px;padding:0 6px;border-radius:15px;text-align:center;font-size:12px;line-height:1;
 color:#eaf0ff;font-variant-numeric:tabular-nums;user-select:none;white-space:nowrap;cursor:pointer}
.annav .annum:hover{background:rgba(255,255,255,.16)}
.annav .annum u{text-decoration:underline;text-decoration-skip-ink:none;text-underline-offset:2px}
.annav .annum .anslash{opacity:.75}
#lb #aexp.off{opacity:.4;cursor:default}
#lb #aclear.off{opacity:.35;cursor:default}
#lb #aclearc.off,#lb #aall.off{opacity:.35;cursor:default}
#lb #acur.off{opacity:.35;cursor:default}
#lb .alllab{font-size:12px;margin-left:7px;white-space:nowrap}
.abox{min-width:300px;padding:16px 18px;border-radius:12px;background:var(--lb-fill);
 border:1px solid var(--lb-line);box-shadow:0 18px 50px rgba(0,0,0,.55);text-align:center}
.amsg{margin:0 0 12px;color:#e9ecf2;font-size:13px;line-height:1.6}
.amsg span{color:#ffb454}
.arow{display:flex;gap:8px;justify-content:center}
.arow button{height:30px;padding:0 14px;border-radius:6px;font-size:12.5px;cursor:pointer;
 border:1px solid var(--lb-line);background:var(--lb-ctl);color:#eef0f4}
.arow button:hover{background:var(--lb-hover)}
.arow button[data-act=export],.arow button[data-act=clear]{background:#2f6cf6;border-color:#2f6cf6;color:#fff}
/* 提示条放在 #lb 之外：原来它在灯箱内部，关灯箱时 #lb{display:none} 会把它一起藏掉，
   于是“已恢复批注”“导出成功”这类提示永远看不见。 */
.toast{position:fixed;z-index:1200;left:50%;bottom:78px;transform:translateX(-50%);
 display:none;padding:7px 14px;border-radius:16px;background:rgba(16,18,23,.92);color:#eef0f4;
 border:1px solid rgba(255,255,255,.16);
 font-size:12.5px;box-shadow:0 6px 20px rgba(0,0,0,.35);pointer-events:none}
.toast.on{display:block}
.shotbox{position:relative;display:block}
.shotbox .thanno{position:absolute;left:0;top:0;pointer-events:none}
/* 当前带批注图片：常驻蓝色高亮框，用伪元素，不改图片本身的 hasann 边框 */
.shotbox::after{content:'';position:absolute;inset:0;z-index:4;border-radius:5px;
 border:3px solid #2f6cf6;box-shadow:0 0 0 3px rgba(47,108,246,.2),0 0 20px rgba(47,108,246,.45);
 opacity:0;transition:opacity .18s ease;pointer-events:none}
.shot.anncur .shotbox::after{opacity:1}

.shot .badge{position:absolute;right:5px;top:5px;z-index:3;display:none;min-width:16px;height:16px;
 padding:0 4px;border-radius:8px;background:#f0a020;color:#3b2600;font-size:10px;line-height:16px;
 text-align:center;font-style:normal;font-weight:600;box-shadow:0 1px 4px rgba(0,0,0,.2)}
.shot.hasann .badge{display:block}
.shot.hasann img{border-color:#f0a020;box-shadow:0 0 0 2px rgba(240,160,32,.35)}
.shots{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}
.shot{margin:0}
.shot img{display:block;width:100%;border:1px solid #e8eaef;border-radius:5px;
 cursor:zoom-in;background:#fff}
.shot figcaption{margin-top:5px;text-align:center;font-size:11px;color:#a8adb8;
 overflow-wrap:anywhere}
.shot figcaption .cl{color:#c82828}
.shot figcaption .cr{color:#1a8b4a}
.shot figcaption .ar{color:#b9bec7}
.miss{display:flex;align-items:center;justify-content:center;
 color:#c2c7d0;font-size:12px;border:1px dashed #e8eaef;border-radius:5px}
.none{color:#8f959e;font-size:13px}
.files .dir,.fl .dir{color:#a8adb8}
.fl{display:inline-block;white-space:nowrap;word-break:break-all}
.fhead{display:grid;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr);
 align-items:baseline;gap:7px;margin:14px 0 10px;
 padding-top:18px;border-top:1px solid #f0f1f4;font-size:12.5px}
.fhead>.fl{white-space:normal;overflow-wrap:anywhere}
.fhead>.fl:last-child{justify-self:end;text-align:right}
.fhead .dir{color:#a8adb8}
.fhead b{font-weight:600;color:#1d2129;word-break:break-all}
.fhead .to{color:#c2c7d0;text-align:center}
.misslist{margin-top:30px;padding-top:14px;border-top:1px solid #e8eaef;
 font-size:12px;color:#8f959e;line-height:2}
.misslist b{font-weight:500;color:#4e5969;word-break:break-all}
.misslist .mi{padding-left:14px;word-break:break-all}
.misslist .mi .dir{color:#a8adb8}
.misslist .mi b{font-weight:500;color:#3d4249}
#lb{position:fixed;inset:0;z-index:999;display:none;background:rgba(15,17,21,.92);
 /* 灯箱统一表面：面板底色/描边、控件底色、悬停底色，四处数值只在这里改 */
 --lb-fill:rgba(16,18,23,.88);--lb-line:rgba(255,255,255,.16);
 --lb-ctl:rgba(255,255,255,.08);--lb-hover:rgba(255,255,255,.16)}
#lb.on{display:block}
#lb .stage{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;
 overflow:hidden;touch-action:none;-ms-touch-action:none}
#lb .stage img{border-radius:4px;background:#fff;box-shadow:0 16px 60px rgba(0,0,0,.55);
 will-change:transform;user-select:none;-webkit-user-drag:none;cursor:default;
 touch-action:none;-ms-touch-action:none}
#lb .cap{position:absolute;left:50%;bottom:18px;transform:translateX(-50%);z-index:5;
 max-width:calc(100% - 150px);padding:6px 14px;border-radius:18px;text-align:center;
 background:var(--lb-fill);border:1px solid var(--lb-line);color:#eef0f4;font-size:12px;line-height:1.45;
 pointer-events:none;overflow-wrap:anywhere;box-shadow:0 2px 12px rgba(0,0,0,.3)}
#lb .grp{color:#aab1bd;font-size:11px}
/* 灯箱底部：上一条/下一条对比结果，仅在结果多于一条时显示 */
#lb .rnav{position:absolute;z-index:5;left:50%;bottom:56px;transform:translateX(-50%);
 display:none;align-items:center;gap:5px;padding:4px 6px;border-radius:11px;
 background:var(--lb-fill);border:1px solid var(--lb-line);box-shadow:0 4px 18px rgba(0,0,0,.35)}
#lb .rnav.on{display:flex}
#lb .rnav .rlab{color:#aeb5c1;font-size:11.5px;white-space:nowrap;padding:0 3px;user-select:none}
#lb .rnav .rlab b{color:#eef0f4;font-weight:600;font-variant-numeric:tabular-nums}
#lb .cap .cl{color:#ff8f83}
#lb .cap .cr{color:#63d79a}
#lb .cap .ar{color:#aab1bd}
.cap b{color:#fff;font-weight:500}
#lb .nav{position:absolute;z-index:3;top:50%;transform:translateY(-50%);width:44px;height:44px;
 border:1px solid var(--lb-line);border-radius:50%;background:var(--lb-fill);color:#fff;
 font-size:22px;line-height:1;cursor:pointer;opacity:.95;
 box-shadow:0 2px 10px rgba(0,0,0,.28);transition:background .12s,opacity .12s}
#lb .nav:hover{background:var(--lb-fill);border-color:rgba(255,255,255,.32);opacity:1}
#lb .x{position:absolute;z-index:4;top:14px;right:16px;width:34px;height:34px;
  border:1px solid var(--lb-line);border-radius:50%;background:var(--lb-fill);color:#fff;
  font-size:16px;line-height:1;cursor:pointer;opacity:.95;
  box-shadow:0 2px 10px rgba(0,0,0,.28);transition:background .12s,opacity .12s}
#lb .x:hover{background:var(--lb-fill);border-color:rgba(255,255,255,.32);opacity:1}
#lb .nav.prev{left:16px}
#lb .nav.next{right:16px}
"""

# 灯箱：滚轮 / ← → 在同一页的几张图之间切换，Esc 关闭
LIGHTBOX = r"""
<div id='lb' role='dialog' aria-modal='true' aria-label='图片预览' tabindex='-1'>
  <div class='stage'><img alt='' draggable='false'><canvas class='anno'></canvas></div>
  <button class='nav prev' aria-label='上一张'>‹</button>
  <button class='nav next' aria-label='下一张'>›</button>
  <button class='x' type='button' title='关闭（Esc / X）' aria-label='关闭'>✕</button>

  <div class='bar'>
    <button class='tb gb shapes' type='button' title='形状：方框（R）/ 圆（E）/ 箭头（A）/ 铅笔（D）' aria-label='形状'>
      <span class='ic'></span><i>▾</i></button>
    <button class='tb gb textg' type='button' title='文字批注（T）' aria-label='文字'>
      <svg viewBox='0 0 20 20'><path d='M5 4.6h10M10 4.6v11M7.6 15.6h4.8' stroke='currentColor' stroke-width='1.8' fill='none'/></svg>
      <i>▾</i></button>
    <span class='sep'></span>
    <button class='tb' id='aclear' type='button' title='删除选中的批注（Delete）' aria-label='删除选中'>
      <svg viewBox='0 0 20 20'><path d='M4 6.2h12' stroke='currentColor' stroke-width='1.6' fill='none'/><path d='M8 6.2V4.5h4v1.7' stroke='currentColor' stroke-width='1.4' fill='none'/><path d='M5.8 6.2l.7 9.5h7l.7-9.5' stroke='currentColor' stroke-width='1.6' fill='none'/><path d='M8.6 9.1v4.4M11.4 9.1v4.4' stroke='currentColor' stroke-width='1.2' fill='none'/></svg></button>
    <button class='tb caret' id='aclearc' type='button' title='更多删除选项' aria-label='删除选项'>
      <svg viewBox='0 0 20 20'><path d='M6.5 8l3.5 3.6L13.5 8' stroke='currentColor' stroke-width='1.6' fill='none'/></svg></button>
    <button class='tb' id='aexp' type='button' title='导出带批注的报告' aria-label='导出'>
      <svg viewBox='0 0 20 20'><path d='M10 3.4v9.2' stroke='currentColor' stroke-width='1.6' fill='none'/><path d='M6.2 9.2l3.8 3.8 3.8-3.8' stroke='currentColor' stroke-width='1.6' fill='none'/><path d='M4 15.4h12' stroke='currentColor' stroke-width='1.6' fill='none'/></svg></button>
  </div>

  <div class='fly sfly'>
    <button class='tb sh' type='button' data-shape='rect' title='方框（R）' aria-label='方框'>
      <svg viewBox='0 0 20 20'><rect x='2.5' y='4.6' width='15' height='10.8' rx='1.4' fill='none' stroke='currentColor' stroke-width='1.7'/></svg></button>
    <button class='tb sh' type='button' data-shape='ellipse' title='圆（E）' aria-label='圆'>
      <svg viewBox='0 0 20 20'><ellipse cx='10' cy='10' rx='7.2' ry='7.2' fill='none' stroke='currentColor' stroke-width='1.7'/></svg></button>
    <button class='tb sh' type='button' data-shape='arrow' title='箭头（A）' aria-label='箭头'>
      <svg viewBox='0 0 20 20'><path d='M3 16.5L16.2 5.2' stroke='currentColor' stroke-width='1.8' fill='none'/><path d='M16.6 4.2l-.9 4.6-4.6-.9z' fill='none' stroke='currentColor' stroke-width='1.4'/></svg></button>
    <button class='tb sh' type='button' data-shape='path' title='铅笔（D）' aria-label='铅笔'>
      <svg viewBox='0 0 20 20'><path d='M3.2 16.8l1.1-4.1 8.9-8.9 3 3-8.9 8.9z' fill='none' stroke='currentColor' stroke-width='1.6'/><path d='M12.4 5l2.6 2.6' stroke='currentColor' stroke-width='1.4' fill='none'/></svg></button>
    <span class='sep'></span>
    <label class='fg'>线宽<input class='num' type='number' id='alw' min='1' max='60' step='1' value='3'></label>
    <span class='sep'></span>
    <span class='fg'>线色</span><span class='sws' data-role='lc'></span>
    <button class='cw' type='button' data-role='lc' title='自定义线色'><span class='dr'></span></button>
  </div>

  <div class='fly efly'>
    <button class='tb' id='acur' type='button' title='删除本页所有批注' aria-label='删除本页批注'>
      <svg viewBox='0 0 20 20'><rect x='3' y='4' width='14' height='12' rx='1.6' fill='none' stroke='currentColor' stroke-width='1.5'/><path d='M3 7.6h14' stroke='currentColor' stroke-width='1.3' fill='none'/><path d='M6.6 11.2h6.8M6.6 13.6h4.2' stroke='currentColor' stroke-width='1.1' fill='none'/></svg>
      <span class='alllab'>删除本页所有批注</span></button>
    <button class='tb allclr' id='aall' type='button' title='删除全部页面的批注' aria-label='删除全部批注'>
      <svg viewBox='0 0 20 20'><path d='M3.4 12.9l6.4-6.4 4.2 4.2-6.4 6.4z' fill='none' stroke='currentColor' stroke-width='1.5'/><path d='M7.2 6.1l1.7-1.7 4.2 4.2-1.7 1.7' fill='none' stroke='currentColor' stroke-width='1.5'/><path d='M12.2 14.6h4.4M12.2 17h4.4' stroke='currentColor' stroke-width='1.2' fill='none'/><path d='M2.6 17h5.2' stroke='currentColor' stroke-width='1.2' fill='none'/></svg>
      <span class='alllab'>删除全部批注</span></button>
  </div>
  <div class='fly tfly'>
    <label class='fg'>字高<input class='num' type='number' id='afs' min='8' max='160' step='1' value='20'></label>
    <span class='sep'></span>
    <span class='fg'>字色</span><span class='sws' data-role='tc'></span>
    <button class='cw' type='button' data-role='tc' title='自定义字色'><span class='dr'></span></button>
    <span class='sep'></span>
    <span class='fg'>底色</span><span class='sws' data-role='bc'></span>
    <button class='cw' type='button' data-role='bc' title='自定义底色'><span class='dr'></span></button>
    <label class='fg'>透明<input class='rng' type='range' id='aba' min='0' max='1' step='0.05' value='0.5'><i id='abav'>50%</i></label>
  </div>

  <div class='wheel'>
    <canvas width='150' height='150'></canvas>
    <div class='wbot'><span class='prev-c'></span><input type='range' id='wv' min='0' max='100' value='100'><button class='wok' type='button'>确定</button></div>
  </div>

  <input class='txtin' type='text' placeholder='输入文字，Enter 确定'>
  <div class='cf'><div class='abox'>
    <p class='amsg'></p>
    <div class='arow'>
      <button type='button' data-act='clear'>删除</button>
      <button type='button' data-act='cancel'>取消</button>
    </div>
  </div></div>
  <div class='rnav' aria-label='对比结果导航'>
    <button class='tb' id='gprev' type='button' title='上一条对比（↑）' aria-label='上一条对比'>
      <svg viewBox='0 0 20 20'><path d='M5 12.5L10 7.5l5 5' stroke='currentColor' stroke-width='1.9' fill='none' stroke-linecap='round' stroke-linejoin='round'/></svg></button>
    <span class='rlab'>结果 <b id='gnum'>1 / 1</b></span>
    <button class='tb' id='gnext' type='button' title='下一条对比（↓）' aria-label='下一条对比'>
      <svg viewBox='0 0 20 20'><path d='M5 7.5L10 12.5l5-5' stroke='currentColor' stroke-width='1.9' fill='none' stroke-linecap='round' stroke-linejoin='round'/></svg></button>
  </div>
  <div class='cap'></div>
</div>

<div class='toast' role='status' aria-live='polite'></div>

<button class='fab' id='fabexp' type='button' title='导出带批注的报告'>导出报告</button>
<div class='annav' id='annav' role='group' aria-label='带批注图片导航'>
  <button type='button' id='annprev' title='上一张带批注图片' aria-label='上一张带批注图片'>
    <svg viewBox='0 0 20 20'><path d='M12.5 4.5L7 10l5.5 5.5' stroke='currentColor' stroke-width='2' fill='none' stroke-linecap='round' stroke-linejoin='round'/></svg></button>
  <button class='annum' id='annnum' type='button' title='回到当前带批注图片' aria-label='回到当前带批注图片'>
    <u class='annsum'><span id='anncur'>0</span><span class='anslash'> / </span><span id='anntot'>0</span></u>
  </button>
  <button type='button' id='annnext' title='下一张带批注图片' aria-label='下一张带批注图片'>
    <svg viewBox='0 0 20 20'><path d='M7.5 4.5L13 10l-5.5 5.5' stroke='currentColor' stroke-width='2' fill='none' stroke-linecap='round' stroke-linejoin='round'/></svg></button>
</div>

<script>
(function () {
  var lb = document.getElementById('lb'),
      stage = lb.querySelector('.stage'),
      big = stage.querySelector('img'),
      cvs = stage.querySelector('canvas.anno'),
      ctx = cvs.getContext('2d'),
      cap = lb.querySelector('.cap'),
      prev = lb.querySelector('.nav.prev'),
      next = lb.querySelector('.nav.next'),
      xbtn = lb.querySelector('.x'),
      bar = lb.querySelector('.bar'),
      sfly = lb.querySelector('.sfly'), efly = lb.querySelector('.efly'),
      tfly = lb.querySelector('.tfly'),
      wheel = lb.querySelector('.wheel'),
      wcvs = wheel.querySelector('canvas'),
      wctx = wcvs.getContext('2d'),
      txt = lb.querySelector('.txtin'),
      cf = lb.querySelector('.cf'),
      aexp = lb.querySelector('#aexp'), fab = document.querySelector('#fabexp'),
      toastEl = document.querySelector('.toast'),
      gnav = lb.querySelector('.rnav'), gnum = lb.querySelector('#gnum'),
      gprev = lb.querySelector('#gprev'), gnext = lb.querySelector('#gnext'),
      annav = document.querySelector('#annav'), annnum = document.querySelector('#annnum'),
      anncur = document.querySelector('#anncur'), anntot = document.querySelector('#anntot'),
      annprev = document.querySelector('#annprev'), annnext = document.querySelector('#annnext'),
      shapeIc = bar.querySelector('.gb.shapes .ic'),
      gbShapes = bar.querySelector('.gb.shapes'),
      gbText = bar.querySelector('.gb.textg'),
      list = [], idx = 0,
      fitW = 0, fitH = 0,        // 1 倍时图片的显示尺寸
      scale = 1, tx = 0, ty = 0, // 缩放倍数，以及相对居中的位移
      u = 0.5, v = 0.5,          // 视野中心落在图片上的归一化坐标
      groups = [], opened = null, gidx = 0,
      drag = null, moved = false,
      mode = null,               // pan / move / resize / draw
      d0 = null,                 // 当前拖拽的起始信息
      tool = null, shape = 'rect', sel = null, draft = null, cur = null, lastDrop = null, dblGuard = 0,
      pending = '',             // 正在输入的文字（由 Canvas 实时绘制，保证所见即所得）
      editing = null,           // 正在编辑的已落盘文字批注（null=新建文字）
      editSaved = null,         // 编辑前工具默认的字号/颜色，结束编辑后还原
      clipAnno = null,          // Ctrl+C 复制的批注（深拷贝，可跨页/跨图粘贴）
      pasteN = 0,               // 连续粘贴的偏移步数，避免叠在一处
      lw = 3, fs = 20, lc = '#e8352e', tc = '#e8352e', bc = '#ffffff', ba = 0.5,
      ANNOS = {}, wheelRole = null, wheelHue = 0, wheelSat = 0, wheelVal = 100,
      DRAFT_FAIL = false;
  var POINTER_BUSY = false;   // 触屏/手写笔手势进行中：屏蔽随后合成的兼容鼠标事件，避免画两遍

  var PENDING_ALL = false;    // 确认框是否用于“删除全部”
  var PENDING_CUR = false;    // 确认框是否用于“删除本页全部”
  var REF = 1000,              // 线宽/字高以“1000 px 宽的图”为基准，换尺寸等比缩放
      MIN = 1, MAX = 6,
      SHAPES = {
        rect: "<svg viewBox='0 0 20 20'><rect x='2.5' y='4.6' width='15' height='10.8' rx='1.4' fill='none' stroke='currentColor' stroke-width='1.7'/></svg>",
        ellipse: "<svg viewBox='0 0 20 20'><ellipse cx='10' cy='10' rx='7.2' ry='7.2' fill='none' stroke='currentColor' stroke-width='1.7'/></svg>",
        path: "<svg viewBox='0 0 20 20'><path d='M3.2 16.8l1.1-4.1 8.9-8.9 3 3-8.9 8.9z' fill='none' stroke='currentColor' stroke-width='1.6'/></svg>",
        arrow: "<svg viewBox='0 0 20 20'><path d='M3 16.5L16.2 5.2' stroke='currentColor' stroke-width='1.8' fill='none'/><path d='M16.6 4.2l-.9 4.6-4.6-.9z' fill='none' stroke='currentColor' stroke-width='1.4'/></svg>"
      },
      PRESET = {
        lc: ['#e8352e', '#ff8a00', '#ffd400', '#2f6cf6', '#1a8b4a'],
        tc: ['#e8352e', '#ff8a00', '#ffd400', '#2f6cf6', '#1a8b4a'],
        bc: ['#12141a', '#ffffff', '#ffe08a', '#ffc9c4', '#c8e8d4']
      };

  function sanitizeAnnos(src) {
    // 数据可能来自手工拼的 JSON 或旧版草稿：只保留“图片 id → 批注数组”，
    // 避免 countAnnos() 对非数组元素取 .length 得到 NaN，导出按钮被错误点亮。
    var out = {};
    if (!src || typeof src !== 'object') { return out; }
    Object.keys(src).forEach(function (k) {
      var arr = src[k];
      if (!Array.isArray(arr)) { return; }
      var keep = arr.filter(function (it) { return it && typeof it === 'object'; });
      if (keep.length) { out[k] = keep; }
    });
    return out;
  }

  var STORE_T = 0;                            // 内嵌批注的导出时间（旧版文件没有）
  try {
    var raw = document.getElementById('anno-store');
    if (raw) {
      var o = JSON.parse(raw.textContent || '{}');
      if (o && o.items) { ANNOS = sanitizeAnnos(o.items); }
      if (o && typeof o.t === 'number') { STORE_T = o.t; }
    }
  } catch (e) { ANNOS = {}; }

  /* ------------------------------------------------ 本机草稿（localStorage） */
  var LS_KEY = 'diffpdf.annos.v1:' + location.pathname,
      LS_SIG = (function () {
        // 签名必须能区分不同报告：只拼 img id（ia-f0-pg0 这类纯序号）的话，
        // 任何报告的签名都一样，重新生成同名报告后旧草稿会贴到新报告上。
        var ids = [];
        Array.prototype.forEach.call(document.querySelectorAll('img.zm'), function (i) { ids.push(i.id); });
        return [document.title || '', ids.length, ids[0] || '', ids[ids.length - 1] || ''].join('#');
      })(),
      DRAFT_JSON = JSON.stringify(ANNOS),
      DRAFT_TIMER = 0,
      RESTORED = 0;
  function draftJSON() {
    return JSON.stringify({ sig: LS_SIG, items: ANNOS });
  }
  function saveDraft() {
    var cur = draftJSON();
    if (cur === DRAFT_JSON) { return; }
    try {
      window.localStorage.setItem(LS_KEY, JSON.stringify({ v: 1, t: Date.now(), sig: LS_SIG, items: ANNOS }));
      DRAFT_JSON = cur;
    } catch (e) {
      if (!DRAFT_FAIL) {          // 容量满 / 无痕模式：提示一次，别让用户以为存上了
        DRAFT_FAIL = true;
        setTimeout(function () { flash('本地草稿保存失败（存储已满或隐私模式）'); }, 0);
      }
    }
  }
  function queueDraft() {
    if (DRAFT_TIMER) { clearTimeout(DRAFT_TIMER); }
    DRAFT_TIMER = setTimeout(function () { DRAFT_TIMER = 0; saveDraft(); }, 250);
  }
  // 关标签/切后台时立刻落盘，不再丢最后 250ms 的改动
  window.addEventListener('pagehide', function () {
    if (DRAFT_TIMER) { clearTimeout(DRAFT_TIMER); DRAFT_TIMER = 0; }
    saveDraft();
  });
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'hidden') {
      if (DRAFT_TIMER) { clearTimeout(DRAFT_TIMER); DRAFT_TIMER = 0; }
      saveDraft();
    }
  });
  DRAFT_JSON = draftJSON();
  var SAVED_JSON = JSON.stringify(ANNOS);   // 已导出/已恢复的批注快照（关页面前比较用）
  try {
    var d = JSON.parse(window.localStorage.getItem(LS_KEY) || 'null');
    // 内嵌批注（导出的 -annotated.html）优先于浏览器草稿：原来只要 sig 匹配就无条件
    // 用草稿覆盖，重开导出件时会被更旧的草稿（甚至空草稿）抹掉批注。
    // 但如果草稿确实比内嵌内容更新（例如改完导出件没导出就关页），仍然恢复它。
    if (d && d.sig === LS_SIG && d.items) {
      var stored = sanitizeAnnos(d.items);
      if (Object.keys(stored).length) {
        var draftNewer = (d.t || 0) > STORE_T && STORE_T > 0;
        if (!Object.keys(ANNOS).length || draftNewer) {
          ANNOS = stored;
          RESTORED = countAnnos();
        }
      }
    }
  } catch (e2) { /* 忽略损坏的草稿 */ }
  SAVED_JSON = JSON.stringify(ANNOS);       // 恢复草稿不算“未导出改动”

  /* ------------------------------------------------ 颜色工具 */
  function hsv2rgb(h, s, v) {
    var c = v * s, x = c * (1 - Math.abs(((h / 60) % 2) - 1)), m = v - c;
    var r = 0, g = 0, b = 0;
    if (h < 60) { r = c; g = x; } else if (h < 120) { r = x; g = c; }
    else if (h < 180) { g = c; b = x; } else if (h < 240) { g = x; b = c; }
    else if (h < 300) { r = x; b = c; } else { r = c; b = x; }
    function f(n) { return ('0' + Math.round((n + m) * 255).toString(16)).slice(-2); }
    return '#' + f(r) + f(g) + f(b);
  }
  function drawWheel() {
    var n = 150, img = wctx.createImageData(n, n), d = img.data;
    for (var y = 0; y < n; y++) {
      for (var x = 0; x < n; x++) {
        var dx = x - n / 2, dy = y - n / 2, r = Math.sqrt(dx * dx + dy * dy), i = (y * n + x) * 4;
        if (r > n / 2 - 1) { d[i + 3] = 0; continue; }
        var h = (Math.atan2(dy, dx) * 180 / Math.PI + 360) % 360, s = Math.min(1, r / (n / 2 - 1));
        var c = hsv2rgb(h, s, wheelVal / 100), rgb = [1, 3, 5].map(function (k) { return parseInt(c.substr(k, 2), 16); });
        d[i] = rgb[0]; d[i + 1] = rgb[1]; d[i + 2] = rgb[2]; d[i + 3] = 255;
      }
    }
    wctx.putImageData(img, 0, 0);
  }
  function openWheel(role, btn) {
    wheelRole = role;
    wheel.classList.add('on');
    drawWheel();
    // 在「自定义」按钮旁边弹出，而不是屏幕正中央
    var lbx = lb.getBoundingClientRect(), wr = wheel.getBoundingClientRect(), br = btn.getBoundingClientRect();
    var left = br.left - lbx.left + br.width / 2 - wr.width / 2;
    left = Math.max(12, Math.min(lbx.width - wr.width - 12, left));
    var top = br.bottom - lbx.top + 8;
    if (top + wr.height > lbx.height - 12) { top = br.top - lbx.top - wr.height - 8; }
    wheel.style.transform = 'none';
    wheel.style.left = Math.round(left) + 'px';
    wheel.style.top = Math.round(Math.max(12, top)) + 'px';
    var sv = wheel.querySelector('#wv'); if (sv) { sv.value = wheelVal; }
    wheel.querySelector('.prev-c').style.background = { lc: lc, tc: tc, bc: bc }[role];
  }
  function applyWheelColor() {
    var c = hsv2rgb(wheelHue, wheelSat, wheelVal / 100);
    if (wheelRole === 'lc') { lc = c; } else if (wheelRole === 'tc') { tc = c; } else { bc = c; }
    wheel.querySelector('.prev-c').style.background = c;
    syncSwatches();
    applyToSel(wheelRole, c);
  }

  /* ------------------------------------------------ 颜色块 */
  function buildSwatches() {
    Array.prototype.forEach.call(lb.querySelectorAll('.sws'), function (box) {
      var role = box.getAttribute('data-role');
      box.innerHTML = '';
      PRESET[role].forEach(function (c) {
        var b = document.createElement('button');
        b.type = 'button'; b.className = 'sw'; b.style.background = c;
        b.setAttribute('data-color', c);
        b.addEventListener('click', function (e) {
          e.stopPropagation();
          if (role === 'lc') { lc = c; } else if (role === 'tc') { tc = c; } else { bc = c; }
          syncSwatches();
          applyToSel(role, c);
        });
        box.appendChild(b);
      });
    });
    syncSwatches();
  }
  function applyToSel(role, c) {
    syncPending();
    if (!sel) { return; }
    if (role === 'lc') { sel.color = c; }
    else if (role === 'tc' && sel.t === 'text') { sel.color = c; }
    else if (role === 'bc' && sel.t === 'text') { sel.bg = c; }
    paint(); paintThumbs();
  }
  function syncSwatches() {
    Array.prototype.forEach.call(lb.querySelectorAll('.sws'), function (box) {
      var role = box.getAttribute('data-role'), cur = { lc: lc, tc: tc, bc: bc }[role].toLowerCase();
      Array.prototype.forEach.call(box.children, function (b) {
        b.classList.toggle('act', (b.getAttribute('data-color') || '').toLowerCase() === cur);
      });
      var hit = PRESET[role].some(function (c) { return c.toLowerCase() === cur; });
      Array.prototype.forEach.call(lb.querySelectorAll('.cw'), function (b) {
        if (b.getAttribute('data-role') !== role) { return; }
        b.classList.toggle('act', !hit);
        var dr = b.querySelector('.dr');
        if (dr) {
          dr.style.background = hit
            ? 'conic-gradient(#e8352e,#f0a020,#e8c93a,#3fa844,#2aa7c4,#2f6cf6,#8a4bd6,#e8352e)'
            : cur;
        }
      });
    });
  }

  /* ------------------------------------------------ 几何换算：以图片实际位置为准 */
  function imgBox() {
    var r = big.getBoundingClientRect(), s = stage.getBoundingClientRect();
    return { x: r.left - s.left, y: r.top - s.top, w: r.width || 1, h: r.height || 1 };
  }
  function toS(nx, ny) {
    var b = imgBox();
    return { x: b.x + nx * b.w, y: b.y + ny * b.h };
  }
  function toN(px, py) {
    var b = imgBox();
    return { x: (px - b.x) / b.w, y: (py - b.y) / b.h };
  }
  function clamp01(n) {
    return { x: Math.min(1, Math.max(0, n.x)), y: Math.min(1, Math.max(0, n.y)) };
  }
  // Shift 约束：方框 / 圆按屏幕像素取正（正方形、正圆），以按下点为锚点
  function snapSquare(it, n, b) {
    var sx = it.x0 * b.w, sy = it.y0 * b.h;
    var dx = n.x * b.w - sx, dy = n.y * b.h - sy;
    var s = Math.max(Math.abs(dx), Math.abs(dy));
    var limX = dx < 0 ? sx : b.w - sx;        // 别把方框拉出画面
    var limY = dy < 0 ? sy : b.h - sy;
    s = Math.max(0, Math.min(s, limX, limY));
    return { x: it.x0 + (dx < 0 ? -s : s) / b.w,
             y: it.y0 + (dy < 0 ? -s : s) / b.h };
  }
  // Shift 约束：铅笔从锚点出发，吸附到 0° / 45° / 90° … 的直线（屏幕像素角度）
  function snapRay(ax, ay, n, b) {
    var sx = ax * b.w, sy = ay * b.h;
    var dx = n.x * b.w - sx, dy = n.y * b.h - sy;
    var step = Math.PI / 4;
    var a = Math.round(Math.atan2(dy, dx) / step) * step;
    var ux = Math.cos(a), uy = Math.sin(a);
    var L = Math.max(0, dx * ux + dy * uy);   // 投影长度：斜向拖动不会突然变长
    var lim = Infinity;
    if (ux > 1e-9) { lim = Math.min(lim, (b.w - sx) / ux); }
    else if (ux < -1e-9) { lim = Math.min(lim, -sx / ux); }
    if (uy > 1e-9) { lim = Math.min(lim, (b.h - sy) / uy); }
    else if (uy < -1e-9) { lim = Math.min(lim, -sy / uy); }
    L = Math.min(L, Math.max(0, lim));
    return { x: (sx + L * ux) / b.w, y: (sy + L * uy) / b.h };
  }
  function fitCanvas() {
    var W = stage.clientWidth, H = stage.clientHeight, dpr = window.devicePixelRatio || 1;
    if (cvs.width !== Math.round(W * dpr) || cvs.height !== Math.round(H * dpr)) {
      cvs.width = Math.round(W * dpr);
      cvs.height = Math.round(H * dpr);
      cvs.style.width = W + 'px';
      cvs.style.height = H + 'px';
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { W: W, H: H };
  }
  function roundRect(g, x, y, w, h, r) {
    g.beginPath();
    g.moveTo(x + r, y);
    g.lineTo(x + w - r, y); g.quadraticCurveTo(x + w, y, x + w, y + r);
    g.lineTo(x + w, y + h - r); g.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    g.lineTo(x + r, y + h); g.quadraticCurveTo(x, y + h, x, y + h - r);
    g.lineTo(x, y + r); g.quadraticCurveTo(x, y, x + r, y);
    g.closePath();
  }

  /* ------------------------------------------------ 绘制一条批注 */
  function textPad(it, W) {
    var f = Math.max(5, it.fs * W / REF);
    return { f: f, pad: Math.max(3, f * 0.24), tw: 0 };
  }
  var INK_CACHE = {};
  function inkOf(it, W) {
    var f = Math.max(5, it.fs * W / REF), txt = it.text || '';
    var key = txt + '|' + Math.round(f * 10) + '|' + Math.round(it.fs * W / REF * 10);
    if (INK_CACHE[key]) { return INK_CACHE[key]; }
    // 缓存以“文字+字号”为键，没有上限会随输入无限增长；超过 200 条就整体清掉
    if (Object.keys(INK_CACHE).length > 200) { INK_CACHE = {}; }
    var cw = Math.min(3000, Math.ceil(Math.max(1, measure(txt, f))) + 30), ch = Math.ceil(f * 2.6) + 20;
    var oc = document.createElement('canvas'); oc.width = cw; oc.height = ch;
    var o = oc.getContext('2d');
    o.font = '600 ' + f.toFixed(1) + 'px -apple-system,"PingFang SC","Microsoft YaHei",Segoe UI,sans-serif';
    o.textBaseline = 'top'; o.fillStyle = '#000'; o.fillText(txt, 12, 1);
    var data = o.getImageData(0, 0, cw, ch).data;
    var y0 = -1, y1 = -1, x0 = -1, x1 = -1;
    for (var y = 0; y < ch; y++) {
      for (var x = 0; x < cw; x++) {
        if (data[(y * cw + x) * 4 + 3] > 8) {
          if (y0 < 0) { y0 = y; }
          y1 = y;
          if (x0 < 0 || x < x0) { x0 = x; }
          if (x > x1) { x1 = x; }
        }
      }
    }
    var r;
    if (y0 < 0) { r = { top: 1, bot: 1 + f, left: 12, right: 12, w: 0, h: f }; }
    else { r = { top: y0 - 1, bot: y1 + 1 - 1, left: x0 - 12, right: x1 + 1 - 12, w: x1 - x0 + 1, h: y1 - y0 + 1 }; }
    INK_CACHE[key] = r;
    return r;
  }
  function textMetrics(g, it, W) {
    var m = textPad(it, W);
    g.font = '600 ' + m.f.toFixed(1) + 'px -apple-system,"PingFang SC","Microsoft YaHei",Segoe UI,sans-serif';
    m.tw = g.measureText(it.text || '').width;
    return m;
  }
  function bbPx(g, it, W, H) {          // 批注包围盒（像素）
    if (it.t === 'path') {
      var pts = it.pts || [], x0 = 1, x1 = 0, y0 = 1, y1 = 0;
      pts.forEach(function (p) { x0 = Math.min(x0, p[0]); x1 = Math.max(x1, p[0]); y0 = Math.min(y0, p[1]); y1 = Math.max(y1, p[1]); });
      return { x: x0 * W, y: y0 * H, w: Math.max((x1 - x0) * W, 1), h: Math.max((y1 - y0) * H, 1) };
    }
    if (it.t === 'text') {
      var m = textMetrics(g, it, W), ink = inkOf(it, W);
      var pd = Math.max(2, m.f * 0.22);
      return { x: it.x0 * W + ink.left - pd, y: it.y0 * H + ink.top - pd,
               w: ink.w + pd * 2, h: Math.max(4, ink.h) + pd * 2 };
    }
    return { x: Math.min(it.x0, it.x1) * W, y: Math.min(it.y0, it.y1) * H,
             w: Math.max(Math.abs(it.x1 - it.x0) * W, 1), h: Math.max(Math.abs(it.y1 - it.y0) * H, 1) };
  }
  function drawItem(g, it, W, H) {
    var k = W / REF;
    var ax = it.x0 * W, ay = it.y0 * H, bx = it.x1 * W, by = it.y1 * H;
    g.lineCap = 'round'; g.lineJoin = 'round';
    g.strokeStyle = it.color; g.lineWidth = Math.max(1, (it.lw || 7) * k);
    if (it.t === 'rect') {
      g.strokeRect(Math.min(ax, bx), Math.min(ay, by), Math.abs(bx - ax), Math.abs(by - ay));
    } else if (it.t === 'ellipse') {
      g.beginPath();
      g.ellipse((ax + bx) / 2, (ay + by) / 2, Math.max(Math.abs(bx - ax) / 2, 0.5),
                Math.max(Math.abs(by - ay) / 2, 0.5), 0, 0, Math.PI * 2);
      g.stroke();
    } else if (it.t === 'path') {
      g.beginPath();
      (it.pts || []).forEach(function (p, i) {
        var x = p[0] * W, y = p[1] * H;
        if (i) { g.lineTo(x, y); } else { g.moveTo(x, y); }
      });
      g.stroke();
    } else if (it.t === 'arrow') {
      var dx = bx - ax, dy = by - ay, len = Math.sqrt(dx * dx + dy * dy) || 1;
      var head = Math.max(7, (it.lw || 7) * k * 3.4);
      var r = Math.max(0, 1 - head / len);
      g.beginPath(); g.moveTo(ax, ay); g.lineTo(ax + dx * r, ay + dy * r); g.stroke();
      var ang = Math.atan2(dy, dx);
      g.beginPath(); g.moveTo(bx, by);
      g.lineTo(bx - head * Math.cos(ang - Math.PI / 7), by - head * Math.sin(ang - Math.PI / 7));
      g.lineTo(bx - head * Math.cos(ang + Math.PI / 7), by - head * Math.sin(ang + Math.PI / 7));
      g.closePath(); g.fillStyle = it.color; g.fill();
    } else if (it.t === 'text') {
      var m = textMetrics(g, it, W), alpha = it.bgA === undefined ? 1 : it.bgA;
      g.textBaseline = 'top';
      var ink = inkOf(it, W), pd = Math.max(2, m.f * 0.22);
      if (it.bg && alpha > 0.01) {
        g.save(); g.globalAlpha = Math.max(0, Math.min(1, alpha)); g.fillStyle = it.bg;
        roundRect(g, ax + ink.left - pd, ay + ink.top - pd, ink.w + pd * 2, Math.max(4, ink.h) + pd * 2,
                  Math.max(3, m.f * 0.16));
        g.fill(); g.restore();
      }
      g.fillStyle = it.color;
      g.fillText(it.text || '', ax, ay);
    }
  }
  /* ------------------------------------------------ 灯箱画布 */
  function paintAnno() {
    var dim = fitCanvas();
    ctx.clearRect(0, 0, dim.W, dim.H);
    if (!cur || !big.src) { return; }
    var b = imgBox();
    ctx.save(); ctx.translate(b.x, b.y);
    var items = ANNOS[cur.id] || [];
    items.forEach(function (it) {
      if (it !== editing) { drawItem(ctx, it, b.w, b.h); }   // 编辑中的那条由输入层实时画
    });
    if (draft) { drawItem(ctx, draft, b.w, b.h); }
    if (txt && txt.style.display === 'block') {
      var nx0 = parseFloat(txt.dataset.nx), ny0 = parseFloat(txt.dataset.ny);

      var ph = !pending;
      // 编辑已有文字且清空时，不画灰色占位，只留虚线输入框
      if (!editing || pending) {
        drawItem(ctx, { t: 'text', x0: nx0, y0: ny0, x1: nx0, y1: ny0,
                        text: pending || (editing ? '' : txt.getAttribute('placeholder')), fs: fs,
                        color: ph ? 'rgba(120,126,140,.9)' : tc,
                        bg: ph ? '' : bc, bgA: ba }, b.w, b.h);
      }
    }
    ctx.restore();
    if (sel) { drawSel(sel, b); }
  }
  function drawSel(it, b) {
    var g = ctx, bb = bbPx(g, it, b.w, b.h);
    g.save();
    g.strokeStyle = 'rgba(47,108,246,.95)'; g.lineWidth = 1.5; g.setLineDash([5, 4]);
    g.strokeRect(b.x + bb.x - 3, b.y + bb.y - 3, bb.w + 6, bb.h + 6);
    g.setLineDash([]);
    g.fillStyle = '#2f6cf6'; g.strokeStyle = '#fff'; g.lineWidth = 1;
    handlesOf(it, b).forEach(function (h) {
      g.beginPath(); g.rect(h.x - 4, h.y - 4, 8, 8); g.fill();
      g.strokeRect(h.x - 4, h.y - 4, 8, 8);
    });
    g.restore();
  }
  function handlesOf(it, b) {
    if (it.t === 'arrow') {
      return [{ id: 'a', x: b.x + it.x0 * b.w, y: b.y + it.y0 * b.h },
              { id: 'b', x: b.x + it.x1 * b.w, y: b.y + it.y1 * b.h }];
    }
    if (it.t === 'text') { return []; }
    var bb = bbPx(ctx, it, b.w, b.h);
    // 铅笔画的直线在某个方向跨度为 0，四角手柄会挤在一起、拖哪个都像另一个，
    // 所以这种“扁/细”的路径改成两端手柄：拖一端只动那一端，稳定不抖。
    if (it.t === 'path') {
      var pts = it.pts || [];
      // 两点路径就是一条直线（Shift 吸附画的线，或快速两笔）。这种线必须始终给两端手柄，
      // 否则拉成斜线后包围盒长宽都超过 14，会退回四角手柄改走包围盒缩放，第二次拖动就抖。
      if (pts.length === 2 || (pts.length > 1 && (bb.w < 14 || bb.h < 14))) {
        return [{ id: 'a', x: b.x + pts[0][0] * b.w, y: b.y + pts[0][1] * b.h },
                { id: 'b', x: b.x + pts[pts.length - 1][0] * b.w,
                  y: b.y + pts[pts.length - 1][1] * b.h }];
      }
    }
    return [
      { id: 'nw', x: b.x + bb.x, y: b.y + bb.y },
      { id: 'ne', x: b.x + bb.x + bb.w, y: b.y + bb.y },
      { id: 'se', x: b.x + bb.x + bb.w, y: b.y + bb.y + bb.h },
      { id: 'sw', x: b.x + bb.x, y: b.y + bb.y + bb.h }
    ];
  }
  function handleAt(n, b) {
    if (!sel) { return null; }
    var px = n.x * b.w, py = n.y * b.h, best = null, bestD = 11;
    handlesOf(sel, b).forEach(function (h) {
      var d = Math.max(Math.abs(h.x - (b.x + px)), Math.abs(h.y - (b.y + py)));
      if (d < bestD) { bestD = d; best = h.id; }
    });
    return best;
  }

  /* ------------------------------------------------ 选中与编辑 */
  function distToSeg(px, py, x1, y1, x2, y2) {
    var dx = x2 - x1, dy = y2 - y1, t = ((px - x1) * dx + (py - y1) * dy) / ((dx * dx + dy * dy) || 1);
    t = Math.max(0, Math.min(1, t));
    var qx = x1 + t * dx, qy = y1 + t * dy;
    return Math.sqrt((px - qx) * (px - qx) + (py - qy) * (py - qy));
  }
  function insideEllipse(px, py, bb) {
    var cx = bb.x + bb.w / 2, cy = bb.y + bb.h / 2;
    var rx = Math.max(bb.w / 2, 1), ry = Math.max(bb.h / 2, 1);
    return Math.pow((px - cx) / rx, 2) + Math.pow((py - cy) / ry, 2) <= 1;
  }
  function hitOne(it, n, b) {
    var px = n.x * b.w, py = n.y * b.h, tol = 8, bb = bbPx(ctx, it, b.w, b.h);
    if (it.t === 'arrow') { return distToSeg(px, py, it.x0 * b.w, it.y0 * b.h, it.x1 * b.w, it.y1 * b.h) < tol + 2; }
    if (it.t === 'path') {
      var pts = it.pts || [], best = 1e9;
      for (var i = 1; i < pts.length; i++) {
        best = Math.min(best, distToSeg(px, py, pts[i - 1][0] * b.w, pts[i - 1][1] * b.h, pts[i][0] * b.w, pts[i][1] * b.h));
      }
      return best < tol;
    }
    if (it.t === 'ellipse') { return insideEllipse(px, py, bb); }
    if (it.t === 'rect' || it.t === 'text') {
      var nb = { x: bb.x - 4, y: bb.y - 4, w: bb.w + 8, h: bb.h + 8 };
      return px >= nb.x && px <= nb.x + nb.w && py >= nb.y && py <= nb.y + nb.h;
    }
    return false;
  }
  function topHit(n) {
    var b = imgBox(), items = (cur && ANNOS[cur.id]) || [];
    for (var i = items.length - 1; i >= 0; i--) { if (hitOne(items[i], n, b)) { return items[i]; } }
    return null;
  }
  function shiftItem(it, dx, dy) {
    it.x0 += dx; it.y0 += dy; it.x1 += dx; it.y1 += dy;
    if (it.pts) { it.pts.forEach(function (p) { p[0] += dx; p[1] += dy; }); }
  }
  function boundItem(it) {                 // 不让批注被拖出画面
    var b = imgBox(), bb = bbPx(ctx, it, b.w, b.h);
    var mx = 0, my = 0;
    if (bb.x < 0) { mx = -bb.x / b.w; } else if (bb.x + bb.w > b.w) { mx = (b.w - bb.x - bb.w) / b.w; }
    if (bb.y < 0) { my = -bb.y / b.h; } else if (bb.y + bb.h > b.h) { my = (b.h - bb.y - bb.h) / b.h; }
    if (mx || my) { shiftItem(it, mx, my); }
  }
  function applyHandle(it, id, n, snap, bb0) {
    var b = imgBox(), bb = bbPx(ctx, it, b.w, b.h);
    var nx = n.x * b.w, ny = n.y * b.h;
    if (it.t === 'arrow') {
      if (id === 'a') { it.x0 = n.x; it.y0 = n.y; } else { it.x1 = n.x; it.y1 = n.y; }
      return;
    }
    // 对角取“按下瞬间”的原始包围盒（bb0），整个拖动过程中都不变。
    // 用当前包围盒重算的话，鼠标翻过对角后对角会跟着跑到鼠标这边，原点就漂了。
    var ab = bb0 || bb;
    var fx = (id === 'nw' || id === 'sw') ? ab.x + ab.w : ab.x;
    var fy = (id === 'nw' || id === 'ne') ? ab.y + ab.h : ab.y;
    var x = Math.min(fx, nx), y = Math.min(fy, ny), w = Math.abs(nx - fx), h = Math.abs(ny - fy);
    if (w < 8) { w = 8; x = (nx >= fx) ? fx : fx - 8; }
    if (h < 8) { h = 8; y = (ny >= fy) ? fy : fy - 8; }
    if (x + w > b.w) { x = b.w - w; }
    if (y + h > b.h) { y = b.h - h; }
    if (x < 0) { x = 0; }
    if (y < 0) { y = 0; }
    if (it.t === 'path') {
      var pts0 = (snap.pts || it.pts).map(function (p) { return [p[0], p[1]]; });
      if (id === 'a' || id === 'b') {
        var idx = (id === 'a') ? 0 : pts0.length - 1;
        pts0[idx] = [n.x, n.y];                 // 两端手柄：只挪被拖的那一端
      } else {
        // 缩放基准必须用按下瞬间的包围盒 ab：用当前包围盒 bb 会让映射原点每帧漂移
        var sx = w / Math.max(ab.w, 1), sy = h / Math.max(ab.h, 1);
        pts0 = pts0.map(function (p) {
          return [((p[0] * b.w - ab.x) * sx + x) / b.w,
                  ((p[1] * b.h - ab.y) * sy + y) / b.h];
        });
      }
      it.pts = pts0;
      it.x0 = pts0[0][0]; it.y0 = pts0[0][1];
      it.x1 = pts0[pts0.length - 1][0]; it.y1 = pts0[pts0.length - 1][1];
      return;
    }
    it.x0 = x / b.w; it.y0 = y / b.h;
    it.x1 = (x + w) / b.w; it.y1 = (y + h) / b.h;
  }
  function delSel() {
    if (!sel || !cur) { return false; }
    var arr = pageAnnos(), i = arr.indexOf(sel);
    if (i >= 0) { arr.splice(i, 1); }
    if (!arr.length) { delete ANNOS[cur.id]; }
    sel = null;
    paint(); paintThumbs();
    return true;
  }
  function cloneAnno(it) { return JSON.parse(JSON.stringify(it)); }
  function copySel() {
    if (!cur || !sel) { flash('请先选中要复制的批注'); return false; }
    clipAnno = cloneAnno(sel);
    pasteN = 0;
    flash('已复制批注');
    return true;
  }
  function pasteSel() {
    if (!cur) { return false; }
    if (!clipAnno) { flash('先选中一条批注，按 Ctrl+C 复制'); return false; }
    var it = cloneAnno(clipAnno);
    var b = imgBox();
    pasteN += 1;
    shiftItem(it, 12 * pasteN / b.w, 12 * pasteN / b.h);   // 每次粘贴错开一点，能看见
    boundItem(it);
    pushAnno(it);
    sel = it;
    paint(); paintThumbs();
    flash('已粘贴批注');
    return true;
  }
  function clearPage() {
    if (!pageAnnos().length) { return; }
    delete ANNOS[cur.id]; sel = null;
    paint(); paintThumbs();
    flash('已删除本页全部批注');
  }
  function clearAll() {
    if (!countAnnos()) { return; }
    ANNOS = {}; sel = null; draft = null; PENDING_ALL = false; PENDING_CUR = false;
    paint(); paintThumbs();
    flash('已删除全部批注');
  }
  // 当前页的批注数组（没有则为空数组，调用方不必再判空）
  function pageAnnos() { return cur ? (ANNOS[cur.id] || []) : []; }
  // 往当前页追加一条批注
  function pushAnno(it) { (ANNOS[cur.id] = ANNOS[cur.id] || []).push(it); }
  // 删除确认框：all = true 删全部页面，false 只删当前页
  function askDelete(all) {
    var n = all ? countAnnos() : pageAnnos().length;
    if (!n) { flash(all ? '还没有批注' : '本页没有批注'); return; }
    efly.classList.remove('on');
    PENDING_ALL = all; PENDING_CUR = !all;
    cf.querySelector('.amsg').innerHTML =
      '确定删除' + (all ? '全部页面共 ' : '本页 ') + '<span>' + n + '</span> 条批注吗？';
    cf.classList.add('on');
  }
  function countAnnos() {
    var n = 0;
    Object.keys(ANNOS || {}).forEach(function (k) {
      var v = ANNOS[k];
      if (Array.isArray(v)) { n += v.length; }
    });
    return n;
  }
  // 统一“置灰 / 恢复”一个按钮（class 与 disabled 总是同步）
  function setOff(el, off) { if (el) { el.classList.toggle('off', off); el.disabled = off; } }
  function updateExportBtns() {
    var n = countAnnos(), cnn = pageAnnos().length;
    var aclear = lb.querySelector('#aclear');
    setOff(aclear, !sel);               // 只删选中的那一条：没选中就置灰
    if (aclear) {
      aclear.title = sel ? ('删除选中的' + (sel.t === 'text' ? '文字框' : '线条') + '（Delete）')
                         : '先选中一条批注';
    }
    var acur = lb.querySelector('#acur');
    setOff(acur, cnn === 0);
    if (acur) {
      acur.querySelector('.alllab').textContent =
        cnn ? '删除本页所有批注（' + cnn + '）' : '删除本页所有批注';
    }
    var aclearc = lb.querySelector('#aclearc'), aall = lb.querySelector('#aall');
    setOff(aclearc, n === 0);
    setOff(aall, n === 0);
    if (aall) { aall.querySelector('.alllab').textContent = n ? '删除全部批注（' + n + '）' : '删除全部批注'; }
    setOff(aexp, n === 0);
    if (aexp) {
      aexp.title = n ? '导出带批注的报告（' + n + ' 条批注）' : '还没有批注，无需导出';
    }
    if (fab) {
      fab.classList.toggle('on', n > 0);
      fab.textContent = n > 0 ? '导出报告（' + n + ' 条批注）' : '导出报告';
    }
    refreshAnnoNav();
  }

  /* ------------------------------------------------ 报告缩略图上的批注 */
  function paintThumbs() {
    queueDraft();
    updateExportBtns();
    Array.prototype.forEach.call(document.querySelectorAll('img.zm'), function (img) {
      var fig = img.closest ? img.closest('figure') : null;
      if (!fig) { return; }
      var c = fig.querySelector('.thanno');
      if (!c) { return; }
      var host = c.parentNode, ir = img.getBoundingClientRect(), hr = host.getBoundingClientRect();
      var W = ir.width, H = ir.height;
      if (!W || !H) { return; }
      var dpr = window.devicePixelRatio || 1;
      var needW = Math.round(W * dpr), needH = Math.round(H * dpr);
      // 尺寸没变就别重设 canvas：重设会清空并重新分配，几十张缩略图时很贵
      if (c.width !== needW || c.height !== needH) {
        c.width = needW; c.height = needH;
      }
      c.style.width = W + 'px'; c.style.height = H + 'px';
      c.style.left = (ir.left - hr.left) + 'px'; c.style.top = (ir.top - hr.top) + 'px';
      var g = c.getContext('2d');
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, W, H);
      var items = ANNOS[img.id] || [];
      items.forEach(function (it) { drawItem(g, it, W, H); });
      fig.classList.toggle('hasann', items.length > 0);
      var badge = fig.querySelector('.badge');
      if (badge) { badge.textContent = items.length ? String(items.length) : ''; }
    });
  }
  /* ------------------------------------------------ 主视图：带批注图片导航 */
  function annotatedImages() {
    var out = [];
    Array.prototype.forEach.call(document.querySelectorAll('img.zm'), function (img) {
      if ((ANNOS[img.id] || []).length) { out.push(img); }
    });
    return out;
  }
  var annList = [], annIdx = -1, annCurId = '';
  function annFigure(img) {
    return (img && img.closest ? img.closest('figure') : null) || img;
  }
  function annMark(fig) {
    Array.prototype.forEach.call(document.querySelectorAll('.shot.anncur'), function (f) {
      if (f !== fig) { f.classList.remove('anncur'); }
    });
    if (fig) { fig.classList.add('anncur'); }
  }
  function annFindId(arr, id) {
    for (var i = 0; i < arr.length; i++) { if (arr[i].id === id) { return i; } }
    return -1;
  }
  function annLabel() {
    if (!annnum) { return; }
    if (!annList.length) {
      anncur.textContent = '0'; anntot.textContent = '0';
      annnum.title = '还没有带批注的图片';
      return;
    }
    var cur = annIdx >= 0 ? annIdx + 1 : 1;
    anncur.textContent = String(cur);
    anntot.textContent = String(annList.length);
    annnum.title = '当前是第 ' + cur + ' / ' + annList.length + ' 张带批注图片，点击回到当前页';
  }
  function refreshAnnoNav() {
    annList = annotatedImages();
    if (!annav) { return; }
    if (!annList.length) {
      annav.classList.remove('on'); annIdx = -1; annCurId = '';
      annprev.disabled = annnext.disabled = true;
      annMark(null); annLabel(); return;
    }
    annav.classList.add('on');
    var keep = annFindId(annList, annCurId);
    if (keep >= 0) { annIdx = keep; }
    else if (annIdx < 0 || annIdx >= annList.length) {
      var c = annCentered(annList);
      annIdx = c >= 0 ? c : 0;
    }
    annCurId = annList[annIdx].id;
    annprev.disabled = annnext.disabled = annList.length < 2;
    annLabel();
    annMark(annFigure(annList[annIdx]));
  }
  // 取“视野里最靠上的那张带批注图片”作为当前位置：在页顶时就是第一张，
  // 滚到页底时第一张已经只剩一条边，会自动落到下一张。
  function annCentered(arr) {
    var vh = window.innerHeight || 800, line = vh * 0.15;
    for (var i = 0; i < arr.length; i++) {
      var r = arr[i].getBoundingClientRect();
      if (r.bottom > line && r.top < vh * 0.8) { return i; }
    }
    return -1;
  }
  // 平滑卷动：把目标图框放到屏幕中部；受文档首尾限制时滚到能到的位置。
  function annScrollTo(fig) {
    var r = fig.getBoundingClientRect();
    var maxY = Math.max(0, (document.documentElement.scrollHeight - window.innerHeight));
    var targetY = window.scrollY + r.top - (window.innerHeight - r.height) / 2;
    targetY = Math.max(0, Math.min(maxY, targetY));
    var startY = window.scrollY, t0 = 0, dur = 460;
    function frame(t) {
      if (!t0) { t0 = t; }
      var p = Math.min(1, (t - t0) / dur);
      var e = 1 - Math.pow(1 - p, 3);
      window.scrollTo(0, startY + (targetY - startY) * e);
      if (p < 1) { requestAnimationFrame(frame); }
    }
    requestAnimationFrame(frame);
  }
  function annSetCurrent(img, scroll) {
    var arr = annotatedImages();
    var i = arr.indexOf(img);
    if (i < 0) { return; }
    annList = arr; annIdx = i; annCurId = img.id;
    annLabel();
    annMark(annFigure(img));
    if (scroll) { annScrollTo(annFigure(img)); }
  }
  function annGo(d) {
    var arr = annotatedImages();
    if (!arr.length) { return; }
    annList = arr;
    var keep = annFindId(arr, annCurId);
    if (keep >= 0) { annIdx = keep; }
    else if (annIdx < 0 || annIdx >= arr.length) {
      var c = annCentered(arr);
      annIdx = c >= 0 ? c : 0;
    }
    var target = (annIdx + d + arr.length) % arr.length;
    annIdx = target; annCurId = arr[target].id;
    annLabel();
    annMark(annFigure(arr[target]));
    annScrollTo(annFigure(arr[target]));
  }
  function annGoCurrent() {
    if (!annList.length) { return; }
    if (annIdx < 0 || annIdx >= annList.length) {
      var c = annCentered(annList);
      annIdx = c >= 0 ? c : 0;
    }
    annCurId = annList[annIdx].id;
    annLabel();
    annMark(annFigure(annList[annIdx]));
    annScrollTo(annFigure(annList[annIdx]));
  }

  var thumbTimer = null;
  function scheduleThumbs() {
    if (thumbTimer) { clearTimeout(thumbTimer); }
    thumbTimer = setTimeout(function () { thumbTimer = null; paintThumbs(); }, 80);
  }

  /* ------------------------------------------------ 灯箱：尺寸与位移 */
  function captionNode(img) {
    var fig = img.closest ? img.closest('figure') : null;
    return fig ? fig.querySelector('figcaption') : null;
  }
  function allGroups() {
    if (groups.length) { return groups; }
    var map = {}, order = [];
    Array.prototype.forEach.call(document.querySelectorAll('img.zm'), function (el) {
      var key = el.getAttribute('data-gal') || '';
      if (!map[key]) { map[key] = []; order.push(key); }
      map[key].push(el);
    });
    groups = order.map(function (k) { return map[k]; });
    return groups;
  }
  function galleryOf(img) {
    var key = img.getAttribute('data-gal') || '';
    return Array.prototype.filter.call(document.querySelectorAll('img.zm'), function (el) {
      return (el.getAttribute('data-gal') || '') === key;
    });
  }
  function fitSize(img) {
    var nw = parseFloat(img.getAttribute('data-w')) || img.naturalWidth || 1000,
        nh = parseFloat(img.getAttribute('data-h')) || img.naturalHeight || 1414;
    var maxW = Math.max(window.innerWidth - 170, 240);
    var maxH = Math.max(window.innerHeight - 215, 240);   // 上方留给工具条
    var f = Math.min(maxW / nw, maxH / nh, 1);
    return { w: Math.round(nw * f), h: Math.round(nh * f) };
  }
  function clampPan() {
    var mx = Math.max(fitW * (scale - 1) / 2, 0), my = Math.max(fitH * (scale - 1) / 2, 0);
    tx = Math.min(mx, Math.max(-mx, tx));
    ty = Math.min(my, Math.max(-my, ty));
  }
  var CHROME_TIMER = 0;
  function scheduleChrome() {
    // 拖动/绘制过程中每帧都会 paint()，没必要每帧都扫全文档去更新按钮和“带批注图片”
    // 导航；合并成 120ms 一次，避免拖动时反复强制布局。
    if (CHROME_TIMER) { return; }
    CHROME_TIMER = setTimeout(function () { CHROME_TIMER = 0; updateExportBtns(); }, 120);
  }
  function paint() {
    queueDraft();
    big.style.width = (fitW * scale).toFixed(1) + 'px';
    big.style.height = (fitH * scale).toFixed(1) + 'px';
    big.style.transform = 'translate(' + tx.toFixed(1) + 'px,' + ty.toFixed(1) + 'px)';
    big.style.cursor = tool ? 'crosshair' : (scale > 1 ? (drag ? 'grabbing' : 'grab') : 'default');
    if (txt && txt.style.display === 'block') { layoutText(); }
    paintAnno();
    scheduleChrome();
  }
  function syncGnav() {
    var on = groups.length > 1;
    if (gnav) { gnav.classList.toggle('on', on); }
    if (on && gnum) { gnum.textContent = (gidx + 1) + ' / ' + groups.length; }
  }
  function show(keepView) {
    commitText();
    if (!list.length) { return; }
    // 换图/换页时清掉未完成的拖拽状态：否则“按住鼠标按 ←”或“拖到一半 Esc”，
    // 松手时会把批注提交到切换后的页面上。
    draft = null; mode = null; d0 = null; drag = null; moved = false;
    lastDrop = null; blankDbl = null;
    if (txt.style.display === 'block') { txt.style.display = 'none'; pending = ''; }
    var img = list[idx];
    cur = img;
    big.src = img.getAttribute('data-big') || img.src;
    var s = fitSize(img);
    fitW = s.w; fitH = s.h;
    if (keepView) {
      tx = -(u - 0.5) * fitW * scale;
      ty = -(v - 0.5) * fitH * scale;
    } else {
      scale = 1; tx = 0; ty = 0; u = 0.5; v = 0.5;
    }
    sel = null;
    clampPan(); paint();

    cap.textContent = '';
    var fc = captionNode(img);
    if (fc) {
      Array.prototype.forEach.call(fc.childNodes, function (n) { cap.appendChild(n.cloneNode(true)); });
    }
    if (list.length > 1) {
      var b = document.createElement('b');
      b.textContent = '　' + (idx + 1) + ' / ' + list.length;
      cap.appendChild(b);
    }
    syncGnav();
    prev.hidden = next.hidden = list.length < 2;
  }
  function rememberView() {
    var w = fitW * scale || 1, h = fitH * scale || 1;
    u = Math.min(1.2, Math.max(-0.2, 0.5 - tx / w));
    v = Math.min(1.2, Math.max(-0.2, 0.5 - ty / h));
  }
  function step(d) {
    if (list.length < 2) { return; }
    rememberView();
    commitText();
    idx = (idx + d + list.length) % list.length;
    show(true);
  }
  function zoomAt(factor, cx, cy) {
    var rect = stage.getBoundingClientRect();
    var x = cx - rect.left - rect.width / 2, y = cy - rect.top - rect.height / 2;
    var ns = Math.min(MAX, Math.max(MIN, scale * factor));
    if (Math.abs(ns - scale) < 0.0005) { return; }
    var k = ns / scale, qx = x - tx, qy = y - ty;
    scale = ns;
    tx = x - qx * k; ty = y - qy * k;
    if (scale <= MIN + 0.0001) { scale = MIN; tx = 0; ty = 0; }
    clampPan(); paint();
    if (txt.style.display === 'block') { syncPending(); }
  }
  function jumpGroup(d) {
    var gs = allGroups();
    if (gs.length < 2) { return; }
    commitText();
    gidx = (gidx + d + gs.length) % gs.length;
    list = gs[gidx];
    // 优先落在差异标注图上（io- 前缀）；单侧页没有差异图时退回第一张
    idx = 0;
    for (var i = 0; i < list.length; i++) {
      if ((list[i].id || '').indexOf('io-') === 0) { idx = i; break; }
    }
    show(false);
  }
  var lastFocus = null;
  function open(img) {
    allGroups();
    opened = img;
    var key = img.getAttribute('data-gal') || '';
    list = galleryOf(img);
    gidx = 0;
    groups.forEach(function (g, i) { if (g[0] && (g[0].getAttribute('data-gal') || '') === key) { gidx = i; } });
    idx = Math.max(list.indexOf(img), 0);
    hideFlies();
    setTool(null);
    lastFocus = document.activeElement;
    lb.classList.add('on');
    document.body.style.overflow = 'hidden';
    show(false);
    try { lb.focus({ preventScroll: true }); } catch (err) { lb.focus(); }
  }
  function closeNow() {
    var target = list.length ? list[idx] : null;
    var block = target && target.closest ? target.closest('.pg') : null;
    commitText();
    hideFlies();
    sel = null;
    draft = null; mode = null; d0 = null; drag = null; moved = false;
    lastDrop = null; blankDbl = null;
    cf.classList.remove('on');
    PENDING_ALL = false; PENDING_CUR = false;
    wheel.classList.remove('on');
    if (txt.style.display === 'block') { txt.style.display = 'none'; pending = ''; }
    lb.classList.remove('on');
    big.removeAttribute('src');
    big.style.transform = '';
    big.style.width = big.style.height = '';
    document.body.style.overflow = '';
    scale = 1; tx = 0; ty = 0;
    paintAnno();
    if (lastFocus && lastFocus.focus) {
      try { lastFocus.focus({ preventScroll: true }); } catch (err) {}
    }
    lastFocus = null;
    if (block && target !== opened) {
      block.scrollIntoView({ block: 'start', inline: 'nearest' });
    }
    opened = null;
  }
  function requestClose() {
    queueDraft();
    closeNow();
  }

  /* ------------------------------------------------ 保存 */
  function saveName() {
    return baseName().replace(/\.html?$/i, '') + '-annotated.html';
  }
  function baseName() {
    var p = (location.pathname || '').split('/').pop() || '';
    try { p = decodeURIComponent(p); } catch (e) { /* 非法转义就保持原样 */ }
    return p && /\.html?$/i.test(p) ? p : 'diffpdf_report.html';
  }
  function htmlWithAnnos() {
    var root = document.documentElement.cloneNode(true);
    var store = root.querySelector('#anno-store');
    // 记下导出时间：重开这份文件时，只有更晚的本机草稿才允许覆盖内嵌批注
    store.textContent = JSON.stringify({ v: 1, t: Date.now(), items: ANNOS }).replace(/<\//g, '<\\/');
    var l = root.querySelector('#lb');
    l.classList.remove('on');
    Array.prototype.forEach.call(l.querySelectorAll('.fly,.wheel,.cf'), function (el) { el.classList.remove('on'); });
    Array.prototype.forEach.call(root.querySelectorAll('.toast'), function (el) { el.classList.remove('on'); });
    // 正在输入的文字框只存在于运行时：不清掉的话，导出件重新打开时
    // paintAnno() 会按旧的 data-nx/ny 在图上画出幽灵占位文字。
    Array.prototype.forEach.call(root.querySelectorAll('.txtin'), function (el) {
      ['style', 'value', 'data-nx', 'data-ny'].forEach(function (a) { el.removeAttribute(a); });
    });
    var bim = l.querySelector('.stage img');
    bim.removeAttribute('src');
    bim.removeAttribute('style');
    bim.className = '';
    var ac = l.querySelector('canvas.anno');
    ['width', 'height'].forEach(function (a) { ac.removeAttribute(a); });
    var cp = l.querySelector('.cap');
    if (cp) { cp.textContent = ''; }
    Array.prototype.forEach.call(root.querySelectorAll('.thanno'), function (c) {
      ['width', 'height', 'style'].forEach(function (a) { c.removeAttribute(a); });
    });
    Array.prototype.forEach.call(root.querySelectorAll('.shot'), function (f) {
      f.classList.remove('anncur');
      var im = f.querySelector('img.zm'), b = f.querySelector('.badge');
      var cn = (im && ANNOS[im.id] ? ANNOS[im.id].length : 0);
      f.classList.toggle('hasann', cn > 0);
      if (b) { b.textContent = cn > 0 ? String(cn) : ''; }
    });
    root.querySelector('body').removeAttribute('style');
    return '<!DOCTYPE html>\n' + root.outerHTML;
  }
  function saveTo(name) {
    // 一律另存：只写新文件，不依赖 File System Access（showSaveFilePicker）
    var html = htmlWithAnnos();
    var blob = new Blob([html], { type: 'text/html;charset=utf-8' });
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 4000);
    SAVED_JSON = JSON.stringify(ANNOS);
    flash('已另存 ' + name);
    return Promise.resolve(true);
  }
  function flash(msg) {
    toastEl.textContent = msg;
    toastEl.classList.add('on');
    clearTimeout(flash.t);
    flash.t = setTimeout(function () { toastEl.classList.remove('on'); }, 1800);
  }

  /* ------------------------------------------------ 文字输入 */
  function layoutText() {
    if (txt.style.display !== 'block') { return; }
    var b = imgBox();
    var fpx = Math.max(5, fs * b.w / REF);   // 与 Canvas 的 textPad 同一公式，不再用 60px 封顶
    var content = pending || (editing ? '' : (txt.getAttribute('placeholder') || ''));
    var bw = 1, padL = 7, padR = 2, padT = 1.5, padB = 2.5, lh = fpx * 1.06;
    var fb = fontBox(fpx);
    var halfLead = (lh - (fb.asc + fb.desc)) / 2;
    var tw = Math.max(40, Math.ceil(measure(content, fpx)) + padL + padR + bw * 2 + 5);
    // 输入框宽度与左边起点按 Canvas 的真实墨迹算：字符步进宽度通常小于墨迹，
    // 只按 measure() 算会让文字从框右侧探出去。
    var ink = inkOf({ t: 'text', text: content, fs: fs }, b.w);
    tw = Math.max(tw, Math.ceil(ink.w) + padL + padR + bw * 2 + 5);
    var th = Math.max(12, Math.ceil(lh) + padT + padB + bw * 2);
    var nx = parseFloat(txt.dataset.nx), ny = parseFloat(txt.dataset.ny);
    var p = toS(nx, ny);
    txt.style.fontSize = fpx.toFixed(1) + 'px';
    txt.style.lineHeight = lh.toFixed(1) + 'px';
    txt.style.padding = padT + 'px ' + padR + 'px ' + padB + 'px ' + padL + 'px';
    txt.style.borderWidth = bw + 'px';
    txt.style.width = tw + 'px';
    txt.style.height = th + 'px';
    // 输入框严格贴着落笔点，不做屏幕内夹紧：靠近右边缘时框和提示文字允许一起超出屏幕，
    // 保证输入位置与鼠标点击的位置一致。
    var left = p.x + ink.left - bw - padL;
    var top = p.y - bw - padT - halfLead - fpx * 0.12;

    txt.style.left = left + 'px';
    txt.style.top = top + 'px';
  }
  function editStyleRestore() {
    if (!editSaved) { return; }
    fs = editSaved.fs; tc = editSaved.tc; bc = editSaved.bc; ba = editSaved.ba; lw = editSaved.lw;
    editSaved = null;
  }
  function openText(n, edit) {
    editing = edit || null;
    editSaved = null;
    if (editing) {
      editSaved = { fs: fs, tc: tc, bc: bc, ba: ba, lw: lw };
      if (editing.fs) { fs = editing.fs; }
      if (editing.color) { tc = editing.color; }
      bc = editing.bg || '';
      ba = (typeof editing.bgA === 'number') ? editing.bgA : 1;
      if (editing.lw) { lw = editing.lw; }
    }
    txt.value = editing ? (editing.text || '') : '';
    pending = txt.value;
    txt.dataset.nx = editing ? editing.x0 : n.x;
    txt.dataset.ny = editing ? editing.y0 : n.y;
    txt.style.display = 'block';
    layoutText();
    syncPending();
    txt.focus();
    if (editing) {   // 双击编辑时全选，打字直接替换，不用先删
      try { txt.select(); } catch (err) {}
    }
  }
  function syncPending() {
    if (txt.style.display !== 'block') { return; }
    txt.style.color = 'transparent';          // 真正显示的文字在 Canvas 上
    txt.style.caretColor = tc;
    txt.style.background = 'transparent';
    txt.style.borderColor = editing ? tc : lc;
    layoutText();
    paintAnno();
  }
  function fontBox(px) {
    var m = measure.ctx || (measure.ctx = document.createElement('canvas').getContext('2d'));
    m.font = '600 ' + px.toFixed(1) + 'px -apple-system,"PingFang SC","Microsoft YaHei",Segoe UI,sans-serif';
    var t = m.measureText('国');
    return { asc: t.fontBoundingBoxAscent || px * 0.82, desc: t.fontBoundingBoxDescent || px * 0.22 };
  }
  function measure(str, px) {
    var m = measure.ctx || (measure.ctx = document.createElement('canvas').getContext('2d'));
    m.font = '600 ' + px.toFixed(1) + 'px -apple-system,"PingFang SC","Microsoft YaHei",Segoe UI,sans-serif';
    return m.measureText(str).width;
  }
  function commitText() {
    if (txt.style.display !== 'block') { return; }
    var edit = editing, val = txt.value.trim();
    var nx = parseFloat(txt.dataset.nx), ny = parseFloat(txt.dataset.ny);
    pending = '';
    editing = null;
    txt.style.display = 'none';
    editStyleRestore();
    if (edit && cur) {
      if (val) {
        edit.text = val;
        sel = edit;
      } else {                              // 清空文字＝删掉这条批注
        var arr = ANNOS[cur.id] || [], at = arr.indexOf(edit);
        if (at >= 0) { arr.splice(at, 1); }
        if (!arr.length) { delete ANNOS[cur.id]; }
        sel = null;
      }
      paint(); paintThumbs();
      return;
    }
    if (val && cur && nx === nx && ny === ny) {
      var it = { t: 'text', x0: nx, y0: ny, x1: nx, y1: ny, text: val,
                 fs: fs, color: tc, bg: bc, bgA: ba, lw: lw };
      pushAnno(it);
      sel = it;
      paint(); paintThumbs();
    }
  }
  function rgba(hex, a) {
    var h = (hex || '#12141a').replace('#', '');
    if (h.length === 3) { h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2]; }
    return 'rgba(' + parseInt(h.substr(0, 2), 16) + ',' + parseInt(h.substr(2, 2), 16) + ','
         + parseInt(h.substr(4, 2), 16) + ',' + a + ')';
  }
  function cancelText() {
    txt.style.display = 'none';
    pending = '';
    editing = null;
    editStyleRestore();
    txt.blur();
    paintAnno();
  }
  txt.addEventListener('mousedown', function (e) { e.stopPropagation(); });
  txt.addEventListener('input', function () { pending = txt.value; layoutText(); paintAnno(); });
  txt.addEventListener('compositionupdate', function (e) { pending = e.data || txt.value; layoutText(); paintAnno(); });
  txt.addEventListener('compositionend', function () { pending = txt.value; layoutText(); paintAnno(); });
  txt.addEventListener('keydown', function (e) {
    e.stopPropagation();
    if (e.isComposing || e.keyCode === 229) { return; }
    if (e.key === 'Escape') { e.preventDefault(); cancelText(); setTool(null); hideFlies(); }
    else if (e.key === 'Enter') { e.preventDefault(); commitText(); }
  });
  txt.addEventListener('blur', function () { commitText(); });
  txt.addEventListener('dblclick', function (e) {
    e.stopPropagation();
    // 双击同一位置＝放弃这条文字：输入框取消，二级工具条也一起收起（这是明确手势，不是误触）
    if (!txt.value.trim()) { cancelText(); setTool(null); hideFlies(); paint(); }
  });

  /* ------------------------------------------------ 工具与工具条 */
  function setShape(name) {
    shape = name;
    shapeIc.innerHTML = SHAPES[name];
    markShapeBtn(tool);
  }
  function setTool(t) {
    tool = t;
    cvs.classList.toggle('draw', !!tool);
    if (t && SHAPES[t]) { setShape(t); }      // 方框 / 圆 / 箭头 / 铅笔都要换图标
    markShapeBtn(t);
    gbShapes.classList.toggle('act', t === 'rect' || t === 'ellipse' || t === 'arrow' || t === 'path');
    gbText.classList.toggle('act', t === 'text');
    if (t !== 'text') { cancelText(); }
    paint();
  }
  function hideFlies() {
    sfly.classList.remove('on'); tfly.classList.remove('on');
    if (efly) { efly.classList.remove('on'); }
    wheel.classList.remove('on');
    gbShapes.classList.remove('open');
    gbText.classList.remove('open');
  }
  function showFly(which) {
    var on = which.classList.contains('on');
    hideFlies();
    if (!on) { which.classList.add('on'); }
  }
  // 强制打开某条二级工具条（快捷键用：再按同一个键不会把它关掉）
  function openFly(which) {
    hideFlies();
    which.classList.add('on');
  }

  function markShapeBtn(t) {
    Array.prototype.forEach.call(sfly.querySelectorAll('.sh'), function (b) {
      b.classList.toggle('act', b.getAttribute('data-shape') === (t || ''));
    });
  }
  // 选中一条已有批注时：把它的样式回填到二级工具条，并把对应的那一条弹出来
  function pickToolbar(it) {
    if (!it) { return; }
    if (it.t === 'text') {
      if (it.fs) { fs = it.fs; }
      if (it.color) { tc = it.color; }
      if (it.bg) { bc = it.bg; }
      if (typeof it.bgA === 'number') { ba = it.bgA; }
      fsIn.value = fs;
      baIn.value = ba;
      baOut.textContent = Math.round(ba * 100) + '%';
      hideFlies();
      tfly.classList.add('on');
    } else {
      if (it.lw) { lw = it.lw; }
      if (it.color) { lc = it.color; }
      lwIn.value = lw;
      markShapeBtn(it.t);
      hideFlies();
      sfly.classList.add('on');
    }
    syncSwatches();
    syncPending();
  }
  gbShapes.addEventListener('click', function (e) {
    e.stopPropagation(); showFly(sfly);
  });
  gbText.addEventListener('click', function (e) {
    e.stopPropagation();
    showFly(tfly);
    setTool('text');
  });
  Array.prototype.forEach.call(sfly.querySelectorAll('.sh'), function (b) {
    b.addEventListener('click', function (e) {
      e.stopPropagation();
      setTool(b.getAttribute('data-shape'));
    });
  });
  aexp.addEventListener('click', function (e) {
    e.stopPropagation();
    if (!countAnnos()) { flash('还没有批注'); return; }
    saveTo(saveName());
  });
  fab.addEventListener('click', function () {
    if (!countAnnos()) { return; }
    saveTo(saveName());
  });
  lb.querySelector('#aclearc').addEventListener('click', function (e) {
    e.stopPropagation(); showFly(efly);
  });
  lb.querySelector('#aall').addEventListener('click', function (e) {
    e.stopPropagation(); askDelete(true);
  });
  lb.querySelector('#acur').addEventListener('click', function (e) {
    e.stopPropagation(); askDelete(false);
  });
  lb.querySelector('#aclear').addEventListener('click', function (e) {
    e.stopPropagation();
    if (!sel) { flash('先选中一条批注'); return; }
    var kind = sel.t === 'text' ? '文字框' : '线条';
    delSel();
    flash('已删除选中的' + kind);
  });

  var lwIn = lb.querySelector('#alw');
  lwIn.addEventListener('input', function () {
    var v = parseFloat(lwIn.value);
    if (v === v) { lw = Math.min(60, Math.max(1, Math.round(v))); syncPending();
      if (sel && sel.lw) { sel.lw = lw; paint(); } }
  });
  var fsIn = lb.querySelector('#afs');
  fsIn.addEventListener('input', function () {
    var v = parseFloat(fsIn.value);
    if (v === v) { fs = Math.min(160, Math.max(8, Math.round(v))); syncPending();
      if (sel && sel.t === 'text') { sel.fs = fs; paint(); } }
  });
  var baIn = lb.querySelector('#aba'), baOut = lb.querySelector('#abav');
  baIn.addEventListener('input', function () {
    ba = parseFloat(baIn.value);
    baOut.textContent = Math.round(ba * 100) + '%';
    syncPending();
    if (sel && sel.t === 'text') { sel.bgA = ba; paint(); }
  });

  Array.prototype.forEach.call(lb.querySelectorAll('.cw'), function (b) {
    b.addEventListener('click', function (e) {
      e.stopPropagation();
      openWheel(b.getAttribute('data-role'), b);
    });
  });
  wcvs.addEventListener('click', function (e) {
    var r = wcvs.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    var dx = x - 75, dy = y - 75, dist = Math.sqrt(dx * dx + dy * dy);
    if (dist > 74) { return; }
    wheelHue = (Math.atan2(dy, dx) * 180 / Math.PI + 360) % 360;
    wheelSat = Math.min(1, dist / 74);
    applyWheelColor();
  });
  lb.querySelector('#wv').addEventListener('input', function () {
    // 只改选中的颜色（图例），不重绘整个色轮
    wheelVal = parseFloat(this.value); applyWheelColor();
  });
  wheel.querySelector('.wok').addEventListener('click', function (e) {
    e.stopPropagation(); wheel.classList.remove('on');
  });

  /* ------------------------------------------------ 画布上的落笔 */
  function beginCanvas(e) {
    if (!cur || !tool) { return; }
    e.preventDefault(); e.stopPropagation();
    var n = toN(e.clientX, e.clientY);
    if (n.x < 0 || n.x > 1 || n.y < 0 || n.y > 1) { commitText(); return; }
    // 同一位置再次按下（双击）→ 退出当前绘制/文字工具
    var now = Date.now();
    if (lastDrop && now - lastDrop.t < 420 &&
        Math.abs(e.clientX - lastDrop.x) < 7 && Math.abs(e.clientY - lastDrop.y) < 7) {
      lastDrop = null;
      draft = null;
      dblGuard = now;          // 双击退出工具后，画布失去 pointer-events，这次 click 会落到遮罩层
      commitText();
      setTool(null);
      hideFlies();
      paint();
      e.preventDefault(); e.stopPropagation();
      return;
    }
    lastDrop = { t: now, x: e.clientX, y: e.clientY };
    // 已有选中框时，先响应手柄缩放/内部拖动，避免误生成下一条批注
    if (sel) {
      var bb0 = imgBox();
      var hd = sel.t === 'text' ? null : handleAt(n, bb0);
      if (hd) {
        var bbx = bbPx(ctx, sel, bb0.w, bb0.h);
        d0 = { handle: hd, n: n, snap: JSON.parse(JSON.stringify(sel)), bb: bbx };
        mode = 'resize';
        e.preventDefault(); e.stopPropagation();
        return;
      }
      if (topHit(n) === sel) {
        d0 = { n: n, snap: JSON.parse(JSON.stringify(sel)), moved: 0 };
        mode = 'move';
        e.preventDefault(); e.stopPropagation();
        return;
      }
    }
    if (tool === 'text') {
      commitText();                 // 已有文字先落盘，不丢失
      openText(n);
      return;
    }
    draft = { t: tool, x0: n.x, y0: n.y, x1: n.x, y1: n.y, pts: [[n.x, n.y]],
              color: lc, lw: lw, fs: fs, text: '', bg: bc, bgA: ba };
    mode = 'draw';
    moved = false;
    paintAnno();
  }
  cvs.addEventListener('mousedown', function (e) {
    if (POINTER_BUSY) { return; }
    beginCanvas(e);
  });
  // 触屏/手写笔走 pointer 事件：鼠标继续用 mousedown，避免同一手势触发两次
  cvs.addEventListener('pointerdown', function (e) {
    if (!e.pointerType || e.pointerType === 'mouse') { return; }
    POINTER_BUSY = true;
    try { cvs.setPointerCapture(e.pointerId); } catch (err) {}
    beginCanvas(e);
  });
  function cursorForHandle(h) {
    if (h === 'nw' || h === 'se') { return 'nwse-resize'; }
    if (h === 'ne' || h === 'sw') { return 'nesw-resize'; }
    return 'crosshair';
  }
  cvs.addEventListener('mousemove', function (e) {
    if (!cur || !tool) { return; }
    if (!sel) { cvs.style.cursor = 'crosshair'; return; }
    var n = toN(e.clientX, e.clientY), h = handleAt(n, imgBox());
    if (h) { cvs.style.cursor = cursorForHandle(h); return; }
    cvs.style.cursor = (topHit(n) === sel) ? 'move' : 'crosshair';
  });
  function moveGesture(e) {
    // 松手发生在窗口外时浏览器不会再发 mouseup：移动事件里发现按键已松开，
    // 就按“结束手势”处理，避免下一次点击莫名其妙补一条批注。
    // 触屏/手写笔不走这条判断（buttons 的语义在各浏览器上不一致），由 pointerup 收尾。
    if (!POINTER_BUSY && mode && e.buttons === 0) { endGesture(e); return; }
    if (mode === 'draw' && draft) {
      var b = imgBox();
      var n = clamp01(toN(e.clientX, e.clientY));
      if (e.shiftKey && (draft.t === 'rect' || draft.t === 'ellipse')) {
        n = snapSquare(draft, n, b);
      }
      draft.x1 = n.x; draft.y1 = n.y;
      if (draft.t === 'path') {
        if (e.shiftKey) {
          if (!draft.leg) {                 // 第一次按下 Shift：以当前落笔点为锚
            var last = draft.pts[draft.pts.length - 1] || [draft.x0, draft.y0];
            draft.leg = { ax: last[0], ay: last[1], keep: draft.pts.slice(0, -1) };
          }
          var e2 = snapRay(draft.leg.ax, draft.leg.ay, n, b);
          draft.pts = draft.leg.keep.concat([[draft.leg.ax, draft.leg.ay], [e2.x, e2.y]]);
          draft.x1 = e2.x; draft.y1 = e2.y;
        } else {
          draft.leg = null;                 // 松开 Shift：接着自由画
          draft.pts.push([n.x, n.y]);
        }
      }
      paintAnno();
      return;
    }
    if (mode === 'pan' && d0) {
      var dx = e.clientX - d0.x, dy = e.clientY - d0.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) { moved = true; }
      tx = d0.tx + dx; ty = d0.ty + dy;
      clampPan(); paint();
      return;
    }
    if ((mode === 'move' || mode === 'resize') && sel && d0) {
      var bb = imgBox();
      var nn = toN(e.clientX, e.clientY);
      var step = (Math.abs(nn.x - d0.n.x) + Math.abs(nn.y - d0.n.y)) * (bb.w + bb.h) / 2;
      if (mode === 'move') {
        shiftItem(sel, nn.x - d0.n.x, nn.y - d0.n.y);
        d0.n = nn; boundItem(sel);
      } else {
        applyHandle(sel, d0.handle, clamp01(nn), d0.snap, d0.bb);
      }
      d0.moved = (d0.moved || 0) + step;
      paint(); return;
    }
  }
  window.addEventListener('mousemove', function (e) {
    if (POINTER_BUSY) { return; }
    moveGesture(e);
  });
  window.addEventListener('pointermove', function (e) {
    if (!e.pointerType || e.pointerType === 'mouse') { return; }
    moveGesture(e);
  });
  window.addEventListener('mouseup', function (e) {
    if (POINTER_BUSY) { return; }
    endGesture(e);
  });
  window.addEventListener('pointerup', function (e) {
    if (!e.pointerType || e.pointerType === 'mouse') { return; }
    POINTER_BUSY = false;
    endGesture(e);
  });
  window.addEventListener('pointercancel', function (e) {
    if (!e.pointerType || e.pointerType === 'mouse') { return; }
    POINTER_BUSY = false;
    cancelGesture();          // 被系统取消的笔画要丢弃，不能当成“画完了”提交
  });
  function cancelGesture() {
    if (mode === 'draw') { draft = null; paintAnno(); }
    else if (mode === 'move' || mode === 'resize') { paintThumbs(); }
    mode = null; d0 = null; drag = null; moved = false;
  }
  function endGesture(e) {
    if (mode === 'draw' && draft) {
      var it = draft; draft = null; mode = null;
      var b = imgBox();
      var n = clamp01(toN(e.clientX, e.clientY));
      if (e.shiftKey && (it.t === 'rect' || it.t === 'ellipse')) {
        n = snapSquare(it, n, b);
        it.x1 = n.x; it.y1 = n.y;
      } else if (e.shiftKey && it.t === 'path' && it.leg) {
        var e2 = snapRay(it.leg.ax, it.leg.ay, n, b);
        it.pts = it.leg.keep.concat([[it.leg.ax, it.leg.ay], [e2.x, e2.y]]);
        it.x1 = e2.x; it.y1 = e2.y;
      }
      delete it.leg;
      var a = { x: it.x0 * b.w, y: it.y0 * b.h }, c = { x: it.x1 * b.w, y: it.y1 * b.h };
      var dist = Math.sqrt((c.x - a.x) * (c.x - a.x) + (c.y - a.y) * (c.y - a.y));
      if (it.t === 'path') {
        // 闭合笔画的起点和终点可能很近，但轨迹本身很大；按包围盒尺寸判断。
        var pts = it.pts || [];
        var minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
        pts.forEach(function (p) {
          minX = Math.min(minX, p[0]); maxX = Math.max(maxX, p[0]);
          minY = Math.min(minY, p[1]); maxY = Math.max(maxY, p[1]);
        });
        var bw = (maxX - minX) * b.w, bh = (maxY - minY) * b.h;
        if (pts.length < 2 || Math.max(bw, bh) < 3) { paintAnno(); return; }
      } else if (dist < 4) { paintAnno(); return; }
      pushAnno(it);
      sel = it;
      paint(); paintThumbs();
      pickToolbar(it);
      return;
    }
    if (mode === 'move' || mode === 'resize') {
      paintThumbs();
    }
    if (mode === 'pan') { mode = null; d0 = null; if (drag) { drag = null; } paint(); return; }
    mode = null; d0 = null; drag = null;
  }

  // 焦点离开窗口（点浏览器外、切到别的应用）时收不到 mouseup，这里兜底结束手势
  window.addEventListener('blur', function () {
    if (!mode) { return; }
    cancelGesture();
    paintAnno();
  });

  /* ------------------------------------------------ 灯箱里的鼠标 */
  Array.prototype.forEach.call(document.querySelectorAll('img.zm'), function (img) {
    img.addEventListener('click', function (e) {
      e.stopPropagation();
      if ((ANNOS[img.id] || []).length) { annSetCurrent(img, false); }   // 点哪张，当前页就换成哪张
      open(img);
    });
    img.title = '点击放大；灯箱内滚轮缩放，← → 换图，↑ ↓ 换结果，Enter 批注，双击文字改字，Ctrl+C / Ctrl+V 复制粘贴批注，Shift 画正圆/正方/直线，Esc / X 关闭';
    img.addEventListener('load', scheduleThumbs);
  });

  prev.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); step(-1); });
  next.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); step(1); });
  gprev.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); jumpGroup(-1); });
  gnext.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); jumpGroup(1); });
  annprev.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); annGo(-1); });
  annnext.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); annGo(1); });
  annnum.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); annGoCurrent(); });
  xbtn.addEventListener('click', function (e) { e.stopPropagation(); requestClose(); });
  stage.addEventListener('click', function (e) {
    if (e.target === stage && !moved) {
      // 点图片外的空白只收工具/取消选中，不关闭灯箱；关闭仍用 X 或 Esc
      if (tool) { commitText(); setTool(null); hideFlies(); }
      else if (sel) { sel = null; paint(); }
    }
    moved = false;
  });
  // 编辑文字时双击图片外的空白，也结束编辑（提交当前内容）
  stage.addEventListener('dblclick', function (e) {
    if (e.target !== stage || !editing) { return; }
    e.preventDefault(); e.stopPropagation();
    commitText();
    setTool(null); hideFlies(); sel = null; paint();
  });

  big.addEventListener('mousemove', function (e) {
    if (!cur || tool || mode === 'pan' || mode === 'resize') { return; }
    var n = toN(e.clientX, e.clientY);
    if (sel) {
      var h = handleAt(n, imgBox());
      if (h) { big.style.cursor = cursorForHandle(h); return; }
    }
    var hit = topHit(n);
    big.style.cursor = hit ? (hit === sel ? 'move' : 'default') : (scale > 1 ? 'grab' : 'default');
  });
  var blankDbl = null;   // 空白处双击计时：两次落在同一处才收工具条，单击不动
  function beginBig(e) {
    if (!cur) { return; }
    // 每次按下都重置“刚才拖动过”的标志，否则上一轮平移留下的 true
    // 会吞掉这一次点空白的 click（现在点空白不再关闭灯箱）。
    moved = false;
    var n = toN(e.clientX, e.clientY);
    if (sel) {
      var h = handleAt(n, imgBox());
      if (h) {
        var bb = imgBox();
        var bbx = bbPx(ctx, sel, bb.w, bb.h);
        d0 = { handle: h, n: n, snap: JSON.parse(JSON.stringify(sel)), bb: bbx };
        mode = 'resize';
        e.preventDefault(); e.stopPropagation();
        return;
      }
    }
    var hit = topHit(n);
    if (hit) {
      sel = hit;
      d0 = { n: n, snap: JSON.parse(JSON.stringify(hit)) };

      blankDbl = null;
      mode = 'move';
      d0.moved = 0;
      e.preventDefault(); e.stopPropagation();
      paint();
      pickToolbar(hit);
      return;
    }
    // 空白处：没有工具在手时，同一位置连点两下＝收起二级工具条（单击仍然不收起）
    var nowB = Date.now();
    var isBlankDbl = blankDbl && nowB - blankDbl.t < 420 &&
        Math.abs(e.clientX - blankDbl.x) < 7 && Math.abs(e.clientY - blankDbl.y) < 7;
    blankDbl = isBlankDbl ? null : { t: nowB, x: e.clientX, y: e.clientY };
    if (isBlankDbl && !tool) { hideFlies(); }
    sel = null;
    if (scale > MIN) {
      drag = { x: e.clientX, y: e.clientY, tx: tx, ty: ty };
      d0 = drag; mode = 'pan'; moved = false;
      e.preventDefault();
      paint();
    } else {
      paint();
    }
  }
  big.addEventListener('mousedown', function (e) {
    if (POINTER_BUSY) { return; }
    beginBig(e);
  });
  big.addEventListener('pointerdown', function (e) {
    if (!e.pointerType || e.pointerType === 'mouse') { return; }
    POINTER_BUSY = true;
    try { big.setPointerCapture(e.pointerId); } catch (err) {}
    beginBig(e);
  });
  // 双击已落盘的文字：在原位置打开输入框改字；
  // 编辑文字时双击图片空白：提交并结束编辑，不新增文字、不关灯箱。
  big.addEventListener('dblclick', function (e) {
    if (!lb.classList.contains('on') || !cur || tool) { return; }
    var n = toN(e.clientX, e.clientY), hit = topHit(n);
    if (editing && (!hit || hit.t !== 'text')) {
      e.preventDefault(); e.stopPropagation();
      commitText();
      setTool(null); hideFlies(); sel = null; paint();
      return;
    }
    if (!hit || hit.t !== 'text') { return; }
    e.preventDefault(); e.stopPropagation();
    commitText();
    sel = null;
    hideFlies();
    openText(n, hit);
  });
  lb.addEventListener('wheel', function (e) {
    e.preventDefault();
    if (!lb.classList.contains('on')) { return; }
    // deltaMode 不统一：像素(0)/行(1)/页(2)，不归一化的话 Firefox 滚一格几乎不动
    var dy = e.deltaY || 0;
    if (e.deltaMode === 1) { dy *= 16; } else if (e.deltaMode === 2) { dy *= 400; }
    zoomAt(Math.exp(-dy * 0.0015), e.clientX, e.clientY);
  }, { passive: false });

  window.addEventListener('resize', function () {
    if (lb.classList.contains('on') && cur) {
      var s = fitSize(cur);           // 窗口变了要重算适配尺寸，否则图会溢出/过小
      fitW = s.w; fitH = s.h;
      clampPan(); paint();
    }
    scheduleThumbs();
  });

  /* ------------------------------------------------ 键盘 */
  document.addEventListener('keydown', function (e) {
    if (!lb.classList.contains('on')) { return; }
    var t = e.target, k = e.key;
    if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT')) { return; }
    // 焦点在按钮上时，Enter/Space 归按钮自己：否则按 Enter 会被全局快捷键
    // 改成“进入文字工具”，按钮本身反而毫无反应。Delete 不受影响，仍然删批注。
    if (t && t.tagName === 'BUTTON' && (k === 'Enter' || k === ' ')) { return; }
    if ((e.ctrlKey || e.metaKey) && !e.altKey) {
      if (k === 'c' || k === 'C' || e.keyCode === 67) {
        if (copySel()) { e.preventDefault(); }
        return;
      }
      if (k === 'v' || k === 'V' || e.keyCode === 86) {
        if (pasteSel()) { e.preventDefault(); }
        return;
      }
    }
    if (k === 'Delete' || k === 'Backspace') {
      if (delSel()) { e.preventDefault(); }
      return;
    }
    if (k === 'x' || k === 'X' || e.keyCode === 88) { e.preventDefault(); requestClose(); return; }
    if (k === 'Enter' && !tool) { e.preventDefault(); setTool('text'); openFly(tfly); return; }
    if (k === 'ArrowRight' || e.keyCode === 39) { e.preventDefault(); step(1); return; }
    if (k === 'ArrowLeft' || e.keyCode === 37) { e.preventDefault(); step(-1); return; }
    if (k === 'ArrowDown' || e.keyCode === 40) { e.preventDefault(); jumpGroup(1); return; }
    if (k === 'ArrowUp' || e.keyCode === 38) { e.preventDefault(); jumpGroup(-1); return; }
    if (k === 'Escape' || e.keyCode === 27) {
      e.preventDefault();
      if (txt.style.display === 'block') { cancelText(); setTool(null); hideFlies(); return; }
      if (tool) { setTool(null); hideFlies(); return; }
      if (sel) { sel = null; paint(); return; }
      requestClose();
      return;
    }
    if (!e.ctrlKey && !e.metaKey && !e.altKey) {
      // 快捷键都落在左手能摸到的位置：R 方框 / E 圆 / A 箭头 / T 文字 / D 铅笔
      var m = { r: 'rect', e: 'ellipse', a: 'arrow', t: 'text', d: 'path' }[k.toLowerCase()];
      if (m) { e.preventDefault(); setTool(m); openFly(m === 'text' ? tfly : sfly); }
    }
  });

  cf.addEventListener('click', function (e) {
    var act = e.target.getAttribute('data-act');
    if (!act) { return; }
    e.stopPropagation();
    cf.classList.remove('on');
    if (act === 'clear') {
      if (PENDING_ALL) { clearAll(); } else if (PENDING_CUR) { clearPage(); }
      PENDING_ALL = false; PENDING_CUR = false;
    } else if (act === 'cancel') { PENDING_ALL = false; PENDING_CUR = false; }
  });
  // 点背景不再自动收起二级工具条：放下文字输入框时 click 的 target 会落到 #lb 上，
  // 会被误判成“点了空白”。收起只保留三种：按 Esc、再点同一个工具按钮、关灯箱。
  window.addEventListener('mousedown', function (e) {
    if (!wheel.classList.contains('on')) { return; }
    if (wheel.contains(e.target) || (e.target.closest && e.target.closest('.cw'))) { return; }
    wheel.classList.remove('on');
  }, true);

  // 有未导出的批注时提示一次（浏览器只显示通用文案，无法自定义）
  window.addEventListener('beforeunload', function (e) {
    if (!countAnnos() || JSON.stringify(ANNOS) === SAVED_JSON) { return; }
    e.preventDefault();
    e.returnValue = '';
    return '';
  });

  /* ------------------------------------------------ 启动 */
  buildSwatches();
  setShape('rect');
  paintThumbs();
  if (RESTORED) {
    // 等首屏缩略图画完再提示，否则提示会先出现、随后被 paintThumbs 覆盖掉
    setTimeout(function () {
      flash('已恢复本机草稿（' + RESTORED + ' 条批注），可继续编辑');
    }, 350);
  }
  window.addEventListener('load', function () { paintThumbs(); setTimeout(paintThumbs, 300); });
  setTimeout(paintThumbs, 100);
})();

</script>
"""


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


def build_html(reports: list[Report], args: DiffOptions,
               missing: list[tuple[str, str]], mode: str) -> str:
    if mode == "files" and not reports:      # 单文件模式必然有一条结果，防御性检查
        raise RuntimeError("没有可比较的文件")
    grouped = mode in ("dirs", "csv")        # 每个文件单独一组，组内已有文件名
    parts: list[str] = []
    parts.append('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">')
    parts.append('<meta name="viewport" content="width=device-width,initial-scale=1">')
    if mode == "dirs":
        title = ("PDF 视觉对比" if args.basename_only
                 else f"{Path(args.a).name} ⇄ {Path(args.b).name}")
    elif mode == "csv":
        title = f"批量对比 {Path(args.files).name}"
    else:
        title = f"{Path(reports[0].file_a).name} ⇄ {Path(reports[0].file_b).name}"
    parts.append(f"<title>{esc(title)}</title><style>{CSS}</style></head><body><div class='deck'>")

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

    parts.append("</div><script id='anno-store' type='application/json'>{}</script>"
                 + LIGHTBOX + "</body></html>")
    return "".join(parts)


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
