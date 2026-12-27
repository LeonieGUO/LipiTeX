"""Unicode script detection and philological document inspection."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Tuple
import unicodedata


@dataclass(frozen=True)
class ScriptSpec:
    """Definition of a philological/linguistic script tracked by LipiTeX."""

    key: str
    label: str
    ranges: Tuple[Tuple[int, int], ...]
    recommended_fonts: Tuple[str, ...]
    latex_macro: str


SCRIPT_SPECS: Tuple[ScriptSpec, ...] = (
    ScriptSpec(
        key="devanagari",
        label="Sanskrit / Devanagari",
        ranges=((0x0900, 0x097F), (0xA8E0, 0xA8FF)),
        recommended_fonts=(
            "Noto Serif Devanagari",
            "Shobhika",
            "Siddhanta",
            "Chandas",
            "ITF Devanagari",
            "Devanagari Sangam MN",
            "Devanagari MT",
        ),
        latex_macro=r"\skt{...}",
    ),
    ScriptSpec(
        key="iast",
        label="Sanskrit / IAST Diacritics",
        ranges=((0x1E00, 0x1EFF), (0x0100, 0x017F)),
        recommended_fonts=(
            "Brill",
            "Gentium Plus",
            "Charis SIL",
            "Libertinus Serif",
            "Noto Serif",
        ),
        latex_macro=r"\iast{...}",
    ),
    ScriptSpec(
        key="tibetan",
        label="Classical Tibetan (Uchen)",
        ranges=((0x0F00, 0x0FFF),),
        recommended_fonts=(
            "BabelStone Tibetan",
            "Jomolhari",
            "Monlam Uni OuChan2",
            "Qomolangma-Uchen Sarchen",
            "Noto Serif Tibetan",
            "Tibetan Machine Uni",
            "Kailasa",
            "Kokonor",
        ),
        latex_macro=r"\tib{...}",
    ),
    ScriptSpec(
        key="tangut",
        label="Tangut / Xixia",
        ranges=((0x17000, 0x187FF), (0x18800, 0x18AFF), (0x18D00, 0x18D7F)),
        recommended_fonts=(
            "Tangut Yinchuan",
            "BabelStone Tangut",
            "Noto Serif Tangut",
            "Tangut N4694",
        ),
        latex_macro=r"\tangut{...}",
    ),
    ScriptSpec(
        key="cjk",
        label="Chinese / CJK",
        ranges=(
            (0x3400, 0x4DBF),
            (0x4E00, 0x9FFF),
            (0x20000, 0x2A6DF),
            (0x3000, 0x303F),
        ),
        recommended_fonts=(
            "Noto Serif CJK TC",
            "Source Han Serif TC",
            "Songti TC",
            "Noto Serif CJK SC",
            "Source Han Serif SC",
            "Songti SC",
            "FandolSong",
            "STSong",
        ),
        latex_macro=r"\zh{...}",
    ),
    ScriptSpec(
        key="ipa",
        label="IPA / Phonetics",
        ranges=((0x0250, 0x02AF), (0x02B0, 0x02FF), (0x1D00, 0x1DBF)),
        recommended_fonts=(
            "Charis SIL",
            "Gentium Plus",
            "Doulos SIL",
            "Brill",
            "Libertinus Serif",
            "Noto Serif",
        ),
        latex_macro=r"\ipa{...}",
    ),
    ScriptSpec(
        key="cyrillic",
        label="Russian / Cyrillic",
        ranges=((0x0400, 0x04FF), (0x0500, 0x052F)),
        recommended_fonts=(
            "Brill",
            "Gentium Plus",
            "Charis SIL",
            "Libertinus Serif",
            "Noto Serif",
            "PT Serif",
        ),
        latex_macro=r"\ru{...}",
    ),
)

SCRIPT_BY_KEY: Dict[str, ScriptSpec] = {spec.key: spec for spec in SCRIPT_SPECS}

# Characters commonly used in IAST / German / linguistic prose inside Latin-1 & Latin Extended
IAST_SPECIFIC_CHARS = set("āīūṛṝḷḹṅñṭḍṇśṣṃḥĀĪŪṚṜḶḸṄÑṬḌṆŚṢṂḤ")
GERMAN_SPECIFIC_CHARS = set("äöüßÄÖÜ")


def classify_char(ch: str) -> str | None:
    """Return the LipiTeX script key for a single character, or None for plain ASCII."""
    cp = ord(ch)
    if cp < 0x80:
        return None
    if ch in IAST_SPECIFIC_CHARS:
        return "iast"
    for spec in SCRIPT_SPECS:
        if spec.key == "iast":
            continue
        for start, end in spec.ranges:
            if start <= cp <= end:
                return spec.key
    return None


@dataclass
class ScriptAnalysis:
    """Summary of scripts and potential issues detected in a TeX document."""

    counts: Dict[str, int]
    has_german_umlauts: bool
    nfd_lines: List[int]
    uses_lipitex: bool


def analyze_text(text: str) -> ScriptAnalysis:
    """Analyze Unicode script distribution and normalization in a TeX string."""
    counts: Dict[str, int] = {}
    has_german = False
    nfd_lines: List[int] = []

    for lineno, line in enumerate(text.splitlines(), start=1):
        # Strip TeX comments (respecting escaped \%)
        stripped = _strip_tex_comment(line)
        if unicodedata.normalize("NFC", stripped) != stripped:
            nfd_lines.append(lineno)
        for ch in stripped:
            if ch in GERMAN_SPECIFIC_CHARS:
                has_german = True
            script = classify_char(ch)
            if script is not None:
                counts[script] = counts.get(script, 0) + 1

    uses_lipitex = (
        r"\usepackage" in text and "lipitex" in text
    ) or (r"\documentclass" in text and "lipitex-article" in text)

    return ScriptAnalysis(
        counts=counts,
        has_german_umlauts=has_german,
        nfd_lines=nfd_lines,
        uses_lipitex=uses_lipitex,
    )


def analyze_file(path: Path) -> ScriptAnalysis:
    """Analyze a TeX file from disk."""
    return analyze_text(path.read_text(encoding="utf-8"))


def _strip_tex_comment(line: str) -> str:
    escaped = False
    for idx, ch in enumerate(line):
        if ch == "\\" and not escaped:
            escaped = True
            continue
        if ch == "%" and not escaped:
            return line[:idx]
        escaped = False
    return line
