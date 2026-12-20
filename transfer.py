#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨电脑文件中转：把文件发到共享目录，或把共享目录里的文件剪切到本地。

三种角色合在一个文件里，避免复制/剪切逻辑出现多套实现：
    · server.py 导入，提供 send_files() / pull_to() 两个接口函数；
    · 资源管理器右键菜单调用 send / pull 子命令；
    · 安装器 install / uninstall 写入或删除 HKCU 右键菜单。

两台电脑的 config.json 中 transfer.shared_dir 指向同一个映射盘或 UNC 目录。
只在真正发送/剪切时检查共享目录连接，不做轮询。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"

# 传输中的临时文件：点开头 + .part，另一端剪切时跳过，避免取到半截文件
PART_PREFIX = ".spark-"
PART_SUFFIX = ".part"

# 自定义请求头：浏览器跨站请求带自定义头会触发预检，而服务不响应 OPTIONS，
# 以此挡住网页伪造调用本机传输接口。
TRANSFER_HEADER = "X-Spark-Transfer"
TRANSFER_HEADER_VALUE = "local"

REG_SEND_KEY = r"Software\Classes\*\shell\SparkTransferSend"
REG_SEND_DIR_KEY = r"Software\Classes\Directory\shell\SparkTransferSend"
REG_PULL_KEY = r"Software\Classes\Directory\Background\shell\SparkTransferPull"
REG_SEND_LABEL = "发送到另一台电脑"
REG_PULL_LABEL = "剪切到此处"

CONNECT_TIMEOUT = 8.0

# 资源管理器多选时会对每个文件各启动一次进程；用共享队列让其中一个进程
# 稍等片刻后集中发送，从而只弹一次结果窗。
QUEUE_DIR = Path(tempfile.gettempdir()) / "spark_transfer_queue"
LEADER_LOCK_NAME = "leader.lock"
LEADER_WAIT = 0.8        # 领队先等一会儿，让同时启动的其他进程把路径入队
COLLECT_MAX_WAIT = 6.0   # 领队最长收集时间
COLLECT_IDLE = 0.2       # 每轮间隔
STALE_LOCK_SECONDS = 30  # 领队异常退出后，超时的锁可被接管

# 传输是纯 I/O，与 webcore.job_lock 分开，避免大文件复制阻塞其他批处理任务
transfer_lock = threading.Lock()


# ---------------------------------------------------------------- 配置与探测


def _read_config() -> dict:
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception as exc:
        raise RuntimeError(f"读取 config.json 失败：{exc}") from exc


def load_transfer_config() -> dict:
    """读取 transfer 配置；未启用或未填共享目录时给出可执行的提示。"""
    config = _read_config()
    transfer = config.get("transfer") or {}
    if not transfer.get("enabled", True):
        raise RuntimeError("文件传输功能已停用（config.json 的 transfer.enabled=false）。")
    raw = str(transfer.get("shared_dir", "")).strip().strip('"')
    if not raw:
        raise RuntimeError(
            "未配置共享目录：请在 config.json 的 transfer.shared_dir 填写映射盘或 UNC 路径。")
    return {"shared_dir": Path(os.path.expandvars(raw)), "config": config}


def _run_with_timeout(func, seconds: float, timeout_message: str):
    """在网络盘上做目录访问可能长时间阻塞，放到线程里限时等待。"""
    outcome: dict = {}

    def worker() -> None:
        try:
            outcome["value"] = func()
        except BaseException as exc:  # 保留原始异常，交给调用方转换
            outcome["error"] = exc

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    thread.join(seconds)
    if thread.is_alive():
        raise RuntimeError(timeout_message)
    error = outcome.get("error")
    if error is not None:
        raise error
    return outcome.get("value")


def check_shared_dir(shared: Path) -> None:
    """现场确认共享目录可用：既验证存在性，也真正触发一次目录读取。"""

    def probe() -> None:
        if not shared.is_dir():
            raise RuntimeError(f"共享目录不存在或未连接：{shared}")
        try:
            os.listdir(shared)
        except OSError as exc:
            raise RuntimeError(f"无法访问共享目录：{shared}（{exc}）") from exc

    _run_with_timeout(
        probe, CONNECT_TIMEOUT,
        f"共享目录无响应，请检查映射盘连接：{shared}")


# ---------------------------------------------------------------- 文件操作


def _timestamp() -> str:
    return time.strftime("%Y%m%d_%H%M%S")


def unique_destination(folder: Path, name: str) -> Path:
    """重名时追加时间戳；同一秒仍冲突再追加序号，绝不覆盖已有文件。"""
    candidate = folder / name
    if not candidate.exists():
        return candidate
    stem, suffix = Path(name).stem, Path(name).suffix
    stamp = _timestamp()
    candidate = folder / f"{stem}_{stamp}{suffix}"
    index = 2
    while candidate.exists():
        candidate = folder / f"{stem}_{stamp}_{index}{suffix}"
        index += 1
    return candidate


def _is_part_name(name: str) -> bool:
    """传输中产生的临时文件/临时目录，另一端必须跳过。"""
    return name.startswith(PART_PREFIX)


def _iter_files(root: Path):
    """递归列出目录下的所有文件，跳过传输临时文件。"""
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            if _is_part_name(name):
                continue
            yield Path(dirpath) / name


def _copy_atomic(source: Path, target: Path) -> None:
    """先写临时文件再改名，另一端不会读到写了一半的文件。"""
    temp = target.parent / f"{PART_PREFIX}{uuid.uuid4().hex}{PART_SUFFIX}"
    try:
        shutil.copy2(source, temp)
        os.replace(temp, target)
    finally:
        if temp.exists():
            try:
                temp.unlink()
            except OSError:
                pass


def _copy_tree(source: Path, target: Path) -> tuple[int, int]:
    """把目录内容复制到尚不存在的 target，保留子目录结构。"""
    count = 0
    size = 0
    target.mkdir(parents=True)
    for file in _iter_files(source):
        dest_file = target / file.relative_to(source)
        dest_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(file, dest_file)
        count += 1
        try:
            size += dest_file.stat().st_size
        except OSError:
            pass
    return count, size


def _send_one(source: Path, shared: Path) -> dict:
    """发送单个文件或整个目录；目录整体先写临时目录再改名。"""
    if source.is_file():
        target = unique_destination(shared, source.name)
        _copy_atomic(source, target)
        return {"source": str(source), "saved_as": str(target), "kind": "file",
                "files": 1, "size": target.stat().st_size}
    if source.is_dir():
        target = unique_destination(shared, source.name)
        temp_dir = shared / f"{PART_PREFIX}{uuid.uuid4().hex}.dir-tmp"
        try:
            count, size = _copy_tree(source, temp_dir)
            os.replace(temp_dir, target)
        finally:
            if temp_dir.exists():
                shutil.rmtree(temp_dir, ignore_errors=True)
        return {"source": str(source), "saved_as": str(target), "kind": "dir",
                "files": count, "size": size}
    raise ValueError("路径不存在")


def send_files(paths) -> dict:
    """把本机文件或目录复制到共享目录，重名加时间戳。"""
    config = load_transfer_config()
    shared = config["shared_dir"]

    if isinstance(paths, str):
        paths = [paths]
    cleaned = [str(item).strip().strip('"') for item in (paths or []) if str(item).strip()]
    if not cleaned:
        raise ValueError("没有要发送的文件。")

    with transfer_lock:
        check_shared_dir(shared)
        sent, failed = [], []
        for raw in cleaned:
            try:
                sent.append(_send_one(Path(raw), shared))
            except Exception as exc:
                failed.append({"source": raw, "error": str(exc)})

        if not sent:
            detail = "；".join(f"{item['source']}（{item['error']}）" for item in failed)
            raise RuntimeError(f"发送失败：{detail}")
        return {
            "ok": True,
            "sent": sent,
            "failed": failed,
            "sent_files": sum(item["files"] for item in sent),
            "shared_dir": str(shared),
        }


def _move_file(source: Path, dest: Path) -> dict:
    target = unique_destination(dest, source.name)
    _copy_atomic(source, target)
    source.unlink()  # 复制并改名成功后才删除源文件
    return {"name": source.name, "saved_as": str(target), "kind": "file", "files": 1}


def _move_dir(source: Path, dest: Path) -> dict:
    target = unique_destination(dest, source.name)
    temp_dir = dest / f"{PART_PREFIX}{uuid.uuid4().hex}.dir-tmp"
    try:
        count, _size = _copy_tree(source, temp_dir)
        os.replace(temp_dir, target)
        shutil.rmtree(source)  # 整棵目录复制成功后再删源
    finally:
        if temp_dir.exists():
            shutil.rmtree(temp_dir, ignore_errors=True)
    return {"name": source.name, "saved_as": str(target), "kind": "dir", "files": count}


def pull_to(dest) -> dict:
    """把共享目录顶层的所有文件/目录剪切到 dest，复制成功后才删除源。"""
    config = load_transfer_config()
    shared = config["shared_dir"]

    raw = str(dest or "").strip().strip('"')
    if not raw:
        raise ValueError("缺少目标文件夹。")
    dest_path = Path(raw)
    if not dest_path.is_dir():
        raise ValueError(f"目标文件夹不存在：{dest_path}")

    moved, skipped, failed = [], [], []
    with transfer_lock:
        check_shared_dir(shared)
        entries = sorted(shared.iterdir(), key=lambda item: item.name.lower())
        if not entries:
            return {
                "ok": True,
                "moved": [],
                "skipped": [],
                "failed": [],
                "moved_files": 0,
                "dest": str(dest_path),
                "shared_dir": str(shared),
                "message": "共享目录没有文件。",
            }

        for entry in entries:
            try:
                if _is_part_name(entry.name):
                    skipped.append({"name": entry.name, "reason": "未完成的临时文件"})
                    continue
                if entry.is_dir():
                    moved.append(_move_dir(entry, dest_path))
                else:
                    moved.append(_move_file(entry, dest_path))
            except Exception as exc:
                failed.append({"name": entry.name, "error": str(exc)})

        message = ""
        if not moved and not failed:
            message = "共享目录没有可剪切的文件。"
        return {
            "ok": True,
            "moved": moved,
            "skipped": skipped,
            "failed": failed,
            "moved_files": sum(item.get("files", 0) for item in moved),
            "dest": str(dest_path),
            "shared_dir": str(shared),
            "message": message,
        }


# ---------------------------------------------------------------- 右键命令


def _local_url(config: dict, path: str) -> str:
    server_cfg = config.get("server") or {}
    port = int(server_cfg.get("port", 8000))
    return f"http://127.0.0.1:{port}{path}"


def _post(path: str, payload: dict, config: dict) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = Request(
        _local_url(config, path),
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            TRANSFER_HEADER: TRANSFER_HEADER_VALUE,
        },
    )
    try:
        with urlopen(request, timeout=600) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        try:
            body = json.loads(exc.read().decode("utf-8"))
            raise RuntimeError(body.get("error") or f"请求失败（{exc.code}）") from exc
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise RuntimeError(f"请求失败（{exc.code}）") from exc
    except URLError as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, ConnectionRefusedError):
            raise RuntimeError("本机服务未启动，请先运行 server.py。") from exc
        raise RuntimeError(f"无法连接本机服务：{reason}") from exc


def _notify(message: str, error: bool = False) -> None:
    """pythonw 启动时没有控制台，用系统弹窗把结果告诉用户。"""
    if sys.platform == "win32" and sys.stdout is None:
        import ctypes

        flags = 0x00000010 if error else 0x00000040  # MB_ICONERROR / MB_ICONINFORMATION
        ctypes.windll.user32.MessageBoxW(None, message, "图纸处理工具集", flags | 0x00040000)
    else:
        stream = sys.stderr if error else sys.stdout
        print(message, file=stream)


# ---------------------------------------------------------------- 多选合并


def _queue_dir() -> Path:
    QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    return QUEUE_DIR


def _enqueue(paths: list[str]) -> None:
    """把本进程收到的路径写入队列；先写临时名再改名，避免读到半个文件。"""
    folder = _queue_dir()
    name = f"{time.time_ns()}_{uuid.uuid4().hex}.json"
    temp = folder / (name + ".tmp")
    temp.write_text(json.dumps(paths, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, folder / name)


def _drain_queue() -> list[str]:
    folder = _queue_dir()
    collected: list[str] = []
    for item in sorted(folder.glob("*.json")):
        try:
            data = json.loads(item.read_text(encoding="utf-8"))
            if isinstance(data, list):
                collected.extend(str(path) for path in data)
        except Exception:
            pass
        try:
            item.unlink()
        except OSError:
            pass
    return collected


def _try_lead() -> bool:
    """用独占锁选出一个领队进程，由它统一发送并只弹一次结果。"""
    folder = _queue_dir()
    lock = folder / LEADER_LOCK_NAME
    try:
        os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        return True
    except FileExistsError:
        try:
            if time.time() - lock.stat().st_mtime > STALE_LOCK_SECONDS:
                lock.unlink()
                os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                return True
        except OSError:
            pass
        return False


def send_via_queue(paths: list[str]) -> dict | None:
    """把并行启动的多个右键进程合并为一次发送。

    资源管理器多选时会对每个文件各启动一次本程序；这里先入队，
    抢到锁的进程稍等片刻收集全部路径后一次性发送，其余进程直接退出。
    返回 None 表示本进程只负责入队。
    """
    _enqueue(paths)
    if not _try_lead():
        return None

    lock = _queue_dir() / LEADER_LOCK_NAME
    try:
        time.sleep(LEADER_WAIT)
        collected: list[str] = []
        deadline = time.monotonic() + COLLECT_MAX_WAIT
        idle = 0
        while True:
            batch = _drain_queue()
            if batch:
                collected.extend(batch)
                idle = 0
            else:
                idle += 1
                if idle >= 2:  # 连续两轮没有新路径，认为这一批已经齐了
                    break
            if time.monotonic() >= deadline:
                break
            time.sleep(COLLECT_IDLE)
        unique = list(dict.fromkeys(collected))
        if not unique:
            return {"ok": True, "sent": [], "failed": [], "sent_files": 0}
        return _post("/api/transfer/send", {"paths": unique}, _read_config())
    finally:
        try:
            lock.unlink()
        except OSError:
            pass


def _pythonw_path() -> str:
    """右键菜单用 pythonw 启动，避免弹黑色控制台窗口。"""
    exe = Path(sys.executable)
    if exe.name.lower().startswith("python") and exe.name.lower().endswith(".exe"):
        candidate = exe.with_name("pythonw.exe")
        if candidate.is_file():
            return str(candidate)
    return str(exe)


def install_menu() -> str:
    if sys.platform != "win32":
        raise RuntimeError("右键菜单安装仅支持 Windows。")
    import winreg

    script = str(ROOT / "transfer.py")
    pythonw = _pythonw_path()
    entries = [
        # 静态动词只用文档支持的 %1；%* 在部分系统上不会展开，会导致命令收不到路径。
        # 多选时资源管理器会为每个文件/文件夹分别调用一次，进程内再合并成一次发送。
        (REG_SEND_KEY, REG_SEND_LABEL, f'"{pythonw}" "{script}" send "%1"', True),
        (REG_SEND_DIR_KEY, REG_SEND_LABEL, f'"{pythonw}" "{script}" send "%1"', True),
        (REG_PULL_KEY, REG_PULL_LABEL, f'"{pythonw}" "{script}" pull "%V"', False),
    ]
    for key, label, command, multi_select in entries:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as handle:
            winreg.SetValueEx(handle, "", 0, winreg.REG_SZ, label)
            if multi_select:
                winreg.SetValueEx(handle, "MultiSelectModel", 0, winreg.REG_SZ, "Player")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key + r"\command") as handle:
            winreg.SetValueEx(handle, "", 0, winreg.REG_SZ, command)
    return ("已注册右键菜单：「发送到另一台电脑」与「剪切到此处」。\n"
            f"Python：{pythonw}")


def _delete_key_tree(root, path: str) -> None:
    import winreg

    try:
        handle = winreg.OpenKey(root, path, 0, winreg.KEY_ALL_ACCESS)
    except FileNotFoundError:
        return
    with handle:
        while True:
            try:
                sub = winreg.EnumKey(handle, 0)
            except OSError:
                break
            _delete_key_tree(root, path + "\\" + sub)
    winreg.DeleteKey(root, path)


def uninstall_menu() -> str:
    if sys.platform != "win32":
        raise RuntimeError("右键菜单卸载仅支持 Windows。")
    import winreg

    for key in (REG_SEND_KEY, REG_SEND_DIR_KEY, REG_PULL_KEY):
        _delete_key_tree(winreg.HKEY_CURRENT_USER, key)
    return "已移除右键菜单。"


# ---------------------------------------------------------------- 入口


class _CommandParser(argparse.ArgumentParser):
    """参数错误改为抛 ValueError：pythonw 下没有 stderr，直接退出会静默无反应。"""

    def error(self, message):
        raise ValueError(message)


def main(argv=None) -> int:
    parser = _CommandParser(description="跨电脑文件中转（右键菜单命令）")
    sub = parser.add_subparsers(dest="action", required=True)

    send_parser = sub.add_parser("send", help="发送文件到共享目录")
    send_parser.add_argument("paths", nargs="+", help="要发送的文件路径")

    pull_parser = sub.add_parser("pull", help="剪切共享目录文件到指定文件夹")
    pull_parser.add_argument("dest", help="保存到的文件夹")

    sub.add_parser("install", help="注册资源管理器右键菜单")
    sub.add_parser("uninstall", help="移除资源管理器右键菜单")

    try:
        args = parser.parse_args(argv)
    except ValueError as exc:
        _notify(f"命令参数有误：{exc}", error=True)
        return 2
    try:
        if args.action == "send":
            result = send_via_queue(args.paths)
            if result is None:  # 本进程只是入队，由领队统一发送
                return 0
            count = len(result.get("sent", []))
            files = result.get("sent_files", count)
            if count == 1 and files == 1:
                text = "已发送 1 个文件到共享目录。"
            elif count == files:
                text = f"已发送 {count} 个文件到共享目录。"
            else:
                text = f"已发送 {files} 个文件（{count} 项）到共享目录。"
            failed = result.get("failed") or []
            if failed:
                detail = "；".join(f"{item['source']}（{item['error']}）" for item in failed)
                text += f"\n失败 {len(failed)} 个：{detail}"
            _notify(text)
        elif args.action == "pull":
            result = _post("/api/transfer/pull", {"dest": args.dest}, _read_config())
            moved = result.get("moved") or []
            moved_files = result.get("moved_files", len(moved))
            if moved:
                text = f"已剪切 {moved_files} 个文件（{len(moved)} 项）到：{args.dest}"
            else:
                text = result.get("message") or "共享目录没有文件。"
            skipped = result.get("skipped") or []
            failed = result.get("failed") or []
            if skipped:
                text += "\n跳过：" + "；".join(f"{i['name']}（{i['reason']}）" for i in skipped)
            if failed:
                text += "\n失败：" + "；".join(f"{i['name']}（{i['error']}）" for i in failed)
            _notify(text)
        elif args.action == "install":
            _notify(install_menu())
        else:
            _notify(uninstall_menu())
        return 0
    except Exception as exc:
        _notify(str(exc), error=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
