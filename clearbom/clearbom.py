#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""clearbom.py —— 按分层规则清理 BOM 表格的行

规则：
    层级 = 本行 A-O 列（0-14 列）中最靠左的整数（图纸 BOM 把层级放在数据左侧）
    匹配 = -c 指定列（Excel 列字母）的文字匹配 -e 给出的正则
    编组 = -g 给条件编组（默认 0）：0 组内各条件按“或”匹配，
           其他组内一行必须同时满足全部条件（“且”）才算命中
    删除 = -S 本行和所有子行 / -s 仅本行的子行 / -F 父行和所有子行 / -f 仅父行的所有子行
    输出 = 同目录下的 <原名>_clear.<后缀>，重名追加序号

用法：
    python clearbom.py bom.xlsx -c E -e "^BSK" -S
    python clearbom.py bom.xlsx -c E -e "^BSK" -f
    python clearbom.py bom.xlsx -c E -e "^BSK" -c F -e "COVER" -g 0 -g 0 -S
    python clearbom.py bom.xlsx -c E -e "^BSK" -c F -e "钢" -g 1 -g 1 -S
    python clearbom.py bom.csv -c F -e "COVER" -s -o out.csv
"""

from __future__ import annotations

__version__ = "1.5.0"

import csv
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Iterable, List, Optional, Sequence

import typer

LEVEL_COLUMNS = 15  # 只在 0-14 列里找层级
ENCODINGS = ("utf-8-sig", "gbk", "gb18030", "utf-8", "big5")
_INT_RE = re.compile(r"^[+-]?\d+$")
_NON_NEGATIVE_RE = re.compile(r"^\d+$")
EXCEL_SUFFIXES = (".xlsx", ".xlsm")


def column_from_letters(text) -> int:
    """Excel 列字母转 0 基列号：E -> 4，AA -> 26。"""
    raw = str(text if text is not None else "").strip().upper()
    if not raw or len(raw) > 3 or not raw.isascii() or not raw.isalpha():
        raise ValueError("列请填写 Excel 列字母，例如 E 表示第 5 列。")
    index = 0
    for char in raw:
        index = index * 26 + (ord(char) - 64)
    return index - 1


def column_letter(index: int) -> str:
    """0 基列号转 Excel 列字母，用于日志与页面回显。"""
    index += 1
    letters = ""
    while index > 0:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


MODES = {
    "S": "删除本行和所有子行",
    "s": "只删除本行的子行，保留本行",
    "F": "删除父行和所有子行",
    "f": "只删除父行的所有子行，保留父行",
}


@dataclass
class Rule:
    """一条匹配条件：匹配哪一列、什么正则、属于哪个编组、命中后删哪一段行。"""

    column: int
    pattern: str
    mode: str = "S"
    group: int = 0

    def validate(self) -> None:
        if self.column < 0:
            raise ValueError("列字母无效。")
        if not self.pattern:
            raise ValueError("请填写匹配正则表达式。")
        if self.mode not in MODES:
            raise ValueError("删除方式请选择 Self+Children、Only Children、"
                             "Parent+Parent's Children 或 Only Parent's Children。")
        if isinstance(self.group, bool) or not isinstance(self.group, int) or self.group < 0:
            raise ValueError("编组请填写非负整数，例如 0、1、2。")
        try:
            re.compile(self.pattern)
        except re.error as exc:
            raise ValueError(f"正则表达式无效：{self.pattern}（{exc}）") from exc

    @classmethod
    def from_dict(cls, item) -> "Rule":
        if not isinstance(item, dict):
            raise ValueError("规则格式不正确。")
        raw_group = item.get("group", 0)
        group_text = str(raw_group if raw_group is not None else "").strip() or "0"
        if not _NON_NEGATIVE_RE.match(group_text):
            raise ValueError("编组请填写非负整数，例如 0、1、2。")
        return cls(
            column=column_from_letters(item.get("column")),
            pattern=str(item.get("pattern") or ""),
            mode=str(item.get("mode") or "S").strip().lstrip("-") or "S",
            group=int(group_text),
        )

    def to_dict(self) -> dict:
        return {
            "column": column_letter(self.column),
            "pattern": self.pattern,
            "mode": self.mode,
            "group": self.group,
        }


def _cell_text(value) -> str:
    """单元格转成用于正则匹配的文字；数字去掉多余的小数点。"""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _cell_int(value) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    text = _cell_text(value)
    return int(text) if _INT_RE.match(text) else None


def row_level(cells: Sequence) -> Optional[int]:
    """取 0-14 列里最靠左的整数作为本行层级；没有整数说明不是数据行。"""
    for index in range(min(LEVEL_COLUMNS, len(cells))):
        level = _cell_int(cells[index])
        if level is not None:
            return level
    return None


def _children_ends(levels: list[int]) -> list[int]:
    """每行所有子行结束后的一行位置；单调栈一次算完，避免逐行向右扫描。"""
    total = len(levels)
    ends = [total] * total
    stack: list[int] = []
    for index in range(total - 1, -1, -1):
        while stack and levels[stack[-1]] > levels[index]:
            stack.pop()
        ends[index] = stack[-1] if stack else total
        stack.append(index)
    return ends


def _parent_indexes(levels: list[int]) -> list[int]:
    """每行最近的上层行位置（-1 表示顶层行）。"""
    parents = [-1] * len(levels)
    stack: list[int] = []
    for index, level in enumerate(levels):
        while stack and levels[stack[-1]] >= level:
            stack.pop()
        parents[index] = stack[-1] if stack else -1
        stack.append(index)
    return parents


def _deletion_range(mode: str, index: int, ends: list[int], parents: list[int]):
    """命中一行时要删除的位置区间；顶层行选父行类方式时返回 None。"""
    if mode == "S":
        return range(index, ends[index])
    if mode == "s":
        return range(index + 1, ends[index])
    parent = parents[index]
    if parent < 0:
        return None
    if mode == "F":
        return range(parent, ends[parent])
    return range(parent + 1, ends[parent])  # -f：只删父行的子行，父行保留


def _rule_hits(levels: list[int], rows: list[Sequence], rule: Rule,
               ends: list[int], parents: list[int]) -> tuple[set[int], set[int]]:
    """返回（命中的行位置，要删除的行位置）。"""
    regex = re.compile(rule.pattern)
    hits: set[int] = set()
    removed: set[int] = set()
    for index, cells in enumerate(rows):
        if rule.column >= len(cells):
            continue
        if not regex.search(_cell_text(cells[rule.column])):
            continue
        hits.add(index)
        span = _deletion_range(rule.mode, index, ends, parents)
        if span is not None:
            removed.update(span)
    return hits, removed


def _and_hits(rows: list[Sequence], rules: list[Rule],
              ends: list[int], parents: list[int]) -> tuple[set[int], set[int]]:
    """同一编组内的条件按“且”匹配：一行要同时满足组内所有条件才算命中。"""
    checks = [(rule.column, re.compile(rule.pattern)) for rule in rules]
    mode = rules[0].mode
    hits: set[int] = set()
    removed: set[int] = set()
    for index, cells in enumerate(rows):
        for column, regex in checks:
            if column >= len(cells) or not regex.search(_cell_text(cells[column])):
                break
        else:
            hits.add(index)
            span = _deletion_range(mode, index, ends, parents)
            if span is not None:
                removed.update(span)
    return hits, removed


def _build_table(values: list[list]) -> list[tuple[int, list, int]]:
    """筛出数据行，保留原行号与层级；表头及无层级行不参与匹配。"""
    data = []
    for index, cells in enumerate(values):
        level = row_level(cells)
        if level is not None:
            data.append((index, cells, level))
    return data


def _apply_rules(data: list[tuple[int, list, int]], rules: Iterable[Rule]) -> tuple[set[int], list[dict]]:
    """按编组逐组清理；后一组基于前一组处理后的剩余行计算。

    0 组内各条件按“或”匹配，每条条件可用自己的删除方式；
    其他编组内一行必须同时满足全部条件，组内删除方式必须一致。
    """
    removed_rows: set[int] = set()
    stats: list[dict] = []

    groups: dict[int, list[Rule]] = {}
    for rule in rules:
        groups.setdefault(rule.group, []).append(rule)

    for group_id, group_rules in groups.items():
        modes = {rule.mode for rule in group_rules}
        if group_id != 0 and len(modes) > 1:
            raise ValueError(
                f"第 {group_id} 组要求同时满足全部条件，组内删除方式必须一致。"
            )

        levels = [item[2] for item in data]
        rows = [item[1] for item in data]
        ends = _children_ends(levels)

        hits: set[int] = set()
        removed: set[int] = set()
        if group_id == 0:
            for rule in group_rules:
                parents = _parent_indexes(levels) if rule.mode in ("F", "f") else []
                rule_hits, rule_removed = _rule_hits(levels, rows, rule, ends, parents)
                hits |= rule_hits
                removed |= rule_removed
        else:
            parents = _parent_indexes(levels) if group_rules[0].mode in ("F", "f") else []
            hits, removed = _and_hits(rows, group_rules, ends, parents)

        removed_rows.update(data[pos][0] for pos in removed)
        stats.append({
            "group": group_id,
            "conditions": [f"{column_letter(rule.column)}:{rule.pattern}" for rule in group_rules],
            "mode": group_rules[0].mode,
            "matched": len(hits),
            "removed": len(removed),
        })
        data = [item for pos, item in enumerate(data) if pos not in removed]
    return removed_rows, stats


def unique_path(target: Path) -> Path:
    """重名时追加序号，不覆盖已有文件。"""
    if not target.exists():
        return target
    index = 2
    while True:
        candidate = target.with_name(f"{target.stem}_{index}{target.suffix}")
        if not candidate.exists():
            return candidate
        index += 1


def output_path(src: Path, target: Optional[Path] = None) -> Path:
    if target is not None:
        target = Path(target).expanduser()
        return unique_path(target)
    return unique_path(src.with_name(f"{src.stem}_clear{src.suffix}"))


def _read_csv(path: Path) -> list[list[str]]:
    for encoding in ENCODINGS:
        try:
            with path.open("r", encoding=encoding, newline="") as handle:
                return [row for row in csv.reader(handle)]
        except UnicodeDecodeError:
            continue
    raise ValueError(f"无法识别 CSV 编码，请另存为 UTF-8 或 GBK：{path}")


def _cell_value(values: list[list], row: int, column: int):
    if 1 <= row <= len(values):
        line = values[row - 1]
        if 1 <= column <= len(line):
            return line[column - 1]
    return None


def _formula_cells(sheet) -> list[tuple[int, int]]:
    """列出公式单元格坐标；用 _cells 只遍历真实存在的单元格，比整块 iter_rows 快。"""
    cells = getattr(sheet, "_cells", None)
    if cells is None:
        iterator = (cell for row in sheet.iter_rows() for cell in row)
    else:
        iterator = cells.values()
    return [(cell.row, cell.column)
            for cell in iterator
            if getattr(cell, "data_type", "") == "f"]


def _read_excel(path: Path):
    """返回（保留公式的工作簿、工作表、匹配用值、公式统计）。

    匹配必须用 Excel 计算后的缓存值，否则公式单元格拿到的是 "=..." 文本；
    保存仍用保留公式的副本，避免把公式换成数值。没有公式的表格直接用它取值，
    只有存在公式时才额外开一份只读副本读缓存值，省掉一次完整解析。
    """
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise RuntimeError("读取 Excel 需要 openpyxl，请运行  pip install openpyxl") from exc
    keep_vba = path.suffix.lower() == ".xlsm"
    workbook = load_workbook(str(path), keep_vba=keep_vba)
    sheet = workbook.active
    values = [list(row) for row in sheet.iter_rows(values_only=True)]

    formula_cells = _formula_cells(sheet)
    missing_cache = 0
    if formula_cells:
        value_book = load_workbook(str(path), data_only=True, read_only=True, keep_vba=keep_vba)
        values = [list(row) for row in value_book.active.iter_rows(values_only=True)]
        value_book.close()
        missing_cache = sum(1 for row, column in formula_cells
                            if _cell_value(values, row, column) is None)
    return workbook, sheet, values, {
        "formulas": len(formula_cells),
        "missing_cache": missing_cache,
    }


def _delete_runs(sheet, removed_rows: set[int]) -> None:
    """按连续区间从下往上删除；遇到合并单元格或图片图表时才走这条较慢但保版式的路。"""
    rows = sorted(removed_rows)
    runs = []
    start = prev = rows[0]
    for row in rows[1:]:
        if row == prev + 1:
            prev = row
            continue
        runs.append((start, prev))
        start = prev = row
    runs.append((start, prev))
    for start, end in reversed(runs):
        sheet.delete_rows(start + 1, end - start + 1)


def _delete_rows(sheet, removed_rows: set[int], max_row: int) -> None:
    """删除指定行（0 基），尽量一次重排而不是逐行 delete_rows。

    openpyxl 每次 delete_rows 都会搬运下方所有单元格，万行表上多删几行就是
    O(行数×删除次数)。这里把保留行整体上移、裁掉尾部，只动一遍单元格。
    含合并单元格、图片或图表时退回按段删除，避免破坏版式。
    """
    if not removed_rows:
        return
    cells = getattr(sheet, "_cells", None)
    has_extra = (sheet.merged_cells.ranges
                 or getattr(sheet, "_images", None)
                 or getattr(sheet, "_charts", None))
    if cells is None or has_extra:
        _delete_runs(sheet, removed_rows)
        return

    row_map: dict[int, int] = {}
    shift = 0
    for row in range(1, max_row + 1):
        if (row - 1) in removed_rows:
            shift += 1
        else:
            row_map[row] = row - shift

    moved: dict[tuple[int, int], object] = {}
    for (row, column), cell in cells.items():
        target = row_map.get(row)
        if target is None:
            continue
        if target != row:
            cell.row = target
        moved[(target, column)] = cell
    cells.clear()
    cells.update(moved)

    dims = sheet.row_dimensions
    kept_dims = {}
    for row, dim in list(dims.items()):
        target = row_map.get(row)
        if target is None:
            continue
        dim.index = target
        kept_dims[target] = dim
    dims.clear()
    dims.update(kept_dims)
    sheet._current_row = len(row_map)


def process(path, rules: Iterable[Rule], target=None) -> dict:
    """读取 BOM、按规则删除行并另存；返回统计信息。"""
    src = Path(path).expanduser()
    if not src.is_file():
        raise ValueError(f"文件不存在：{src}")
    suffix = src.suffix.lower()
    if suffix not in (".csv",) + EXCEL_SUFFIXES:
        if suffix == ".xls":
            raise ValueError("不支持 .xls，请先用 Excel 另存为 .xlsx。")
        raise ValueError(f"仅支持 .xlsx、.xlsm、.csv：{src.name}")

    rule_list = list(rules)
    if not rule_list:
        raise ValueError("请至少添加一条规则。")
    for rule in rule_list:
        rule.validate()

    dest = output_path(src, Path(target) if target else None)
    is_csv = suffix == ".csv"

    if is_csv:
        values = _read_csv(src)
        warnings: list[str] = []
    else:
        workbook, sheet, values, formula_info = _read_excel(src)
        warnings = []
        if formula_info["missing_cache"]:
            warnings.append(
                f"有 {formula_info['missing_cache']} 个公式单元格没有缓存结果，已按空值处理；"
                "请用 Excel 打开该文件后保存一次再清理。"
            )
        if formula_info["formulas"]:
            warnings.append(
                f"文件含 {formula_info['formulas']} 个公式，删除行后公式引用不会自动调整，"
                "请在 Excel 中复核结果。"
            )
        for text in warnings:
            print(f"提示：{text}")

    data = _build_table(values)
    removed_rows, stats = _apply_rules(data, rule_list)

    if is_csv:
        with dest.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerows(
                row for index, row in enumerate(values) if index not in removed_rows
            )
    else:
        _delete_rows(sheet, removed_rows, len(values))
        workbook.save(dest)

    total = len(data)
    print(f"数据行 {total}，删除 {len(removed_rows)}，保留 {total - len(removed_rows)}")
    for item in stats:
        scope = "或" if item["group"] == 0 else "且"
        conditions = " + ".join(item["conditions"])
        print(
            f"  组 {item['group']}（{scope}）{conditions}："
            f"命中 {item['matched']} 行，删除 {item['removed']} 行"
        )
    print(f"生成：{dest}")

    return {
        "output": str(dest),
        "total": total,
        "removed": len(removed_rows),
        "kept": total - len(removed_rows),
        "rules": stats,
        "warnings": warnings,
    }


RULES_FILE = Path(__file__).with_name("rules.json")


def parse_rules(items) -> list[Rule]:
    """校验页面或 JSON 传入的规则列表。"""
    if not isinstance(items, (list, tuple)):
        raise ValueError("规则格式不正确。")
    if not items:
        raise ValueError("请至少添加一条规则。")
    rules = []
    for index, item in enumerate(items, start=1):
        try:
            rule = Rule.from_dict(item)
            rule.validate()
        except ValueError as exc:
            raise ValueError(f"第 {index} 条规则：{exc}") from exc
        rules.append(rule)
    return rules


def load_rules_file(path=None) -> list[Rule]:
    """读规则 JSON；文件缺失、损坏或单条无效时跳过，保证页面总能打开。"""
    target = Path(path).expanduser() if path else RULES_FILE
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return []
    items = data.get("rules") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    rules = []
    for item in items:
        try:
            rule = Rule.from_dict(item)
            rule.validate()
        except ValueError:
            continue
        rules.append(rule)
    return rules


def save_rules_file(rules: Iterable[Rule], path=None) -> Path:
    """把规则写成 JSON；默认覆盖模块目录下的 rules.json。"""
    target = Path(path).expanduser() if path else RULES_FILE
    if path:
        if target.suffix.lower() != ".json":
            raise ValueError("规则文件必须是 .json。")
        if not target.parent.is_dir():
            raise ValueError(f"目录不存在：{target.parent}")
    payload = {"version": 1, "rules": [rule.to_dict() for rule in rules]}
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    temp = target.with_name(f"{target.name}.tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, target)
    return target


def _show_version(value: bool) -> None:
    if value:
        print(f"clearbom v{__version__}")
        raise typer.Exit(code=0)

app = typer.Typer(
    add_completion=False,
    rich_markup_mode=None,
    context_settings={"help_option_names": ["-h", "--help"]},
    help="按层级规则删除 BOM 中的行，另存为 <原名>_clear。",
)


@app.command(no_args_is_help=False)
def cli(
    src: Path = typer.Argument(..., help="BOM 文件：.xlsx、.xlsm 或 .csv"),
    column: List[str] = typer.Option(
        [], "-c", "--column", help="匹配用的 Excel 列字母，例如 E；可重复填写多个条件"),
    expr: List[str] = typer.Option(
        [], "-e", "--expr", help="匹配用的正则表达式，与 -c 按顺序一一对应"),
    group: List[int] = typer.Option(
        [], "-g", "--group",
        help="条件编组，默认 0；0 组内按“或”匹配，其他组内需同时满足全部条件"),
    delete_self: bool = typer.Option(
        False, "-S", help="删除本行和所有子行"),
    children_only: bool = typer.Option(
        False, "-s", help="只删除本行的子行，保留本行"),
    delete_parent: bool = typer.Option(
        False, "-F", help="删除父行和所有子行"),
    parent_children_only: bool = typer.Option(
        False, "-f", help="只删除父行的所有子行，保留父行"),
    output: Optional[Path] = typer.Option(None, "-o", "--output", help="输出文件，默认 <原名>_clear"),
    version: bool = typer.Option(
        False, "-v", "--version", is_eager=True, callback=_show_version,
        help="显示版本号并退出",
    ),
) -> None:
    """按层级规则删除 BOM 中的行。"""
    try:
        flags = {
            "S": delete_self,
            "s": children_only,
            "F": delete_parent,
            "f": parent_children_only,
        }
        chosen = [mode for mode, enabled in flags.items() if enabled]
        if len(chosen) != 1:
            raise ValueError("请指定删除方式：-S、-s、-F、-f 四选一，不能组合使用。")
        if not column or not expr:
            raise ValueError("请至少给出一组 -c 与 -e。")
        if len(column) != len(expr):
            raise ValueError("每个 -c 都需要对应的 -e，条件数量不一致。")
        if len(group) > len(column):
            raise ValueError("-g 的数量不能多于 -c。")

        groups = list(group) + [0] * (len(column) - len(group))
        rules = []
        for letters, pattern, group_id in zip(column, expr, groups):
            if group_id < 0:
                raise ValueError("编组请填写非负整数，例如 0、1、2。")
            rules.append(Rule(
                column=column_from_letters(letters),
                pattern=pattern,
                mode=chosen[0],
                group=group_id,
            ))
        process(src, rules, output)
    except (ValueError, RuntimeError) as exc:
        print(f"错误：{exc}")
        raise typer.Exit(code=2)


if __name__ == "__main__":
    app()
