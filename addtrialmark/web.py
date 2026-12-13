"""addtrialmark 的 Web 接口：固定使用默认印章参数，支持反向操作（删除印章）。

各 PDF 在原文件所在目录原地处理。
"""

from __future__ import annotations

from pathlib import Path

import webcore
import addtrialmark as core


def handle(action: str, payload: dict, query: dict, raw: bytes = b"") -> dict:
    if action != "run":
        raise ValueError(f"未知操作：{action}")
    return _run(payload)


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


def _run(payload: dict) -> dict:
    targets = _targets(payload)

    reverse = bool(payload.get("reverse", False))
    opts = core.StampOptions(
        paths=tuple(str(t) for t in targets),
        backup=False,
        recursive=False,
        stamp_width=140.0,
        margin_right=465.0,
        margin_bottom=108.0,
        text=core.DEFAULT_TEXT,
        font=None,
        remove_stamp=reverse,
    )

    with webcore.job_lock:
        core.ERRORS.clear()
        core.STATS.update({"removed_pages": 0, "removed_files": 0, "skipped_pages": 0})
        with webcore.capture_output() as (out, err):
            font_obj, builtin = core.load_font(opts.font)
            pdfs, invalid = core.collect_targets(opts.paths, opts.recursive)
            processed = []
            for pdf in pdfs:
                pdf = pdf.resolve()
                if core.process(pdf, opts, font_obj, builtin):
                    processed.append(pdf.name)

            captured_err = webcore.text_of(err)
            captured_out = webcore.text_of(out)

    if not pdfs:
        raise ValueError(f"没有找到 PDF 文件：{'、'.join(str(t) for t in targets)}")

    save_locations = []
    seen_folders = set()
    for pdf in pdfs:
        folder = pdf.resolve().parent
        key = str(folder).casefold()
        if key not in seen_folders:
            seen_folders.add(key)
            save_locations.append({
                "path": str(folder),
                "open_folder_token": webcore.register_folder(folder),
            })

    lines = []
    if reverse:
        lines.append(f"共检查 {len(pdfs)} 个 PDF。")
        removed_pages = core.STATS["removed_pages"]
        removed_files = core.STATS["removed_files"]
        if removed_pages:
            lines.append(f"已删除印章：{removed_pages} 页 / {removed_files} 个文件。")
        else:
            lines.append("没有找到可删除的印章。")
        if core.STATS["skipped_pages"]:
            lines.append(f"有 {core.STATS['skipped_pages']} 页无法定位印章内容流，已跳过。")
    else:
        lines.append(f"共检查 {len(pdfs)} 个 PDF，实际修改 {len(processed)} 个文件。")
        if processed:
            lines.append("已盖章：" + "、".join(processed))
    lines.append("保存位置：" + "、".join(item["path"] for item in save_locations))
    if invalid:
        lines.append("无效路径：" + "、".join(str(item) for item in invalid))
    for message in core.ERRORS:
        lines.append(message)
    if captured_err:
        lines.append(captured_err)
    if captured_out:
        lines.append(captured_out)

    return {
        "ok": True,
        "total": len(pdfs),
        "processed": processed,
        "errors": list(core.ERRORS),
        "save_locations": save_locations,
        "log": "\n".join(lines),
    }
