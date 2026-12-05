"""pdf2png 的 Web 接口：由根目录 server.py 调用。

转换结果统一渲染到项目临时目录（temp/pdf2png/），不再写入原 PDF 所在目录；
重启服务时清空临时目录。勾选下载时按 webcore 登记的文件复制到指定目录。
"""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path

import pymupdf

import webcore

TEMP_ROOT = webcore.PROJECT_ROOT / "temp" / "pdf2png"

# 重启服务时清理上一次运行留下的临时图片
if TEMP_ROOT.exists():
    shutil.rmtree(TEMP_ROOT, ignore_errors=True)
TEMP_ROOT.mkdir(parents=True, exist_ok=True)


def _dpi_of(query: dict) -> int:
    raw = (query.get("dpi") or ["144"])[0]
    try:
        dpi = int(raw)
    except (TypeError, ValueError):
        raise ValueError("分辨率必须是整数。")
    if not 1 <= dpi <= 1200:
        raise ValueError("分辨率需要在 1 到 1200 之间。")
    return dpi


def handle(action: str, payload: dict, query: dict, raw: bytes = b"") -> dict:
    if action == "convert-path":
        return _convert_path(payload, _dpi_of(query))
    if action == "download":
        return _download(payload)
    raise ValueError(f"未知操作：{action}")


def _render_doc(doc, dpi: int, stem: str) -> list[dict]:
    """把整份文档渲染到本次转换专属的临时目录。"""
    session = TEMP_ROOT / uuid.uuid4().hex[:12]
    session.mkdir(parents=True, exist_ok=True)
    stem = stem.strip() or "page"
    records = []
    for page_num, page in enumerate(doc, start=1):
        pix = page.get_pixmap(dpi=dpi)
        output = session / f"{stem}_page{page_num}.png"
        pix.save(output)
        records.append({
            "page": page_num,
            "name": output.name,
            "width": pix.width,
            "height": pix.height,
            "path": output,
        })
    return records


def _result(records: list[dict], dpi: int) -> dict:
    return {
        "ok": True,
        "dpi": dpi,
        "count": len(records),
        "outputs": [
            {
                "page": item["page"],
                "name": item["name"],
                "width": item["width"],
                "height": item["height"],
                "url": webcore.register_file(item["path"]),
            }
            for item in records
        ],
    }


def _convert_path(payload: dict, dpi: int) -> dict:
    raw_path = str(payload.get("path", "")).strip().strip('"')
    if not raw_path:
        raise ValueError("请填写 PDF 文件路径。")
    pdf_path = Path(raw_path).expanduser()
    if not pdf_path.is_file():
        raise ValueError(f"文件不存在：{pdf_path}")
    if pdf_path.suffix.lower() != ".pdf":
        raise ValueError("路径必须指向 .pdf 文件。")
    try:
        doc = pymupdf.open(pdf_path)
    except pymupdf.FileDataError as exc:
        raise ValueError("不是有效的 PDF 文件。") from exc
    with doc:
        return _result(_render_doc(doc, dpi, pdf_path.stem), dpi)


def _unique(target: Path) -> Path:
    """目标文件已存在时追加 _1、_2 …，避免覆盖。"""
    if not target.exists():
        return target
    index = 1
    while True:
        candidate = target.with_name(f"{target.stem}_{index}{target.suffix}")
        if not candidate.exists():
            return candidate
        index += 1


def _download(payload: dict) -> dict:
    urls = payload.get("urls") or []
    if not isinstance(urls, list) or not urls:
        raise ValueError("请先勾选要下载的图片。")
    raw_dest = str(payload.get("dest_dir") or "").strip().strip('"')
    if not raw_dest:
        raise ValueError("请填写保存目录。")
    dest = Path(raw_dest).expanduser()
    try:
        dest.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(f"无法创建保存目录：{exc}") from exc
    if not dest.is_dir():
        raise ValueError("保存位置必须是文件夹。")

    saved, skipped = [], []
    for url in urls:
        token = str(url).strip().rsplit("/", 1)[-1]
        source = webcore.resolve_file(token)
        if source is None:
            skipped.append(str(url))
            continue
        target = _unique(dest / source.name)
        shutil.copy2(source, target)
        saved.append(target.name)
    return {
        "ok": True,
        "saved": saved,
        "skipped": skipped,
        "dest_dir": str(dest.resolve()),
    }
