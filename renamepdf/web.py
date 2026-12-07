"""renamepdf 的 Web 接口：固定使用默认命名规则，支持反向操作（删除文件名片段）。

保存位置与原文件所在目录相同则原地改名；选择其他文件夹则复制文件到该目录后再改名，
原文件保持不动。
"""

from __future__ import annotations

import shutil
from pathlib import Path

import webcore
import renamepdf as core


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
    use_prefix = bool(payload.get("use_prefix", True))
    use_suffix = bool(payload.get("use_suffix", True))
    if not use_prefix and not use_suffix:
        raise ValueError("请至少勾选前缀或后缀。")

    pdfs, _invalid = core.collect_targets(tuple(str(t) for t in targets), False)
    if not pdfs:
        raise ValueError(f"没有找到 PDF 文件：{'、'.join(str(t) for t in targets)}")

    work_paths: list[Path] = []
    for pdf in pdfs:
        pdf = pdf.resolve()
        if dest == pdf.parent:            # 保存到原目录：直接改原文件
            work_paths.append(pdf)
            continue
        output = dest / pdf.name
        if output.exists():               # 多选的文件可能重名，避免覆盖
            output = core.unique_target(output)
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
        use_prefix=use_prefix,
        use_suffix=use_suffix,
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
