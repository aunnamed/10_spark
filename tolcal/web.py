"""tolcal 的 Web 接口：计算尺寸链并保存 HTML 报告。"""

from __future__ import annotations

from pathlib import Path

import tolcal as core
import webcore


def _report_path(payload: dict) -> Path:
    dest = str(payload.get("dest") or "").strip().strip('"')
    if not dest:
        raise ValueError("请先选择保存位置。")
    target = Path(dest).expanduser()
    if target.suffix == "":
        target = target.with_suffix(".html")
    elif target.suffix.lower() != ".html":
        target = Path(f"{target}.html")
    if not target.parent.is_dir():
        raise ValueError(f"保存目录不存在：{target.parent}")
    return core.unique_path(target)


def handle(action: str, payload: dict, query: dict, raw: bytes = b"") -> dict:
    if action == "calc":
        result = core.calculate(payload.get("rows"))
        return {"ok": True, "result": result, "chart": core.chart_data(result)}

    if action == "save":
        result = core.calculate(payload.get("rows"))
        target_path = _report_path(payload)
        target_path.write_text(core.build_html(result), encoding="utf-8")
        return {
            "ok": True,
            "result": result,
            "chart": core.chart_data(result),
            "output_path": str(target_path),
            "report_url": webcore.register_file(target_path),
            "open_folder_token": webcore.register_folder(target_path.parent),
        }

    raise ValueError(f"未知操作：{action}")
