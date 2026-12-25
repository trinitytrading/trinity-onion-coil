#!/usr/bin/env python3
"""Start the local Command Center and open http://127.0.0.1:8787. Dry-run only."""
from __future__ import annotations

import os
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
URL = "http://127.0.0.1:8787/"


def python_bin():
    for c in (ROOT / ".venv" / "Scripts" / "python.exe", ROOT / ".venv" / "bin" / "python"):
        if c.exists():
            return str(c)
    return sys.executable


def main():
    os.chdir(ROOT)
    creation = 0x08000000 if os.name == "nt" else 0
    kwargs = {"cwd": str(ROOT)}
    if os.name == "nt":
        kwargs["creationflags"] = creation
    subprocess.Popen([python_bin(), str(ROOT / "command_center" / "server.py"), "--no-browser"], **kwargs)
    time.sleep(0.8)
    webbrowser.open(URL)
    print("Trinity Fleet Command:", URL)


if __name__ == "__main__":
    main()
