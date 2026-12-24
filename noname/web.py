"""noname 的 Web 接口：读取 PDF 零件名，在各自目录生成 namelist.xlsx。"""

from __future__ import annotations

from pathlib import Path

import webcore
import noname as core


def _targets(payload: dict) -> list[Path]:
    """读取页面提交的路径：优先 paths 多选列表，否则兼容单个 path。"""
    raw_paths = payload.get("paths")
    raw_list = [str(item).strip().strip('"') for item in raw_paths] \
        if isinstance(raw_paths, list) else []
    raw_list = [item for item in raw_list if item]
    if not raw_list:
        single = str(payload.get("path") or "").strip().strip('"')
        raw_list = [single] if single else []
    if not raw_list:
        raise ValueError("请选择 PDF 文件或文件夹。")

    targets = []
    for raw in raw_list:
        target = Path(raw).expanduser()
        if not target.exists():
            raise ValueError(f"路径不存在：{target}")
        if target.is_file() and target.suffix.lower() != ".pdf":
            raise ValueError(f"选择的文件不是 PDF：{target.name}")
        targets.append(target)
    return targets


def handle(action: str, payload: dict, query: dict, raw: bytes = b"") -> dict:
    if action != "run":
        raise ValueError(f"未知操作：{action}")

    targets = _targets(payload)

    with webcore.capture_output() as (out, err):
        result = core.process(targets)

    if not result["outputs"]:
        raise ValueError(f"没有找到 PDF 文件：{'、'.join(str(t) for t in targets)}")

    save_locations = []
    for output in result["outputs"]:
        folder = output.parent
        save_locations.append({
            "path": str(folder),
            "open_folder_token": webcore.register_folder(folder),
        })

    log = webcore.text_of(out)
    err_text = webcore.text_of(err)
    if err_text:
        log = (log + "\n" + err_text).strip()

    return {
        "ok": True,
        "records": result["records"],
        "counts": result["counts"],
        "save_locations": save_locations,
        "log": log,
    }
