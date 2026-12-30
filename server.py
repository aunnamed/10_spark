#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""图纸处理工具集 —— 唯一的 Web 服务入口。

启动：
    python server.py                 # 使用 config.json 里的 host/port
    python server.py --port 8010     # 临时换端口
    python server.py --host 0.0.0.0  # 允许内网其他电脑访问

首页列出 config.json 中启用的功能模块；各模块的处理逻辑位于各自目录的
web.py 中，增减模块只需要改 config.json。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import mimetypes
import os
import re
import sys
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse
from urllib.request import Request, urlopen

import webcore
import transfer

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
WEB_DIR = ROOT / "web"

MODULES: dict[str, dict] = {}
HANDLERS: dict[str, object] = {}

TEXT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
}

ALLOWED_SYNC_SUFFIXES = {".py", ".html", ".css", ".js", ".json", ".pdf"}

# 模块目录里可以随页面直接下载的说明文件类型
MODULE_ASSET_TYPES = {".html", ".pdf", ".png", ".svg"}


# ---------------------------------------------------------------- 配置与模块


def load_config() -> dict:
    """每次从磁盘读取，便于手工编辑后无需改代码。"""
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def _safe_relative(rel: str) -> str | None:
    """校验同步/静态文件路径：必须是项目内的相对路径，且扩展名在白名单内。"""
    if not rel:
        return None
    path = Path(str(rel).replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts:
        return None
    if path.suffix.lower() not in ALLOWED_SYNC_SUFFIXES:
        return None
    return path.as_posix()


def load_modules(config: dict) -> None:
    """按配置加载各模块的 web.py；模块目录会加入 sys.path 以便导入同目录脚本。"""
    MODULES.clear()
    HANDLERS.clear()
    for item in config.get("modules", []):
        if not item.get("enabled", True):
            continue
        module_id = str(item.get("id", "")).strip()
        web_rel = item.get("web")
        page_rel = item.get("page")
        if not module_id or not web_rel or not page_rel:
            print(f"[警告] 模块配置不完整，已跳过：{item}", file=sys.stderr)
            continue
        web_path = (ROOT / web_rel).resolve()
        page_path = (ROOT / page_rel).resolve()
        if not web_path.is_file() or not page_path.is_file():
            print(f"[警告] 模块 {module_id} 缺少文件：{web_rel} / {page_rel}", file=sys.stderr)
            continue
        folder = str(web_path.parent)
        if folder not in sys.path:
            sys.path.insert(0, folder)
        spec = importlib.util.spec_from_file_location(f"_spark_web_{module_id}", web_path)
        if spec is None or spec.loader is None:
            print(f"[警告] 无法加载模块 {module_id}: {web_rel}", file=sys.stderr)
            continue
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        MODULES[module_id] = {**item, "id": module_id, "_page": page_path}
        HANDLERS[module_id] = module
        print(f"[模块] 已加载 {item.get('name', module_id)} v{item.get('version', '?')}")


def public_modules() -> list[dict]:
    """给首页的数据：不含本机路径。"""
    result = []
    for item in MODULES.values():
        result.append({
            "id": item["id"],
            "name": item.get("name", item["id"]),
            "description": item.get("description", ""),
            "version": item.get("version", ""),
            "url": f"/m/{quote(item['id'])}/",
        })
    return result


# ---------------------------------------------------------------- 在线更新


def _remote_source(config: dict) -> tuple[str, object] | tuple[None, None]:
    """解析更新源，返回 (模式, 位置)。

    remote_base_url 支持两种写法：
      · http://192.168.1.100:8000 —— 那台机器运行着 server.py，走接口拉取
      · Z:\\spark 或 \\\\nas\\share\\spark —— 网络映射盘，直接读共享目录里的文件，
        服务器只做存储，不需要运行任何服务
    """
    update = config.get("update") or {}
    raw = str(update.get("remote_base_url", "")).strip().strip('"')
    if not raw:
        return None, None
    if re.match(r"^https?://", raw, re.IGNORECASE):
        return "http", raw.rstrip("/")
    return "dir", Path(raw)


def _http_get(url: str, timeout: float = 8.0) -> bytes:
    request = Request(url, headers={"User-Agent": "spark-tools-updater"})
    with urlopen(request, timeout=timeout) as response:
        return response.read()


def _fetch_manifest(base: str) -> dict:
    raw = _http_get(base + "/api/update/manifest")
    return json.loads(raw.decode("utf-8"))


def _read_manifest(mode: str, source) -> dict:
    """读取更新源上的 config.json：HTTP 走接口，共享目录直接读文件。"""
    if mode == "http":
        return _fetch_manifest(source)
    path = Path(source) / "config.json"
    if not path.is_file():
        raise RuntimeError(f"更新源里没有 config.json：{path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _read_dist_file(mode: str, source, rel: str) -> bytes:
    """读取更新源上的单个文件。"""
    if mode == "http":
        return _http_get(f"{source}/api/dist/file?path={quote(rel, safe='')}")
    path = Path(source) / rel
    if not path.is_file():
        raise RuntimeError(f"更新源缺少文件：{rel}")
    return path.read_bytes()


def check_update() -> dict:
    """对比本机与更新源（内网服务或共享目录）上的 config.json 版本信息。"""
    config = load_config()
    update = config.get("update") or {}
    if not update.get("enabled", True):
        return {"ok": True, "enabled": False}
    mode, source = _remote_source(config)
    if not mode:
        return {"ok": True, "enabled": False, "reason": "未配置更新源"}
    try:
        remote = _read_manifest(mode, source)
    except Exception as exc:  # 源不可用时只提示，不影响本机使用
        return {
            "ok": False,
            "enabled": True,
            "mode": mode,
            "remote_base_url": str(source),
            "error": f"无法读取更新源：{exc}",
        }

    local_version = str(config.get("version", ""))
    remote_version = str(remote.get("version", ""))
    local_mods = {str(m.get("id")): m for m in config.get("modules", [])}
    remote_mods = {str(m.get("id")): m for m in remote.get("modules", [])}

    changes = []
    for module_id, rmod in remote_mods.items():
        lmod = local_mods.get(module_id)
        local_ver = str(lmod.get("version", "")) if lmod else "未安装"
        remote_ver = str(rmod.get("version", ""))
        if lmod is None or local_ver != remote_ver:
            changes.append({
                "id": module_id,
                "name": rmod.get("name", module_id),
                "local": local_ver,
                "remote": remote_ver,
            })
    removed = sorted(set(local_mods) - set(remote_mods))
    # 安装脚本独立计版本：只改 installer.py 时也要能提示更新
    local_installer = config.get("installer") or {}
    remote_installer = remote.get("installer") or {}
    installer_change = None
    remote_installer_version = str(remote_installer.get("version", ""))
    if remote_installer_version:
        local_installer_version = str(local_installer.get("version", ""))
        if local_installer_version != remote_installer_version:
            installer_change = {
                "local": local_installer_version or "未安装",
                "remote": remote_installer_version,
            }
    has_update = (remote_version != local_version or bool(changes)
                  or bool(removed) or installer_change is not None)
    return {
        "ok": True,
        "enabled": True,
        "has_update": has_update,
        "local_version": local_version,
        "remote_version": remote_version,
        "changes": changes,
        "removed": removed,
        "installer": installer_change,
        "mode": mode,
        "remote_base_url": str(source),
    }


def _sync_manifest(config: dict) -> dict:
    """汇总需要同步的文件：配置文件 + 平台文件 + 各模块脚本与页面。"""
    files = ["config.json"]
    for rel in config.get("core_files", []):
        safe = _safe_relative(rel)
        if safe:
            files.append(safe)
    # 安装脚本单独登记，便于和运行平台文件分开维护版本
    installer = config.get("installer") or {}
    safe = _safe_relative(installer.get("file", ""))
    if safe:
        files.append(safe)
    for module in config.get("modules", []):
        for key in ("entry", "web", "page"):
            safe = _safe_relative(module.get(key, ""))
            if safe:
                files.append(safe)
        # 模块自带的附属文件（样式、脚本、规则、帮助文档）不在 entry/web/page 里，
        # 必须由 assets 显式声明，否则在线更新后这些文件仍是旧的甚至缺失
        for rel in module.get("assets") or []:
            safe = _safe_relative(rel)
            if safe:
                files.append(safe)
    # 去重并保持顺序
    return {"files": list(dict.fromkeys(files))}


def apply_update() -> dict:
    """把更新源上的 config.json 与脚本文件同步到本机。"""
    config = load_config()
    update = config.get("update") or {}
    mode, source = _remote_source(config)
    if not update.get("enabled", True) or not mode:
        raise RuntimeError("未启用在线更新，或未配置更新源。")

    remote = _read_manifest(mode, source)
    plan = _sync_manifest(remote)
    payloads: dict[str, bytes] = {}
    for rel in plan["files"]:
        if rel == "config.json":
            continue
        payloads[rel] = _read_dist_file(mode, source, rel)

    # 本机的服务地址与更新服务器地址属于环境设置，在线更新时保留本地值
    merged = dict(remote)
    merged["server"] = config.get("server", merged.get("server"))
    merged["update"] = config.get("update", merged.get("update"))
    # 共享目录属于本机环境设置，在线更新时同样保留本地值
    if "transfer" in config:
        merged["transfer"] = config["transfer"]
    payloads["config.json"] = json.dumps(merged, ensure_ascii=False, indent=2).encode("utf-8")

    written = []
    for rel, data in payloads.items():
        target = (ROOT / rel).resolve()
        if ROOT not in target.parents and target != ROOT:
            raise RuntimeError(f"拒绝写入项目目录之外的文件：{rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(target.name + ".updating")
        temp.write_bytes(data)
        os.replace(temp, target)
        written.append(rel)

    return {
        "ok": True,
        "files": written,
        "remote_version": remote.get("version", ""),
        "restart_required": True,
    }


def dist_allowed_paths(config: dict) -> set[str]:
    """服务器允许对外提供的文件清单（只包含配置里声明的文件）。"""
    return set(_sync_manifest(config)["files"])


# ---------------------------------------------------------------- 路径补全


def fs_complete(raw: str, kind: str = "dir") -> list[dict]:
    """路径自动补全：列出父目录下匹配前缀的目录，以及 kind 对应的文件类型。"""
    raw = raw.strip().strip('"')
    if not raw:
        # 空输入列出可用盘符，便于起始选择
        return [
            {"name": f"{letter}:\\", "path": f"{letter}:\\", "is_dir": True}
            for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ"
            if Path(f"{letter}:\\").exists()
        ]
    suffixes = {"pdf": {".pdf"}, "csv": {".csv"},
                "bom": {".pdf", ".csv"},
                "bom-compare": {".csv", ".xlsx", ".xlsm"}}.get(kind)
    normalized = raw.replace("/", "\\")
    if normalized.endswith("\\"):
        base, prefix = normalized, ""
    else:
        base, _, prefix = normalized.rpartition("\\")
        if not base and re.match(r"^[A-Za-z]:$", prefix):
            # "E:" -> 列出 E 盘根目录
            base, prefix = prefix + "\\", ""
        elif base and re.match(r"^[A-Za-z]:$", base):
            # "E:\图" 拆分后 base 为 "E:"，需要补回分隔符
            base = base + "\\"
    base_path = Path(base) if base else Path(".")
    try:
        entries = list(base_path.iterdir())
    except OSError:
        return []

    prefix_lower = prefix.lower()
    items = []
    for entry in entries:
        name = entry.name
        if prefix_lower and not name.lower().startswith(prefix_lower):
            continue
        try:
            is_dir = entry.is_dir()
        except OSError:
            continue
        if not is_dir and (suffixes is None or entry.suffix.lower() not in suffixes):
            continue
        path_text = str(base_path / name)
        if is_dir:
            path_text += "\\"
        items.append({"name": name, "path": path_text, "is_dir": is_dir})
    items.sort(key=lambda item: (not item["is_dir"], item["name"].lower()))
    return items[:50]


# ---------------------------------------------------------------- HTTP 处理


class Handler(BaseHTTPRequestHandler):
    server_version = "SparkTools/1.0"
    protocol_version = "HTTP/1.1"

    # ---- 基础响应 ----

    def _send(self, status: int, content_type: str, body: bytes,
              extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, payload: dict, status: int = 200) -> None:
        self._send(status, "application/json; charset=utf-8",
                   json.dumps(payload, ensure_ascii=False).encode("utf-8"))

    def _text(self, status: int, message: str) -> None:
        self._send(status, "text/plain; charset=utf-8", message.encode("utf-8"))

    def _read_body(self) -> bytes:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        return self.rfile.read(length) if length > 0 else b""

    def _read_json(self) -> dict:
        raw = self._read_body()
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"请求内容不是有效的 JSON：{exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("请求内容必须是 JSON 对象。")
        return data

    # ---- 路由 ----

    def do_GET(self) -> None:
        url = urlparse(self.path)
        path = unquote(url.path)
        try:
            if path in ("/", "/index.html"):
                self._send_file(WEB_DIR / "home.html", ".html")
            elif path.startswith("/assets/"):
                self._serve_asset(path[len("/assets/"):])
            elif path == "/api/modules":
                cfg = load_config()
                self._json({
                    "ok": True,
                    "modules": public_modules(),
                    "version": cfg.get("version", ""),
                    "site_title": cfg.get("site_title", "图纸处理工具集"),
                    "site_subtitle": cfg.get("site_subtitle", ""),
                })
            elif path == "/api/update/manifest":
                data = CONFIG_PATH.read_bytes()
                self._send(200, "application/json; charset=utf-8", data)
            elif path == "/api/dist/file":
                self._serve_dist_file(parse_qs(url.query))
            elif path == "/api/update/check":
                self._json(check_update())
            elif path.startswith("/api/output/"):
                self._serve_output(path[len("/api/output/"):])
            elif path == "/favicon.ico":
                self._send(204, "image/x-icon", b"")
            elif path.startswith("/m/"):
                self._serve_module_page(path[len("/m/"):])
            else:
                self._text(404, "页面不存在")
        except Exception as exc:  # 兜底，避免连接被直接断开
            traceback.print_exc()
            self._json({"ok": False, "error": f"服务器错误：{exc}"}, 500)

    def do_POST(self) -> None:
        url = urlparse(self.path)
        path = unquote(url.path)
        try:
            if path == "/api/browse":
                self._handle_browse()
            elif path == "/api/open-folder":
                self._handle_open_folder()
            elif path == "/api/fs/complete":
                self._handle_fs_complete()
            elif path == "/api/update/apply":
                self._json(apply_update())
            elif path == "/api/transfer/send":
                self._handle_transfer("send")
            elif path == "/api/transfer/pull":
                self._handle_transfer("pull")
            elif path.startswith("/m/") and "/api/" in path:
                self._handle_module_api(path)
            else:
                self._text(404, "接口不存在")
        except ValueError as exc:
            self._json({"ok": False, "error": str(exc)}, 400)
        except RuntimeError as exc:
            self._json({"ok": False, "error": str(exc)}, 400)
        except Exception as exc:
            traceback.print_exc()
            self._json({"ok": False, "error": f"处理失败：{exc}"}, 500)

    # ---- 具体处理 ----

    def _handle_browse(self) -> None:
        payload = self._read_json()
        kind = str(payload.get("kind", "file")).lower()
        title = str(payload.get("title", "请选择"))
        start = str(payload.get("start") or "").strip().strip('"')
        raw_types = payload.get("filetypes") or [["所有文件", "*.*"]]
        filetypes = []
        for entry in raw_types:
            if isinstance(entry, (list, tuple)) and len(entry) == 2:
                filetypes.append((str(entry[0]), str(entry[1])))
        path = webcore.browse_dialog(
            kind=kind,
            title=title,
            filetypes=filetypes,
            defaultextension=str(payload.get("defaultextension", "")),
            initialdir=start,
            multiple=bool(payload.get("multiple", False)),
        )
        if isinstance(path, list):
            self._json({"ok": True, "paths": path,
                        "path": path[0] if path else ""})
        else:
            self._json({"ok": True, "path": path})

    def _handle_open_folder(self) -> None:
        payload = self._read_json()
        token = payload.get("token")
        if not isinstance(token, str) or not token.strip():
            raise ValueError("缺少有效的文件夹令牌。")
        webcore.open_folder(token.strip())
        self._json({"ok": True})

    def _handle_fs_complete(self) -> None:
        payload = self._read_json()
        raw = str(payload.get("path", ""))
        kind = str(payload.get("kind", "dir")).lower()
        self._json({"ok": True, "items": fs_complete(raw, kind)})

    def _handle_transfer(self, action: str) -> None:
        """共享目录传输接口：只允许本机右键命令调用。

        server.host 可能是 0.0.0.0，若不限制，局域网内任何人都能移动文件；
        要求自定义请求头还能挡住浏览器跨站伪造（预检不会被响应）。
        """
        client = self.client_address[0] if self.client_address else ""
        if client not in ("127.0.0.1", "::1"):
            self._json({"ok": False, "error": "传输接口仅限本机调用。"}, 403)
            return
        if self.headers.get(transfer.TRANSFER_HEADER) != transfer.TRANSFER_HEADER_VALUE:
            self._json({"ok": False, "error": "传输接口仅限本机右键菜单调用。"}, 403)
            return
        payload = self._read_json()
        if action == "send":
            result = transfer.send_files(payload.get("paths"))
        else:
            result = transfer.pull_to(payload.get("dest"))
        self._json(result)

    def _handle_module_api(self, path: str) -> None:
        parts = path.strip("/").split("/")
        # /m/<id>/api/<action>
        if len(parts) < 4 or parts[0] != "m" or parts[2] != "api":
            self._text(404, "接口不存在")
            return
        module_id, action = parts[1], parts[3]
        handler = HANDLERS.get(module_id)
        if handler is None or not hasattr(handler, "handle"):
            self._json({"ok": False, "error": f"模块未启用：{module_id}"}, 404)
            return
        raw = self._read_body()
        payload: dict = {}
        if raw and raw[:1] in (b"{", b"[", b" ", b"\n", b"\r", b"\t"):
            try:
                decoded = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError(f"请求内容不是有效的 JSON：{exc}") from exc
            if not isinstance(decoded, dict):
                raise ValueError("请求内容必须是 JSON 对象。")
            payload = decoded
        query = parse_qs(urlparse(self.path).query)
        result = handler.handle(action, payload, query, raw)
        if not isinstance(result, dict):
            result = {"ok": True, "data": result}
        result.setdefault("ok", True)
        self._json(result)

    def _serve_module_page(self, rest: str) -> None:
        has_slash = rest.endswith("/")
        parts = [part for part in rest.strip("/").split("/") if part]
        if not parts:
            self._text(404, "页面不存在")
            return
        module_id = parts[0]
        if not has_slash and len(parts) == 1:  # /m/<id> -> /m/<id>/
            self._send(301, "text/plain; charset=utf-8", b"",
                       {"Location": f"/m/{quote(module_id)}/"})
            return
        if len(parts) > 2:
            self._text(404, "页面不存在")
            return
        module = MODULES.get(module_id)
        if module is None:
            self._text(404, "模块不存在或已停用")
            return
        if len(parts) == 1:
            self._send_file(module["_page"], ".html")
            return
        # 模块目录内的说明文件（如帮助 PDF）允许随页面一起访问
        name = parts[1]
        folder = module["_page"].parent
        target = (folder / name).resolve()
        if (folder.resolve() not in target.parents
                or target.suffix.lower() not in MODULE_ASSET_TYPES
                or not target.is_file()):
            self._text(404, "文件不存在")
            return
        self._send_file(target, target.suffix)

    def _serve_asset(self, rel: str) -> None:
        safe = Path(rel)
        if safe.is_absolute() or ".." in safe.parts:
            self._text(404, "资源不存在")
            return
        target = (WEB_DIR / safe).resolve()
        if WEB_DIR.resolve() not in target.parents or not target.is_file():
            self._text(404, "资源不存在")
            return
        self._send_file(target, target.suffix)

    def _serve_output(self, token: str) -> None:
        target = webcore.resolve_file(token.strip("/"))
        if target is None:
            self._text(404, "文件不存在或已过期")
            return
        self._send_file(target, target.suffix)

    def _serve_dist_file(self, query: dict) -> None:
        rel = _safe_relative(unquote(query.get("path", [""])[0]))
        config = load_config()
        if rel is None or rel not in dist_allowed_paths(config):
            self._text(403, "不允许下载该文件")
            return
        target = (ROOT / rel).resolve()
        if ROOT not in target.parents or not target.is_file():
            self._text(404, "文件不存在")
            return
        self._send_file(target, target.suffix)

    def _send_file(self, target: Path, suffix: str) -> None:
        if not target.is_file():
            self._text(404, "文件不存在")
            return
        content_type = TEXT_TYPES.get(suffix.lower()) or mimetypes.guess_type(str(target))[0] \
            or "application/octet-stream"
        self._send(200, content_type, target.read_bytes())

    def log_message(self, fmt: str, *args) -> None:
        # 只保留错误日志，正常请求不刷屏
        pass


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address) -> None:
        # 浏览器取消请求、刷新页面时会断开连接，这属于正常情况，不打印堆栈
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


# ---------------------------------------------------------------- 启动


def main(argv=None) -> int:
    try:
        config = load_config()
    except Exception as exc:
        print(f"读取 config.json 失败：{exc}", file=sys.stderr)
        return 1

    server_cfg = config.get("server") or {}
    parser = argparse.ArgumentParser(description="图纸处理工具集 Web 服务")
    parser.add_argument("--host", default=str(server_cfg.get("host", "127.0.0.1")),
                        help="监听地址，默认取 config.json 的 server.host")
    parser.add_argument("--port", type=int, default=int(server_cfg.get("port", 8000)),
                        help="监听端口，默认取 config.json 的 server.port")
    parser.add_argument("--open", dest="open_browser", action="store_true",
                        help="启动后自动打开浏览器")
    parser.add_argument("--no-open", dest="open_browser", action="store_false",
                        help="启动后不打开浏览器")
    parser.set_defaults(open_browser=bool(server_cfg.get("open_browser", True)))
    args = parser.parse_args(argv)

    try:
        load_modules(config)
    except Exception as exc:
        traceback.print_exc()
        print(f"加载功能模块失败：{exc}", file=sys.stderr)
        return 1

    try:
        httpd = Server((args.host, args.port), Handler)
    except OSError as exc:
        print(f"无法监听 {args.host}:{args.port} —— {exc}", file=sys.stderr)
        print("端口可能已被占用，可用 --port 换一个端口。", file=sys.stderr)
        return 1

    url = f"http://{args.host}:{args.port}/"
    print(f"服务已启动：{url}（Ctrl+C 停止）")
    print(f"功能模块 {len(MODULES)} 个：" + "、".join(
        m.get("name", mid) for mid, m in MODULES.items()))
    if args.host in ("0.0.0.0", "::"):
        print("提示：内网其他电脑可用本机 IP 访问。")
    if args.open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止。")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
