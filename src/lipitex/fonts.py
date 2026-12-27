"""Cross-platform TeX engine and multilingual font diagnostics."""

from __future__ import annotations

from dataclasses import dataclass
import shutil
import subprocess
from typing import Dict, List, Optional, Tuple

from lipitex.scripts import SCRIPT_SPECS, ScriptSpec


@dataclass(frozen=True)
class EngineStatus:
    name: str
    path: Optional[str]


@dataclass(frozen=True)
class FontCheckResult:
    script: ScriptSpec
    resolved_font: Optional[str]
    resolved_path: Optional[str]


def detect_engines() -> List[EngineStatus]:
    """Detect installed TeX engines and build tools."""
    tools = ("lualatex", "xelatex", "latexmk", "kpsewhich", "luaotfload-tool")
    return [EngineStatus(name=tool, path=shutil.which(tool)) for tool in tools]


def _query_luaotfload(font_name: str) -> Optional[str]:
    """Resolve a single font name via luaotfload-tool without triggering DB rebuilds."""
    tool = shutil.which("luaotfload-tool")
    if not tool:
        return None
    try:
        proc = subprocess.run(
            [tool, f"--find={font_name}", "--no-reload"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None

    output = proc.stdout + "\n" + proc.stderr
    if "found!" not in output:
        return None
    for line in output.splitlines():
        if "Resolved file name" in line and '"' in line:
            parts = line.split('"')
            if len(parts) >= 2:
                return parts[1]
    return font_name


def _query_fc_list() -> Optional[set[str]]:
    """Collect installed font family names via fontconfig `fc-list` if available."""
    fc = shutil.which("fc-list")
    if not fc:
        return None
    try:
        proc = subprocess.run(
            [fc, ":", "family"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    families: set[str] = set()
    for line in proc.stdout.splitlines():
        for fam in line.split(","):
            cleaned = fam.strip()
            if cleaned:
                families.add(cleaned.lower())
    return families


def check_script_fonts() -> List[FontCheckResult]:
    """Check font availability for every LipiTeX script cascade."""
    has_luaotfload = shutil.which("luaotfload-tool") is not None
    fc_families = None if has_luaotfload else _query_fc_list()

    results: List[FontCheckResult] = []
    cache: Dict[str, Optional[str]] = {}

    for spec in SCRIPT_SPECS:
        resolved_name: Optional[str] = None
        resolved_path: Optional[str] = None

        for candidate in spec.recommended_fonts:
            if candidate in cache:
                hit = cache[candidate]
            elif has_luaotfload:
                hit = _query_luaotfload(candidate)
                cache[candidate] = hit
            elif fc_families is not None:
                hit = candidate if candidate.lower() in fc_families else None
                cache[candidate] = hit
            else:
                hit = None

            if hit is not None:
                resolved_name = candidate
                resolved_path = hit
                break

        results.append(
            FontCheckResult(
                script=spec,
                resolved_font=resolved_name,
                resolved_path=resolved_path,
            )
        )

    return results


def check_tex_packages() -> List[Tuple[str, bool]]:
    """Verify key TeX Live packages used by LipiTeX."""
    kpse = shutil.which("kpsewhich")
    packages = (
        "fontspec.sty",
        "babel.sty",
        "luatexja.sty",
        "luatexja-fontspec.sty",
        "xeCJK.sty",
        "microtype.sty",
        "booktabs.sty",
        "titlesec.sty",
    )
    if not kpse:
        return [(pkg, False) for pkg in packages]
    try:
        proc = subprocess.run(
            [kpse, *packages],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        found_lines = {line.strip().rsplit("/", 1)[-1] for line in proc.stdout.splitlines() if line.strip()}
    except (OSError, subprocess.SubprocessError):
        found_lines = set()
    return [(pkg, pkg in found_lines) for pkg in packages]
