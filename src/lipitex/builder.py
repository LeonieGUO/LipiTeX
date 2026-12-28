"""LaTeX compilation runner with automatic TEXINPUTS injection, SyncTeX, and log audit."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Any, Dict, List, Optional, Tuple


MISSING_CHAR_RE = re.compile(r"Missing character:.*")


@dataclass
class BuildResult:
    returncode: int
    pdf_path: Optional[Path]
    log_path: Optional[Path]
    missing_characters: List[str]
    duration_ms: int = 0
    synctex_path: Optional[Path] = None


def locate_tex_tree() -> Optional[Path]:
    """Locate LipiTeX's bundled `tex/latex/lipitex` directory."""
    # Relative to editable source layout: <repo>/src/lipitex/builder.py -> <repo>/tex/latex/lipitex
    here = Path(__file__).resolve()
    candidates = [
        here.parents[2] / "tex" / "latex" / "lipitex",
        here.parent / "tex",
    ]
    for candidate in candidates:
        if (candidate / "lipitex.sty").is_file():
            return candidate
    return None


def find_synctex_file(pdf_path: Path) -> Optional[Path]:
    """Return the companion `.synctex.gz` or `.synctex` file for a PDF if present."""
    stem = pdf_path.stem
    for suffix in (".synctex.gz", ".synctex"):
        cand = pdf_path.parent / f"{stem}{suffix}"
        if cand.is_file():
            return cand
    return None


def build_tex(
    tex_file: Path,
    engine: str = "lualatex",
    output_dir: Optional[Path] = None,
    use_latexmk: bool = True,
    synctex: bool = True,
    fast: bool = False,
) -> BuildResult:
    """Compile a `.tex` document with LipiTeX's package directory on TEXINPUTS.

    When `fast=True`, runs a single-pass direct engine compile (skipping `latexmk`
    multi-pass overhead) for responsive interactive editing and live preview.
    """
    tex_file = tex_file.resolve()
    if not tex_file.is_file():
        raise FileNotFoundError(f"TeX source not found: {tex_file}")

    if engine not in ("lualatex", "xelatex"):
        raise ValueError(f"Unsupported engine '{engine}'. Choose 'lualatex' or 'xelatex'.")

    env = os.environ.copy()
    tex_tree = locate_tex_tree()
    if tex_tree is not None:
        existing_texinputs = env.get("TEXINPUTS", "")
        env["TEXINPUTS"] = f"{tex_tree}{os.pathsep}{existing_texinputs}{os.pathsep}"
        existing_luainputs = env.get("LUAINPUTS", "")
        env["LUAINPUTS"] = f"{tex_tree}{os.pathsep}{existing_luainputs}{os.pathsep}"

    out_dir = output_dir.resolve() if output_dir else tex_file.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    use_mk = use_latexmk and not fast
    latexmk = shutil.which("latexmk") if use_mk else None
    if latexmk:
        engine_flag = "-lualatex" if engine == "lualatex" else "-xelatex"
        cmd = [
            latexmk,
            engine_flag,
            "-e",
            "$hash_calc_ignore_pattern{'luc'} = '^';",
            "-interaction=nonstopmode",
            "-halt-on-error",
        ]
        if synctex:
            cmd.append("-synctex=1")
        cmd.extend([f"-outdir={out_dir}", str(tex_file.name)])
    else:
        compiler = shutil.which(engine)
        if not compiler:
            raise RuntimeError(f"TeX engine '{engine}' not found on PATH.")
        cmd = [
            compiler,
            "-interaction=nonstopmode",
            "-halt-on-error",
        ]
        if synctex:
            cmd.append("-synctex=1")
        cmd.extend([f"-output-directory={out_dir}", str(tex_file.name)])

    t0 = time.perf_counter()
    proc = subprocess.run(
        cmd,
        cwd=str(tex_file.parent),
        env=env,
        check=False,
    )
    duration_ms = int((time.perf_counter() - t0) * 1000)

    stem = tex_file.stem
    pdf_path = out_dir / f"{stem}.pdf"
    log_path = out_dir / f"{stem}.log"
    missing_chars: List[str] = []
    if log_path.is_file():
        log_text = log_path.read_text(encoding="utf-8", errors="replace")
        missing_chars = MISSING_CHAR_RE.findall(log_text)

    synctex_path = find_synctex_file(pdf_path) if pdf_path.is_file() else None

    return BuildResult(
        returncode=proc.returncode,
        pdf_path=pdf_path if pdf_path.is_file() else None,
        log_path=log_path if log_path.is_file() else None,
        missing_characters=missing_chars,
        duration_ms=duration_ms,
        synctex_path=synctex_path,
    )


def _parse_synctex_view_output(stdout: str) -> List[Dict[str, float]]:
    """Parse `synctex view` output blocks into PDF point rectangles."""
    boxes: List[Dict[str, float]] = []
    in_result = False
    cur: Dict[str, float] = {}

    def _flush() -> None:
        if "page" in cur and "h" in cur and "v" in cur:
            w = max(cur.get("w", 0.0), 12.0)
            h_box = max(cur.get("h_box", 0.0), 10.0)
            boxes.append(
                {
                    "page": int(cur["page"]),
                    "x": cur.get("x", cur["h"]),
                    "y": cur.get("y", cur["v"]),
                    "h": cur["h"],
                    "v": cur["v"],
                    "w": w,
                    "height": h_box,
                }
            )

    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        if line == "SyncTeX result begin":
            in_result = True
            cur = {}
            continue
        if line == "SyncTeX result end":
            _flush()
            in_result = False
            cur = {}
            continue
        if not in_result or ":" not in line:
            continue
        key, val = line.split(":", 1)
        if key == "Page":
            if cur:
                _flush()
                cur = {}
            try:
                cur["page"] = int(val.strip())
            except ValueError:
                pass
        elif key in ("x", "y", "h", "v", "W", "H"):
            try:
                num = float(val.strip())
            except ValueError:
                continue
            if key == "W":
                cur["w"] = num
            elif key == "H":
                cur["h_box"] = num
            else:
                cur[key] = num

    return boxes


def synctex_forward(
    tex_file: Path,
    line: int,
    pdf_file: Path,
    *,
    col: int = 1,
    end_line: Optional[int] = None,
) -> Dict[str, Any]:
    """Map source `.tex` line (or line range) to PDF page + highlight rectangles via SyncTeX."""
    synctex_bin = shutil.which("synctex")
    if not synctex_bin:
        return {"ok": False, "reason": "synctex CLI not found on PATH", "boxes": []}

    tex_resolved = tex_file.resolve()
    pdf_resolved = pdf_file.resolve()
    if not pdf_resolved.is_file():
        return {"ok": False, "reason": "PDF not compiled yet", "boxes": []}
    if find_synctex_file(pdf_resolved) is None:
        return {"ok": False, "reason": "SyncTeX index missing; recompile PDF once", "boxes": []}

    start_ln = max(1, int(line))
    end_ln = max(start_ln, int(end_line)) if end_line is not None else start_ln
    col_num = max(1, int(col))

    # Build a compact line list so multi-line code selections stay fast (<150ms)
    span = end_ln - start_ln + 1
    if span <= 12:
        sample_lines = list(range(start_ln, end_ln + 1))
    else:
        step = max(1, span // 10)
        sample_lines = sorted(set(list(range(start_ln, end_ln + 1, step)) + [end_ln]))

    def _query_line(ln: int, c: int) -> List[Dict[str, float]]:
        proc = subprocess.run(
            [synctex_bin, "view", "-i", f"{ln}:{c}:{tex_resolved}", "-o", str(pdf_resolved)],
            cwd=str(pdf_resolved.parent),
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode != 0:
            return []
        return _parse_synctex_view_output(proc.stdout)

    collected: List[Dict[str, float]] = []
    seen: set[Tuple[int, int, int, int]] = set()
    for idx, ln in enumerate(sample_lines):
        c = col_num if idx == 0 else 1
        for box in _query_line(ln, c):
            sig = (int(box["page"]), round(box["h"]), round(box["v"]), round(box["w"]))
            if sig not in seen:
                seen.add(sig)
                collected.append(box)

    # Graceful fallback for blank/comment lines: probe adjacent lines
    if not collected and start_ln == end_ln:
        for delta in (1, -1, 2, -2):
            probe = start_ln + delta
            if probe < 1:
                continue
            boxes = _query_line(probe, 1)
            if boxes:
                collected.extend(boxes)
                break

    if not collected:
        return {"ok": False, "reason": "No PDF region matched this source line", "boxes": []}

    return {
        "ok": True,
        "page": int(collected[0]["page"]),
        "boxes": collected,
    }


def synctex_inverse(
    pdf_file: Path,
    page: int,
    x: float,
    y: float,
    workspace_dir: Path,
) -> Dict[str, Any]:
    """Map a clicked PDF point `(page, x, y)` in PDF points back to workspace `.tex` file and line."""
    synctex_bin = shutil.which("synctex")
    if not synctex_bin:
        return {"ok": False, "reason": "synctex CLI not found on PATH"}

    pdf_resolved = pdf_file.resolve()
    ws_resolved = workspace_dir.resolve()
    if not pdf_resolved.is_file() or find_synctex_file(pdf_resolved) is None:
        return {"ok": False, "reason": "SyncTeX index not available"}

    proc = subprocess.run(
        [synctex_bin, "edit", "-o", f"{int(page)}:{float(x):.2f}:{float(y):.2f}:{pdf_resolved}"],
        cwd=str(pdf_resolved.parent),
        capture_output=True,
        text=True,
        timeout=3,
        check=False,
    )
    if proc.returncode != 0:
        return {"ok": False, "reason": "SyncTeX inverse lookup failed"}

    in_result = False
    input_path = ""
    line_no = 0
    col_no = -1
    for raw_line in proc.stdout.splitlines():
        ln = raw_line.strip()
        if ln == "SyncTeX result begin":
            in_result = True
            continue
        if ln == "SyncTeX result end":
            break
        if not in_result or ":" not in ln:
            continue
        k, v = ln.split(":", 1)
        if k == "Input":
            input_path = v.strip()
        elif k == "Line":
            try:
                line_no = int(v.strip())
            except ValueError:
                pass
        elif k == "Column":
            try:
                col_no = int(v.strip())
            except ValueError:
                pass

    if not input_path or line_no <= 0:
        return {"ok": False, "reason": "No source location mapped to this PDF point"}

    try:
        resolved_src = Path(input_path).resolve()
        rel_src = resolved_src.relative_to(ws_resolved).as_posix()
    except (OSError, ValueError):
        return {"ok": False, "reason": "Point maps outside active workspace"}

    return {
        "ok": True,
        "file": rel_src,
        "line": line_no,
        "column": max(1, col_no) if col_no > 0 else 1,
    }
