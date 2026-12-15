from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path


def resolve_pythonw() -> Path:
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    return pyw if pyw.exists() else exe


def _is_pid_running(pid: int) -> bool:
    try:
        res = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return f'"{pid}"' in res.stdout
    except Exception:
        return False


def _kill_pid_tree(pid: int) -> bool:
    try:
        res = subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return res.returncode == 0
    except Exception:
        return False


def start_background(
    extra_args: list[str] | None = None,
    pid_file: Path = Path("logs/autofarm.pid"),
    workdir: Path | None = None,
) -> int:
    cwd = workdir or Path.cwd()
    pid_path = pid_file if pid_file.is_absolute() else (cwd / pid_file)
    pid_path.parent.mkdir(parents=True, exist_ok=True)

    # Clean up stale or already-running instance
    if pid_path.exists():
        try:
            old_pid = int(pid_path.read_text(encoding="utf-8").strip())
            if _is_pid_running(old_pid):
                print(f"[提示] 已有后台刷分身进程运行中 (PID={old_pid})，先自动停止旧进程...")
                _kill_pid_tree(old_pid)
                time.sleep(0.5)
        except Exception:
            pass
        pid_path.unlink(missing_ok=True)

    pyw = resolve_pythonw()
    main_py = cwd / "main.py"
    startup_log = pid_path.parent / "background_startup.log"
    cmd = [
        str(pyw),
        str(main_py),
        "--no-countdown",
        "--pid-file",
        str(pid_path),
        *(extra_args or []),
    ]

    flags = (
        getattr(subprocess, "DETACHED_PROCESS", 0)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    )
    with startup_log.open("wb") as log_fp:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            stdin=subprocess.DEVNULL,
            stdout=log_fp,
            stderr=log_fp,
            creationflags=flags,
            close_fds=True,
        )
    pid_path.write_text(str(proc.pid), encoding="utf-8")

    # Verify it stays alive past startup
    time.sleep(1.2)
    rc = proc.poll()
    if rc is not None:
        print(f"[错误] 后台刷分身启动后立即退出 (exit={rc})，请检查 logs\\ 下最新日志。")
        try:
            detail = startup_log.read_text(encoding="utf-8", errors="replace").strip()
            if detail:
                print("--- 启动输出 ---")
                for line in detail.splitlines()[-12:]:
                    print(line)
        except OSError:
            pass
        pid_path.unlink(missing_ok=True)
        return 1

    print(f"[已启动] 无黑框后台静默刷分身已运行 (PID={proc.pid})")
    print("随时按键盘 [F8] 或双击「一键停止刷分身.bat」停止；运行日志见 logs\\ 目录。")
    return 0


def stop_background(pid_file: Path = Path("logs/autofarm.pid"), workdir: Path | None = None) -> int:
    cwd = workdir or Path.cwd()
    pid_path = pid_file if pid_file.is_absolute() else (cwd / pid_file)
    if not pid_path.exists():
        print("未发现正在运行的后台刷分身进程（logs\\autofarm.pid 不存在）。")
        return 0
    try:
        pid = int(pid_path.read_text(encoding="utf-8").strip())
    except Exception:
        pid_path.unlink(missing_ok=True)
        print("PID 文件已损坏并清理。")
        return 0

    ok = _kill_pid_tree(pid)
    pid_path.unlink(missing_ok=True)
    if ok:
        print(f"已停止后台刷分身进程 (PID={pid})。")
    else:
        print(f"后台进程 (PID={pid}) 已不在运行，已清理 PID 文件。")
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(errors="replace")
            except Exception:
                pass
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] not in ("start", "stop"):
        print("Usage: python -m morimens_autofarm.launcher [start|stop] [extra args...]")
        return 2
    action = args[0]
    rest = args[1:]
    if action == "start":
        return start_background(extra_args=rest)
    return stop_background()


if __name__ == "__main__":
    raise SystemExit(main())
