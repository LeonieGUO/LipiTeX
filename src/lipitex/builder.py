"""LaTeX compilation runner with automatic TEXINPUTS injection and log audit."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import List, Optional


MISSING_CHAR_RE = re.compile(r"Missing character:.*")


@dataclass
class BuildResult:
    returncode: int
    pdf_path: Optional[Path]
    log_path: Optional[Path]
    missing_characters: List[str]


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


def build_tex(
    tex_file: Path,
    engine: str = "lualatex",
    output_dir: Optional[Path] = None,
    use_latexmk: bool = True,
) -> BuildResult:
    """Compile a `.tex` document with LipiTeX's package directory on TEXINPUTS."""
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

    latexmk = shutil.which("latexmk") if use_latexmk else None
    if latexmk:
        engine_flag = "-lualatex" if engine == "lualatex" else "-xelatex"
        cmd = [
            latexmk,
            engine_flag,
            "-e",
            "$hash_calc_ignore_pattern{'luc'} = '^';",
            "-interaction=nonstopmode",
            "-halt-on-error",
            f"-outdir={out_dir}",
            str(tex_file.name),
        ]
    else:
        compiler = shutil.which(engine)
        if not compiler:
            raise RuntimeError(f"TeX engine '{engine}' not found on PATH.")
        cmd = [
            compiler,
            "-interaction=nonstopmode",
            "-halt-on-error",
            f"-output-directory={out_dir}",
            str(tex_file.name),
        ]

    proc = subprocess.run(
        cmd,
        cwd=str(tex_file.parent),
        env=env,
        check=False,
    )

    stem = tex_file.stem
    pdf_path = out_dir / f"{stem}.pdf"
    log_path = out_dir / f"{stem}.log"
    missing_chars: List[str] = []
    if log_path.is_file():
        log_text = log_path.read_text(encoding="utf-8", errors="replace")
        missing_chars = MISSING_CHAR_RE.findall(log_text)

    return BuildResult(
        returncode=proc.returncode,
        pdf_path=pdf_path if pdf_path.is_file() else None,
        log_path=log_path if log_path.is_file() else None,
        missing_characters=missing_chars,
    )
