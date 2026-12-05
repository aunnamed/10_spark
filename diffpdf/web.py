"""diffpdf 的 Web 接口：固定使用默认参数（默认 --both、逐页对齐）调用 execute()。

页面只提供「两个路径」和「CSV 清单」两种输入方式，参数一律用脚本默认值，
生成的 HTML 报告登记为可打开的文件。
"""

from __future__ import annotations

import json
import tempfile
import time
import uuid
from pathlib import Path

import webcore
import diffpdf as core

REPORT_DIR = webcore.PROJECT_ROOT / "reports"


def _text(value) -> str:
    return str(value or "").strip().strip('"')


def _check_pdf(label: str, path: Path) -> None:
    if path.is_file() and path.suffix.lower() != ".pdf":
        raise ValueError(f"{label}选择的文件不是 PDF：{path.name}")


def handle(action: str, payload: dict, query: dict, raw: bytes = b"") -> dict:
    if action != "run":
        raise ValueError(f"未知操作：{action}")

    mode = str(payload.get("mode") or "pair").strip().lower()
    left = right = csv_list = ""

    if mode == "csv":
        csv_list = _text(payload.get("csv"))
        if not csv_list:
            raise ValueError("请选择 CSV 批量清单。")
        csv_path = Path(csv_list).expanduser()
        if not csv_path.exists():
            raise ValueError(f"文件不存在：{csv_list}")
        if csv_path.is_dir():
            raise ValueError("CSV 批量清单必须是一个文件，不能是文件夹。")
        if csv_path.suffix.lower() != ".csv":
            raise ValueError("CSV 批量清单必须是 .csv 文件。")
        csv_list = str(csv_path)
    else:
        left = _text(payload.get("left"))
        right = _text(payload.get("right"))
        if not left or not right:
            raise ValueError("请选择左右两侧的 PDF 或文件夹。")
        left_path = Path(left).expanduser()
        right_path = Path(right).expanduser()
        for label, target in (("左侧", left_path), ("右侧", right_path)):
            if not target.exists():
                raise ValueError(f"{label}路径不存在：{target}")
            _check_pdf(label, target)
        if left_path.is_file() != right_path.is_file():
            raise ValueError("左侧与右侧类型冲突：请两侧都选文件，或两侧都选文件夹。")
        left, right = str(left_path), str(right_path)

    raw_dest = _text(payload.get("dest_dir"))
    if raw_dest:
        dest = Path(raw_dest).expanduser()
        try:
            dest.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ValueError(f"无法创建保存目录：{exc}") from exc
        if not dest.is_dir():
            raise ValueError("保存位置必须是文件夹。")
    else:
        dest = REPORT_DIR
        dest.mkdir(parents=True, exist_ok=True)
    out = dest / f"diff_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.html"

    opts = core.DiffOptions(
        a=left or None,
        b=right or None,
        files=csv_list or None,
        out=str(out),
        dpi=150,
        threshold=24,
        min_pixels=8,
        min_ratio=0.0,
        blur=0.0,
        img_width=520,
        zoom_width=1600,
        save_images=False,
        no_progress=True,
        password=None,
        allow_left=True,          # 默认 --both：任一侧独有文件也出报告
        allow_right=True,
        align=True,
        debug_align=False,
        basename_only=False,
    )

    summary = None
    with tempfile.TemporaryDirectory(prefix="diffpdf_summary_") as temp_dir:
        opts.json = str(Path(temp_dir) / "summary.json")
        started = time.time()
        with webcore.capture_output() as (stdout, stderr):
            code = core.execute(opts)
        elapsed = time.time() - started

        summary_path = Path(opts.json)
        if code in (0, 1) and summary_path.is_file():
            data = json.loads(summary_path.read_text(encoding="utf-8"))
            summary = {
                "total_pages": data["total_pages"],
                "diff_pages": data["diff_pages"],
                "missing": data["missing"],
            }

    log = webcore.text_of(stdout)
    err_text = webcore.text_of(stderr)
    if err_text:
        log = (log + "\n" + err_text).strip()

    result = {
        "ok": True,
        "code": code,
        "elapsed": round(elapsed, 1),
        "log": log,
        "report_path": str(out),
    }
    if summary is not None:
        result["summary"] = summary
    if out.is_file():
        result["report_url"] = webcore.register_file(out)
    return result
