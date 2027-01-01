"""Small icon-bearing launcher for the AirPods Mic Link application."""

from __future__ import annotations

import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import sys


if getattr(sys, "frozen", False):
    # PyInstaller extracts the launcher to a temporary directory.  The real
    # application and its resources remain next to the executable.
    APP_DIR = Path(sys.executable).resolve().parent
else:
    APP_DIR = Path(__file__).resolve().parent
APP_SCRIPT = APP_DIR / "airpods_push_to_talk.py"


def find_pythonw() -> str | None:
    candidates: list[Path] = []
    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            candidates.append(Path(local_app_data) / "Programs" / "Python" / "Python313" / "pythonw.exe")
        candidates.append(Path(sys.executable).with_name("pythonw.exe"))
        located = shutil.which("pythonw.exe")
        if located:
            candidates.append(Path(located))

    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def show_error(message: str) -> None:
    if os.name == "nt":
        ctypes.windll.user32.MessageBoxW(None, message, "AirPods Mic Link", 0x10)


def main() -> int:
    if not APP_SCRIPT.is_file():
        show_error(f"Application file not found:\n{APP_SCRIPT}")
        return 1

    pythonw = find_pythonw()
    if not pythonw:
        show_error("pythonw.exe was not found. Please install Python or use AirPodsMicLink.cmd.")
        return 1

    flags = 0
    if os.name == "nt":
        flags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS
    subprocess.Popen([pythonw, str(APP_SCRIPT)], cwd=str(APP_DIR), creationflags=flags)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
