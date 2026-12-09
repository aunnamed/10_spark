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

import argparse
import csv
import os
import re
import sys
from pathlib import Path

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

# 序号可能是纯数字，也可能是 D1、D2 这类带前缀的编号
_ID_RE = re.compile(r"[A-Za-z]{0,3}\d{1,3}")

# 常见单位：PDF 文本层有时把单位和备注文字并成一个词，需要从备注里剥出来
_UNIT_TOKENS = ("个", "件", "套", "pcs", "pc", "g", "kg", "mg", "mm", "cm", "m",
                "ml", "l", "卷", "根", "条", "块", "片")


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
            raise argparse.ArgumentTypeError(
                "expected comma-separated integers, got %r" % text)
        if col < 0:
            raise argparse.ArgumentTypeError("column indexes must be 0 or greater")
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


def _group_words_by_row(words):
    """按词的中心 y 分行，返回 [(中心 y, [词...]), ...]，从上到下。"""
    if not words:
        return []
    tol = max(_word_height(words) * 0.6, 2.0)
    rows = []
    for word in sorted(words, key=lambda w: (w["top"] + w["bottom"]) / 2):
        center = (word["top"] + word["bottom"]) / 2
        if rows and abs(center - rows[-1][0]) <= tol:
            rows[-1][1].append(word)
        else:
            rows.append([center, [word]])
    for _, items in rows:
        items.sort(key=lambda w: w["x0"])
    return rows


def _merge_cells(words, gap):
    """把同一行中紧挨着的词合并成一个表头单元格。"""
    cells = []
    for word in sorted(words, key=lambda w: w["x0"]):
        if cells and word["x0"] - cells[-1]["x1"] <= gap:
            cell = cells[-1]
            cell["text"] += word["text"]
            cell["x1"] = max(cell["x1"], word["x1"])
            cell["top"] = min(cell["top"], word["top"])
            cell["bottom"] = max(cell["bottom"], word["bottom"])
        else:
            cells.append({
                "text": word["text"], "x0": word["x0"], "x1": word["x1"],
                "top": word["top"], "bottom": word["bottom"],
            })
    return cells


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


def _find_header(rows):
    """找到 BOM 表头行，返回 (行号, 字段 -> 单元格)；找不到返回 None。"""
    for index, (_, items) in enumerate(rows):
        # 表头词本身通常已完整，只有被拆开的字才需要合并；阈值必须小于列间距，
        # 否则“序号/零件号”“数量/单位/备注”会被粘成一个单元格
        gap = max(_word_height(items) * 0.25, 1.5)
        mapping = {}
        for cell in _merge_cells(items, gap):
            field = _match_field(cell["text"])
            if field and field not in mapping:
                mapping[field] = cell
        # 至少要有“代号”加上另外两个字段，避免把正文里的字误判成表头
        if "part" in mapping and len(mapping) >= 3:
            return index, mapping
    return None


def _column_layout(mapping):
    """按表头单元格的中心确定各列区间，用于把数据词归列。"""
    columns = []
    for field in HEADER_FIELDS:
        cell = mapping.get(field)
        if cell is None:
            continue
        columns.append({
            "field": field,
            "x0": cell["x0"], "x1": cell["x1"],
            "center": (cell["x0"] + cell["x1"]) / 2,
        })
    columns.sort(key=lambda item: item["center"])
    for index, column in enumerate(columns):
        # 最右列的备注文字常比表头宽，向右多留一些空间，避免被截断
        column["left"] = ((columns[index - 1]["center"] + column["center"]) / 2
                          if index > 0 else column["x0"] - 2.0)
        column["right"] = ((column["center"] + columns[index + 1]["center"]) / 2
                           if index + 1 < len(columns) else column["x1"] + 60.0)
    return columns


def _field_at(x: float, columns):
    for column in columns:
        if column["left"] <= x < column["right"]:
            return column["field"]
    return None


def _join_words(words) -> str:
    """按阅读顺序拼接同一单元格内的词，中文直接相连、英文按空格分开。"""
    if not words:
        return ""
    tol = max(_word_height(words) * 0.6, 2.0)
    lines = []
    for word in sorted(words, key=lambda w: (w["top"] + w["bottom"]) / 2):
        center = (word["top"] + word["bottom"]) / 2
        if lines and abs(center - lines[-1][0]) <= tol:
            lines[-1][1].append(word)
        else:
            lines.append([center, [word]])

    parts = []
    for _, items in lines:
        items.sort(key=lambda w: w["x0"])
        text = ""
        for word in items:
            piece = word["text"].strip()
            if not piece:
                continue
            if (text and text[-1].isascii() and text[-1].isalnum()
                    and piece[0].isascii() and piece[0].isalnum()):
                text += " "
            text += piece
        if text:
            parts.append(text)
    return " ".join(parts)


def _id_row_bands(words, columns, header_bottom):
    """用“序号”列的编号作为行锚点，处理名称换行成多行的情况。"""
    id_column = next((c for c in columns if c["field"] == "id"), None)
    if id_column is None:
        return []
    anchors = []
    for word in words:
        if word["top"] <= header_bottom:
            continue
        center = (word["x0"] + word["x1"]) / 2
        if not (id_column["left"] <= center < id_column["right"]):
            continue
        value = _norm(word["text"])
        if _ID_RE.fullmatch(value):
            anchors.append((word["top"], value))
    anchors.sort(key=lambda item: item[0])
    if not anchors:
        return []

    # 同一行的编号可能被拆成多个词，按 y 去重
    kept = []
    for item in anchors:
        if kept and abs(item[0] - kept[-1][0]) < 2.0:
            continue
        kept.append(item)

    # 编号允许跳号（如 23 后接 25、数字后接 D1）；只丢弃与上一行间距异常大的
    # 零散数字，避免把标题栏、页码当成明细行
    pitches = [b[0] - a[0] for a, b in zip(kept, kept[1:]) if b[0] > a[0]]
    pitch = _median(pitches)
    limit = max(pitch * 6, 150.0) if pitch else float("inf")
    filtered = [kept[0]]
    for item in kept[1:]:
        if item[0] - filtered[-1][0] <= limit:
            filtered.append(item)
    kept = filtered

    last_end = kept[-1][0] + max(pitch * 3, 40.0)
    bands = []
    for index, (top, _) in enumerate(kept):
        bands.append((top, kept[index + 1][0] if index + 1 < len(kept) else last_end))
    return bands


def _y_row_bands(words, columns, header_bottom):
    """没有“序号”列时按纵向间距聚类成行。"""
    left, right = columns[0]["left"], columns[-1]["right"]
    table_words = [w for w in words if w["bottom"] > header_bottom
                   and left <= (w["x0"] + w["x1"]) / 2 <= right]
    if not table_words:
        return []
    height = _word_height(table_words)
    bands = []
    start = None
    previous = None
    for word in sorted(table_words, key=lambda w: (w["top"] + w["bottom"]) / 2):
        center = (word["top"] + word["bottom"]) / 2
        if previous is None or center - previous > height * 1.6:
            if start is not None:
                bands.append((start, word["top"]))
            start = word["top"]
        previous = center
    if start is not None:
        bands.append((start, max(w["bottom"] for w in table_words) + 2.0))
    return bands


def _rows_from_bands(words, columns, bands, header_bottom):
    rows = []
    for start, end in bands:
        cells = {field: [] for field in HEADER_FIELDS}
        for word in words:
            if word["bottom"] <= header_bottom:
                continue
            center = (word["top"] + word["bottom"]) / 2
            if not (start <= center < end):
                continue
            field = _field_at((word["x0"] + word["x1"]) / 2, columns)
            if field:
                cells[field].append(word)
        row = [_join_words(cells[field]) for field in HEADER_FIELDS]
        if any(row):
            rows.append(row)
    return rows


def _clean_row(raw_row):
    """去除单元格内多余空白/换行，过滤 None。"""
    cells = []
    for c in raw_row:
        if c is None:
            cells.append("")
            continue
        # 合并单元格/跨行续行有时用 \n 拼接，改成空格
        cells.append(re.sub(r"\s+", " ", str(c)).strip())
    return cells


def _is_bom_header(raw_row):
    """判断一行是否长得像 BOM 表头（含 part 字段 + 至少 3 个字段）。"""
    mapping = {}
    for cell in raw_row:
        if not cell:
            continue
        field = _match_field(str(cell))
        if field and field not in mapping:
            mapping[field] = str(cell)
    return "part" in mapping and len(mapping) >= 3


def _align_table_to_fields(header_row, data_rows):
    """用表头别名确定列 -> HEADER_FIELDS 的映射，补齐缺失列。"""
    mapping = {}           # field -> 该 field 在本表头里出现的最左列下标
    for col_idx, cell in enumerate(header_row):
        if not cell:
            continue
        field = _match_field(str(cell))
        if field and field not in mapping:
            mapping[field] = col_idx

    table_cols = len(header_row)
    out = []
    for row in [header_row] + data_rows:
        row = _clean_row(row)
        if len(row) < table_cols:
            row = row + [""] * (table_cols - len(row))
        out_row = []
        for field in HEADER_FIELDS:
            if field in mapping:
                out_row.append(row[mapping[field]])
            else:
                out_row.append("")
        out.append(out_row)
    return out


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


def _collect_data_rows_for_header(header_info, word_rows):
    """
    基于单个 BOM 表头，从 word_rows 中提取数据行。

    只取 x 在 header_info["x_range"] 内、y 低于 header_bottom 的词，
    用相邻表头词中心的中点作为硬列边界归属。

    遇到连续 N 个 word_rows 都没有 in-range 词时停止——这是 Creo 常见的
    同一页面内嵌多套搜索文本层（一套在正常 y 范围，一套在页底），
    中间有大段 y 空隙。
    """
    mapping = header_info["mapping"]
    x_min, x_max = header_info["x_range"]
    header_bottom = header_info["header_bottom"]
    header_row_idx = header_info["row_index"]
    col_bins = _column_bins(mapping)   # [(left, right, field), ...]

    # 计算一个合理的行间距（用表头词高度估算）
    header_word_heights = [w["bottom"] - w["top"] for w in mapping.values()]
    typical_row_pitch = max(_median(header_word_heights) * 2.0, 15.0)
    # 最大允许的 y 空隙：超过这个就认为续表断开了
    max_y_gap = typical_row_pitch * 6
    # 连续多少个空 word_rows 就放弃
    empty_run_limit = 5

    data = []
    empty_run = 0
    last_data_y = None
    for yi in range(header_row_idx + 1, len(word_rows)):
        cy, rwords = word_rows[yi]
        if cy <= header_bottom + 2:
            continue
        # 停止条件 1：碰到同一列区域内的另一个 BOM 表头。
        # 只考虑落在本表 x 范围内的词——否则会被同一页另一套搜索文本层
        # （例如 Creo 在负坐标输出的页外底表）的表头误触发，
        # 导致本表在 D4/D5 之间被腰斩，丢失后半段数据。
        m2 = {}
        for ww in rwords:
            if not (x_min <= ww["x0"] and ww["x1"] <= x_max):
                continue
            f2 = _match_field(ww["text"])
            if f2 and f2 not in m2:
                m2[f2] = ww
        if "part" in m2 and len(m2) >= 3:
            break

        # 停止条件 2：y 间隙过大
        if last_data_y is not None and cy - last_data_y > max_y_gap:
            break

        cells = {f: [] for f in HEADER_FIELDS}
        for w in sorted(rwords, key=lambda w: w["x0"]):
            # 按词中心判定是否属于本表 x 范围——备注文字常比表头宽，
            # 不能要求整个词都落在 x_range 内
            cx = (w["x0"] + w["x1"]) / 2
            if not (x_min <= cx < x_max):
                continue
            wx = (w["x0"] + w["x1"]) / 2
            # 用 word center 落在哪个 bin 来归属
            assigned = False
            for left, right, f in col_bins:
                if left <= wx < right:
                    cells[f].append(w["text"])
                    assigned = True
                    break
            if not assigned:
                for left, right, f in col_bins:
                    if left <= w["x0"] < right or left < w["x1"] <= right:
                        cells[f].append(w["text"])
                        break

        row_vals = [" ".join(cells[f]).strip() for f in HEADER_FIELDS]
        if any(v for v in row_vals):
            data.append(row_vals)
            empty_run = 0
            last_data_y = cy
        else:
            empty_run += 1
            if empty_run >= empty_run_limit:
                break
    return data


def _score_table(mapping, data_rows):
    """给一张表打分，越高越好。"""
    # 1. 字段完整性（最多 6 分）
    s_fields = sum(1 for f in HEADER_FIELDS if f in mapping)
    # 2. 行数（越多越好，封顶 50）
    s_rows = min(len(data_rows), 50) / 50.0
    # 3. 数量列有实际数字的行数比例（排除 qty 全空的无效表）
    qty_filled = sum(1 for r in data_rows if r[3] and re.search(r"\d", r[3]))
    s_qty = qty_filled / max(len(data_rows), 1)
    # 4. 零件号列有值的行数比例
    part_filled = sum(1 for r in data_rows if r[1])
    s_part = part_filled / max(len(data_rows), 1)
    # 5. 序号列有值的行数比例
    id_filled = sum(1 for r in data_rows if r[0])
    s_id = id_filled / max(len(data_rows), 1)
    return (s_fields * 3 + s_rows + s_qty * 3 + s_part * 2 + s_id)


def _fix_name_qty_split(name_val, qty_val):
    """
    修复名称尾数字被拆到 qty 列的情况。

    例如 bom_only.pdf off-page 表里 CHASSIS-ASSY1 是一个 PDF 词但最后
    那个数字属于 qty。当 qty 列实际是空时，把 name 尾部的数字移过去。
    同时处理：qty 列被混入了英文字（如 LOCKE1R 应该是 '1'）、
    part 列尾部粘了 name 文字（如 3K20-1668-JXCABLE 里的 CABLE）。
    """
    name_fixed, qty_fixed = name_val, qty_val
    if not name_fixed:
        return name_fixed, qty_fixed

    # 1) name 尾紧跟独立数字 → 移到 qty（qty 空时优先）
    m = re.search(r"^(.+?)(\d{1,3})$", name_fixed)
    if m and not qty_fixed:
        name_fixed = m.group(1).rstrip(" -_")
        qty_fixed = m.group(2)

    # 2) qty 列混了英文单词（如 LOCKE1R、ARM-ASSY 1）→ 提取数字
    if qty_fixed and not re.match(r"^\d+$", qty_fixed):
        # qty 里有数字 + 其他字符 → 把非数字去掉，保留数字
        digits = re.findall(r"\d+", qty_fixed)
        if digits:
            qty_fixed = digits[0]
        else:
            # 纯中文（如 D3/D4 的 '书'）→ 保持，交给 _fix_cjk_qty_swap
            pass

    return name_fixed, qty_fixed


def _fix_cjk_qty_swap(name_val, qty_val):
    """
    修复 D3/D4 风格：名称列末尾是单个汉字（被当成"书"）而 qty 列是
    数字 1。这是 Creo 把 '指示书 1' 拆成 '指示1 书' 后放错列。

    模式：name 末尾 1-2 个汉字 + qty 是 '书' 或其他中文 → 交换
          name 里还嵌着一个数字 '1' → 把数字抽出来当 qty
    """
    if not name_val or not qty_val:
        return name_val, qty_val
    # qty 是纯中文（无数字），name 末尾有中文 → 可能交换了
    if re.match(r"^[\u4e00-\u9fff]{1,3}$", qty_val):
        # 尝试从 name 里找嵌在末尾的数字
        m = re.search(r"^(.+?\D)(\d{1,3})$", name_val)
        if m:
            return m.group(1), m.group(2)  # name 末尾带数字，把数字抽去 qty
    return name_val, qty_val


def _noise_score(row):
    """
    估计一行的噪声程度（越高越像噪声）：
    - 所有内容挤在一列（特别是 comment 列）
    - 序号列是乱码（反向英文等）
    """
    # 全空跳过
    if not any(row):
        return 100
    filled_cols = [i for i, v in enumerate(row) if v]
    if not filled_cols:
        return 100
    # 如果只有 comment 列有内容 → 噪声
    if filled_cols == [5]:
        return 80
    # 如果只有 id 列有内容且是单个乱码词 → 噪声
    if filled_cols == [0]:
        text = row[0]
        # 反转英文特征
        if re.search(r"[a-zA-Z]", text):
            # 检查是否像反转文本（所有英文单词长度 < 3 或单词开头是小写）
            words = text.split()
            if all(len(w) < 5 and w[0].islower() for w in words if re.search(r"[a-zA-Z]", w)):
                return 70
        # 长度很短的数字可能也是噪声
        if re.match(r"^[a-z]+$", text):
            return 60
    return 0


def _row_quality(row):
    """
    估计一行数据“干净”的程度，越高越可信。用于去重时择优。

    干净的标志：part 是规整的零件号、name 是正常英文/中文名、qty 是纯数字。
    脏的标志：name 为空而 part 尾部粘了名称（如 AAB001-M4L12BOLT）、
    name 像 Creo 文件名（aab020-m3l4.4prt）、qty 缺失。
    """
    id_v, part, name, qty = row[0], row[1], row[2], row[3]
    score = 0.0
    # 1) part 有值 + 规整（字母数字加连字符/下划线）
    if part:
        if re.match(r"^[A-Za-z0-9][A-Za-z0-9\-_.]*$", part):
            score += 3
            # 常规零件号不会把英文单词粘在末尾（无连字符的长英文尾）
            if re.search(r"[A-Z]{3,}$", part) and "-" not in part[-6:]:
                score -= 2
        else:
            score += 1
    # 2) name 有值 + 不是文件名垃圾
    if name:
        if re.search(r"\.(prt|asm|dwg)$", name, re.I):
            score -= 3               # Creo 文件名，不是名称
        elif re.search(r"[A-Za-z\u4e00-\u9fff]", name):
            score += 4
            if name.islower() and "-" in name and not name.replace("-", "").isalpha():
                score -= 1
    else:
        score -= 1                   # name 空，可能被粘进 part
    # 3) qty 是纯数字且有值
    if qty:
        if re.match(r"^\d+$", qty):
            score += 2
        else:
            score -= 1
    return score


def _dedupe_bom_rows(rows):
    """
    去重：同一张表可能被多个 x_range 提取（如 Creo 同时输出页内视觉表
    和页外完整底表），产生重复的序号行。按序号去重，保留 _row_quality
    最高的一行——这能自动淘汰“part 粘连 name / name 是文件名”的脏行。
    """
    seen = {}
    for row in rows:
        id_val = row[0].strip()
        if id_val:
            key = (id_val,)
        else:
            key = ("", row[1].strip())
            if not key[1]:
                continue

        if key not in seen:
            seen[key] = row
        else:
            if _row_quality(row) > _row_quality(seen[key]):
                seen[key] = row
    return list(seen.values())


def _clean_name(name_val, qty_val):
    """
    清理名称列里的 Creo 文件名垃圾，如 aab020-m3l4.4prt。
    返回 (name, qty)；能从中救出的数量回填到 qty。
    """
    if not name_val:
        return name_val, qty_val
    # 形如 xxx-yyy.prt / .asm：取主干，末端数字可能是被并进来的数量
    m = re.match(r"^(.+?)\.(prt|asm|dwg)$", name_val, re.I)
    if m:
        stem = m.group(1)
        # stem 末尾可能多带了一个重复的数量数字（.4prt 来自 '4'），先去掉
        if not qty_val:
            mm = re.search(r"(\d)$", stem)
            if mm:
                qty_val = mm.group(1)
        name_val = stem
    return name_val, qty_val


def _post_process_rows(data_rows):
    """对所有提取到的数据行做后处理修复。"""
    fixed = []
    for row in data_rows:
        # 噪声行直接丢弃
        if _noise_score(row) >= 60:
            continue
        row = list(row)

        # part 列尾部粘了英文单词（3K20-1668-JXCABLE → 3K20-1668-JX + CABLE）
        # 模式：part 以 -[A-Z]{4,} 结尾（像零件名）
        if row[1] and row[2] == "":
            m = re.match(r"^(.+?)(-[A-Z]{4,})$", row[1])
            if m:
                row[1] = m.group(1)
                row[2] = m.group(2).lstrip("-")
            else:
                # 无连字符粘连：AAB001-M4L12BOLT → AAB001-M4L12 + BOLT
                # 仅当尾部是纯大写字母（≥3）且前面紧接数字时拆分
                m2 = re.match(r"^(.+?\d)([A-Z]{3,})$", row[1])
                if m2:
                    row[1] = m2.group(1)
                    row[2] = m2.group(2)

        # 清理 name 里的 .prt/.asm 文件名垃圾
        row[2], row[3] = _clean_name(row[2], row[3])

        # 零件号末尾的单字母被拆进名称列：AAE002-D16T1 + "C RINGS" →
        # AAE002-D16T1C + "RINGS"。仅当零件号以数字结尾、名称以“单字母+空格”开头时处理。
        if row[1] and re.search(r"\d$", row[1]):
            mm = re.match(r"^([A-Z])\s+([A-Z][A-Z\s\-]+)$", row[2])
            if mm:
                row[1] = row[1] + mm.group(1)
                row[2] = mm.group(2).strip()

        # 修复 name → qty 数字错位
        row[2], row[3] = _fix_name_qty_split(row[2], row[3])
        row[2], row[3] = _fix_cjk_qty_swap(row[2], row[3])

        # qty 列还有非数字（如 'ARM-ASSY'）→ 清空（qty 不能是零件名）
        if row[3] and not re.match(r"^\d+$", row[3]):
            # 如果包含英文字母且没数字 → 清掉
            if re.match(r"^[a-zA-Z\-_ ]+$", row[3]):
                row[3] = ""
            elif re.search(r"[a-zA-Z]", row[3]) and re.search(r"\d", row[3]):
                # 有字母也有数字 → 提取数字
                digits = re.findall(r"\d+", row[3])
                if digits:
                    row[3] = digits[0]

        # 单位被文本层并到备注词头（如“个线缆图中未表示”）：
        # 单位列空且备注以已知单位开头时，把前缀剥到单位列
        if not row[4] and row[5]:
            for unit in _UNIT_TOKENS:
                if row[5].startswith(unit):
                    row[4] = unit
                    row[5] = row[5][len(unit):].strip()
                    break

        fixed.append(row)
    return fixed


def _pdf_words(page, x_tol: float = 3.0, y_tol: float = 3.0):
    """
    提取一页的搜索文本词，行为与 pdfplumber.extract_words 对齐。

    PyMuPDF 的 get_text("words") 会丢掉页面外的文字，而 Creo 常在负坐标
    输出完整底表；get_texttrace() 能拿到全部字符（含不可见文字层）。
    这里按“横排字符 → 聚行 → 行内按间距切词”重建词表：
    - wmode=1（竖排）或带旋转的 span 丢弃，等价于 upright 过滤；
    - 行内相邻字符间隙超过 x_tol 时切开，默认 3pt。
    """
    chars = []
    for span in page.get_texttrace():
        if span.get("wmode", 0) != 0:
            continue
        if abs(span.get("dir", (1.0, 0.0))[1]) > 1e-3:
            continue
        for code, _gid, _origin, bbox in span["chars"]:
            ch = chr(code)
            if not ch.strip():
                continue
            x0, y0, x1, y1 = bbox
            chars.append((y0, x0, x1, y1, ch))

    # 按 top 聚成行：与行首字符 top 相差不超过 y_tol 视为同一行
    chars.sort(key=lambda c: (c[0], c[1]))
    lines = []
    for item in chars:
        if lines and item[0] - lines[-1][0][0] <= y_tol:
            lines[-1].append(item)
        else:
            lines.append([item])

    words = []
    for line in lines:
        line.sort(key=lambda c: c[1])
        cur = None
        prev_x1 = None
        for y0, x0, x1, y1, ch in line:
            if cur is not None and x0 - prev_x1 <= x_tol:
                cur["text"] += ch
                cur["x1"] = max(cur["x1"], x1)
                cur["top"] = min(cur["top"], y0)
                cur["bottom"] = max(cur["bottom"], y1)
            else:
                cur = {"text": ch, "x0": x0, "x1": x1,
                       "top": y0, "bottom": y1}
                words.append(cur)
            prev_x1 = x1
    return words


def load_pdf_rows(path: Path, page: int = 0):
    """
    从 PDF 中提取 BOM 表（PyMuPDF 读取文字层），支持：
    - Creo 方案（曲线 + 搜索文本），用搜索文本的 x 坐标作为列锚点，
      再用表头的 x 范围隔离不同的 BOM 表（Creo 常在负坐标输出完整底表）
    - 一页多列长表（多表头）、多页续表，按阅读顺序合并并去重
    - 自动修复：名称尾数字错位到 qty 列、Creo D3/D4 风格 CJK 互换、噪声过滤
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
            rect = current.rect
            page_bbox = (rect.x0, rect.y0, rect.x1, rect.y1)

            # 取所有搜索文本，不过滤负坐标（Creo 常在负 x 输出完整底表）
            words = _pdf_words(current)
            if not words:
                continue

            headers, word_rows = _find_all_bom_headers(words)
            if not headers:
                continue

            # 为每个表头收集数据行，并按“页内 / 页外（图框外）”分组。
            # 要求：无视图框外的表。Creo 常在负坐标或图框外再输出一张完整底表，
            # 它与页内视觉表是同一张 BOM 的不同编号，混用会产生重复/错位。
            # 因此只要页内存在 BOM 表，就完全忽略页外的表；
            # 仅当页内一张 BOM 表都没有时，才退回页外表兜底。
            in_page = []
            off_page = []
            for h in headers:
                data = _collect_data_rows_for_header(h, word_rows)
                if len(data) < 2:
                    continue
                # 页内/页外判定用表头词自身的 x 范围，不能用扩展后的 x_range
                # （备注列右扩 100pt 会把负坐标的底表右边界顶进正坐标）
                hx0 = min(w["x0"] for w in h["mapping"].values())
                hx1 = max(w["x1"] for w in h["mapping"].values())
                overlaps = (hx1 > page_bbox[0]) and (hx0 < page_bbox[2])
                (in_page if overlaps else off_page).append((h, data))

            def _layer_rows(tables):
                rows = []
                for _h, data in tables:
                    rows.extend(data)
                return rows

            if in_page:
                # 页内表优先，图框外一律不看
                all_data.extend(_layer_rows(in_page))
            elif off_page:
                # 兜底：整页没有任何页内 BOM 表时，才使用图框外的底表
                all_data.extend(_layer_rows(off_page))

        if all_data:
            all_data = _post_process_rows(all_data)
            all_data = _dedupe_bom_rows(all_data)
            return [list(PDF_HEADER_ROW)] + all_data
    finally:
        doc.close()

    raise BomTableNotFound(
        "未在 PDF 中找到 BOM 表头（序号/代号/名称/数量…）：%s" % path)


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


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="mkbom.py",
        description="Recursively generate a hierarchical BOM from a BOM PDF or a parts list CSV "
                    "(output <name>_bom.csv, or <name>_bom.xlsx with --excel)",
    )
    parser.add_argument("src_file", help="top-level parts list, e.g. A0001.pdf or reducer.csv")
    parser.add_argument("-l", "--level", type=int, default=0,
                        help="level number of the top-level assembly, default 0")
    parser.add_argument("-p", "--pattern", default=None,
                        help="file name rule for sub-lists; available fields: {col1} part number, "
                             "{row} row index (0-based), {parent} parent file name; "
                             "default {col1}.pdf for PDF input, {col1}.csv for CSV input")
    parser.add_argument("--page", type=int, default=0,
                        help="BOM table page for PDF input, 1-based; default 0 = auto-detect")
    parser.add_argument("-o", "--output", default=None,
                        help="output file name, default <name>_bom.csv or <name>_bom.xlsx")
    parser.add_argument("--excel", action="store_true",
                        help="write an Excel .xlsx workbook instead of CSV")
    parser.add_argument("-c", "--col", type=int, default=START_COL,
                        help="starting column, 0-based, default 1 (skip the 1st column and start from \"Part No.\")")
    parser.add_argument("-r", "--row", type=int, default=START_ROW,
                        help="starting row, 0-based, default 1 (skip the 1st header row)")
    parser.add_argument("--upper", type=_col_list, default=None, metavar="COLS",
                        help="comma-separated 0-based CSV columns to write in upper case "
                             "(default: the first column read, i.e. the Part No. column)")
    parser.add_argument("--lower", type=_col_list, default=None, metavar="COLS",
                        help="comma-separated 0-based CSV columns to write in lower case")
    parser.add_argument("-d", "--max-depth", type=int, default=30,
                        help="maximum recursion depth, default 30")
    args = parser.parse_args(argv)

    if args.col < 0 or args.row < 0:
        parser.error("--col and --row must be 0 or greater")

    upper_cols, lower_cols = args.upper, args.lower
    if upper_cols is None and lower_cols is None:
        upper_cols = [args.col]           # default: first column read (Part No.)

    src = Path(args.src_file).expanduser()
    if not src.is_file():
        parser.error("file not found: %s" % src)
    if src.suffix.lower() not in (".pdf", ".csv"):
        parser.error("only .pdf or .csv is supported: %s" % src)

    pattern = args.pattern or ("{col1}.pdf" if src.suffix.lower() == ".pdf" else "{col1}.csv")
    suffix = "_bom.xlsx" if args.excel else "_bom.csv"
    out = Path(args.output).expanduser() if args.output else src.with_name(src.stem + suffix)

    if src.suffix.lower() == ".csv" and args.col > 0:
        first = load_rows(src)
        if first and len(first[0]) > args.col and first[0][0] in ("Part No.", "Part Number", "Drawing No."):
            print('[hint] column 1 of this CSV already looks like "%s"; if the part number is missing '
                  "from the result, add option -c 0" % first[0][0], file=sys.stderr)

    index = build_index(src.parent)
    builder = BomBuilder(index, pattern, args.max_depth, out, args.level,
                         start_row=args.row, start_col=args.col,
                         upper_cols=upper_cols or (), lower_cols=lower_cols or (),
                         page=args.page)
    try:
        builder.expand(src, args.level, [])
    except RuntimeError as exc:
        print("[error] %s" % exc, file=sys.stderr)
        return 1
    builder.write(out, src.stem, args.level, excel=args.excel)

    print("Generated: %s" % out)
    print("  Top: %s (level %d)" % (src.stem, args.level))
    print("  Merged lists: %d, detail rows: %d" % (len(builder.files), len(builder.rows)))
    for w in builder.warnings:
        print("  " + w, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
# (Note: content generated by AI)
