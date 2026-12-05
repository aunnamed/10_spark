"""renamepdf 的 Web 接口：固定使用默认命名规则，支持反向操作（删除文件名片段）。

保存位置与原文件所在目录相同则原地改名；选择其他文件夹则复制文件到该目录后再改名，
原文件保持不动。
"""

from __future__ import annotations

import shutil
from pathlib import Path

import webcore
import renamepdf as core


def handle(action: str, payload: dict, query: dict, raw: bytes = b"") -> dict:
    if action != "run":
        raise ValueError(f"未知操作：{action}")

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
    pdfs, _invalid = core.collect_targets((str(target),), False)
    if not pdfs:
        raise ValueError(f"没有找到 PDF 文件：{target}")

    work_paths: list[Path] = []
    for pdf in pdfs:
        if in_place:
            work_paths.append(pdf)
            continue
        try:
            rel = pdf.resolve().relative_to(root)
        except (OSError, ValueError):
            rel = Path(pdf.name)
        output = dest / rel
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ValueError(f"无法创建目录 {output.parent}：{exc}") from exc
        try:
            shutil.copy2(pdf, output)
        except OSError as exc:
            raise ValueError(f"复制失败 {pdf.name}：{exc}") from exc
        work_paths.append(output)

    opts = core.RenameOptions(
        paths=tuple(work_paths),
        origin="top-left",
        prefix_rect=None,
        suffix_rect=None,
        page=1,
        sep="-",
        recursive=False,
        dry_run=False,
        no_progress=True,
        remove=reverse,
        case_mode="lower",
        case_explicit=False,
    )

    records: list[dict] = []
    with webcore.capture_output() as (out, err):
        code = core.run(opts, records)

    log = webcore.text_of(out)
    err_text = webcore.text_of(err)
    if err_text:
        log = (log + "\n" + err_text).strip()

    counts = {"renamed": 0, "skipped": 0, "failed": 0, "unchanged": 0}
    for record in records:
        key = record.get("status")
        if key in counts:
            counts[key] += 1

    return {
        "ok": True,
        "code": code,
        "records": records,
        "counts": counts,
        "dest_dir": str(dest),
        "open_folder_token": webcore.register_folder(dest),
        "log": log,
    }
