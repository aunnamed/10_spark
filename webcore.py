"""Web GUI 公共工具：文件登记、原生选择框、任务锁与输出捕获。

各功能目录下的 web.py 通过它把处理结果交给 server.py 提供下载，
避免模块之间互相依赖。
"""

from __future__ import annotations

import contextlib
import io
import subprocess
import threading
import uuid
from pathlib import Path
from typing import Iterator, Optional

PROJECT_ROOT = Path(__file__).resolve().parent

# 所有批处理任务共用一个锁：脚本内部大量使用 print / 全局统计，
# 同一时间只允许一个任务改写 sys.stdout 与这些全局状态。
job_lock = threading.RLock()

_dialog_lock = threading.Lock()
_files: dict[str, Path] = {}
_folders: dict[str, Path] = {}


def register_file(path) -> str:
    """登记一个可下载/预览的文件，返回给浏览器用的 URL。"""
    target = Path(path).resolve()
    if not target.is_file():
        raise FileNotFoundError(f"文件不存在：{target}")
    token = uuid.uuid4().hex
    _files[token] = target
    return f"/api/output/{token}"


def resolve_file(token: str) -> Optional[Path]:
    """按 token 取回登记过的文件；未登记的一律拒绝。"""
    target = _files.get(token)
    if target is None or not target.is_file():
        return None
    return target


def register_folder(path) -> str:
    """登记本次任务已确定的输出目录，返回页面操作使用的令牌。"""
    target = Path(path).expanduser().resolve()
    if not target.is_dir():
        raise ValueError(f"文件夹不存在：{target}")
    token = uuid.uuid4().hex
    _folders[token] = target
    return token


def open_folder(token: str) -> None:
    """打开登记过的目录；浏览器不能直接提交任意路径。"""
    target = _folders.get(token)
    if target is None:
        raise ValueError("文件夹信息已失效，请重新执行操作。")
    try:
        target = target.resolve(strict=True)
    except OSError as exc:
        raise ValueError("文件夹不存在或已删除，请重新执行操作。") from exc
    if not target.is_dir():
        raise ValueError("目标不是文件夹，请重新执行操作。")
    try:
        subprocess.Popen(["explorer.exe", str(target)], shell=False)
    except OSError as exc:
        raise RuntimeError(f"无法打开文件夹：{exc}") from exc


def browse_dialog(kind: str = "file", title: str = "请选择",
                  filetypes: Optional[list] = None,
                  defaultextension: str = "",
                  initialdir: str = "") -> str:
    """在运行服务的电脑上弹出原生文件选择框，返回所选路径（取消返回空串）。"""
    if not _dialog_lock.acquire(blocking=False):
        raise RuntimeError("已经有一个选择框打开了，请先完成上一个选择。")
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            if initialdir:
                base = Path(initialdir).expanduser()
                initialdir = str(base if base.is_dir() else base.parent)
                if not Path(initialdir).is_dir():
                    initialdir = ""

            if kind == "dir":
                return filedialog.askdirectory(parent=root, title=title,
                                               initialdir=initialdir) or ""
            if kind == "save":
                return filedialog.asksaveasfilename(
                    parent=root,
                    title=title,
                    initialdir=initialdir,
                    defaultextension=defaultextension,
                    filetypes=filetypes or [("所有文件", "*.*")],
                ) or ""
            return filedialog.askopenfilename(
                parent=root,
                title=title,
                initialdir=initialdir,
                filetypes=filetypes or [("所有文件", "*.*")],
            ) or ""
        finally:
            root.destroy()
    finally:
        _dialog_lock.release()


@contextlib.contextmanager
def capture_output() -> Iterator[tuple[io.StringIO, io.StringIO]]:
    """在任务锁内捕获脚本输出，返回 (stdout, stderr) 两个缓冲区。"""
    out, err = io.StringIO(), io.StringIO()
    with job_lock:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            yield out, err


def text_of(buffer: io.StringIO) -> str:
    """把捕获到的输出整理成适合网页显示的文本。"""
    return buffer.getvalue().replace("\r\n", "\n").replace("\r", "\n").strip()
