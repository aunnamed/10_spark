"""addtrialmark 的 Web 接口：固定使用默认印章参数，支持反向操作（删除印章）。

保存位置与原文件所在目录相同则覆盖原文件，选择其他文件夹则生成新文件。
"""

from __future__ import annotations

import shutil
from pathlib import Path

import webcore
import addtrialmark as core


def handle(action: str, payload: dict, query: dict, raw: bytes = b"") -> dict:
    if action != "run":
        raise ValueError(f"未知操作：{action}")
    return _run(payload)


def _run(payload: dict) -> dict:
    raw_path = str(payload.get("path") or "").strip().strip('"')
    if not raw_path:
        raise ValueError("请选择 PDF 文件或文件夹。")
    target = Path(raw_path).expanduser()
    if not target.exists():
        raise ValueError(f"路径不存在：{target}")
    if target.is_file() and target.suffix.lower() != ".pdf":
        raise ValueError("选择的文件不是 PDF。")

    raw_dest = str(payload.get("dest_dir") or "").strip().strip('"')
    if not raw_dest:
        raise ValueError("请选择保存位置。")
    dest = Path(raw_dest).expanduser()
    try:
        dest.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(f"无法创建保存目录：{exc}") from exc
    if not dest.is_dir():
        raise ValueError("保存位置必须是文件夹。")
    dest = dest.resolve()

    reverse = bool(payload.get("reverse", False))
    root = target.resolve() if target.is_dir() else target.parent.resolve()
    in_place = dest == root
    opts = core.StampOptions(
        paths=(str(target),),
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
                if in_place:
                    if core.process(pdf, opts, font_obj, builtin):
                        processed.append(pdf.name)
                    continue

                try:
                    rel = pdf.resolve().relative_to(root)
                except (OSError, ValueError):
                    rel = Path(pdf.name)
                output = dest / rel
                try:
                    output.parent.mkdir(parents=True, exist_ok=True)
                except OSError as exc:
                    core.ERRORS.append(f"× 无法创建目录 {output.parent}: {exc}")
                    continue
                existed = output.exists()
                try:
                    shutil.copy2(pdf, output)
                except OSError as exc:
                    core.ERRORS.append(f"× 复制失败 {pdf.name}: {exc}")
                    continue
                changed = core.process(output, opts, font_obj, builtin)
                if not changed and not existed:
                    try:
                        output.unlink()
                    except OSError:
                        pass
                if changed:
                    processed.append(str(rel))

            captured_err = webcore.text_of(err)
            captured_out = webcore.text_of(out)

    if not pdfs:
        raise ValueError(f"没有找到 PDF 文件：{target}")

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
    lines.append(f"保存位置：{dest}")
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
        "dest_dir": str(dest),
        "open_folder_token": webcore.register_folder(dest),
        "log": "\n".join(lines),
    }
