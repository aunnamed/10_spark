#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""clearbom.py —— 按分层规则清理 BOM 表格的行

规则：
    层级 = 本行 A-O 列（0-14 列）中最靠左的整数（图纸 BOM 把层级放在数据左侧）
    匹配 = -c 指定列（Excel 列字母）的文字匹配 -e 给出的正则
    删除 = -S 本行和所有子行 / -s 仅本行的子行 / -F 父行和所有子行 / -f 仅父行的所有子行
    输出 = 同目录下的 <原名>_clear.<后缀>，重名追加序号

用法：
    python clearbom.py bom.xlsx -c E -e "^BSK" -S
    python clearbom.py bom.xlsx -c E -e "^BSK" -f
    python clearbom.py bom.csv -c F -e "COVER" -s -o out.csv
"""

from __future__ import annotations

__version__ = "1.4.0"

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
    """一条删除规则：匹配哪一列、什么正则、删哪一段行。"""

    column: int
    pattern: str
    mode: str = "S"

    def validate(self) -> None:
        if self.column < 0:
            raise ValueError("列字母无效。")
        if not self.pattern:
            raise ValueError("请填写匹配正则表达式。")
        if self.mode not in MODES:
            raise ValueError("参数请填写 -S、-s、-F 或 -f 之一，且不能组合使用。")
        try:
            re.compile(self.pattern)
        except re.error as exc:
            raise ValueError(f"正则表达式无效：{self.pattern}（{exc}）") from exc

    @classmethod
    def from_dict(cls, item) -> "Rule":
        if not isinstance(item, dict):
            raise ValueError("规则格式不正确。")
        return cls(
            column=column_from_letters(item.get("column")),
            pattern=str(item.get("pattern") or ""),
            mode=str(item.get("mode") or "S").strip().lstrip("-") or "S",
        )

    def to_dict(self) -> dict:
        return {
            "column": column_letter(self.column),
            "pattern": self.pattern,
            "mode": self.mode,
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
    for cell in list(cells)[:LEVEL_COLUMNS]:
        level = _cell_int(cell)
        if level is not None:
            return level
    return None


def _children_end(levels: list[int], index: int) -> int:
    """index 行所有子行结束后的一行位置。"""
    level = levels[index]
    end = index + 1
    while end < len(levels) and levels[end] > level:
        end += 1
    return end


def _parent_index(levels: list[int], index: int) -> Optional[int]:
    """index 行最近的上层行位置；没有上层行说明它是顶层行。"""
    for pos in range(index - 1, -1, -1):
        if levels[pos] < levels[index]:
            return pos
    return None


def _rule_hits(levels: list[int], rows: list[Sequence], rule: Rule) -> tuple[int, set[int]]:
    """返回（命中行数，要删除的行位置集合）。"""
    regex = re.compile(rule.pattern)
    matched = 0
    removed: set[int] = set()
    for index, cells in enumerate(rows):
        if rule.column >= len(cells):
            continue
        if not regex.search(_cell_text(cells[rule.column])):
            continue
        matched += 1
        if rule.mode == "S":
            removed.update(range(index, _children_end(levels, index)))
        elif rule.mode == "s":
            removed.update(range(index + 1, _children_end(levels, index)))
        else:
            parent = _parent_index(levels, index)
            if parent is None:
                continue
            if rule.mode == "F":
                removed.update(range(parent, _children_end(levels, parent)))
            else:  # -f：只删父行的子行，父行保留
                removed.update(range(parent + 1, _children_end(levels, parent)))
    return matched, removed


def _build_table(values: list[list]) -> list[tuple[int, list, int]]:
    """筛出数据行，保留原行号与层级；表头及无层级行不参与匹配。"""
    data = []
    for index, cells in enumerate(values):
        level = row_level(cells)
        if level is not None:
            data.append((index, cells, level))
    return data


def _apply_rules(data: list[tuple[int, list, int]], rules: Iterable[Rule]) -> tuple[set[int], list[dict]]:
    """逐条规则清理；每条规则都基于上一条处理后的剩余行计算。"""
    removed_rows: set[int] = set()
    stats: list[dict] = []
    for rule in rules:
        levels = [item[2] for item in data]
        rows = [item[1] for item in data]
        matched, removed = _rule_hits(levels, rows, rule)
        removed_rows.update(data[pos][0] for pos in removed)
        stats.append({
            "column": column_letter(rule.column),
            "pattern": rule.pattern,
            "matched": matched,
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


def _read_excel(path: Path):
    """返回（保留公式的工作簿、工作表、匹配用值、公式统计）。

    匹配必须用 Excel 计算后的缓存值，否则公式单元格拿到的是 "=..." 文本；
    保存仍用保留公式的副本，避免把公式换成数值。
    """
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise RuntimeError("读取 Excel 需要 openpyxl，请运行  pip install openpyxl") from exc
    keep_vba = path.suffix.lower() == ".xlsm"
    workbook = load_workbook(str(path), keep_vba=keep_vba)
    value_book = load_workbook(str(path), data_only=True, keep_vba=keep_vba)
    sheet = workbook.active
    values = [list(row) for row in value_book.active.iter_rows(values_only=True)]

    formulas = 0
    missing_cache = 0
    for row_cells, value_cells in zip(sheet.iter_rows(), values):
        for cell, value in zip(row_cells, value_cells):
            if getattr(cell, "data_type", "") != "f":
                continue
            formulas += 1
            if value is None:
                missing_cache += 1
    value_book.close()
    return workbook, sheet, values, {"formulas": formulas, "missing_cache": missing_cache}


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
        for index in sorted(removed_rows, reverse=True):
            sheet.delete_rows(index + 1, 1)
        workbook.save(dest)

    total = len(data)
    print(f"数据行 {total}，删除 {len(removed_rows)}，保留 {total - len(removed_rows)}")
    for item in stats:
        print(
            f"  列 {item['column']} / {item['pattern']}："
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
    column: str = typer.Option(
        ..., "-c", "--column", help="匹配用的 Excel 列字母，例如 E"),
    expr: str = typer.Option(
        ..., "-e", "--expr", help="匹配用的正则表达式"),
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
        rule = Rule(
            column=column_from_letters(column),
            pattern=expr,
            mode=chosen[0],
        )
        process(src, [rule], output)
    except (ValueError, RuntimeError) as exc:
        print(f"错误：{exc}")
        raise typer.Exit(code=2)


if __name__ == "__main__":
    app()
