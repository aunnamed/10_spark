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


def _find_header(rows):
    """找到 BOM 表头行，返回 (行号, 字段 -> 单元格)；找不到返回 None。"""
    for index, (_, items) in enumerate(rows):
        gap = max(_word_height(items) * 0.7, 6.0)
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
    """用“序号”列的数字作为行锚点，处理名称换行成多行的情况。"""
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
        if value.isdigit():
            anchors.append((word["top"], int(value)))
    anchors.sort()
    if not anchors:
        return []

    # 从编号 1 开始，只保留连续递增的项，避免把标题栏里的数字当成行
    start = next((i for i, item in enumerate(anchors) if item[1] == 1), 0)
    kept = [anchors[start]]
    for item in anchors[start + 1:]:
        if item[1] == kept[-1][1] + 1:
            kept.append(item)

    pitches = [b[0] - a[0] for a, b in zip(kept, kept[1:]) if b[0] > a[0]]
    last_end = kept[-1][0] + max((_median(pitches) if pitches else 0.0) * 3, 40.0)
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


def load_pdf_rows(path: Path, page: int = 0):
    """从 PDF 里识别 BOM 表头并读出数据行，返回与 CSV 相同的二维结构。"""
    try:
        import pdfplumber
    except ImportError as exc:
        raise RuntimeError("缺少依赖 pdfplumber，请先执行 pip install pdfplumber") from exc

    with pdfplumber.open(str(path)) as pdf:
        if page > 0:
            if page > len(pdf.pages):
                raise RuntimeError("PDF 只有 %d 页，没有第 %d 页" % (len(pdf.pages), page))
            pages = [pdf.pages[page - 1]]
        else:
            pages = pdf.pages

        for current in pages:
            try:
                words = current.extract_words(
                    use_text_flow=False, keep_blank_chars=False, extra_attrs=[])
            except TypeError:                      # 兼容旧版本签名
                words = current.extract_words()
            words = [w for w in words if w.get("upright", True) and w["text"].strip()]
            if not words:
                continue

            rows = _group_words_by_row(words)
            found = _find_header(rows)
            if found is None:
                continue

            header_index, mapping = found
            header_bottom = max(w["bottom"] for w in rows[header_index][1])
            columns = _column_layout(mapping)
            bands = _id_row_bands(words, columns, header_bottom) \
                or _y_row_bands(words, columns, header_bottom)
            data = _rows_from_bands(words, columns, bands, header_bottom)
            return [list(PDF_HEADER_ROW)] + data

    raise BomTableNotFound("未在 PDF 中找到 BOM 表头（序号/代号/名称/数量…）：%s" % path)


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
    try:
        builder.write(out, src.stem, args.level, excel=args.excel)
    except RuntimeError as exc:
        print("[error] %s" % exc, file=sys.stderr)
        return 1

    print("Generated: %s" % out)
    print("  Top: %s (level %d)" % (src.stem, args.level))
    print("  Merged lists: %d, detail rows: %d" % (len(builder.files), len(builder.rows)))
    for w in builder.warnings:
        print("  " + w, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
# (Note: content generated by AI)
