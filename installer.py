# -*- coding: utf-8 -*-
"""Spark 一键安装：离线依赖、开机任务、右键菜单与内网更新源配置。

在已解压的安装目录中运行：

    python installer.py
    python installer.py --no-start   # 安装完成后不立即启动服务

脚本可重复执行：pip 已安装的依赖会跳过，任务计划会覆盖，右键菜单会重写，
config.json 只修改 update.remote_base_url 与 transfer.enabled 两个字段。
"""

from __future__ import annotations

import json
import locale
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from xml.sax.saxutils import escape

BASE = Path(__file__).resolve().parent
TASK_NAME = "spark"
REMOTE_BASE_URL = r"\\internal-file.kpi\3.机械部\8-组内共用资源\2-脚本工具"
ELEVATED_FLAG = "--elevated"

# pip 与 schtasks 在中文 Windows 上的权限错误文本并不统一，全部作为提权依据
PERMISSION_MARKERS = (
    "winerror 5",
    "permission denied",
    "access is denied",
    "拒绝访问",
    "0x80070005",
)


class NeedElevation(RuntimeError):
    """当前步骤缺少管理员权限，需要提权重跑。"""


def _decode(data: bytes) -> str:
    return data.decode(locale.getpreferredencoding(False) or "utf-8", errors="replace")


def _run(args, cwd: Path | None = None) -> tuple[int, str]:
    """执行外部命令，返回 (退出码, 合并后的输出)。"""
    proc = subprocess.run(
        [str(arg) for arg in args],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
    )
    output = (_decode(proc.stdout or b"") + "\n" + _decode(proc.stderr or b"")).strip()
    return proc.returncode, output


def _is_admin() -> bool:
    if sys.platform != "win32":
        return False
    import ctypes

    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def _permission_denied(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in PERMISSION_MARKERS)


def _pythonw() -> str:
    """优先使用 pythonw.exe，避免开机任务弹出黑色控制台窗口。"""
    candidate = Path(sys.executable).with_name("pythonw.exe")
    return str(candidate if candidate.is_file() else sys.executable)


def _current_user() -> str:
    domain = os.environ.get("USERDOMAIN", "").strip()
    user = os.environ.get("USERNAME", "").strip()
    return f"{domain}\\{user}" if domain else user


def _elevate(reason: str) -> int:
    """以管理员身份重新运行安装脚本，由 --elevated 标记防止循环提权。"""
    print(f"需要管理员权限：{reason}")
    print("正在请求提权，确认 UAC 后会从头重新执行安装…")
    if sys.platform != "win32":
        return 1
    import ctypes

    result = ctypes.windll.shell32.ShellExecuteW(
        None,
        "runas",
        sys.executable,
        f'"{Path(__file__).resolve()}" {ELEVATED_FLAG}',
        str(BASE),
        1,
    )
    if result <= 32:
        print("提权失败：用户取消了 UAC 或系统拒绝启动。请右键以管理员身份运行 installer.py。",
              file=sys.stderr)
        return 1
    return 0


def _task_xml() -> str:
    """生成任务计划 XML：开机触发、延时 3 分钟、关闭电池相关限制。"""
    pythonw = escape(_pythonw())
    script = escape(str(BASE / "server.py"))
    workdir = escape(str(BASE))
    user = escape(_current_user())
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Spark 图纸处理工具集：登录后启动本机服务</Description>
  </RegistrationInfo>
  <Triggers>
    <BootTrigger>
      <Enabled>true</Enabled>
      <Delay>PT3M</Delay>
    </BootTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{user}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{pythonw}</Command>
      <Arguments>"{script}" --no-open</Arguments>
      <WorkingDirectory>{workdir}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def install_requirements() -> None:
    """按 requirement.txt + packages 目录离线安装依赖。"""
    requirement = BASE / "requirement.txt"
    if not requirement.is_file():
        requirement = BASE / "requirements.txt"
    if not requirement.is_file():
        raise RuntimeError("找不到依赖清单 requirement.txt（或 requirements.txt）。")
    packages = BASE / "packages"
    if not packages.is_dir():
        raise RuntimeError(f"找不到离线依赖目录：{packages}")

    print(f"依赖清单：{requirement.name}；离线包目录：{packages}")
    code, output = _run(
        [sys.executable, "-m", "pip", "install", "--no-index",
         "--find-links", str(packages), "-r", str(requirement)],
        cwd=BASE,
    )
    if code == 0:
        tail = output.splitlines()[-1] if output else ""
        print(f"依赖安装完成{f'：{tail}' if tail else ''}")
        return

    print(output)
    if _permission_denied(output) and not _is_admin():
        raise NeedElevation("pip 无法写入 Python 的 site-packages")
    raise RuntimeError("依赖安装失败，请检查 packages 中的离线包是否与 Python 3.14 匹配。")


def install_task() -> None:
    """用 schtasks 注册开机任务，任务名固定为 spark。"""
    xml_path: Path | None = None
    try:
        fd, name = tempfile.mkstemp(prefix="spark_task_", suffix=".xml")
        os.close(fd)
        xml_path = Path(name)
        # Task Scheduler 要求 XML 为 UTF-16 编码
        xml_path.write_text(_task_xml(), encoding="utf-16")

        code, output = _run(["schtasks", "/Create", "/TN", TASK_NAME,
                             "/XML", str(xml_path), "/F"])
        if code != 0:
            print(output)
            if _permission_denied(output) and not _is_admin():
                raise NeedElevation("schtasks 无法创建开机启动任务")
            raise RuntimeError(f"创建任务计划失败（schtasks 返回 {code}）。")

        query_code, query_output = _run(["schtasks", "/Query", "/TN", TASK_NAME])
        if query_code != 0:
            raise RuntimeError(f"任务 {TASK_NAME} 创建后查询失败：{query_output}")
        print(f"已注册任务计划 {TASK_NAME}：开机后延时 3 分钟启动 server.py。")
    finally:
        if xml_path is not None:
            try:
                xml_path.unlink()
            except OSError:
                pass


def install_menu() -> None:
    """调用 transfer.py 自带的安装器写入 HKCU 右键菜单。"""
    script = BASE / "transfer.py"
    if not script.is_file():
        raise RuntimeError(f"找不到右键菜单脚本：{script}")
    code, output = _run([sys.executable, script, "install"], cwd=BASE)
    if code != 0:
        print(output)
        raise RuntimeError("右键菜单安装失败。")
    if output:
        print(output)


def _server_port() -> int:
    """读取本机服务端口，读取失败时按默认 8000 处理。"""
    try:
        config = json.loads((BASE / "config.json").read_text(encoding="utf-8"))
        return int((config.get("server") or {}).get("port", 8000))
    except Exception:
        return 8000


def _port_open(port: int) -> bool:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _wait_port(port: int, timeout: float = 8.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _port_open(port):
            return True
        time.sleep(0.3)
    return False


def start_task() -> None:
    """注册完成后立即启动服务；端口已占用时跳过，避免重复实例。"""
    port = _server_port()
    if _port_open(port):
        print(f"检测到 {port} 端口已被占用，跳过自动启动（避免重复实例）。")
        return

    code, output = _run(["schtasks", "/Run", "/TN", TASK_NAME])
    if code != 0:
        print(output)
        if _permission_denied(output) and not _is_admin():
            raise NeedElevation("schtasks 无法启动任务")
        raise RuntimeError(f"启动任务计划失败（schtasks 返回 {code}）。")

    if _wait_port(port):
        print(f"已启动任务计划，服务地址：http://127.0.0.1:{port}")
    else:
        print("已发出启动命令，但服务尚未就绪；请稍后访问或查看任务计划历史。")


def update_config() -> None:
    """只改更新源与 transfer 开关，其余本机配置保持不变。"""
    path = BASE / "config.json"
    if not path.is_file():
        raise RuntimeError(f"找不到配置文件：{path}")
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"config.json 格式有误：{exc}") from exc

    config.setdefault("update", {})["remote_base_url"] = REMOTE_BASE_URL
    config.setdefault("transfer", {})["enabled"] = False

    temp_path = path.with_name(path.name + ".tmp")
    temp_path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
    os.replace(temp_path, path)

    saved = json.loads(path.read_text(encoding="utf-8"))
    if saved.get("update", {}).get("remote_base_url") != REMOTE_BASE_URL:
        raise RuntimeError("配置校验失败：update.remote_base_url 未生效。")
    if saved.get("transfer", {}).get("enabled") is not False:
        raise RuntimeError("配置校验失败：transfer.enabled 未关闭。")
    print(f"已更新 config.json：更新源 {REMOTE_BASE_URL}；transfer.enabled=false。")


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    elevated = ELEVATED_FLAG in args
    no_start = "--no-start" in args
    print("Spark 一键安装")
    print(f"安装目录：{BASE}")

    if sys.platform != "win32":
        print("installer.py 仅支持 Windows 10/11。", file=sys.stderr)
        return 1
    if sys.version_info < (3, 10):
        print(f"当前 Python {sys.version.split()[0]}，请使用 3.14。", file=sys.stderr)
        return 1

    steps = [
        ("安装依赖", install_requirements),
        ("注册开机任务", install_task),
        ("安装右键菜单", install_menu),
        ("更新配置", update_config),
    ]
    if not no_start:
        steps.append(("启动服务", start_task))
    for index, (label, action) in enumerate(steps, start=1):
        print(f"[{index}/{len(steps)}] {label}…")
        try:
            action()
        except NeedElevation as exc:
            if elevated or _is_admin():
                print(f"{label}失败：{exc}", file=sys.stderr)
                return 1
            return _elevate(str(exc))
        except Exception as exc:
            print(f"{label}失败：{exc}", file=sys.stderr)
            return 1

    print("安装完成。")
    print(f"任务计划：{TASK_NAME}（开机后延时 3 分钟启动）")
    print(f"访问地址：http://127.0.0.1:{_server_port()}")
    if no_start:
        print(f"未自动启动；可重启电脑或运行 `schtasks /Run /TN {TASK_NAME}`。")
    return 0


if __name__ == "__main__":
    exit_code = main()
    if sys.stdin and sys.stdin.isatty():
        input("按回车退出…")
    sys.exit(exit_code)
