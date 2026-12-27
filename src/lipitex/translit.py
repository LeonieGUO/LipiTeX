"""Philological transliteration utilities for LipiTeX.

Includes:
  * Harvard-Kyoto -> IAST (Sanskrit romanization)
  * Basic EWTS (Extended Wylie Transliteration Scheme) -> Tibetan Unicode
"""

from __future__ import annotations

from typing import Dict, List, Tuple

# Harvard-Kyoto -> IAST ordered by descending token length
_HK_TO_IAST: Tuple[Tuple[str, str], ...] = (
    ("RR", "ṝ"),
    ("lR", "ḷ"),
    ("lRR", "ḹ"),
    ("A", "ā"),
    ("I", "ī"),
    ("U", "ū"),
    ("R", "ṛ"),
    ("G", "ṅ"),
    ("J", "ñ"),
    ("T", "ṭ"),
    ("D", "ḍ"),
    ("N", "ṇ"),
    ("z", "ś"),
    ("S", "ṣ"),
    ("M", "ṃ"),
    ("H", "ḥ"),
)


def hk_to_iast(text: str) -> str:
    """Convert Harvard-Kyoto ASCII Sanskrit transliteration to Unicode IAST."""
    # Ensure longest tokens match first (e.g., lRR before lR, RR before R)
    ordered = sorted(_HK_TO_IAST, key=lambda kv: len(kv[0]), reverse=True)
    out: List[str] = []
    i = 0
    n = len(text)
    while i < n:
        matched = False
        for src, dst in ordered:
            if text.startswith(src, i):
                out.append(dst)
                i += len(src)
                matched = True
                break
        if not matched:
            out.append(text[i])
            i += 1
    return "".join(out)


# ---------------------------------------------------------------------------
# Basic EWTS Wylie -> Tibetan Unicode converter (core syllable stacks)
# ---------------------------------------------------------------------------

_TIB_CONSONANTS: Dict[str, str] = {
    "k": "ཀ", "kh": "ཁ", "g": "ག", "ng": "ང",
    "c": "ཅ", "ch": "ཆ", "j": "ཇ", "ny": "ཉ",
    "t": "ཏ", "th": "ཐ", "d": "ད", "n": "ན",
    "p": "པ", "ph": "ཕ", "b": "བ", "m": "མ",
    "ts": "ཙ", "tsh": "ཚ", "dz": "ཛ", "w": "ཝ",
    "zh": "ཞ", "z": "ཟ", "'": "འ", "y": "ཡ",
    "r": "ར", "l": "ལ", "sh": "ཤ", "s": "ས",
    "h": "ཧ",
}

_TIB_SUBJOINED: Dict[str, str] = {
    k: chr(ord(v) + 0x50) for k, v in _TIB_CONSONANTS.items()
}

_TIB_VOWELS: Dict[str, str] = {
    "a": "",
    "i": "ི",
    "u": "ུ",
    "e": "ེ",
    "o": "ོ",
}

_PREFIXES = {"g", "d", "b", "m", "'"}
_SUPERSCRIPTS = {"r", "l", "s"}
_SUBSCRIPTS = {"y", "r", "l", "w"}
_CONSONANT_KEYS = sorted(_TIB_CONSONANTS.keys(), key=len, reverse=True)


def _tokenize_consonants(cluster: str) -> List[str]:
    tokens: List[str] = []
    i = 0
    n = len(cluster)
    while i < n:
        if cluster[i] == ".":
            tokens.append(".")
            i += 1
            continue
        matched = False
        for key in _CONSONANT_KEYS:
            if cluster.startswith(key, i):
                tokens.append(key)
                i += len(key)
                matched = True
                break
        if not matched:
            tokens.append(cluster[i])
            i += 1
    return tokens


def _convert_wylie_syllable(syllable: str) -> str:
    if not syllable:
        return ""

    # Find first vowel in syllable
    vowel_idx = -1
    for idx, ch in enumerate(syllable):
        if ch in _TIB_VOWELS:
            vowel_idx = idx
            break

    if vowel_idx == -1:
        return "".join(_TIB_CONSONANTS.get(tok, tok) for tok in _tokenize_consonants(syllable))

    onset_str = syllable[:vowel_idx]
    vowel = syllable[vowel_idx]
    coda_str = syllable[vowel_idx + 1 :]

    if not onset_str:
        onset_out = "ཨ"
    else:
        tokens = _tokenize_consonants(onset_str)
        if "." in tokens:
            # Explicit dot separates prefix from root stack (e.g., g.yag -> གཡག)
            dot_idx = tokens.index(".")
            prefix_part = "".join(_TIB_CONSONANTS.get(t, t) for t in tokens[:dot_idx])
            root_tokens = tokens[dot_idx + 1 :]
            onset_out = prefix_part + _stack_tokens(root_tokens)
        else:
            onset_out = _render_onset(tokens)

    coda_tokens = _tokenize_consonants(coda_str)
    coda_out = "".join(_TIB_CONSONANTS.get(t, t) for t in coda_tokens)
    return onset_out + _TIB_VOWELS[vowel] + coda_out


def _stack_tokens(tokens: List[str]) -> str:
    if not tokens:
        return ""
    head = _TIB_CONSONANTS.get(tokens[0], tokens[0])
    rest = "".join(_TIB_SUBJOINED.get(t, t) for t in tokens[1:])
    return head + rest


def _render_onset(tokens: List[str]) -> str:
    if len(tokens) == 1:
        return _TIB_CONSONANTS.get(tokens[0], tokens[0])

    # Handle prefix + root (+ subscript) or superscript + root (+ subscript)
    if len(tokens) >= 2:
        first, second = tokens[0], tokens[1]
        if first in _PREFIXES and (
            len(tokens) == 2 and second not in _SUBSCRIPTS
            or (len(tokens) >= 3 and second in _SUPERSCRIPTS)
            or (len(tokens) == 3 and tokens[2] in _SUBSCRIPTS and first not in _SUPERSCRIPTS)
        ):
            return _TIB_CONSONANTS[first] + _stack_tokens(tokens[1:])
    return _stack_tokens(tokens)


def wylie_to_tibetan(text: str) -> str:
    """Convert basic EWTS Wylie transliteration into space-free Tibetan Unicode.

    Uses tsheg (་) between syllables and shad (།) for `/` punctuation.
    """
    raw = text.strip()
    if not raw:
        return ""

    out: List[str] = []
    parts = raw.split()
    for idx, part in enumerate(parts):
        if part == "/":
            out.append("།")
            continue
        if part == "//":
            out.append("༎")
            continue
        trailing_shad = ""
        if part.endswith("//"):
            trailing_shad = "༎"
            part = part[:-2]
        elif part.endswith("/"):
            trailing_shad = "།"
            part = part[:-1]

        converted = _convert_wylie_syllable(part)
        out.append(converted)
        if trailing_shad:
            out.append(trailing_shad)
        elif idx < len(parts) - 1 and parts[idx + 1] not in ("/", "//"):
            out.append("་")
        elif idx == len(parts) - 1:
            out.append("་")

    return "".join(out)
