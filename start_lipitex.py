#!/usr/bin/env python3
"""Smart macOS desktop launcher for LipiTeX Studio with automatic update on click.

- Checks for fast-forward updates on `origin/main` (non-blocking, skips if dirty or offline).
- Checks if LipiTeX Studio is already running on port 3198 and matches the latest version,
  git commit, and source mtime; if fresh, opens it immediately.
- If LipiTeX was updated (either via git pull or local edits), cleanly restarts the server
  with the updated version and opens http://127.0.0.1:3198 in the default browser.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser

PROJECT_ROOT = Path(__file__).resolve().parent
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from lipitex import __version__
from lipitex.studio import DEFAULT_PORT, compute_code_mtime_ms, get_git_info

PREFERRED_PORT = DEFAULT_PORT


def find_python() -> str:
    for candidate in (
        "/opt/homebrew/bin/python3",
        "/usr/local/bin/python3",
        sys.executable,
        "/usr/bin/python3",
    ):
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return sys.executable


def try_auto_update() -> bool:
    """Fast-forward pull from origin/main when clean; silent & bounded so offline launch stays fast."""
    git = shutil.which("git")
    if not git or not (PROJECT_ROOT / ".git").exists():
        return False
    info = get_git_info()
    if info.get("dirty") or info.get("branch") != "main":
        return False
    before = info.get("commit")
    try:
        proc = subprocess.run(
            [git, "pull", "--ff-only", "origin", "main"],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=6,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if proc.returncode != 0:
        return False
    after = get_git_info().get("commit")
    return bool(before and after and before != after)


def get_health(port: int):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=0.8) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def shutdown_server(port: int) -> None:
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/shutdown",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=1.5):
            pass
    except Exception:
        pass
    for _ in range(25):
        if get_health(port) is None:
            return
        time.sleep(0.12)


def find_free_port(preferred: int) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def main() -> None:
    updated = try_auto_update()
    code_mtime_ms = compute_code_mtime_ms()
    current_commit = get_git_info().get("commit")

    st = get_health(PREFERRED_PORT)
    if st and st.get("app") == "lipitex":
        started_at_ms = int(st.get("startedAtMs") or 0)
        is_fresh = (
            not updated
            and st.get("version") == __version__
            and st.get("startedCommit") == current_commit
            and started_at_ms >= code_mtime_ms
        )
        if is_fresh:
            webbrowser.open(f"http://127.0.0.1:{PREFERRED_PORT}")
            return
        shutdown_server(PREFERRED_PORT)

    port = find_free_port(PREFERRED_PORT)
    log_dir = PROJECT_ROOT / "data"
    log_dir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["PYTHONPATH"] = f"{SRC_DIR}{os.pathsep}{env.get('PYTHONPATH', '')}".rstrip(os.pathsep)
    env["PATH"] = (
        "/Library/TeX/texbin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:"
        + env.get("PATH", "")
    )

    with open(log_dir / "lipitex_studio.log", "a", encoding="utf-8") as log_file:
        subprocess.Popen(
            [find_python(), "-m", "lipitex.studio", "--port", str(port)],
            cwd=str(PROJECT_ROOT),
            env=env,
            stdout=log_file,
            stderr=log_file,
            start_new_session=True,
        )

    for _ in range(40):
        if get_health(port) is not None:
            break
        time.sleep(0.15)

    webbrowser.open(f"http://127.0.0.1:{port}")


if __name__ == "__main__":
    main()
