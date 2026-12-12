"""Double-click launcher for Windows: starts the app if needed and opens it in Brave.

    pythonw launch.py                    open the app
    pythonw launch.py --stop             stop the app
    python  launch.py --make-shortcuts   put both shortcuts on the Desktop
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PORT = 8765  # its own number, so it doesn't clash with a copy started by hand (8501)
URL = f"http://localhost:{PORT}"
STATE = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "RunningApp"
PID_FILE, LOG_FILE = STATE / "server.pid", STATE / "server.log"


def find_brave() -> Path | None:
    for name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        base = os.environ.get(name)
        if base:
            exe = Path(base) / "BraveSoftware/Brave-Browser/Application/brave.exe"
            if exe.is_file():
                return exe
    return None


def server_command() -> list[str]:
    # pythonw has no window or output; the server runs under python.exe, hidden
    python = Path(sys.executable).with_name("python.exe")
    return [str(python), "-m", "streamlit", "run", str(ROOT / "app.py"), "--server.headless", "true",
            "--server.address", "localhost",  # this computer only, not others on the Wi-Fi
            "--server.port", str(PORT), "--browser.gatherUsageStats", "false"]


def running() -> bool:
    try:
        with urllib.request.urlopen(f"{URL}/_stcore/health", timeout=1) as reply:
            return reply.read().strip() == b"ok"
    except OSError:
        return False


def tell(message: str) -> None:
    ctypes.windll.user32.MessageBoxW(None, message, "Running app", 0x40)


def start() -> bool:
    STATE.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("w", encoding="utf-8") as log:
        server = subprocess.Popen(server_command(), cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log,
                                  stderr=log, creationflags=subprocess.CREATE_NO_WINDOW)
    PID_FILE.write_text(str(server.pid))
    for _ in range(180):  # the first start after a restart can be slow
        if running():
            return True
        if server.poll() is not None:
            break
        time.sleep(0.5)
    return False


def open_app() -> None:
    if not running() and not start():
        tell(f"The app didn't start. The reason is in:\n{LOG_FILE}")
        return
    brave = find_brave()
    if brave:
        subprocess.Popen([str(brave), f"--app={URL}"])  # its own window, without tabs or address bar
    else:
        webbrowser.open(URL)


def stop_app() -> None:
    # Only stop when our app answers, so a reused process number is never killed by mistake.
    if not running():
        tell("The app isn't running.")
    elif not PID_FILE.exists():
        tell("The app is running, but wasn't started by this shortcut.")
    else:
        subprocess.run(["taskkill", "/PID", PID_FILE.read_text().strip(), "/T", "/F"],
                       capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        PID_FILE.unlink()
        tell("The app is still running." if running() else "The app has stopped.")


def make_shortcuts() -> None:
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    brave = find_brave()
    quote = lambda text: "'" + str(text).replace("'", "''") + "'"  # noqa: E731  (PowerShell string)
    lines = ["$shell = New-Object -ComObject WScript.Shell",
             "$desktop = [Environment]::GetFolderPath('Desktop')"]
    for name, extra in (("Running app", ""), ("Stop Running app", " --stop")):
        lines += [f"$s = $shell.CreateShortcut((Join-Path $desktop {quote(name + '.lnk')}))",
                  f"$s.TargetPath = {quote(pythonw)}",
                  f"$s.Arguments = {quote(chr(34) + str(ROOT / 'launch.py') + chr(34) + extra)}",
                  f"$s.WorkingDirectory = {quote(ROOT)}"]
        if brave:
            lines.append(f"$s.IconLocation = {quote(str(brave) + ',0')}")
        lines += ["$s.Save()", "Write-Output $s.FullName"]
    subprocess.run(["powershell", "-NoProfile", "-Command", "; ".join(lines)], check=True)


if __name__ == "__main__":
    if "--make-shortcuts" in sys.argv:
        make_shortcuts()
    elif "--stop" in sys.argv:
        stop_app()
    else:
        open_app()
