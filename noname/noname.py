#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""noname.py —— 从 PDF 标题栏提取零件名并生成 namelist.xlsx

规则：
    零件号 = PDF 文件名去掉 .pdf 后缀
    零件名 = 页面右下角固定矩形内的文字，偏移量单位为毫米：
             普通图纸 (width-91, height-28) 到 (width-28, height-19)
             BSK 系列 (width-85, height-33) 到 (width-25, height-24)
    输出   = 每个输入目录下的 namelist.xlsx（同名文件会被覆盖）

用法：
    python noname.py                     # 处理当前目录
    python noname.py 零件图.pdf           # 处理单个 PDF
    python noname.py 图纸目录             # 处理目录内所有 PDF
    python noname.py a.pdf 图纸目录       # 可同时传多个文件或目录
    python noname.py -v                  # 查看版本号
"""

from __future__ import annotations

__version__ = "1.0.3"

import re
import sys
from collections import OrderedDict
from pathlib import Path
from typing import Iterable, List, Optional

import typer

try:
    import pdfplumber
except ImportError:
    sys.stderr.write("错误：缺少依赖 pdfplumber，请先执行  pip install pdfplumber\n")
    raise typer.Exit(code=1)

OUTPUT_NAME = "namelist.xlsx"
PT_PER_MM = 72 / 25.4  # PDF 点与毫米的换算系数

# 零件名读取窗口（毫米）：(距右边缘, 距下边缘, 距右边缘, 距下边缘)
# 依次对应 (width-左偏移, height-上偏移) 到 (width-右偏移, height-下偏移)
WINDOW_DEFAULT = (91, 28, 28, 19)
WINDOW_BSK = (85, 33, 25, 24)


def _center(word: dict) -> tuple[float, float]:
    return (
        (word["x0"] + word["x1"]) / 2,
        (word["top"] + word["bottom"]) / 2,
    )


def _join_words(words: Iterable[dict]) -> str:
    """按先上后下、先左后右拼接文字，避免把标题栏里的多个词粘在一起。"""
    picked = sorted(words, key=lambda w: (round(w["top"], 1), w["x0"]))
    return re.sub(r"\s+", " ", " ".join(w["text"] for w in picked)).strip()


def window_rect(page, part_no: str = "") -> tuple[float, float, float, float]:
    """按页面尺寸与零件号算出读取窗口；BSK 系列图纸的标题栏位置不同。"""
    far_x, far_y, near_x, near_y = (
        WINDOW_BSK if "bsk" in part_no.casefold() else WINDOW_DEFAULT
    )
    width = float(page.width)
    height = float(page.height)
    return (
        width - far_x * PT_PER_MM,
        height - far_y * PT_PER_MM,
        width - near_x * PT_PER_MM,
        height - near_y * PT_PER_MM,
    )


def extract_part_name(page, part_no: str = "") -> str:
    """读取 PDF 右下角固定矩形范围内的零件名。

    偏移量单位为毫米，与图纸标题栏标注习惯一致；换算成 PDF 点坐标后再比对。
    坐标为 pdfplumber 的左上角原点坐标。
    """
    words = page.extract_words()
    if not words:
        return ""
    x0, y0, x1, y1 = window_rect(page, part_no)

    picked = []
    for word in words:
        cx, cy = _center(word)
        if x0 <= cx <= x1 and y0 <= cy <= y1:
            picked.append(word)
    return _join_words(picked)


def collect_pdfs(raws: Iterable[str]) -> tuple[list[Path], list[str]]:
    """展开输入：目录只取当前层的 PDF，文件必须是 PDF。"""
    pdfs: list[Path] = []
    invalid: list[str] = []
    seen: set[str] = set()

    def add(path: Path) -> None:
        key = str(path.resolve()).casefold()
        if key not in seen:
            seen.add(key)
            pdfs.append(path)

    for raw in raws:
        path = Path(raw).expanduser()
        if path.is_dir():
            for item in sorted(path.iterdir(), key=lambda p: p.name.casefold()):
                if item.is_file() and item.suffix.lower() == ".pdf":
                    add(item)
        elif path.is_file() and path.suffix.lower() == ".pdf":
            add(path)
        else:
            invalid.append(raw)
    return pdfs, invalid


def read_one(pdf_path: Path) -> dict:
    """读取单个 PDF，返回一条清单记录。"""
    part_no = pdf_path.stem.strip()
    try:
        with pdfplumber.open(str(pdf_path)) as pdf:
            if not pdf.pages:
                return {
                    "part_no": part_no,
                    "part_name": "",
                    "status": "missing",
                    "reason": "PDF 没有页面",
                }
            part_name = extract_part_name(pdf.pages[0], part_no)
    except Exception as exc:
        return {
            "part_no": part_no,
            "part_name": "",
            "status": "failed",
            "reason": f"读取出错 —— {exc}",
        }

    if not part_name:
        return {
            "part_no": part_no,
            "part_name": "",
            "status": "missing",
            "reason": "未找到零件名",
        }
    return {
        "part_no": part_no,
        "part_name": part_name,
        "status": "ok",
        "reason": "",
    }


def write_excel(output: Path, records: list[dict]) -> None:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font
    except ImportError as exc:
        raise RuntimeError("生成 Excel 需要 openpyxl，请运行  pip install openpyxl") from exc

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "零件清单"
    sheet.append(["零件号", "零件名"])
    for record in records:
        sheet.append([record["part_no"], record["part_name"]])
    sheet.column_dimensions["A"].width = 28
    sheet.column_dimensions["B"].width = 32
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    sheet.freeze_panes = "A2"
    workbook.save(output)


def process(raws: Iterable[str]) -> dict:
    """按目录分组处理，每个目录生成一个 namelist.xlsx。"""
    pdfs, invalid = collect_pdfs(raws)
    groups: OrderedDict[Path, list[Path]] = OrderedDict()
    for pdf in pdfs:
        groups.setdefault(pdf.parent, []).append(pdf)

    records: list[dict] = []
    outputs: list[Path] = []
    for folder, files in groups.items():
        folder_records = [read_one(pdf) for pdf in files]
        output = folder / OUTPUT_NAME
        write_excel(output, folder_records)
        outputs.append(output)
        records.extend(folder_records)
        print(f"生成：{output}（{len(folder_records)} 项）")

    for record in records:
        if record["status"] != "ok":
            print(f"  {record['part_no']}：{record['reason']}")

    counts = {
        "total": len(records),
        "ok": sum(1 for r in records if r["status"] == "ok"),
        "missing": sum(1 for r in records if r["status"] == "missing"),
        "failed": sum(1 for r in records if r["status"] == "failed"),
    }
    return {
        "records": records,
        "outputs": outputs,
        "counts": counts,
        "invalid": invalid,
    }


def _show_version(value: bool) -> None:
    if value:
        print(f"noname v{__version__}")
        raise typer.Exit(code=0)


app = typer.Typer(
    add_completion=False,
    rich_markup_mode=None,
    context_settings={"help_option_names": ["-h", "--help"]},
    help="读取 PDF 文件名与标题栏零件名，生成 namelist.xlsx。",
)


@app.command(no_args_is_help=False)
def cli(
    paths: Optional[List[str]] = typer.Argument(
        None, help="PDF 文件或目录，可写多个；不写则处理当前目录"),
    version: bool = typer.Option(
        False, "-v", "--version", is_eager=True, callback=_show_version,
        help="显示版本号并退出",
    ),
) -> None:
    """读取 PDF 文件名与标题栏零件名，生成 namelist.xlsx。"""
    result = process(paths or (".",))

    for raw in result["invalid"]:
        print(f"Invalid argument: {raw}")

    if not result["outputs"]:
        print("No pdf was found!")
        raise typer.Exit(code=2 if result["invalid"] else 0)

    counts = result["counts"]
    print(
        f"完成：共 {counts['total']} 个 PDF，"
        f"已读取 {counts['ok']}，未找到 {counts['missing']}，失败 {counts['failed']}"
    )
    raise typer.Exit(code=2 if (counts["failed"] or result["invalid"]) else 0)


if __name__ == "__main__":
    app()
