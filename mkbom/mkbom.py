#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mkbom — Recursively expands a parts list to generate a hierarchical BOM table.

The parts list can be a Creo drawing PDF (BOM table is detected by its header)
or a legacy CSV. Child lists are located by part number: `A0002.pdf` for a PDF
input, `A0002.csv` for a CSV input.

Usage
----
    python ./mkbom.py A0001.pdf              # Read the BOM table from the PDF
    python ./mkbom.py A0001.pdf --page 2     # Only read page 2 of the PDF
    python ./mkbom.py reducer.csv            # Legacy CSV input, top level number 0
    python ./mkbom.py reducer.csv -l 2       # Legacy CSV input, top level number 2

Example:
Directory structure:
example_folder/
|-- A0001.csv
|-- A0002.csv
|-- A0004.csv
|-- mkbom.py

A0001.csv
ID.|Part No.|Name             |qty|unit|comment|
---+--------+-----------------+---+----+-------|
1  |A0002   |driving-gear-assy| 1 |pc  |       |
2  |A0003   |driven-gear-assy | 2 |pcs |       |
3  |A0004   |bearing          | 4 |pcs |       |

A0002.csv
ID.|Part No.|Name |qty|unit|comment|
---+--------+-----+---+----+-------|
1  |A0005   |shaft| 1 |pc  |driving|
2  |A0006   |gear | 1 |pc  |driving|
3  |A0007   |key  | 1 |pc  |       |

A0004.csv
ID.|Part No.|Name |qty|unit|comment|
---+--------+-----+---+----+-------|
1  |A0008   |shaft| 1 |pc  |driven |
2  |A0009   |gear | 1 |pc  |driven |
3  |A0007   |key  | 1 |pc  |       |

Running the following command will generate A0001_bom.csv, with the content as follows:

> python ./mkbom.py A0001.csv

     |Part No.|Name             |qty|unit|comment|
-|-|-|--------+-----------------+---+----+-------|
0| | |A0001   |                 |   |    |       |
 |1| |A0002   |driving-gear-assy| 1 |pc  |       |
 | |2|A0005   |shaft            | 1 |pc  |driving|
 | |2|A0006   |gear             | 1 |pc  |driving|
 | |2|A0007   |key              | 1 |pc  |       |
 |1| |A0003   |driven-gear-assy | 2 |pcs |       |
 | |2|A0008   |shaft            | 1 |pc  |driven |
 | |2|A0009   |gear             | 1 |pc  |driven |
 | |2|A0007   |key              | 1 |pc  |       |
 |1| |A0004   |bearing          | 4 |pcs |       |

Use option -l with parameter 2, the output will be:

     |Part No.|Name             |qty|unit|comment|
-|-|-|--------+-----------------+---+----+-------|
2| | |A0001   |                 |   |    |       |
 |3| |A0002   |driving-gear-assy| 1 |pc  |       |
 | |4|A0005   |shaft            | 1 |pc  |driving|
 | |4|A0006   |gear             | 1 |pc  |driving|
 | |4|A0007   |key              | 1 |pc  |       |
 |3| |A0003   |driven-gear-assy | 2 |pcs |       |
 | |4|A0008   |shaft            | 1 |pc  |driven |
 | |4|A0009   |gear             | 1 |pc  |driven |
 | |4|A0007   |key              | 1 |pc  |       |
 |3| |A0004   |bearing          | 4 |pcs |       |

Use options --row and --col with integer parameters to set the starting row and column of the CSVs.
Row and column start from 0.

Defaults: --row=1, --col=1

For example:
> python ./mkbom.py reducer.csv --row 2 --col 2
> python ./mkbom.py reducer.csv -l 2 --row 2 --col 2
"""

from __future__ import annotations

import csv
import os
import re
import sys
from pathlib import Path
from typing import Annotated, Optional

import typer

HEADER = ["Level", "Part No.", "Name", "Qty", "Unit", "Comment"]
COLUMNS = len(HEADER)

START_ROW = 1          # 0-based: skip the header row
START_COL = 1          # 0-based: start from col1 (Part No.)

ENCODINGS = ("utf-8-sig", "gbk", "gb18030", "utf-8", "big5")
NUMBER_RE = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)")

# PDF 表头别名：匹配时忽略空白与常见标点，因此这里也写成规范化的形式
HEADER_ALIASES = {
    "id": ("序号", "项次", "no", "item"),
    "part": ("代号", "零件号", "图号", "零件代号", "partno", "partnumber"),
    "name": ("名称", "零件名", "零件名称", "品名", "name", "description", "partname"),
    "qty": ("数量", "件数", "qty", "quantity"),
    "unit": ("单位", "unit", "uom"),
    "comment": ("备注", "说明", "comment", "remark", "remarks", "note", "notes"),
}
HEADER_FIELDS = ("id", "part", "name", "qty", "unit", "comment")
PDF_HEADER_ROW = ["序号", "代号", "名称", "数量", "单位", "备注"]

class BomTableNotFound(RuntimeError):
    """PDF 里没有可识别的 BOM 表头（子件图纸常见，按叶子零件处理）。"""


def _col_list(text):
    """Parse comma-separated 0-based column indexes such as "1,3"."""
    cols = []
    for token in text.split(","):
        token = token.strip()
        if not token:
            continue
        try:
            col = int(token)
        except ValueError:
            raise typer.BadParameter(
                "expected comma-separated integers, got %r" % text)
        if col < 0:
            raise typer.BadParameter("column indexes must be 0 or greater")
        cols.append(col)
    return cols


def _clean(raw):
    """Strip whitespace around cells, trailing empty columns and empty rows (keep empty cells in the first column)."""
    rows = []
    for line in raw:
        cells = [c.strip() for c in line]
        while cells and cells[-1] == "":
            cells.pop()
        if any(cells):
            rows.append(cells)
    return rows


def _norm(text: str) -> str:
    """表头比对用：去掉空白和常见标点后转小写。"""
    drop = " \t\r\n.:：、·•　"
    return "".join(ch for ch in str(text) if ch not in drop).lower()


def _median(values):
    ordered = sorted(values)
    return ordered[len(ordered) // 2] if ordered else 0.0


def _word_height(words) -> float:
    heights = [w["bottom"] - w["top"] for w in words if w["bottom"] > w["top"]]
    return _median(heights) or 10.0


def _match_field(text: str):
    """把一个表头单元格归入 id/part/name/qty/unit/comment。"""
    key = _norm(text)
    if not key:
        return None
    for field in HEADER_FIELDS:
        for alias in HEADER_ALIASES[field]:
            if key == alias or (len(alias) >= 2 and
                                (key.startswith(alias) or key.endswith(alias))):
                return field
    return None


def _match_fields_all(text: str):
    """
    找出表头文本里包含的所有字段及其在规范化文本中的字符区间。

    Creo 有时把“数量”和“单位”挤在一个文本块里输出成“数量单位”，
    单字段匹配只会留下 qty，单位列就此消失。这里返回全部命中，
    供调用方按字符位置把该表头词拆成多个虚拟列头。
    """
    key = _norm(text)
    if not key:
        return []
    found = []
    for field in HEADER_FIELDS:
        for alias in HEADER_ALIASES[field]:
            if len(alias) < 2:
                continue
            idx = key.find(alias)
            if idx >= 0:
                found.append((field, idx, idx + len(alias)))
    # 按起始位置排序，同字段只保留第一次出现
    found.sort(key=lambda item: item[1])
    seen = set()
    result = []
    for field, start, end in found:
        if field in seen:
            continue
        seen.add(field)
        result.append((field, start, end))
    return result


def _group_words_by_row_tol(words, tol=None):
    """按词中心 y 分行，返回 [(center_y, [word...])]，从上到下。"""
    if not words:
        return []
    if tol is None:
        tol = max(_word_height(words) * 0.6, 2.0)
    rows = []
    for word in sorted(words, key=lambda w: (w["top"] + w["bottom"]) / 2):
        center = (word["top"] + word["bottom"]) / 2
        if rows and abs(center - rows[-1][0]) <= tol:
            rows[-1][1].append(word)
        else:
            rows.append([center, [word]])
    return rows


def _find_all_bom_headers(page_words):
    """
    在一页 PDF 的搜索文本中找出所有 BOM 表头。

    注意：Creo 在 BOM 太长时会把表横向拆成多列并排显示，每列各有自己的
    表头，而且这些表头往往落在同一 y 上（同一行里出现多组“序号/零件号/…”）。
    因此不能把一行里所有表头词合并成一个 mapping，而要在遇到“重复字段”
    （如第二个“序号”）时切分成新的表头。

    返回 List[dict]，每个 dict 包含：
      - mapping:     {field: header_word_dict}  字段 → 表头词
      - x_range:     (x_min, x_max)              该表覆盖的 x 范围（用于隔离不同表的词）
      - header_bottom: float                     表头行底部 y
      - header_y:    float                       表头行中心 y
      - row_index:   int                         在 word rows 中的下标
    """
    word_rows = _group_words_by_row_tol(page_words)
    headers = []
    for yi, (_cy, rwords) in enumerate(word_rows):
        # 把这一行按 x 排序后扫描，遇到重复字段就切出一个新表头
        cluster_maps = []
        current = {}
        for w in sorted(rwords, key=lambda w: w["x0"]):
            if not w["text"].strip():
                continue
            matches = _match_fields_all(w["text"])
            if not matches:
                continue
            # 一个词里可能塞了多个字段（如“数量单位”=qty+unit），
            # 按字符比例把该词的 x 区间拆给每个字段
            key = _norm(w["text"])
            total = len(key) or 1
            # 若再次遇到“序号”说明进入下一张并排表，先切分
            has_id = any(f == "id" for f, _, _ in matches)
            if has_id and "id" in current:
                cluster_maps.append(current)
                current = {}
            for field, cs, ce in matches:
                if field in current:
                    # 其他同义字段重复（如 代号/零件号 都映射到 part）忽略
                    continue
                if len(matches) > 1:
                    x0 = w["x0"] + (w["x1"] - w["x0"]) * cs / total
                    x1 = w["x0"] + (w["x1"] - w["x0"]) * ce / total
                else:
                    x0, x1 = w["x0"], w["x1"]
                current[field] = {
                    "text": w["text"], "x0": x0, "x1": x1,
                    "top": w["top"], "bottom": w["bottom"],
                }
        if current:
            cluster_maps.append(current)

        for mapping in cluster_maps:
            if "part" not in mapping or len(mapping) < 3:
                continue
            # x_range：左边界取表头最左词前 5pt；右边界要覆盖备注列，
            # 因为备注文字常比表头词宽（_column_bins 对末列右扩 100pt）。
            xs = [w["x0"] for w in mapping.values()]
            xe = [w["x1"] for w in mapping.values()]
            headers.append({
                "mapping": mapping,
                "x_range": (min(xs) - 5, max(xe) + 100),
                "header_bottom": max(w["bottom"] for w in mapping.values()),
                "header_y": max(w["top"] for w in mapping.values()),
                "row_index": yi,
            })
    # 按 y 从上到下、x 从左到右排序，符合阅读顺序
    headers.sort(key=lambda h: (round(h["header_y"], 1), h["x_range"][0]))
    # 同一 y 带上并排的多张表，把左表的右边界夹紧到右表左边界之前，
    # 避免备注列的宽 x_range 把右表的词误收进来
    for i, h in enumerate(headers):
        for j, other in enumerate(headers):
            if i == j:
                continue
            if abs(h["header_y"] - other["header_y"]) > 20:
                continue
            if h["x_range"][0] < other["x_range"][0]:
                h["x_range"] = (
                    h["x_range"][0],
                    min(h["x_range"][1], other["x_range"][0] - 5),
                )
    return headers, word_rows


def _column_bins(mapping):
    """
    给定表头 mapping {field: header_word}, 计算各列的 x 范围区间。

    返回：[(x_left, x_right, field), ...] 按 x 排序。
    边界取相邻列中心的中点；第一列左边界取表头词左端点前少量；
    最后一列右边界取表头词右端点后延伸一个间距。
    """
    cols_sorted = sorted(mapping.items(), key=lambda kv: kv[1]["x0"])
    centers = [(f, (w["x0"] + w["x1"]) / 2) for f, w in cols_sorted]

    # 计算列边界（中点）
    midpoints = []
    for i in range(1, len(centers)):
        mid = (centers[i - 1][1] + centers[i][1]) / 2
        midpoints.append(mid)

    bins = []
    for i, (f, ctr) in enumerate(centers):
        left = midpoints[i - 1] if i > 0 else cols_sorted[i][1]["x0"] - 10
        right = midpoints[i] if i < len(midpoints) else cols_sorted[i][1]["x1"] + 100
        bins.append((left, right, f))
    return bins


def _bin_field(word, col_bins):
    """判断一个词属于哪一列：优先按词中心，落不进就用区间重叠兜底。"""
    wx = (word["x0"] + word["x1"]) / 2
    for left, right, field in col_bins:
        if left <= wx < right:
            return field
    for left, right, field in col_bins:
        if left <= word["x0"] < right or left < word["x1"] <= right:
            return field
    return None


def _detect_alignment(mapping, first_geo):
    """
    用表头词与第一行数据，确定每一列的对齐方式和参考锚点。

    表头与数据通常是同一种对齐，所以分别比较“左边界 / 中心 / 右边界”
    与表头词的偏移，偏移最小的方向就是该列的对齐方式。锚点取第一行对应
    的边界值（不用表头值，因为表头字宽与数据常不同，会带来系统性偏差）。

    返回 {field: (mode, anchor)}，mode ∈ {"left", "center", "right"}。
    """
    align = {}
    for field, header_word in mapping.items():
        geo = first_geo.get(field)
        if geo is None:
            continue
        rx0, rx1, rc = geo
        hx0, hx1 = header_word["x0"], header_word["x1"]
        hc = (hx0 + hx1) / 2
        candidates = (
            (abs(hx0 - rx0), "left", rx0),
            (abs(hc - rc), "center", rc),
            (abs(hx1 - rx1), "right", rx1),
        )
        _, mode, anchor = min(candidates, key=lambda item: item[0])
        align[field] = (mode, anchor)
    return align


def _alignment_matches(row_geo, align, tol):
    """本行每一列的对齐是否都与参考一致；任一列偏离超过 tol 即返回 False。"""
    for field, (mode, anchor) in align.items():
        geo = row_geo.get(field)
        if geo is None:
            continue                       # 本行该列无内容，不参与判断
        x0, x1, center = geo
        value = x0 if mode == "left" else x1 if mode == "right" else center
        if abs(value - anchor) > tol:
            return False
    return True


def _collect_data_rows_for_header(header_info, word_rows):
    """
    基于单个 BOM 表头，从 word_rows 中提取数据行。

    只取 x 在 header_info["x_range"] 内、y 低于 header_bottom 的词，
    用相邻表头词中心的中点作为硬列边界归属。

    列表范围的结束判定改用“列对齐”：先用表头词和第一行数据确定每列的
    对齐方式（左/中/右）与参考锚点，之后逐行检查，只要有任何一列内容的
    对齐偏离参考，就认为已越出当前表头下的列表范围，停止并把该行丢弃。
    因此不再依赖“下一个表头 / y 间隙 / 连续空行”这些启发式。

    同一页有多个表头时，调用方会为每个表头分别调用本函数，各自独立判定。
    """
    mapping = header_info["mapping"]
    x_min, x_max = header_info["x_range"]
    header_bottom = header_info["header_bottom"]
    header_row_idx = header_info["row_index"]
    col_bins = _column_bins(mapping)   # [(left, right, field), ...]

    # 对齐容许误差：按表头字高的一半估算（约半个字宽），至少 3pt
    header_heights = [w["bottom"] - w["top"] for w in mapping.values()]
    tol = max(_median(header_heights) * 0.5, 3.0)

    align = None        # {field: (mode, anchor)}，由第一行数据确定
    data = []

    for yi in range(header_row_idx + 1, len(word_rows)):
        cy, rwords = word_rows[yi]
        if cy <= header_bottom + 2:
            continue

        # 收集本行落在 x 范围内的词，按列归属，并算每列的外接几何
        cells = {f: [] for f in HEADER_FIELDS}
        row_geo = {}
        for w in sorted(rwords, key=lambda w: w["x0"]):
            # 按词中心判定是否属于本表 x 范围——备注文字常比表头宽，
            # 不能要求整个词都落在 x_range 内
            cx = (w["x0"] + w["x1"]) / 2
            if not (x_min <= cx < x_max):
                continue
            field = _bin_field(w, col_bins)
            if field is None:
                continue
            cells[field].append(w["text"])
            if field in row_geo:
                gx0, gx1, _ = row_geo[field]
                gx0, gx1 = min(gx0, w["x0"]), max(gx1, w["x1"])
                row_geo[field] = (gx0, gx1, (gx0 + gx1) / 2)
            else:
                row_geo[field] = (w["x0"], w["x1"],
                                  (w["x0"] + w["x1"]) / 2)

        row_vals = [" ".join(cells[f]).strip() for f in HEADER_FIELDS]
        # 序号/代号/名称/数量任一为空 → 视为空行，跳过该行（单位、备注不参与判断）
        if not all(row_vals[HEADER_FIELDS.index(f)]
                   for f in ("id", "part", "name", "qty")):
            continue

        if align is None:
            # 第一行数据：连同表头确定每列对齐方式
            align = _detect_alignment(mapping, row_geo)
            data.append(row_vals)
            continue

        # 任一列对齐偏离参考 → 已越出本表范围，停止并丢弃该行
        if not _alignment_matches(row_geo, align, tol):
            break
        data.append(row_vals)

    return data

def _pdf_words(page, x_tol: float = 3.0, space_tol: float = 10.0):
    """
    提取一页的搜索文本词，按 PDF 内容流的原始文本块（span）聚词。

    用 get_texttrace() 而不是 get_text("words")：前者能拿到不可见文字层的
    全部字符。页外表（Creo 常在负坐标或图框外输出的完整底表）在这里就按
    页面水平范围排除——整段页外 span 直接跳过，产出的词也只保留与页面有
    水平重叠的，后续聚类/表头识别/行收集都不再处理页外数据。

    Creo 里名称与数量等相邻单元格的文字可能在 x 上重叠，但它们在内容流中
    本就分属不同文本块、各自字符串是正确的；若把整行字符按 x 重排再拼接，
    数量会被插进名称中间（如“直线模组调平行指示书”被拆成“…指示1 书”）。
    因此这里在 span 内按原始顺序拼接、跨 span 不合并：
    - wmode=1（竖排）或带旋转的 span 丢弃，等价于 upright 过滤；
    - span 内相邻字符间隙超过 x_tol 时切开，默认 3pt；
    - 两个词之间只隔空格、且间隙不超过 space_tol（默认 10pt）时，视为同一
      格内的同一条文本，保留空格拼成一个词（如 “P K20-2029”）；间隙更大
      （如跨列）仍切开，避免把相邻列的文字并到一起。
    """
    rect = page.rect
    px0, px1 = rect.x0, rect.x1
    words = []
    for span in page.get_texttrace():
        if span.get("wmode", 0) != 0:
            continue
        if abs(span.get("dir", (1.0, 0.0))[1]) > 1e-3:
            continue
        # 整段落在页面左右之外（页外表）→ 直接跳过，连字符循环都不进
        sb = span.get("bbox")
        if sb and (sb[2] <= px0 or sb[0] >= px1):
            continue
        cur = None
        prev_x1 = None
        pending_space = False
        for code, _gid, _origin, bbox in span["chars"]:
            ch = chr(code)
            if not ch.strip():
                # 空白先记账，等下一个可见字符再决定：间距小则是同格内的词间
                # 空格（并入并保留），间距大则是跨列分隔（断开）。
                if cur is not None:
                    pending_space = True
                continue
            x0, y0, x1, y1 = bbox
            # 有空格时用更宽松的 space_tol（同格词间空格），无空格时用 x_tol
            limit = space_tol if pending_space else x_tol
            if cur is not None and x0 - prev_x1 <= limit:
                if pending_space:
                    cur["text"] += " "
                cur["text"] += ch
                cur["x1"] = max(cur["x1"], x1)
                cur["top"] = min(cur["top"], y0)
                cur["bottom"] = max(cur["bottom"], y1)
            else:
                cur = {"text": ch, "x0": x0, "x1": x1,
                       "top": y0, "bottom": y1}
                words.append(cur)
            prev_x1 = x1
            pending_space = False
    # 只保留与页面水平范围有交集的词；完全在页面左/右之外的丢弃
    return [w for w in words if w["x1"] > px0 and w["x0"] < px1]


def load_pdf_rows(path: Path, page: int = 0):
    """
    从 PDF 中提取 BOM 表（PyMuPDF 读取文字层），支持：
    - Creo 方案（曲线 + 搜索文本），用搜索文本的 x 坐标作为列锚点，
      再用表头的 x 范围隔离不同的 BOM 表
    - 一页多列长表（多表头）、多页续表，按阅读顺序合并
    - 页外表（图框外/负坐标的完整底表）在 _pdf_words 提取阶段已排除，
      这里不再考虑，也不做兜底
    - 页内没有 BOM 表时返回空表（仅表头行），由调用方按“不展开”处理
    """
    try:
        import pymupdf
    except ImportError:
        try:
            import fitz as pymupdf       # 旧版 PyMuPDF 只有 fitz 模块名
        except ImportError as exc:
            raise RuntimeError("缺少依赖 PyMuPDF，请先执行 pip install pymupdf") from exc

    doc = pymupdf.open(str(path))
    try:
        if page > 0:
            if page > doc.page_count:
                raise RuntimeError("PDF 只有 %d 页，没有第 %d 页" % (doc.page_count, page))
            pages = [doc[page - 1]]
        else:
            pages = [doc[i] for i in range(doc.page_count)]

        all_data = []                         # 合并所有页上的 BOM 数据行

        for current in pages:
            # _pdf_words 已在提取阶段排除页外表，这里看到的都是页内文字
            words = _pdf_words(current)
            if not words:
                continue

            headers, word_rows = _find_all_bom_headers(words)
            if not headers:
                continue

            # 每个表头都收集数据行；页外已在提取阶段排除，无需再分层
            for h in headers:
                data = _collect_data_rows_for_header(h, word_rows)
                if len(data) < 2:
                    continue
                all_data.extend(data)

        if all_data:
            return [list(PDF_HEADER_ROW)] + all_data
        # 页内没有 BOM 表：视为空表，不展开（不再回退页外表）
        return [list(PDF_HEADER_ROW)]
    finally:
        doc.close()


def load_csv_rows(path: Path):
    """Try the common encodings one by one to read the CSV."""
    for enc in ENCODINGS:
        try:
            with path.open("r", encoding=enc, newline="") as fh:
                return _clean(list(csv.reader(fh)))
        except UnicodeDecodeError:
            continue
    raise SystemExit("[error] cannot detect encoding: %s (please save as UTF-8 or GBK)" % path)


def load_rows(path: Path, page: int = 0):
    """按后缀读取零件表：PDF 走表头识别，其余按 CSV 处理。"""
    if path.suffix.lower() == ".pdf":
        return load_pdf_rows(path, page)
    return load_csv_rows(path)


def build_index(root: Path):
    """Scan the directory once and build a filename (lowercase) -> [paths] index."""
    index = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for fn in sorted(filenames):
            if fn.lower().endswith((".csv", ".pdf")):
                index.setdefault(fn.lower(), []).append(Path(dirpath) / fn)
    return index


class BomBuilder:
    def __init__(self, index, pattern, max_depth, out_path: Path, root_level,
                 start_row=START_ROW, start_col=START_COL,
                 upper_cols=(), lower_cols=(), page=0):
        self.index = index
        self.pattern = pattern
        self.max_depth = max_depth
        self.out_path = out_path.resolve()
        self.root_level = root_level
        self.start_row = start_row
        self.start_col = start_col
        self.page = page
        self.upper_cols = set(upper_cols)
        self.lower_cols = set(lower_cols)
        self.rows = []
        self.files = []
        self.warnings = []

    def _convert(self, col, value):
        """Apply upper/lower case to a cell by its 0-based CSV column index."""
        if col in self.lower_cols:
            return value.lower()
        if col in self.upper_cols:
            return value.upper()
        return value

    # ---- recursive expansion --------------------------------------
    def expand(self, csv_path: Path, level: int, stack):
        key = csv_path.resolve()
        if key in stack:                      # circular reference guard
            self.warnings.append("[skip] circular reference: %s" % csv_path)
            return
        if len(stack) > self.max_depth:        # depth guard
            self.warnings.append("[skip] exceeds max depth %d: %s" % (self.max_depth, csv_path))
            return

        stack = stack + [key]
        self.files.append(csv_path)

        try:
            rows = load_rows(csv_path, self.page)
        except BomTableNotFound:
            if len(stack) <= 1:               # 顶层必须能读到表头
                raise
            # 子件图纸通常没有 BOM 表，视为叶子零件，继续处理其他分支
            self.warnings.append("[skip] 未找到 BOM 表，按叶子零件处理：%s" % csv_path)
            return
        if len(rows) <= self.start_row:
            return                             # header only, no detail rows

        base_dir = csv_path.parent.resolve()
        # Write only this row's own level number: place it in the column matching
        # this depth; smaller numbers (0, 1, 2 ...) are not repeated
        depth = level + 1 - self.root_level
        prefix = [""] * depth + [str(level + 1)]
        for r_index, cells in enumerate(rows[self.start_row:], start=self.start_row):
            body = cells[self.start_col:]
            if self.upper_cols or self.lower_cols:
                body = [self._convert(self.start_col + i, v) for i, v in enumerate(body)]
            self.rows.append((prefix, body))

            part_no = cells[self.start_col] if len(cells) > self.start_col else ""
            if not part_no:
                continue

            child_name = self.pattern.format(col1=part_no, row=r_index, parent=csv_path.stem)
            # Skip the current output and any list produced by this tool (*_bom.csv)
            cands = [p for p in self.index.get(child_name.lower(), [])
                     if p.resolve() != self.out_path
                     and not p.name.lower().endswith("_bom.csv")]
            if not cands:
                continue

            # Same-named files may exist in several directories:
            # prefer the same directory, then the shortest path
            cands.sort(key=lambda p: (0 if p.parent.resolve() == base_dir else 1,
                                      len(p.as_posix()), p.as_posix()))
            if len(cands) > 1:
                self.warnings.append('[warn] "%s" has %d same-named lists; using %s, ignoring %s'
                                     % (child_name, len(cands), cands[0],
                                        ", ".join(str(p) for p in cands[1:])))

            self.expand(cands[0], level + 1, stack)

    # ---- write output ---------------------------------------------
    def write(self, out: Path, root_name: str, root_level: int, excel: bool = False):
        # Unified level column count: use the deepest prefix in the whole tree
        width = max((len(p) for p, _ in self.rows), default=1)
        width = max(width, 1)
        # Body width follows the widest data row so the header never ends short
        body_cols = max((len(body) for _, body in self.rows), default=0)
        body_cols = max(body_cols, COLUMNS - 1)
        target = width + body_cols

        rows = [
            [""] * width + HEADER[1:] + [""] * (body_cols - (COLUMNS - 1)),
            ([str(root_level)] + [""] * (width - 1)
             + [self._convert(self.start_col, root_name)]
             + [""] * (body_cols - 1)),
        ]
        for prefix, body in self.rows:
            # Pad missing level columns on the left of Part No. to keep it vertically aligned
            row = prefix + [""] * (width - len(prefix)) + body
            if len(row) < target:
                row += [""] * (target - len(row))
            rows.append(row)

        if excel:
            self._write_excel(out, rows)
            return
        with out.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.writer(fh, lineterminator="\n")
            writer.writerows(rows)

    @staticmethod
    def _excel_value(value):
        """纯数字写成数值；带前导零的编号仍按文本保留。"""
        if not isinstance(value, str):
            return value
        text = value.strip()
        if not NUMBER_RE.fullmatch(text):
            return value
        integer = text.lstrip("+-").split(".", 1)[0]
        if len(integer) > 1 and integer.startswith("0"):
            return value
        return float(text) if "." in text else int(text)

    @staticmethod
    def _write_excel(out: Path, rows):
        """数字使用数值类型，文本避免被识别成公式。"""
        try:
            from openpyxl import Workbook
        except ImportError as exc:
            raise RuntimeError("Excel 输出需要 openpyxl，请运行 pip install openpyxl") from exc

        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "BOM"
        for row in rows:
            sheet.append([BomBuilder._excel_value(value) for value in row])
        for row in sheet.iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
        workbook.save(out)


app = typer.Typer(add_completion=False,
                  context_settings={"help_option_names": ["-h", "--help"]})


@app.command()
def bom(
    src_file: Annotated[
        Path,
        typer.Argument(help="top-level parts list, e.g. A0001.pdf or reducer.csv"),
    ],
    level: Annotated[
        int,
        typer.Option("-l", "--level",
                     help="level number of the top-level assembly, default 0"),
    ] = 0,
    pattern: Annotated[
        Optional[str],
        typer.Option(
            "-p", "--pattern",
            help="file name rule for sub-lists; available fields: {col1} part number, "
                 "{row} row index (0-based), {parent} parent file name; "
                 "default {col1}.pdf for PDF input, {col1}.csv for CSV input",
        ),
    ] = None,
    page: Annotated[
        int,
        typer.Option("--page",
                     help="BOM table page for PDF input, 1-based; default 0 = auto-detect"),
    ] = 0,
    output: Annotated[
        Optional[Path],
        typer.Option("-o", "--output",
                     help="output file name, default <name>_bom.csv or <name>_bom.xlsx"),
    ] = None,
    excel: Annotated[
        bool,
        typer.Option("--excel", help="write an Excel .xlsx workbook instead of CSV"),
    ] = False,
    col: Annotated[
        int,
        typer.Option("-c", "--col", min=0,
                     help='starting column, 0-based, default 1 (skip the 1st column and start from "Part No.")'),
    ] = START_COL,
    row: Annotated[
        int,
        typer.Option("-r", "--row", min=0,
                     help="starting row, 0-based, default 1 (skip the 1st header row)"),
    ] = START_ROW,
    upper: Annotated[
        Optional[str],
        typer.Option(
            "--upper", metavar="COLS",
            help="comma-separated 0-based CSV columns to write in upper case "
                 "(default: the first column read, i.e. the Part No. column)",
        ),
    ] = None,
    lower: Annotated[
        Optional[str],
        typer.Option(
            "--lower", metavar="COLS",
            help="comma-separated 0-based CSV columns to write in lower case",
        ),
    ] = None,
    max_depth: Annotated[
        int,
        typer.Option("-d", "--max-depth", help="maximum recursion depth, default 30"),
    ] = 30,
) -> None:
    """Recursively generate a hierarchical BOM from a BOM PDF or a parts list CSV
    (output <name>_bom.csv, or <name>_bom.xlsx with --excel)."""
    upper_cols = _col_list(upper) if upper is not None else None
    lower_cols = _col_list(lower) if lower is not None else None
    if upper_cols is None and lower_cols is None:
        upper_cols = [col]               # default: first column read (Part No.)

    src = src_file.expanduser()
    if not src.is_file():
        raise typer.BadParameter("file not found: %s" % src)
    if src.suffix.lower() not in (".pdf", ".csv"):
        raise typer.BadParameter("only .pdf or .csv is supported: %s" % src)

    pattern_value = pattern or ("{col1}.pdf" if src.suffix.lower() == ".pdf" else "{col1}.csv")
    suffix = "_bom.xlsx" if excel else "_bom.csv"
    out = output.expanduser() if output else src.with_name(src.stem + suffix)

    if src.suffix.lower() == ".csv" and col > 0:
        first = load_rows(src)
        if first and len(first[0]) > col and first[0][0] in ("Part No.", "Part Number", "Drawing No."):
            typer.echo('[hint] column 1 of this CSV already looks like "%s"; if the part number is missing '
                       "from the result, add option -c 0" % first[0][0], err=True)

    index = build_index(src.parent)
    builder = BomBuilder(index, pattern_value, max_depth, out, level,
                         start_row=row, start_col=col,
                         upper_cols=upper_cols or (), lower_cols=lower_cols or (),
                         page=page)
    try:
        builder.expand(src, level, [])
    except RuntimeError as exc:
        typer.echo("[error] %s" % exc, err=True)
        raise typer.Exit(code=1)
    builder.write(out, src.stem, level, excel=excel)

    typer.echo("Generated: %s" % out)
    typer.echo("  Top: %s (level %d)" % (src.stem, level))
    typer.echo("  Merged lists: %d, detail rows: %d" % (len(builder.files), len(builder.rows)))
    for warning in builder.warnings:
        typer.echo("  " + warning, err=True)


def main(argv=None) -> int:
    """程序化入口：按命令行方式解析 argv 并执行，返回退出码（mkbom/web.py 使用）。"""
    args = sys.argv[1:] if argv is None else list(argv)
    try:
        app(args, prog_name="mkbom.py")
    except SystemExit as exc:
        code = exc.code
        return 0 if code is None else int(code)
    return 0


if __name__ == "__main__":
    sys.exit(main())
# (Note: content generated by AI)
