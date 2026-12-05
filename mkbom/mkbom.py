#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mkbom — Recursively expands a single-level parts list CSV to generate a hierarchical BOM table.

Usage
----
    python ./mkbom.py reducer.csv            # Generate reducer_bom.csv, top level number 0
    python ./mkbom.py reducer.csv -l 2       # Generate reducer_bom.csv, top level number 2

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
import sys
from pathlib import Path

HEADER = ["Level", "Part No.", "Name", "Qty", "Unit", "Comment"]
COLUMNS = len(HEADER)

START_ROW = 1          # 0-based: skip the header row
START_COL = 1          # 0-based: start from col1 (Part No.)

ENCODINGS = ("utf-8-sig", "gbk", "gb18030", "utf-8", "big5")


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


def load_rows(path: Path):
    """Try the common encodings one by one to read the CSV."""
    for enc in ENCODINGS:
        try:
            with path.open("r", encoding=enc, newline="") as fh:
                return _clean(list(csv.reader(fh)))
        except UnicodeDecodeError:
            continue
    raise SystemExit("[error] cannot detect encoding: %s (please save as UTF-8 or GBK)" % path)


def build_index(root: Path):
    """Scan the directory once and build a filename (lowercase) -> [paths] index."""
    index = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for fn in sorted(filenames):
            if fn.lower().endswith(".csv"):
                index.setdefault(fn.lower(), []).append(Path(dirpath) / fn)
    return index


class BomBuilder:
    def __init__(self, index, pattern, max_depth, out_path: Path, root_level,
                 start_row=START_ROW, start_col=START_COL,
                 upper_cols=(), lower_cols=()):
        self.index = index
        self.pattern = pattern
        self.max_depth = max_depth
        self.out_path = out_path.resolve()
        self.root_level = root_level
        self.start_row = start_row
        self.start_col = start_col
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

        rows = load_rows(csv_path)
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
    def write(self, out: Path, root_name: str, root_level: int):
        # Unified level column count: use the deepest prefix in the whole tree
        width = max((len(p) for p, _ in self.rows), default=1)
        width = max(width, 1)
        # Body width follows the widest data row so the header never ends short
        body_cols = max((len(body) for _, body in self.rows), default=0)
        body_cols = max(body_cols, COLUMNS - 1)
        target = width + body_cols

        header = [""] * width + HEADER[1:] + [""] * (body_cols - (COLUMNS - 1))
        root_row = ([str(root_level)] + [""] * (width - 1)
                    + [self._convert(self.start_col, root_name)]
                    + [""] * (body_cols - 1))

        with out.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.writer(fh, lineterminator="\n")
            writer.writerow(header)
            writer.writerow(root_row)
            for prefix, body in self.rows:
                # Pad missing level columns on the left of Part No. to keep it vertically aligned
                row = prefix + [""] * (width - len(prefix)) + body
                if len(row) < target:
                    row += [""] * (target - len(row))
                writer.writerow(row)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="mkbom.py",
        description="Recursively generate a hierarchical BOM from parts list CSVs (output <name>_bom.csv)",
    )
    parser.add_argument("csv_file", help="top-level parts list, e.g. reducer.csv")
    parser.add_argument("-l", "--level", type=int, default=0,
                        help="level number of the top-level assembly, default 0")
    parser.add_argument("-p", "--pattern", default="{col1}.csv",
                        help="file name rule for sub-lists; available fields: {col1} part number, "
                             "{row} row index (0-based), {parent} parent file name; default {col1}.csv")
    parser.add_argument("-o", "--output", default=None,
                        help="output file name, default <name>_bom.csv")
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

    src = Path(args.csv_file).expanduser()
    if not src.is_file():
        parser.error("file not found: %s" % src)

    out = Path(args.output).expanduser() if args.output else src.with_name(src.stem + "_bom.csv")

    if args.col > 0:
        first = load_rows(src)
        if first and len(first[0]) > args.col and first[0][0] in ("Part No.", "Part Number", "Drawing No."):
            print('[hint] column 1 of this CSV already looks like "%s"; if the part number is missing '
                  "from the result, add option -c 0" % first[0][0], file=sys.stderr)

    index = build_index(src.parent)
    builder = BomBuilder(index, args.pattern, args.max_depth, out, args.level,
                         start_row=args.row, start_col=args.col,
                         upper_cols=upper_cols or (), lower_cols=lower_cols or ())
    builder.expand(src, args.level, [])
    builder.write(out, src.stem, args.level)

    print("Generated: %s" % out)
    print("  Top: %s (level %d)" % (src.stem, args.level))
    print("  Merged lists: %d, detail rows: %d" % (len(builder.files), len(builder.rows)))
    for w in builder.warnings:
        print("  " + w, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
# (Note: content generated by AI)
