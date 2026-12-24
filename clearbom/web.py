"""clearbom 的 Web 接口：按页面上的规则清理 BOM，并提供规则的保存与导入。"""

from __future__ import annotations

from pathlib import Path

import webcore
import clearbom as core


def _target(payload: dict) -> Path:
    raw = str(payload.get("path") or "").strip().strip('"')
    if not raw:
        raise ValueError("请选择 Excel 或 CSV 的 BOM 文件。")
    path = Path(raw).expanduser()
    if not path.is_file():
        raise ValueError(f"文件不存在：{path}")
    return path


def _rules(payload: dict) -> list[core.Rule]:
    return core.parse_rules(payload.get("rules"))


def _run(payload: dict) -> dict:
    target = _target(payload)
    rules = _rules(payload)

    with webcore.capture_output() as (out, err):
        result = core.process(target, rules)

    output = Path(result["output"])
    log = webcore.text_of(out)
    err_text = webcore.text_of(err)
    if err_text:
        log = (log + "\n" + err_text).strip()

    return {
        "ok": True,
        "counts": {
            "total": result["total"],
            "removed": result["removed"],
            "kept": result["kept"],
        },
        "rules": result["rules"],
        "warnings": result.get("warnings", []),
        "output_path": str(output),
        "output_url": webcore.register_file(output),
        "save_locations": [{
            "path": str(output.parent),
            "open_folder_token": webcore.register_folder(output.parent),
        }],
        "log": log,
    }


def _rules_load(payload: dict) -> dict:
    path = core.RULES_FILE
    return {
        "ok": True,
        "exists": path.is_file(),
        "path": str(path),
        "rules": [rule.to_dict() for rule in core.load_rules_file()],
    }


def _rules_save(payload: dict) -> dict:
    rules = _rules(payload)
    path = core.save_rules_file(rules)
    return {
        "ok": True,
        "path": str(path),
        "rules": [rule.to_dict() for rule in rules],
    }


def _rules_export(payload: dict) -> dict:
    rules = _rules(payload)
    raw = str(payload.get("dest") or "").strip().strip('"')
    if not raw:
        raise ValueError("请选择保存位置。")
    path = core.save_rules_file(rules, Path(raw).expanduser())
    return {
        "ok": True,
        "path": str(path),
        "rules": [rule.to_dict() for rule in rules],
        "save_locations": [{
            "path": str(path.parent),
            "open_folder_token": webcore.register_folder(path.parent),
        }],
    }


def _rules_import(payload: dict) -> dict:
    raw = str(payload.get("path") or "").strip().strip('"')
    if not raw:
        raise ValueError("请选择规则 JSON 文件。")
    path = Path(raw).expanduser()
    if not path.is_file():
        raise ValueError(f"文件不存在：{path}")
    if path.suffix.lower() != ".json":
        raise ValueError("请选择 .json 规则文件。")
    rules = core.load_rules_file(path)
    if not rules:
        raise ValueError(f"没有可用的规则：{path.name}")
    return {
        "ok": True,
        "path": str(path),
        "rules": [rule.to_dict() for rule in rules],
    }


_ACTIONS = {
    "run": _run,
    "rules-load": _rules_load,
    "rules-save": _rules_save,
    "rules-export": _rules_export,
    "rules-import": _rules_import,
}


def handle(action: str, payload: dict, query: dict, raw: bytes = b"") -> dict:
    handler = _ACTIONS.get(action)
    if handler is None:
        raise ValueError(f"未知操作：{action}")
    return handler(payload)
