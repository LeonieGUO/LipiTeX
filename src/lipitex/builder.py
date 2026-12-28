"""LaTeX compilation runner with font-cache acceleration, chapter-only preview, SyncTeX, and log audit."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from lipitex.fonts import _query_fc_list, _query_luaotfload, check_script_fonts


MISSING_CHAR_RE = re.compile(r"Missing character:.*")
CHAPTER_PREVIEW_STEM = "_lipitex_chapter_preview"

# Process-level resolved font cache so fontconfig is queried at most once per Studio session
_CACHED_FONT_SLOTS: Optional[Dict[str, str]] = None


@dataclass
class BuildResult:
    returncode: int
    pdf_path: Optional[Path]
    log_path: Optional[Path]
    missing_characters: List[str]
    duration_ms: int = 0
    synctex_path: Optional[Path] = None
    font_cache_used: bool = False
    chapter_only: bool = False


def locate_tex_tree() -> Optional[Path]:
    """Locate LipiTeX's bundled `tex/latex/lipitex` directory."""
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


def _pick_first_available(candidates: Tuple[str, ...]) -> str:
    has_lua = shutil.which("luaotfload-tool") is not None
    fc = None if has_lua else _query_fc_list()
    for cand in candidates:
        if has_lua:
            if _query_luaotfload(cand) is not None:
                return cand
        elif fc is not None and cand.lower() in fc:
            return cand
    return ""


def get_cached_font_slots() -> Dict[str, str]:
    """Resolve installed system fonts once per process to skip repeated TeX \\IfFontExistsTF probes."""
    global _CACHED_FONT_SLOTS
    if _CACHED_FONT_SLOTS is not None:
        return dict(_CACHED_FONT_SLOTS)

    slots: Dict[str, str] = {}
    script_map = {
        "latin_iast": "main",
        "ipa": "ipa",
        "cyrillic": "cyrillic",
        "devanagari": "devanagari",
        "tibetan": "tibetan",
        "tangut": "tangut",
        "cjk": "cjk",
    }
    for res in check_script_fonts():
        slot = script_map.get(res.script.key)
        if slot and res.resolved_font:
            slots[slot] = res.resolved_font

    sans = _pick_first_available(
        ("Noto Sans", "Libertinus Sans", "Source Sans 3", "Helvetica Neue", "DejaVu Sans"),
    )
    mono = _pick_first_available(
        ("Libertinus Mono", "JetBrains Mono", "Fira Code", "DejaVu Sans Mono", "Menlo", "Courier New"),
    )
    if sans:
        slots["sans"] = sans
    if mono:
        slots["mono"] = mono

    _CACHED_FONT_SLOTS = slots
    return dict(slots)


def _collect_referenced_tex_files(entry_tex: Path, max_files: int = 80) -> List[Path]:
    """Follow \\input / \\include references starting from `entry_tex` (bounded)."""
    ws = entry_tex.parent.resolve()
    found: List[Path] = []
    seen: Set[Path] = set()
    queue: List[Path] = [entry_tex.resolve()]

    while queue and len(found) < max_files:
        cur = queue.pop(0)
        if cur in seen or not cur.is_file():
            continue
        seen.add(cur)
        found.append(cur)
        try:
            txt = cur.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in re.finditer(r"\\(?:input|include)\{([^{}]+)\}", txt):
            ref = m.group(1).strip()
            if not ref.endswith(".tex"):
                ref += ".tex"
            cand = (ws / ref).resolve()
            if cand.is_file() and cand not in seen:
                queue.append(cand)
    return found


def _detect_needed_scripts(tex_files: List[Path]) -> Tuple[Set[str], bool]:
    """Inspect compiled `.tex` files to determine which optional scripts are actually used."""
    needed: Set[str] = set()
    has_font_report = False

    re_deva = re.compile(r"[\u0900-\u097F]|\\(?:skt|dev)\b|\\begin\{sanskrit\}|\\lipitexdevanagarifont")
    re_tib = re.compile(r"[\u0F00-\u0FFF]|\\tib\b|\\begin\{tibetan\}|\\lipitextibetanfont")
    re_tangut = re.compile(r"[\U00017000-\U00018AFF\U00018D00-\U00018D7F]|\\(?:tangut|xixia)\b|\\begin\{tangutblock\}|\\lipitextangutfont")
    re_cjk = re.compile(r"[\u3400-\u4DBF\u4E00-\u9FFF\u3000-\u303F\uFF00-\uFFEF]|\\(?:zh|han|cjk)\b|\\begin\{chinese\}|\\lipitexcjkfont")
    re_ipa = re.compile(r"[\u0250-\u02AF]|\\(?:ipa|phon|phonem)\b|\\lipitexipafont")
    re_cyr = re.compile(r"[\u0400-\u04FF]|\\ru\b|mainlang=russian|\\lipitexcyrillicfont")

    for path in tex_files:
        try:
            txt = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return {"devanagari", "tibetan", "tangut", "cjk", "ipa", "cyrillic"}, True
        if "\\LipiFontReport" in txt:
            has_font_report = True
        if "devanagari" not in needed and re_deva.search(txt):
            needed.add("devanagari")
        if "tibetan" not in needed and re_tib.search(txt):
            needed.add("tibetan")
        if "tangut" not in needed and re_tangut.search(txt):
            needed.add("tangut")
        if "cjk" not in needed and re_cjk.search(txt):
            needed.add("cjk")
        if "ipa" not in needed and re_ipa.search(txt):
            needed.add("ipa")
        if "cyrillic" not in needed and re_cyr.search(txt):
            needed.add("cyrillic")

    return needed, has_font_report


def _build_font_cache_cfg(entry_tex: Path, *, prune_unused: bool = True) -> Optional[str]:
    """Generate TeX config lines for `lipitex-fontcache.cfg` to accelerate font setup."""
    slots = get_cached_font_slots()
    if not slots:
        return None

    lines = ["% Auto-generated LipiTeX font cache (skips repeated \\IfFontExistsTF probes)"]
    for slot, font_name in slots.items():
        safe_name = font_name.replace("{", "").replace("}", "").replace("%", "")
        if safe_name:
            lines.append(f"\\def\\lipitex@cache@{slot}{{{safe_name}}}")

    if prune_unused:
        tex_files = _collect_referenced_tex_files(entry_tex)
        needed, has_report = _detect_needed_scripts(tex_files)
        if not has_report:
            for script in ("ipa", "cyrillic", "devanagari", "tibetan", "tangut", "cjk"):
                if script not in needed:
                    lines.append(f"\\def\\lipitex@skip@{script}{{1}}")
            if "cjk" not in needed and "tangut" not in needed:
                lines.append("\\def\\lipitex@skip@luatexja{1}")

    return "\n".join(lines) + "\n"


def prepare_chapter_preview_tex(main_tex: Path, chapter_rel: str) -> Path:
    """Create a shadow master `.tex` that compiles ONLY `chapter_rel` with `main.tex`'s preamble.

    Works seamlessly for workspaces that use either `\\input{...}` or `\\include{...}`
    without ever modifying `main.tex` or overwriting `main.pdf`.
    """
    main_resolved = main_tex.resolve()
    main_text = main_resolved.read_text(encoding="utf-8", errors="replace")

    doc_marker = "\\begin{document}"
    end_marker = "\\end{document}"
    beg_idx = main_text.find(doc_marker)
    if beg_idx == -1:
        raise ValueError("Master main.tex does not contain \\begin{document}")

    preamble = main_text[: beg_idx + len(doc_marker)]
    body = main_text[beg_idx + len(doc_marker) :]
    end_idx = body.rfind(end_marker)
    if end_idx != -1:
        body = body[:end_idx]

    # Preserve non-chapter document setup lines (e.g. \thispagestyle, \pagestyle, \pagenumbering)
    kept_setup: List[str] = []
    for raw_ln in body.splitlines():
        st = raw_ln.strip()
        if re.match(r"^\\(?:thispagestyle|pagestyle|pagenumbering|setcounter|selectlanguage|hypersetup)\b", st):
            kept_setup.append(raw_ln)

    chapter_no_ext = chapter_rel[:-4] if chapter_rel.endswith(".tex") else chapter_rel
    preview_body = "\n".join(
        [
            "% LipiTeX Chapter-Only Fast Preview (auto-generated, safe to delete)",
            *kept_setup,
            f"\\input{{{chapter_no_ext}}}",
            "\\end{document}",
            "",
        ]
    )

    preview_path = main_resolved.parent / f"{CHAPTER_PREVIEW_STEM}.tex"
    preview_path.write_text(preamble + "\n" + preview_body, encoding="utf-8")
    return preview_path


def build_tex(
    tex_file: Path,
    engine: str = "lualatex",
    output_dir: Optional[Path] = None,
    use_latexmk: bool = True,
    synctex: bool = True,
    fast: bool = False,
    use_font_cache: bool = True,
    chapter_only: bool = False,
) -> BuildResult:
    """Compile a `.tex` document with LipiTeX's package directory on TEXINPUTS.

    When `fast=True`, runs a single-pass direct engine compile (skipping `latexmk`
    multi-pass overhead) and injects a pre-resolved font cache for responsive editing.
    """
    tex_file = tex_file.resolve()
    if not tex_file.is_file():
        raise FileNotFoundError(f"TeX source not found: {tex_file}")

    if engine not in ("lualatex", "xelatex"):
        raise ValueError(f"Unsupported engine '{engine}'. Choose 'lualatex' or 'xelatex'.")

    env = os.environ.copy()
    tex_tree = locate_tex_tree()
    texinputs_parts: List[str] = []
    font_cache_dir: Optional[tempfile.TemporaryDirectory] = None
    font_cache_used = False

    if use_font_cache:
        cfg_text = _build_font_cache_cfg(tex_file, prune_unused=True)
        if cfg_text:
            font_cache_dir = tempfile.TemporaryDirectory(prefix="lipitex_fcache_")
            (Path(font_cache_dir.name) / "lipitex-fontcache.cfg").write_text(cfg_text, encoding="utf-8")
            texinputs_parts.append(font_cache_dir.name)
            font_cache_used = True

    if tex_tree is not None:
        texinputs_parts.append(str(tex_tree))
        existing_luainputs = env.get("LUAINPUTS", "")
        env["LUAINPUTS"] = f"{tex_tree}{os.pathsep}{existing_luainputs}{os.pathsep}"

    if texinputs_parts:
        existing_texinputs = env.get("TEXINPUTS", "")
        prefix = os.pathsep.join(texinputs_parts)
        env["TEXINPUTS"] = f"{prefix}{os.pathsep}{existing_texinputs}{os.pathsep}"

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
            if font_cache_dir is not None:
                font_cache_dir.cleanup()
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
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(tex_file.parent),
            env=env,
            check=False,
        )
    finally:
        if font_cache_dir is not None:
            font_cache_dir.cleanup()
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
        font_cache_used=font_cache_used,
        chapter_only=chapter_only,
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
