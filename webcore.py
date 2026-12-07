"""Web GUI 公共工具：文件登记、原生选择框、任务锁与输出捕获。

各功能目录下的 web.py 通过它把处理结果交给 server.py 提供下载，
避免模块之间互相依赖。
"""

from __future__ import annotations

import contextlib
import ctypes
import ctypes.wintypes
import io
import subprocess
import sys
import threading
import time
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


_winapi_ready = False


def _prepare_winapi() -> None:
    """声明 64 位窗口句柄的参数类型，避免被 ctypes 当成 32 位整数截断。"""
    global _winapi_ready
    if _winapi_ready:
        return
    hwnd = ctypes.wintypes.HWND
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.GetClassNameW.argtypes = [hwnd, ctypes.c_wchar_p, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.GetForegroundWindow.restype = hwnd
    user32.GetWindowThreadProcessId.argtypes = [hwnd, ctypes.POINTER(ctypes.wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = ctypes.wintypes.DWORD
    user32.AttachThreadInput.argtypes = [ctypes.wintypes.DWORD, ctypes.wintypes.DWORD, ctypes.c_bool]
    user32.AttachThreadInput.restype = ctypes.c_bool
    user32.ShowWindow.argtypes = [hwnd, ctypes.c_int]
    user32.ShowWindow.restype = ctypes.c_bool
    user32.SetForegroundWindow.argtypes = [hwnd]
    user32.SetForegroundWindow.restype = ctypes.c_bool
    user32.BringWindowToTop.argtypes = [hwnd]
    user32.BringWindowToTop.restype = ctypes.c_bool
    kernel32.GetCurrentThreadId.restype = ctypes.wintypes.DWORD
    _winapi_ready = True


def _explorer_windows() -> set:
    """枚举当前所有资源管理器窗口（CabinetWClass）的句柄。"""
    _prepare_winapi()
    user32 = ctypes.windll.user32
    handles = set()

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
    def enum_proc(window, _lparam):
        name = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(window, name, 64)
        if name.value == "CabinetWClass":
            handles.add(window)
        return True

    user32.EnumWindows(enum_proc, 0)
    return handles


def _bring_to_front(window) -> None:
    """把窗口提到最前，绕过 Windows 的前台窗口锁定。"""
    _prepare_winapi()
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.ShowWindow(window, 9)  # SW_RESTORE：还原并激活
    foreground = user32.GetForegroundWindow()
    if foreground == window:
        return
    target_thread = 0
    if foreground:
        pid = ctypes.wintypes.DWORD()
        target_thread = user32.GetWindowThreadProcessId(foreground, ctypes.byref(pid))
    current_thread = kernel32.GetCurrentThreadId()
    attached = False
    try:
        # 附加到当前前台窗口的输入队列后，系统才允许本进程切换前台窗口
        if target_thread:
            attached = bool(user32.AttachThreadInput(current_thread, target_thread, True))
        user32.SetForegroundWindow(window)
        user32.BringWindowToTop(window)
    finally:
        if attached:
            user32.AttachThreadInput(current_thread, target_thread, False)


def _watch_new_explorer_window(before: set, timeout: float = 3.0) -> None:
    """等待 explorer 打开新窗口，然后把它激活到最前。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            created = _explorer_windows() - before
        except OSError:
            return
        if created:
            _bring_to_front(created.pop())
            return
        time.sleep(0.05)


def open_folder(token: str) -> None:
    """打开登记过的目录，并把新窗口激活到最前；浏览器不能直接提交任意路径。"""
    target = _folders.get(token)
    if target is None:
        raise ValueError("文件夹信息已失效，请重新执行操作。")
    try:
        target = target.resolve(strict=True)
    except OSError as exc:
        raise ValueError("文件夹不存在或已删除，请重新执行操作。") from exc
    if not target.is_dir():
        raise ValueError("目标不是文件夹，请重新执行操作。")
    before = None
    if sys.platform == "win32":
        try:
            before = _explorer_windows()
        except OSError:
            before = None
    try:
        subprocess.Popen(["explorer.exe", str(target)], shell=False)
    except OSError as exc:
        raise RuntimeError(f"无法打开文件夹：{exc}") from exc
    if before is not None:
        threading.Thread(target=_watch_new_explorer_window, args=(before,), daemon=True).start()


def browse_dialog(kind: str = "file", title: str = "请选择",
                  filetypes: Optional[list] = None,
                  defaultextension: str = "",
                  initialdir: str = "",
                  multiple: bool = False):
    """在运行服务的电脑上弹出原生选择框。

    file 返回字符串路径（取消返回空串）；multiple=True 时返回路径列表，
    可按住 Ctrl/Shift 多选或用鼠标框选。
    """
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
            if multiple:
                return list(filedialog.askopenfilenames(
                    parent=root,
                    title=title,
                    initialdir=initialdir,
                    filetypes=filetypes or [("所有文件", "*.*")],
                ))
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
