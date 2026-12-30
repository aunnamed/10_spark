"""commentpdf 的 Web 接口：生成批注页面，并把页面提交的批注写回 PDF。"""

from __future__ import annotations

import base64
import binascii
import time
from pathlib import Path

import webcore
import commentpdf as core

PNG_PREFIX = "data:image/png;base64,"
MAX_IMAGE_BYTES = 32 * 1024 * 1024


def _decode_png(value) -> bytes | None:
    """只接受浏览器导出的 PNG dataURL，解码异常或超限时返回 None。"""
    if not isinstance(value, str) or not value.startswith(PNG_PREFIX):
        return None
    try:
        data = base64.b64decode(value[len(PNG_PREFIX):], validate=True)
    except (ValueError, binascii.Error):
        return None
    if not data.startswith(core.PNG_MAGIC) or len(data) > MAX_IMAGE_BYTES:
        return None
    return data

# 批注令牌 -> 参与本次批注的 PDF；保存时只允许写回这里登记过的文件
_REGISTRY: dict[str, dict] = {}
_TTL = 12 * 3600


def _purge() -> None:
    now = time.time()
    for token in [key for key, item in _REGISTRY.items() if now - item["created"] > _TTL]:
        _REGISTRY.pop(token, None)


def _paths(payload: dict) -> list[Path]:
    raw = payload.get("paths")
    items = [str(item).strip().strip('"') for item in raw] if isinstance(raw, list) else []
    items = [item for item in items if item]
    if not items:
        text = str(payload.get("path") or "").replace("\n", ";")
        items = [part.strip().strip('"') for part in text.split(";") if part.strip()]
    if not items:
        raise ValueError("请选择 PDF 文件或文件夹。")
    return [Path(item).expanduser() for item in items]


def _prepare(payload: dict) -> dict:
    paths = _paths(payload)
    started = time.time()
    with webcore.job_lock:
        report, entries, token = core.generate(paths)
    elapsed = time.time() - started
    _purge()
    _REGISTRY[token] = {"files": [entry["path"] for entry in entries],
                        "created": time.time()}

    pages = sum(len(entry["pages"]) for entry in entries)
    folders = []
    for entry in entries:
        parent = Path(entry["path"]).parent
        if parent not in folders:
            folders.append(parent)

    return {
        "ok": True,
        "report_name": report.name,
        "report_path": str(report),
        "report_url": webcore.register_file(report),
        "files": len(entries),
        "pages": pages,
        "elapsed": round(elapsed, 1),
        "save_locations": [
            {"path": str(folder), "open_folder_token": webcore.register_folder(folder)}
            for folder in folders
        ],
    }


def _save(payload: dict) -> dict:
    token = str(payload.get("token") or "").strip()
    state = _REGISTRY.get(token)
    if state is None:
        raise ValueError("批注页面已失效，请回到功能页重新生成。")

    entries = payload.get("files")
    if not isinstance(entries, list) or not entries:
        raise ValueError("没有可保存的批注。")

    outputs: list[Path] = []
    with webcore.job_lock:
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            try:
                index = int(entry.get("index"))
            except (TypeError, ValueError):
                continue
            if not 0 <= index < len(state["files"]):
                continue
            pages = entry.get("pages")
            if not isinstance(pages, dict) or not pages:
                continue
            images: dict[int, bytes] = {}
            for raw_page, value in pages.items():
                try:
                    page_no = int(raw_page)
                except (TypeError, ValueError):
                    continue
                if page_no < 0:
                    continue
                data = _decode_png(value)
                if data is not None:
                    images[page_no] = data
            if not images:
                continue
            source = Path(state["files"][index])
            dest = core.unique_path(source.with_name(f"{source.stem}_annotated.pdf"))
            core.annotate_pdf(source, dest, images)
            outputs.append(dest)

    if not outputs:
        raise ValueError("没有可保存的批注。")

    folder = outputs[0].parent
    return {
        "ok": True,
        "files": [
            {"name": item.name, "url": webcore.register_file(item), "path": str(item)}
            for item in outputs
        ],
        "folder": str(folder),
        "open_folder_token": webcore.register_folder(folder),
    }


def handle(action: str, payload: dict, query: dict, raw: bytes = b"") -> dict:
    if action == "prepare":
        return _prepare(payload)
    if action == "save":
        return _save(payload)
    raise ValueError(f"未知操作：{action}")
