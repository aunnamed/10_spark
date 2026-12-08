"""mkbom 的 Web 接口：固定使用默认参数调用 main()，默认输出 Excel。"""

from __future__ import annotations

from pathlib import Path

import webcore
import mkbom as core


def handle(action: str, payload: dict, query: dict, raw: bytes = b"") -> dict:
    if action != "run":
        raise ValueError(f"未知操作：{action}")

    raw_path = str(payload.get("csv_path") or "").strip().strip('"')
    if not raw_path:
        raise ValueError("请选择顶层 BOM PDF 或 CSV 文件。")
    src = Path(raw_path).expanduser()
    if not src.exists():
        raise ValueError(f"文件不存在：{src}")
    if src.is_dir():
        raise ValueError("这里需要选择 BOM PDF 或 CSV 文件，不能是文件夹。")
    if src.suffix.lower() not in (".pdf", ".csv"):
        raise ValueError("请选择 .pdf 或 .csv 文件。")
    src = src.resolve()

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
    excel = payload.get("excel", True) is not False
    out_path = dest / (src.stem + ("_bom.xlsx" if excel else "_bom.csv"))

    pattern = "{col1}.pdf" if src.suffix.lower() == ".pdf" else "{col1}.csv"
    argv = [
        str(src),
        "-l", "0",
        "-p", pattern,
        "-c", "1",
        "-r", "1",
        "-d", "30",
        "-o", str(out_path),
    ]
    if excel:
        argv.append("--excel")
    with webcore.capture_output() as (out, err):
        try:
            code = core.main(argv)
        except SystemExit as exc:
            if isinstance(exc.code, int):
                code = exc.code
            else:
                code = 0 if exc.code is None else 1

    log = webcore.text_of(out)
    err_text = webcore.text_of(err)
    if err_text:
        log = (log + "\n" + err_text).strip()

    out_path = out_path.resolve()

    result = {
        "ok": True,
        "code": code,
        "output_path": str(out_path),
        "log": log,
    }
    if code == 0 and out_path.is_file():
        result["open_folder_token"] = webcore.register_folder(out_path.parent)
    return result
