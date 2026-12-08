"""diffbom 的 Web 接口：比较两个 BOM 文件并返回结构化差异。"""

from __future__ import annotations

from pathlib import Path

import diffbom as core
import webcore


def _bom_path(payload: dict, key: str, label: str) -> Path:
    raw = str(payload.get(key) or "").strip().strip('"')
    if not raw:
        raise ValueError(f"请选择{label} BOM 文件。")
    path = Path(raw).expanduser()
    if not path.is_file():
        raise ValueError(f"文件不存在：{path}")
    if path.suffix.lower() not in core.SUPPORTED_SUFFIXES:
        raise ValueError("仅支持 .csv、.xlsx、.xlsm 文件。")
    return path.resolve()


def _unique_report_path(dest: Path, left: Path, right: Path) -> Path:
    base = f"{left.stem}_与_{right.stem}_对比"
    candidate = dest / f"{base}.html"
    index = 2
    while candidate.exists():
        candidate = dest / f"{base}_{index}.html"
        index += 1
    return candidate


def handle(action: str, payload: dict, query: dict, raw: bytes = b"") -> dict:
    if action != "run":
        raise ValueError(f"未知操作：{action}")

    left = _bom_path(payload, "left", "旧版")
    right = _bom_path(payload, "right", "新版")
    raw_dest = str(payload.get("dest_dir") or "").strip().strip('"')
    if not raw_dest:
        raise ValueError("请选择报告保存位置。")
    dest = Path(raw_dest).expanduser()
    try:
        dest.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(f"无法创建保存目录：{exc}") from exc
    if not dest.is_dir():
        raise ValueError("保存位置必须是文件夹。")
    dest = dest.resolve()
    try:
        with webcore.capture_output() as (out, err):
            result = core.compare_files(left, right)
            report_path = _unique_report_path(dest, left, right)
            report_path.write_text(core.build_html(result), encoding="utf-8")
            report_url = webcore.register_file(report_path)
    except Exception as exc:
        raise RuntimeError(f"BOM 比对失败：{exc}") from exc

    log = (webcore.text_of(out) + "\n" + webcore.text_of(err)).strip()
    return {
        "ok": True,
        "code": 0 if result["same"] else 1,
        "same": result["same"],
        "summary": result["summary"],
        "differences": result["differences"],
        "report_url": report_url,
        "output_path": str(report_path),
        "log": log,
    }
