"""比较两个 CSV/XLSX BOM 文件的内容，不比较字体、颜色等格式。"""

from __future__ import annotations

import csv
import difflib
import html
import sys
from collections import deque
from datetime import date, datetime, time
from pathlib import Path
from typing import Annotated, Optional

import typer

ENCODINGS = ("utf-8-sig", "gbk", "gb18030", "utf-8", "big5")
SUPPORTED_SUFFIXES = {".csv", ".xlsx", ".xlsm"}

# 零件号列的备选表头，与 mkbom 的 HEADER_ALIASES["part"] 保持一致
PART_KEY_ALIASES = ("代号", "零件号", "图号", "零件代号", "partno", "partnumber")


def _column_letter(number: int) -> str:
    """把 1 开始的列号转成 Excel 列字母，避免仅为格式化地址导入 openpyxl。"""
    letters = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _text(value) -> str:
    """统一 CSV 与 Excel 的单元格表示，避免数字 1 与文本 1 被误判。

    去掉首尾空白：导出表格常用空格或换行填充“空白”单元格，
    这些不可见字符不应被当成内容差异。
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else format(value, ".15g")
    return str(value).replace("\r\n", "\n").replace("\r", "\n").strip()


def _trim(rows) -> list[list[str]]:
    """去掉末尾空白行列，避免仅由格式产生的使用区域影响比较。"""
    result = [[_text(value) for value in row] for row in rows]
    while result and not any(result[-1]):
        result.pop()
    width = max((len(row) for row in result), default=0)
    while width and all(len(row) < width or not row[width - 1] for row in result):
        width -= 1
    return [row[:width] + [""] * (width - len(row)) for row in result]


def _load_csv(path: Path) -> dict[str, list[list[str]]]:
    for encoding in ENCODINGS:
        try:
            with path.open("r", encoding=encoding, newline="") as handle:
                return {"CSV": _trim(csv.reader(handle))}
        except UnicodeDecodeError:
            continue
    raise ValueError(f"无法识别 CSV 编码，请另存为 UTF-8 或 GBK：{path}")


def _load_excel(path: Path) -> dict[str, list[list[str]]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise RuntimeError("读取 Excel 需要 openpyxl，请运行 pip install openpyxl") from exc

    # 比较公式本身而非缓存结果，避免文件未由 Excel 重算时读到空值
    workbook = load_workbook(path, read_only=True, data_only=False)
    try:
        return {
            sheet.title: _trim(sheet.iter_rows(values_only=True))
            for sheet in workbook.worksheets
        }
    finally:
        workbook.close()


def load_bom(path: Path) -> dict[str, list[list[str]]]:
    path = path.expanduser().resolve()
    if not path.is_file():
        raise ValueError(f"文件不存在：{path}")
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ValueError("仅支持 .csv、.xlsx、.xlsm 文件。")
    if suffix == ".csv":
        return _load_csv(path)
    return _load_excel(path)


def _aligned_differences(sheet: dict) -> list[dict]:
    """只统计对齐后的实际内容差异，不把后续相同行的位移计入。"""
    differences = []
    for row in sheet["rows"]:
        row_number = row["left_number"] or row["right_number"]
        for col_index in range(sheet["width"]):
            if not (row["left_diff"][col_index] or row["right_diff"][col_index]):
                continue
            old = row["left"][col_index]
            new = row["right"][col_index]
            kind = "修改" if old and new else ("新增内容" if new else "删除内容")
            column_number = sheet["left_columns"][col_index] or sheet["right_columns"][col_index]
            differences.append({
                "sheet": sheet["name"],
                "cell": f"{_column_letter(column_number)}{row_number}",
                "kind": kind,
                "left": old,
                "right": new,
            })
    return differences


def _lcs_pairs(left: list[str], right: list[str]) -> list[tuple[int, int]]:
    """稳定匹配重复表头：优先对齐靠前的空列，将新增空列留在空列组末尾。"""
    left_count, right_count = len(left), len(right)
    lengths = [[0] * (right_count + 1) for _ in range(left_count + 1)]
    for left_index in range(left_count - 1, -1, -1):
        for right_index in range(right_count - 1, -1, -1):
            if left[left_index] == right[right_index]:
                lengths[left_index][right_index] = lengths[left_index + 1][right_index + 1] + 1
            else:
                lengths[left_index][right_index] = max(
                    lengths[left_index + 1][right_index], lengths[left_index][right_index + 1],
                )
    pairs = []
    left_index = right_index = 0
    while left_index < left_count and right_index < right_count:
        if left[left_index] == right[right_index]:
            pairs.append((left_index, right_index))
            left_index += 1
            right_index += 1
        elif lengths[left_index + 1][right_index] > lengths[left_index][right_index + 1]:
            left_index += 1
        else:
            right_index += 1
    return pairs


def _is_part_header(header: str) -> bool:
    """识别零件号列表头，兼容 mkbom 中的同义列名。"""
    key = str(header).strip().lower().replace(" ", "")
    if not key:
        return False
    for alias in PART_KEY_ALIASES:
        if key == alias:
            return True
        if len(alias) >= 2 and (key.startswith(alias) or key.endswith(alias)):
            return True
    return False


def _find_part_column(headers: list[str], mapping: list[Optional[int]]) -> Optional[int]:
    """在列对齐结果中找到零件号列的位置，找不到返回 None。"""
    for index, header in enumerate(headers):
        if not _is_part_header(header):
            continue
        try:
            return mapping.index(index)
        except ValueError:
            return None
    return None


def _row_key(row: list[str], part_col: int) -> str:
    """数据行主键：优先用零件号；没有零件号时用整行内容避免误配。"""
    part = (row[part_col] if part_col < len(row) else "").strip()
    if part:
        return "part:" + part.casefold()
    return "row:" + "\x1f".join(row)


def _match_rows_by_key(left: list[list[str]], right: list[list[str]],
                       left_col: int, right_col: int) -> list[tuple[Optional[int], Optional[int]]]:
    """首行按表头配对，其余数据行按零件号主键配对。

    重复零件号按出现顺序一一对应；只在一侧存在的行单独成行，
    这样插入或删除行不会把后续行整体错位。
    """
    units: list[tuple[Optional[int], Optional[int]]] = []
    left_start = 1 if left else 0
    right_start = 1 if right else 0
    if left_start and right_start:
        units.append((0, 0))
    elif left_start:
        units.append((0, None))
    elif right_start:
        units.append((None, 0))

    right_queues: dict[str, deque[int]] = {}
    for index in range(right_start, len(right)):
        right_queues.setdefault(_row_key(right[index], right_col), deque()).append(index)

    matched_right: set[int] = set()
    data_units: list[tuple[Optional[int], Optional[int]]] = []
    for index in range(left_start, len(left)):
        queue = right_queues.get(_row_key(left[index], left_col))
        if queue:
            right_index = queue.popleft()
            matched_right.add(right_index)
            data_units.append((index, right_index))
        else:
            data_units.append((index, None))

    right_only = [index for index in range(right_start, len(right))
                  if index not in matched_right]
    # 仅新版的行插到右侧前一个已匹配行之后，并按右表原顺序排列
    for right_index in reversed(right_only):
        anchor = -1
        for position, (_left_index, matched) in enumerate(data_units):
            if matched is not None and matched < right_index:
                anchor = position
        data_units.insert(anchor + 1, (None, right_index))
    return units + data_units


def _align_sheet(name: str, left: list[list[str]], right: list[list[str]]) -> dict:
    """先对齐列再对齐行，行列增删均在另一侧留下灰色占位。"""
    left_width = max((len(row) for row in left), default=0)
    right_width = max((len(row) for row in right), default=0)
    left_signatures = [
        tuple(row[col] if col < len(row) else "" for row in left)
        for col in range(left_width)
    ]
    right_signatures = [
        tuple(row[col] if col < len(row) else "" for row in right)
        for col in range(right_width)
    ]
    left_headers = [signature[0] if signature else "" for signature in left_signatures]
    right_headers = [signature[0] if signature else "" for signature in right_signatures]
    # BOM 通常有表头；优先按表头匹配列，避免新增行改变整列签名后无法对齐
    has_headers = any(left_headers) or any(right_headers)
    if has_headers:
        # 表头比较忽略大小写与首尾空格，避免 PartNo/partno 被当成两列
        pairs = _lcs_pairs(
            [header.strip().casefold() for header in left_headers],
            [header.strip().casefold() for header in right_headers],
        )
    else:
        pairs = _lcs_pairs(left_signatures, right_signatures)
    column_map = []
    previous_left = previous_right = -1
    for left_index, right_index in [*pairs, (left_width, right_width)]:
        left_gap = list(range(previous_left + 1, left_index))
        right_gap = list(range(previous_right + 1, right_index))
        for offset in range(max(len(left_gap), len(right_gap))):
            column_map.append((
                left_gap[offset] if offset < len(left_gap) else None,
                right_gap[offset] if offset < len(right_gap) else None,
            ))
        if left_index < left_width and right_index < right_width:
            column_map.append((left_index, right_index))
        previous_left, previous_right = left_index, right_index
    if not column_map:
        column_map = [(None, None)]

    left_map = [item[0] for item in column_map]
    right_map = [item[1] for item in column_map]
    common_columns = [index for index, pair in enumerate(column_map) if all(value is not None for value in pair)]

    def project(row, mapping):
        return [
            row[index] if index is not None and index < len(row) else ""
            for index in mapping
        ]

    projected_left = [project(row, left_map) for row in left]
    projected_right = [project(row, right_map) for row in right]
    width = len(column_map)
    left_key_col = _find_part_column(left_headers, left_map)
    right_key_col = _find_part_column(right_headers, right_map)
    if left_key_col is not None and right_key_col is not None:
        # 按零件号主键匹配数据行，插入/删除行不会让后续行整体错位
        row_units = _match_rows_by_key(projected_left, projected_right,
                                       left_key_col, right_key_col)
    else:
        # 找不到零件号列时退回整行匹配，保持原有行为
        left_keys = [tuple(row[col] for col in common_columns) for row in projected_left]
        right_keys = [tuple(row[col] for col in common_columns) for row in projected_right]
        matcher = difflib.SequenceMatcher(None, left_keys, right_keys, autojunk=False)
        row_units = []
        for _tag, left_start, left_end, right_start, right_end in matcher.get_opcodes():
            block = max(left_end - left_start, right_end - right_start)
            for offset in range(block):
                left_index = left_start + offset
                right_index = right_start + offset
                row_units.append((left_index if left_index < left_end else None,
                                  right_index if right_index < right_end else None))

    aligned = []
    for left_index, right_index in row_units:
        has_left = left_index is not None
        has_right = right_index is not None
        left_row = projected_left[left_index] if has_left else [""] * width
        right_row = projected_right[right_index] if has_right else [""] * width
        left_diff = [
            has_left and left_map[col] is not None and left_row[col] != right_row[col]
            for col in range(width)
        ]
        right_diff = [
            has_right and right_map[col] is not None and right_row[col] != left_row[col]
            for col in range(width)
        ]
        aligned.append({
            "left_number": left_index + 1 if has_left else None,
            "right_number": right_index + 1 if has_right else None,
            "left": left_row,
            "right": right_row,
            "left_diff": left_diff,
            "right_diff": right_diff,
        })
    return {
        "name": name,
        "width": width,
        "left_columns": [index + 1 if index is not None else None for index in left_map],
        "right_columns": [index + 1 if index is not None else None for index in right_map],
        "rows": aligned,
    }


def compare_files(left_path: Path, right_path: Path) -> dict:
    left_path = Path(left_path)
    right_path = Path(right_path)
    left = load_bom(left_path)
    right = load_bom(right_path)
    differences = []
    sheets = []
    compared_cells = 0

    # 双方都是单工作表时直接比较内容，允许 CSV 与 XLSX 互比
    if len(left) == 1 and len(right) == 1:
        left_name, left_rows = next(iter(left.items()))
        right_name, right_rows = next(iter(right.items()))
        name = left_name if left_name == right_name else f"{left_name} ↔ {right_name}"
        sheet = _align_sheet(name, left_rows, right_rows)
        sheets.append(sheet)
        compared_cells += max(len(left_rows), len(right_rows)) * sheet["width"]
        differences.extend(_aligned_differences(sheet))
    else:
        for name in dict.fromkeys([*left, *right]):
            left_rows = left.get(name, [])
            right_rows = right.get(name, [])
            sheets.append(_align_sheet(name, left_rows, right_rows))
            if name not in left:
                differences.append({
                    "sheet": name, "cell": "—", "kind": "仅新版有工作表",
                    "left": "", "right": "存在",
                })
                continue
            if name not in right:
                differences.append({
                    "sheet": name, "cell": "—", "kind": "仅旧版有工作表",
                    "left": "存在", "right": "",
                })
                continue
            sheet = sheets[-1]
            compared_cells += max(len(left_rows), len(right_rows)) * sheet["width"]
            differences.extend(_aligned_differences(sheet))

    return {
        "same": not differences,
        "summary": {
            "left_file": left_path.name,
            "right_file": right_path.name,
            "left_sheets": len(left),
            "right_sheets": len(right),
            "compared_cells": compared_cells,
            "diff_cells": len(differences),
        },
        "differences": differences,
        "sheets": sheets,
    }


def build_html(result: dict) -> str:
    """左右分屏显示完整 BOM，容器尺寸与滚动位置保持同步。"""
    summary = result["summary"]

    def escape(value) -> str:
        return html.escape("" if value is None else str(value))

    def render_table(sheet: dict, side: str) -> str:
        columns = "".join(
            f'<th class="placeholder">{_column_letter(index)}</th>' if number is None
            else f"<th>{_column_letter(index)}</th>"
            for index, number in enumerate(sheet[f"{side}_columns"], start=1)
        )
        number_key = f"{side}_number"
        diff_key = f"{side}_diff"
        diff_class = "diff-old" if side == "left" else "diff-new"
        body = []
        for display_number, row in enumerate(sheet["rows"], start=1):
            placeholder = row[number_key] is None
            number_class = "row-number placeholder" if placeholder else (
                f"row-number {diff_class}" if any(row[diff_key]) else "row-number"
            )
            cells = "".join(
                f'<td class="{"placeholder" if placeholder or column is None else (diff_class if diff else "")}">'
                f'{escape(value)}</td>'
                for value, diff, column in zip(row[side], row[diff_key], sheet[f"{side}_columns"])
            )
            body.append(
                f'<tr><td class="{number_class}">{display_number}</td>{cells}</tr>'
            )
        return (
            '<div class="table-wrap"><table><thead><tr><th class="row-number">行</th>'
            f"{columns}</tr></thead><tbody>{''.join(body)}</tbody></table></div>"
        )

    def render_sheet(sheet: dict) -> str:
        return f"""<section class="sheet">
<h2>{escape(sheet['name'])}</h2>
<div class="split">
  <div class="pane"><div class="pane-title">{escape(summary['left_file'])}</div>{render_table(sheet, 'left')}</div>
  <div class="pane"><div class="pane-title">{escape(summary['right_file'])}</div>{render_table(sheet, 'right')}</div>
</div></section>"""

    notice = (
        '<div class="same-note">两个 BOM 内容一致，没有发现差异。</div>'
        if result["same"] else ""
    )
    content = notice + "".join(render_sheet(sheet) for sheet in result["sheets"])
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>BOM 内容对比报告</title>
<style>
* {{ box-sizing: border-box; }}
body {{ margin: 0; background: #f4f5f7; color: #1f2937; font: 14px/1.55 "Segoe UI", "Microsoft YaHei", sans-serif; }}
main {{ padding: 24px 24px 48px; }}
h1 {{ margin: 0 0 6px; font-size: 25px; }}
.subtitle {{ color: #6b7280; margin-bottom: 20px; font-size: 13px; }}
.same-note {{ margin-bottom: 16px; color: #15803d; font-size: 16px; }}
.sheet {{ margin-top: 24px; }}
.sheet h2 {{ margin: 0 0 8px; font-size: 18px; }}
.split {{ display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 14px; align-items: start; }}
.pane {{ min-width: 0; }}
.pane-title {{ margin: 0 0 7px; font-size: 15px; font-weight: 600; overflow-wrap: anywhere; }}
.table-wrap {{ width: 100%; height: 62vh; min-width: 240px; min-height: 180px; overflow: auto; resize: both; background: #fff; border: 1px solid #d7dce2; border-radius: 8px; }}
table {{ width: max-content; min-width: 100%; border-collapse: collapse; table-layout: auto; }}
th, td {{ padding: 7px 10px; border-right: 1px solid #edf0f2; border-bottom: 1px solid #e5e7eb; text-align: left; vertical-align: top; }}
th {{ position: sticky; top: 0; z-index: 1; background: #f9fafb; color: #4b5563; font-size: 12px; text-align: center; white-space: nowrap; }}
td {{ min-width: 90px; max-width: 420px; white-space: pre-wrap; overflow-wrap: anywhere; }}
.row-number {{ width: 48px; min-width: 48px; max-width: 48px; text-align: right; color: #6b7280; font-family: Consolas, monospace; background: #f9fafb; }}
.diff-old {{ background: #dcfce7; color: #166534; font-weight: 600; }}
.diff-new {{ background: #fee2e2; color: #b91c1c; font-weight: 600; }}
.placeholder {{ background: #e5e7eb; color: transparent; }}
th.placeholder, .row-number.placeholder {{ color: #6b7280; }}
</style>
</head>
<body><main>
<h1>BOM 内容对比报告</h1>
<div class="subtitle">生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} · 仅比较内容，不比较格式 · 灰色行/列用于对齐 · 拖动表格右下角可同步调整两侧尺寸</div>
{content}
</main>
<script>
document.querySelectorAll('.sheet').forEach((sheet) => {{
  const areas = sheet.querySelectorAll('.table-wrap');
  if (areas.length !== 2) return;

  const tables = Array.from(areas, (area) => area.querySelector('table'));
  const headers = tables.map((table) => Array.from(table.rows[0].cells));
  const columnWidths = headers[0].map((_, index) => Math.ceil(Math.max(
    ...headers.map((cells) => cells[index].getBoundingClientRect().width),
  )));
  headers.forEach((cells) => cells.forEach((cell, index) => {{
    const width = columnWidths[index] + 'px';
    cell.style.width = width;
    cell.style.minWidth = width;
    cell.style.maxWidth = width;
  }}));
  tables.forEach((table) => {{ table.style.tableLayout = 'fixed'; }});

  function alignRows() {{
    const rowCount = Math.max(...tables.map((table) => table.rows.length));
    // 读写分离：先批量清空，再统一读取，最后批量写入。
    // 逐行读写会让每行都触发一次整表布局，大表下会卡住数秒。
    tables.forEach((table) => {{
      for (const row of table.rows) row.style.height = '';
    }});
    const heights = new Array(rowCount);
    for (let index = 0; index < rowCount; index++) {{
      heights[index] = Math.max(...tables.map((table) => {{
        const row = table.rows[index];
        return row ? row.getBoundingClientRect().height : 0;
      }}));
    }}
    tables.forEach((table) => {{
      for (let index = 0; index < table.rows.length; index++) {{
        table.rows[index].style.height = heights[index] + 'px';
      }}
    }});
  }}

  let alignTimer = 0;
  function scheduleAlign() {{
    clearTimeout(alignTimer);
    alignTimer = setTimeout(alignRows, 120);
  }}

  // 先让表格完成首次绘制，再做行高对齐，避免打开报告时白屏
  requestAnimationFrame(() => requestAnimationFrame(alignRows));

  let resizing = false;
  const observer = new ResizeObserver((entries) => {{
    if (!resizing) {{
      for (const entry of entries) {{
        const source = entry.target;
        const target = source === areas[0] ? areas[1] : areas[0];
        const sourceRect = source.getBoundingClientRect();
        const targetRect = target.getBoundingClientRect();
        if (Math.abs(sourceRect.width - targetRect.width) < 2 &&
            Math.abs(sourceRect.height - targetRect.height) < 2) continue;
        resizing = true;
        target.style.width = sourceRect.width + 'px';
        target.style.height = sourceRect.height + 'px';
        requestAnimationFrame(() => {{ resizing = false; }});
        break;
      }}
    }}
    requestAnimationFrame(scheduleAlign);
  }});
  areas.forEach((area) => observer.observe(area));

  let scrolling = false;
  areas.forEach((area) => {{
    area.addEventListener('scroll', () => {{
      if (scrolling) return;
      const target = area === areas[0] ? areas[1] : areas[0];
      scrolling = true;
      target.scrollLeft = area.scrollLeft;
      target.scrollTop = area.scrollTop;
      requestAnimationFrame(() => {{ scrolling = false; }});
    }});
  }});
}});
</script>
</body></html>"""


app = typer.Typer(add_completion=False,
                  context_settings={"help_option_names": ["-h", "--help"]})


@app.command()
def compare(
    left: Annotated[
        Path,
        typer.Argument(help="旧版 BOM，支持 CSV/XLSX/XLSM"),
    ],
    right: Annotated[
        Path,
        typer.Argument(help="新版 BOM，支持 CSV/XLSX/XLSM"),
    ],
    report: Annotated[
        Optional[Path],
        typer.Option("-o", "--report", help="同时生成 HTML 对比报告"),
    ] = None,
) -> None:
    # 参数问题统一按用法错误处理（退出码 2），与 mkbom 一致
    for path in (left, right):
        if not path.exists():
            raise typer.BadParameter(f"文件不存在：{path}")
        if path.suffix.lower() not in SUPPORTED_SUFFIXES:
            raise typer.BadParameter(f"仅支持 .csv、.xlsx、.xlsm 文件：{path}")

    try:
        result = compare_files(left, right)
        if report:
            target = report.expanduser()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(build_html(result), encoding="utf-8")
    except Exception as exc:
        typer.echo(f"[error] {exc}", err=True)
        raise typer.Exit(code=2)

    summary = result["summary"]
    typer.echo(f"旧版：{summary['left_file']}")
    typer.echo(f"新版：{summary['right_file']}")
    if report:
        typer.echo(f"报告：{report.expanduser().resolve()}")
    if result["same"]:
        typer.echo("内容一致，没有发现差异。")
        return

    typer.echo(f"发现 {summary['diff_cells']} 处内容差异：")
    for item in result["differences"]:
        typer.echo(f"[{item['sheet']}] {item['cell']} {item['kind']}：{item['left']} -> {item['right']}")
    raise typer.Exit(code=1)


def main(argv=None) -> int:
    """程序化入口：按命令行方式解析 argv 并执行，返回退出码（diffbom/web.py 使用）。"""
    args = sys.argv[1:] if argv is None else list(argv)
    try:
        app(args, prog_name="diffbom.py")
    except SystemExit as exc:
        code = exc.code
        return 0 if code is None else int(code)
    return 0


if __name__ == "__main__":
    sys.exit(main())
