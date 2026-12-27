"""Zero-dependency local web Studio for LipiTeX (HMST Proofreader, Lexicon Editor, PDF preview, auto-update)."""

from __future__ import annotations

import base64
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlparse

from lipitex import __version__
from lipitex.builder import build_tex, locate_tex_tree
from lipitex.fonts import check_script_fonts, check_tex_packages, detect_engines
from lipitex.hmst_lint import (
    autofix_text,
    extract_docx_text,
    format_report_markdown,
    lint_text,
    load_hmst_lexicon,
    reset_user_lexicon,
    save_user_lexicon,
)
from lipitex.scripts import SCRIPT_BY_KEY, analyze_text
from lipitex.translit import hk_to_iast, wylie_to_tibetan


PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_DIR = PROJECT_ROOT / "data" / "workspace"
TEMPLATES_DIR = PROJECT_ROOT / "templates"
ASSETS_DIR = PROJECT_ROOT / "assets"
STUDIO_UI_PATH = Path(__file__).resolve().with_name("studio_ui.html")
DEFAULT_PORT = 3198


def get_git_info() -> Dict[str, Any]:
    """Return local git branch, short commit SHA, and dirty status."""
    git = shutil.which("git")
    if not git or not (PROJECT_ROOT / ".git").exists():
        return {"available": False, "branch": None, "commit": None, "dirty": False}

    def _run(*args: str) -> str:
        proc = subprocess.run(
            [git, *args],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return proc.stdout.strip() if proc.returncode == 0 else ""

    branch = _run("rev-parse", "--abbrev-ref", "HEAD")
    commit = _run("rev-parse", "--short", "HEAD")
    status = _run("status", "--porcelain")
    return {
        "available": True,
        "branch": branch or "main",
        "commit": commit or "unknown",
        "dirty": bool(status),
    }


def compute_code_mtime_ms() -> int:
    """Compute the latest modification timestamp across LipiTeX source and TeX files."""
    latest = 0.0
    for rel in ("src/lipitex", "tex/latex/lipitex", "templates"):
        root = PROJECT_ROOT / rel
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if path.is_file() and "__pycache__" not in path.parts:
                try:
                    mtime = path.stat().st_mtime
                    if mtime > latest:
                        latest = mtime
                except OSError:
                    pass
    return int(latest * 1000)


def perform_git_update() -> Dict[str, Any]:
    """Pull fast-forward updates from origin/main when working tree is clean."""
    git = shutil.which("git")
    if not git or not (PROJECT_ROOT / ".git").exists():
        return {"ok": False, "updated": False, "message": "Not a Git checkout."}

    info = get_git_info()
    if info["dirty"]:
        return {
            "ok": False,
            "updated": False,
            "commit": info["commit"],
            "message": "Local uncommitted changes detected; skipping automatic pull.",
        }

    before = info["commit"]
    proc = subprocess.run(
        [git, "pull", "--ff-only", "origin", "main"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    after_info = get_git_info()
    after = after_info["commit"]
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()
        return {
            "ok": False,
            "updated": False,
            "commit": after,
            "message": f"git pull failed: {err}",
        }

    updated = before != after
    return {
        "ok": True,
        "updated": updated,
        "before": before,
        "commit": after,
        "message": f"Updated {before} -> {after}." if updated else f"Already up to date ({after}).",
    }


def _ensure_workspace() -> Path:
    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    main_tex = WORKSPACE_DIR / "main.tex"
    if not main_tex.is_file():
        src = TEMPLATES_DIR / "hmst-paper" / "main.tex"
        if not src.is_file():
            src = TEMPLATES_DIR / "philology-article" / "main.tex"
        if src.is_file():
            shutil.copy2(src, main_tex)
        else:
            main_tex.write_text(
                "\\documentclass{lipitex-article}\n\\begin{document}\nHello LipiTeX.\n\\end{document}\n",
                encoding="utf-8",
            )
    return main_tex


def _format_doctor_report() -> str:
    lines = [f"LipiTeX v{__version__} — Environment & Font Doctor\n", "1. TeX Engines & Tooling"]
    for eng in detect_engines():
        mark = "OK" if eng.path else "MISSING"
        lines.append(f"   [{mark:<7}] {eng.name:<16} {eng.path or 'not found'}")
    tex_tree = locate_tex_tree()
    lines.append(f"\n2. LipiTeX Package Tree\n   {'OK: ' + str(tex_tree) if tex_tree else 'NOT FOUND'}")
    lines.append("\n3. Key TeX Live Packages")
    for pkg, ok in check_tex_packages():
        lines.append(f"   [{'OK' if ok else 'MISSING':<7}] {pkg}")
    lines.append("\n4. Multilingual Script Fonts")
    for res in check_script_fonts():
        if res.resolved_font:
            lines.append(f"   [OK     ] {res.script.label:<28} -> {res.resolved_font}")
        else:
            recs = ", ".join(res.script.recommended_fonts[:3])
            lines.append(f"   [MISSING] {res.script.label:<28} (install e.g. {recs})")
    return "\n".join(lines)


def create_handler(port: int, started_at_ms: int, git_commit: Optional[str]):
    class LipiTeXStudioHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, payload: Dict[str, Any], status: int = HTTPStatus.OK) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> Dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8") or "{}")

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/" or path == "/index.html":
                raw = STUDIO_UI_PATH.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)
                return

            if path == "/assets/lipitex-icon.png":
                icon_path = ASSETS_DIR / "lipitex-icon.png"
                if icon_path.is_file():
                    raw = icon_path.read_bytes()
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                else:
                    self.send_error(HTTPStatus.NOT_FOUND)
                return

            if path == "/api/health":
                git_info = get_git_info()
                self._send_json(
                    {
                        "app": "lipitex",
                        "version": __version__,
                        "port": port,
                        "startedAtMs": started_at_ms,
                        "startedCommit": git_commit,
                        "commit": git_info.get("commit"),
                        "branch": git_info.get("branch"),
                    }
                )
                return

            if path == "/api/document":
                main_tex = _ensure_workspace()
                pdf_path = WORKSPACE_DIR / "main.pdf"
                self._send_json(
                    {
                        "content": main_tex.read_text(encoding="utf-8"),
                        "hasPdf": pdf_path.is_file(),
                    }
                )
                return

            if path == "/api/lexicon":
                self._send_json(load_hmst_lexicon())
                return

            if path == "/api/template":
                qs = parse_qs(parsed.query)
                name = (qs.get("name") or [""])[0]
                if name not in ("hmst-paper", "philology-article", "sanskrit-edition", "minimal-multilingual"):
                    self._send_json({"error": "Unknown template"}, HTTPStatus.BAD_REQUEST)
                    return
                tpl = TEMPLATES_DIR / name / "main.tex"
                if not tpl.is_file():
                    self._send_json({"error": "Template missing"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"content": tpl.read_text(encoding="utf-8")})
                return

            if path == "/api/pdf":
                pdf_path = WORKSPACE_DIR / "main.pdf"
                if not pdf_path.is_file():
                    self.send_error(HTTPStatus.NOT_FOUND, "No PDF built yet.")
                    return
                raw = pdf_path.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)
                return

            if path == "/api/doctor":
                self._send_json({"report": _format_doctor_report()})
                return

            self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/shutdown":
                self._send_json({"ok": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return

            if path == "/api/check":
                body = self._read_json()
                analysis = analyze_text(str(body.get("content", "")))
                counts = {SCRIPT_BY_KEY[k].label: v for k, v in analysis.counts.items()}
                self._send_json({"counts": counts, "nfdLines": analysis.nfd_lines})
                return

            if path == "/api/lint":
                body = self._read_json()
                content = str(body.get("content", ""))
                profile = str(body.get("profile", "hmst-en"))
                filename = str(body.get("filename", "main.tex"))
                if profile not in ("hmst-en", "hmst-zh"):
                    profile = "hmst-en"
                report = lint_text(content, filename=filename, profile=profile)
                self._send_json(report.to_dict())
                return

            if path == "/api/lint/fix":
                body = self._read_json()
                content = str(body.get("content", ""))
                profile = str(body.get("profile", "hmst-en"))
                if profile not in ("hmst-en", "hmst-zh"):
                    profile = "hmst-en"
                fixed, fixes = autofix_text(content, profile=profile)
                report = lint_text(fixed, filename="main.tex", profile=profile)
                self._send_json({"content": fixed, "fixes": fixes, "report": report.to_dict()})
                return

            if path == "/api/lint/report":
                body = self._read_json()
                content = str(body.get("content", ""))
                profile = str(body.get("profile", "hmst-en"))
                filename = str(body.get("filename", "main.tex"))
                if profile not in ("hmst-en", "hmst-zh"):
                    profile = "hmst-en"
                report = lint_text(content, filename=filename, profile=profile)
                self._send_json({"markdown": format_report_markdown(report)})
                return

            if path == "/api/lexicon":
                body = self._read_json()
                if not isinstance(body.get("entries"), list):
                    self._send_json({"ok": False, "error": "Invalid lexicon payload"}, HTTPStatus.BAD_REQUEST)
                    return
                save_user_lexicon(body)
                self._send_json({"ok": True, "count": len(body["entries"])})
                return

            if path == "/api/lexicon/reset":
                self._send_json(reset_user_lexicon())
                return

            if path == "/api/upload-docx":
                body = self._read_json()
                try:
                    raw_bytes = base64.b64decode(str(body.get("dataBase64", "")))
                    text = extract_docx_text(raw_bytes)
                    self._send_json({"ok": True, "content": text})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/translit":
                body = self._read_json()
                scheme = str(body.get("scheme", "hk"))
                text = str(body.get("text", ""))
                result = wylie_to_tibetan(text) if scheme == "wylie" else hk_to_iast(text)
                self._send_json({"result": result})
                return

            if path == "/api/build":
                body = self._read_json()
                content = str(body.get("content", ""))
                engine = str(body.get("engine", "lualatex"))
                main_tex = _ensure_workspace()
                main_tex.write_text(content, encoding="utf-8")
                try:
                    res = build_tex(main_tex, engine=engine, output_dir=WORKSPACE_DIR, use_latexmk=True)
                    log_tail = ""
                    if res.log_path and res.log_path.is_file():
                        log_text = res.log_path.read_text(encoding="utf-8", errors="replace")
                        log_tail = "\n".join(log_text.splitlines()[-120:])
                    self._send_json(
                        {
                            "ok": res.returncode == 0 and res.pdf_path is not None,
                            "returncode": res.returncode,
                            "missingCharacters": res.missing_characters,
                            "log": log_tail,
                        }
                    )
                except Exception as exc:
                    self._send_json({"ok": False, "log": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/update":
                result = perform_git_update()
                self._send_json(result)
                if result.get("ok") and result.get("updated"):
                    def _restart() -> None:
                        time.sleep(0.5)
                        self.server.shutdown()
                        os.execv(sys.executable, [sys.executable, "-m", "lipitex.studio", "--port", str(port)])
                    threading.Thread(target=_restart, daemon=True).start()
                return

            self.send_error(HTTPStatus.NOT_FOUND)

    return LipiTeXStudioHandler


def run_studio(port: int = DEFAULT_PORT, host: str = "127.0.0.1") -> None:
    """Start the LipiTeX local Studio HTTP server."""
    _ensure_workspace()
    started_at_ms = int(time.time() * 1000)
    git_commit = get_git_info().get("commit")
    server = ThreadingHTTPServer((host, port), create_handler(port, started_at_ms, git_commit))
    print(f"LipiTeX Studio v{__version__} listening on http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Run LipiTeX local Studio server.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--host", default="127.0.0.1")
    ns = parser.parse_args()
    run_studio(port=ns.port, host=ns.host)
