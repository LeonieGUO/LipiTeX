"""Context-aware philological style linter modeled on the Hamburg Manual of Style for Tibetology (HMST)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
import re
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple


RULES_PATH = Path(__file__).resolve().with_name("hmst_rules.json")
LEXICON_PATH = Path(__file__).resolve().with_name("hmst_lexicon.json")
USER_LEXICON_PATH = Path(__file__).resolve().parents[2] / "data" / "user_hmst_lexicon.json"
_RULES_CACHE: Optional[Dict] = None


def load_hmst_rules() -> Dict:
    global _RULES_CACHE
    if _RULES_CACHE is None:
        _RULES_CACHE = json.loads(RULES_PATH.read_text(encoding="utf-8"))
    return _RULES_CACHE


def load_hmst_lexicon() -> Dict:
    """Load bundled HMST + Corpus lexicon merged with any local user edits."""
    if USER_LEXICON_PATH.is_file():
        try:
            return json.loads(USER_LEXICON_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    if LEXICON_PATH.is_file():
        return json.loads(LEXICON_PATH.read_text(encoding="utf-8"))
    return {"version": "0", "source": "HMST", "entries": []}


def save_user_lexicon(payload: Dict) -> Path:
    USER_LEXICON_PATH.parent.mkdir(parents=True, exist_ok=True)
    USER_LEXICON_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return USER_LEXICON_PATH


def reset_user_lexicon() -> Dict:
    if USER_LEXICON_PATH.is_file():
        USER_LEXICON_PATH.unlink()
    return load_hmst_lexicon()


def extract_docx_text(docx_bytes: bytes) -> str:
    """Zero-dependency .docx text extractor (paragraphs + footnotes) for proofreading Word files."""
    import io
    import xml.etree.ElementTree as ET
    import zipfile

    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    w_tag = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as z:
        footnotes: Dict[str, str] = {}
        if "word/footnotes.xml" in z.namelist():
            fn_root = ET.fromstring(z.read("word/footnotes.xml"))
            for fn in fn_root.findall("w:footnote", ns):
                fid = fn.attrib.get(w_tag + "id")
                ftype = fn.attrib.get(w_tag + "type", "")
                if ftype in ("separator", "continuationSeparator") or fid in ("-1", "0"):
                    continue
                ftxt = " ".join("".join(p.itertext()).strip() for p in fn.findall("w:p", ns)).strip()
                if fid and ftxt:
                    footnotes[fid] = ftxt

        doc_root = ET.fromstring(z.read("word/document.xml"))
        paras: List[str] = []
        for p in doc_root.findall(".//w:body/w:p", ns):
            chunks: List[str] = []
            in_instr = False
            for r in p.findall(".//w:r", ns):
                for ch in r:
                    if ch.tag == w_tag + "fldChar":
                        ft = ch.attrib.get(w_tag + "fldCharType", "")
                        in_instr = ft == "begin"
                    elif ch.tag == w_tag + "instrText":
                        continue
                    elif ch.tag == w_tag + "t" and not in_instr and ch.text:
                        chunks.append(ch.text)
                    elif ch.tag == w_tag + "footnoteReference":
                        fid = ch.attrib.get(w_tag + "id")
                        if fid in footnotes:
                            chunks.append(f"\\footnote{{{footnotes[fid]}}}")
            line = "".join(chunks).strip()
            if line:
                paras.append(line)
        return "\n\n".join(paras)


@dataclass
class LintIssue:
    rule_id: str
    section: str
    severity: str  # "error" | "warning" | "info"
    line: int
    column: int
    context: str   # "body" | "footnote" | "heading" | "blockquote" | "edition" | "bibliography"
    excerpt: str
    message: str
    suggestion: Optional[str] = None
    fixable: bool = False
    start: int = 0
    end: int = 0
    matched_text: str = ""
    candidates: List[str] = field(default_factory=list)
    group_key: str = ""
    corpus_basis: str = ""
    lexicon_id: Optional[str] = None

    def to_dict(self) -> Dict:
        return asdict(self)


@dataclass
class LintReport:
    file: str
    profile: str
    issues: List[LintIssue] = field(default_factory=list)
    stats: Dict[str, int] = field(default_factory=dict)

    @property
    def error_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "warning")

    @property
    def info_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "info")

    def to_dict(self) -> Dict:
        return {
            "file": self.file,
            "profile": self.profile,
            "summary": {
                "total": len(self.issues),
                "errors": self.error_count,
                "warnings": self.warning_count,
                "info": self.info_count,
            },
            "stats": self.stats,
            "issues": [i.to_dict() for i in self.issues],
        }


# ---------------------------------------------------------------------------
# Classical Tibetan Wylie Root-Letter (ming gzhi) Analyzer (HMST §8.1)
# ---------------------------------------------------------------------------

# Valid Tibetan stacked syllables where first letter is prescript/superscript and second is root (ming gzhi)
_PRESCRIPT_VALID: Dict[str, Set[str]] = {
    "g": {"c", "ny", "t", "d", "n", "ts", "zh", "z", "y", "sh", "s"},
    "d": {"k", "g", "ng", "p", "b", "m", "ky", "gy", "py", "by", "my", "kr", "gr", "pr", "br"},
    "b": {"k", "g", "c", "t", "d", "ts", "zh", "z", "sh", "s", "r", "l", "s"},
    "m": {"kh", "g", "ng", "ch", "j", "ny", "th", "d", "n", "tsh", "dz"},
    "’": {"kh", "g", "ch", "j", "th", "d", "ph", "b", "tsh", "dz"},
}
_SUPERSCRIPT_VALID: Dict[str, Set[str]] = {
    "r": {"k", "g", "ng", "j", "ny", "t", "d", "n", "b", "m", "ts", "dz"},
    "l": {"k", "g", "ng", "c", "j", "t", "d", "p", "b", "h"},
    "s": {"k", "g", "ng", "ny", "t", "d", "n", "p", "b", "m", "ts"},
}
_VOWELS = set("aeiouāīū")
_TIB_ONSETS = [
    "tsh", "kh", "ng", "ch", "ny", "th", "ph", "ts", "dz", "zh", "sh",
    "k", "g", "c", "j", "t", "d", "n", "p", "b", "m", "w", "z", "’", "y", "r", "l", "s", "h", "a",
]


def _split_vowel(syllable_lower: str) -> Tuple[str, str]:
    for idx, ch in enumerate(syllable_lower):
        if ch in _VOWELS:
            return syllable_lower[:idx], syllable_lower[idx:]
    return syllable_lower, ""


def compute_tibetan_ming_gzhi_capitalized(syllable: str) -> Optional[str]:
    """
    Given a Tibetan Wylie syllable (e.g. 'dpal', 'klong', 'lha', 'bstan', 'rgyal'),
    return its HMST §8.1 root-letter capitalized form ('dPal', 'Klong', 'lHa', 'bsTan', 'rGyal'),
    or None if it is not a recognizable Tibetan Wylie syllable.
    """
    low = syllable.lower()
    if not low:
        return None
    cluster, rest = _split_vowel(low)
    if not rest:
        return None

    # Strip subjoined glides (-y, -r, -l, -w) from the end of the consonant cluster
    # carefully keeping at least 1 consonant for the root
    core_cluster = cluster
    subjoined = ""
    while len(core_cluster) >= 2 and core_cluster[-1] in ("y", "r", "l", "w"):
        # Don't strip 'y' from 'ny', or 'r' from 'gr' only when it's truly subjoined
        if core_cluster.endswith(("ny", "kh", "ch", "th", "ph", "zh", "sh", "ts", "dz", "ng")):
            break
        # Special case: 'lha' -> core 'lh', 'h' is not glide
        if core_cluster[-1] == "w" and len(core_cluster) >= 2:
            subjoined = core_cluster[-1] + subjoined
            core_cluster = core_cluster[:-1]
        elif core_cluster[-1] in ("y", "r", "l"):
            # 'l' is only subjoined after k, g, b, z, r, s
            if core_cluster[-1] == "l" and core_cluster[-2] not in ("k", "g", "b", "z", "r", "s"):
                break
            # 'y' is only subjoined after k, kh, g, p, ph, b, m
            if core_cluster[-1] == "y" and not any(core_cluster[:-1].endswith(c) for c in ("k", "kh", "g", "p", "ph", "b", "m")):
                break
            # 'r' is only subjoined after k, kh, g, t, th, d, n, p, ph, b, m, sh, s, h
            if core_cluster[-1] == "r" and not any(core_cluster[:-1].endswith(c) for c in ("k", "kh", "g", "t", "th", "d", "n", "p", "ph", "b", "m", "sh", "s", "h")):
                break
            subjoined = core_cluster[-1] + subjoined
            core_cluster = core_cluster[:-1]
        else:
            break

    # Now determine prefix/superscript + root in core_cluster
    if core_cluster == "":
        # Vowel-initial syllable (e.g. 'a')
        return rest[0].upper() + rest[1:]

    # Check if core_cluster itself is a single valid Tibetan consonant (root only)
    if core_cluster in _TIB_ONSETS:
        return core_cluster[0].upper() + core_cluster[1:] + subjoined + rest

    # Check prescript + superscript + root (e.g., b + s + t -> bsTan, b + r + g -> brGy)
    if len(core_cluster) >= 3 and core_cluster[0] == "b" and core_cluster[1] in ("r", "l", "s"):
        rem = core_cluster[2:]
        if rem in _SUPERSCRIPT_VALID[core_cluster[1]]:
            return core_cluster[:2] + rem[0].upper() + rem[1:] + subjoined + rest

    # Check superscript + root (r-, l-, s-)
    if len(core_cluster) >= 2 and core_cluster[0] in _SUPERSCRIPT_VALID:
        rem = core_cluster[1:]
        if rem in _SUPERSCRIPT_VALID[core_cluster[0]]:
            return core_cluster[0] + rem[0].upper() + rem[1:] + subjoined + rest

    # Check prescript + root (g-, d-, b-, m-, ’-)
    if len(core_cluster) >= 2 and core_cluster[0] in _PRESCRIPT_VALID:
        rem = core_cluster[1:]
        if rem in _PRESCRIPT_VALID[core_cluster[0]] or (rem + subjoined) in _PRESCRIPT_VALID[core_cluster[0]]:
            return core_cluster[0] + rem[0].upper() + rem[1:] + subjoined + rest

    return None


# ---------------------------------------------------------------------------
# LaTeX Context Segmentation Helpers
# ---------------------------------------------------------------------------

def _strip_tex_comments(text: str) -> str:
    """Replace TeX % comments with spaces of equal length so line/column indices remain exact."""
    out_lines: List[str] = []
    for line in text.splitlines(keepends=True):
        nl = ""
        if line.endswith("\r\n"):
            body, nl = line[:-2], "\r\n"
        elif line.endswith("\n"):
            body, nl = line[:-1], "\n"
        else:
            body = line
        buf: List[str] = []
        i = 0
        while i < len(body):
            ch = body[i]
            if ch == "\\" and i + 1 < len(body):
                buf.append(ch)
                buf.append(body[i + 1])
                i += 2
                continue
            if ch == "%":
                buf.append(" " * (len(body) - i))
                break
            buf.append(ch)
            i += 1
        out_lines.append("".join(buf) + nl)
    return "".join(out_lines)


def _find_matching_brace(text: str, open_idx: int) -> int:
    """Return index of '}' matching '{' at open_idx, or -1 if unmatched."""
    depth = 0
    i = open_idx
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _build_line_offsets(text: str) -> List[int]:
    offsets = [0]
    for idx, ch in enumerate(text):
        if ch == "\n":
            offsets.append(idx + 1)
    return offsets


def _offset_to_line_col(offsets: List[int], pos: int) -> Tuple[int, int]:
    lo, hi = 0, len(offsets) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if offsets[mid] <= pos:
            lo = mid + 1
        else:
            hi = mid - 1
    line_idx = max(0, hi)
    return line_idx + 1, pos - offsets[line_idx] + 1


def _mask_spans(text: str, patterns: Sequence[str]) -> str:
    """Replace matched spans with spaces (preserving newlines) so downstream checks ignore URLs/paths/macros."""
    chars = list(text)
    for pat in patterns:
        for m in re.finditer(pat, text, flags=re.DOTALL):
            for idx in range(m.start(), m.end()):
                if chars[idx] != "\n":
                    chars[idx] = " "
    return "".join(chars)


@dataclass
class Segment:
    context: str
    start: int
    end: int
    raw: str


def _extract_segments(full_text: str) -> Tuple[List[Segment], Set[str]]:
    """
    Parse a .tex or .md document into context-labeled segments (body, footnote, heading,
    blockquote, edition, bibliography) while preserving exact character offsets.
    Also extracts any declared witness sigla from `% hmst-witnesses: P, D, N, C` or `\\LipiWitnesses{...}`.
    """
    witnesses: Set[str] = set()
    for m in re.finditer(r"(?:%\s*hmst-witnesses\s*:\s*([^\n]+)|\\LipiWitnesses\{([^}]+)\})", full_text):
        raw_w = m.group(1) or m.group(2) or ""
        for tok in re.split(r"[,;\s]+", raw_w.strip()):
            if tok:
                witnesses.add(tok)

    clean = _strip_tex_comments(full_text)

    # Skip LaTeX preamble if \begin{document} exists
    doc_start = 0
    doc_end = len(clean)
    m_begin = re.search(r"\\begin\{document\}", clean)
    if m_begin:
        doc_start = m_begin.end()
    m_end = re.search(r"\\end\{document\}", clean)
    if m_end and m_end.start() > doc_start:
        doc_end = m_end.start()

    # Track region contexts across [doc_start, doc_end)
    n = len(clean)
    ctx_map = ["skip"] * n
    for i in range(doc_start, doc_end):
        ctx_map[i] = "body"

    # Mark bibliography environments and bibliography sections
    bib_env_re = re.compile(
        r"\\begin\{(hmstbib|thebibliography|bibentries)\}.*?\\end\{\1\}",
        re.DOTALL,
    )
    for m in bib_env_re.finditer(clean, doc_start, doc_end):
        for i in range(m.start(), m.end()):
            ctx_map[i] = "bibliography"

    # Also mark bibliography section by heading if not wrapped in a bib env
    bib_sec_re = re.compile(
        r"\\(?:section\*?|chapter\*?|thesischapter|hmstsection)\{[^}]*(?:Bibliography|References|參考文獻|参考文献)[^}]*\}",
        re.IGNORECASE,
    )
    m_bib_sec = bib_sec_re.search(clean, doc_start, doc_end)
    if m_bib_sec:
        # Until next top-level chapter/acknowledgements or end
        next_sec = re.search(
            r"\\(?:section\*?|chapter\*?|thesischapter)\{[^}]*(?:Acknowl|致謝|致谢|Appendix|Epilogue)[^}]*\}",
            clean[m_bib_sec.end():doc_end],
            re.IGNORECASE,
        )
        b_end = (m_bib_sec.end() + next_sec.start()) if next_sec else doc_end
        for i in range(m_bib_sec.end(), b_end):
            ctx_map[i] = "bibliography"

    # Mark edition & blockquote environments
    for env_name, ctx_label in [
        ("hmstedition", "edition"),
        ("criticaledition", "edition"),
        ("hmstquote", "blockquote"),
        ("quote", "blockquote"),
        ("quotation", "blockquote"),
    ]:
        for m in re.finditer(rf"\\begin\{{{env_name}\}}.*?\\end\{{{env_name}\}}", clean, re.DOTALL):
            if m.start() >= doc_start and m.end() <= doc_end:
                for i in range(m.start(), m.end()):
                    ctx_map[i] = ctx_label

    # Mark heading arguments
    heading_re = re.compile(
        r"\\(?:title|chapter|section|subsection|subsubsection|thesischapter|thesischapterinline|thesissubsection|hmstsection|hmstsubsection)\*?(?:\[[^\]]*\])?\{"
    )
    for m in heading_re.finditer(clean, doc_start, doc_end):
        open_b = m.end() - 1
        close_b = _find_matching_brace(clean, open_b)
        if close_b != -1:
            for i in range(open_b + 1, close_b):
                ctx_map[i] = "heading"

    # Mark footnote / apparatus arguments (highest priority inside body/blockquote)
    fn_re = re.compile(r"\\(?:footnote|appnote|parnote|note[A-Z]|hmstnote)\*?(?:\[[^\]]*\])?\{")
    for m in fn_re.finditer(clean, doc_start, doc_end):
        open_b = m.end() - 1
        close_b = _find_matching_brace(clean, open_b)
        if close_b != -1:
            for i in range(open_b + 1, close_b):
                ctx_map[i] = "footnote"

    # Also mark 2nd arg of \critnote{lemma}{apparatus} and \parspan{text}{note} as footnote
    two_arg_re = re.compile(r"\\(?:critnote|critspan|parspan|hmstapp)\{")
    for m in two_arg_re.finditer(clean, doc_start, doc_end):
        b1 = _find_matching_brace(clean, m.end() - 1)
        if b1 != -1 and b1 + 1 < doc_end and clean[b1 + 1] == "{":
            b2 = _find_matching_brace(clean, b1 + 1)
            if b2 != -1:
                for i in range(b1 + 2, b2):
                    ctx_map[i] = "footnote"

    # Mask verbatim / url / includegraphics / label / ref / path macros
    masked = _mask_spans(
        clean,
        [
            r"\\begin\{verbatim\}.*?\\end\{verbatim\}",
            r"\\verb\*?([^\s]).*?\1",
            r"\\url\{[^}]*\}",
            r"\\href\{[^}]*\}",
            r"\\includegraphics(?:\[[^\]]*\])?\{[^}]*\}",
            r"\\thesisfigure(?:\[[^\]]*\])?\{[^}]*\}",
            r"\\fnfigure(?:\[[^\]]*\])?\{[^}]*\}",
            r"\\fnfigurepair(?:\[[^\]]*\])?\{[^}]*\}\{[^}]*\}",
            r"\\(?:label|ref|pageref|eqref|input|include|graphicspath|usepackage|documentclass)(?:\[[^\]]*\])?\{[^}]*\}",
            r"\\addcontentsline\{[^}]*\}\{[^}]*\}",
        ],
    )

    # Coalesce contiguous runs with identical context into Segment objects
    segments: List[Segment] = []
    i = doc_start
    while i < doc_end:
        c = ctx_map[i]
        if c == "skip":
            i += 1
            continue
        j = i + 1
        while j < doc_end and ctx_map[j] == c:
            j += 1
        segments.append(Segment(context=c, start=i, end=j, raw=masked[i:j]))
        i = j

    return segments, witnesses


def _strip_inline_commands_keep_offsets(text: str) -> str:
    """Helper to check whether an index lies inside \\textit{...} / \\emph{...} / \\iast{...} / \\tib{...}."""
    return text


def _italic_mask(text: str) -> List[bool]:
    """Return a boolean array marking characters inside \\textit{...}, \\emph{...}, \\iast{...}, \\hmstterm{...}."""
    mask = [False] * len(text)
    it_re = re.compile(r"\\(?:textit|emph|iast|hmstterm|hmsttitle|hmstequiv|hmstapprox|textsl)\{")
    for m in it_re.finditer(text):
        close_b = _find_matching_brace(text, m.end() - 1)
        if close_b != -1:
            for idx in range(m.end(), close_b):
                mask[idx] = True
    # Also mark \hmstequiv{eng}{skt}{tib} 2nd & 3rd args as italic
    eq_re = re.compile(r"\\(?:hmstequiv|hmstapprox)\{")
    for m in eq_re.finditer(text):
        b1 = _find_matching_brace(text, m.end() - 1)
        if b1 != -1 and b1 + 1 < len(text) and text[b1 + 1] == "{":
            b2 = _find_matching_brace(text, b1 + 1)
            if b2 != -1:
                for idx in range(b1 + 2, b2):
                    mask[idx] = True
                if b2 + 1 < len(text) and text[b2 + 1] == "{":
                    b3 = _find_matching_brace(text, b2 + 1)
                    if b3 != -1:
                        for idx in range(b2 + 2, b3):
                            mask[idx] = True
    # Mark explicit \textrm / \textup / \textnormal inside italics back to False
    rm_re = re.compile(r"\\(?:textrm|textup|textnormal|hmstroman)\{")
    for m in rm_re.finditer(text):
        close_b = _find_matching_brace(text, m.end() - 1)
        if close_b != -1:
            for idx in range(m.end(), close_b):
                mask[idx] = False
    return mask


def _paren_depth_mask(text: str) -> List[int]:
    depths = [0] * len(text)
    d = 0
    for idx, ch in enumerate(text):
        if ch in "(（":
            d += 1
        depths[idx] = d
        if ch in ")）":
            d = max(0, d - 1)
    return depths


# ---------------------------------------------------------------------------
# Main Linter Engine
# ---------------------------------------------------------------------------

def lint_text(
    text: str,
    *,
    filename: str = "<memory>",
    profile: str = "hmst-en",
) -> LintReport:
    """Run all deterministic HMST philological style rules on a LaTeX or Markdown document."""
    if profile not in ("hmst-en", "hmst-zh"):
        raise ValueError(f"Unsupported profile '{profile}'. Choose 'hmst-en' or 'hmst-zh'.")

    rules = load_hmst_rules()
    en_mode = profile == "hmst-en"
    offsets = _build_line_offsets(text)
    segments, declared_witnesses = _extract_segments(text)
    report = LintReport(file=filename, profile=profile)
    issues = report.issues

    def add(
        rule_id: str,
        section: str,
        severity: str,
        abs_pos: int,
        ctx: str,
        excerpt: str,
        message: str,
        suggestion: Optional[str] = None,
        fixable: bool = False,
        abs_end: Optional[int] = None,
        matched_text: Optional[str] = None,
        candidates: Optional[List[str]] = None,
        corpus_basis: str = "",
        lexicon_id: Optional[str] = None,
    ) -> None:
        line, col = _offset_to_line_col(offsets, abs_pos)
        m_txt = matched_text if matched_text is not None else excerpt
        span_end = abs_end if abs_end is not None else min(len(text), abs_pos + max(1, len(m_txt)))
        # Ensure matched_text matches actual document slice when valid
        actual_slice = text[abs_pos:span_end]
        if matched_text is None and actual_slice and actual_slice.strip():
            m_txt = actual_slice
        clean_excerpt = excerpt.replace("\n", " ").strip()
        if len(clean_excerpt) > 72:
            clean_excerpt = clean_excerpt[:69] + "..."
        cand_list = list(candidates) if candidates else ([suggestion] if suggestion else [])
        g_key = f"{rule_id}::{m_txt.strip() or clean_excerpt[:24]}"
        issues.append(
            LintIssue(
                rule_id=rule_id,
                section=section,
                severity=severity,
                line=line,
                column=col,
                context=ctx,
                excerpt=clean_excerpt,
                message=message,
                suggestion=suggestion,
                fixable=fixable,
                start=abs_pos,
                end=span_end,
                matched_text=m_txt,
                candidates=cand_list,
                group_key=g_key,
                corpus_basis=corpus_basis or f"HMST {section}",
                lexicon_id=lexicon_id,
            )
        )

    british_map: Dict[str, str] = rules["british_to_american"]
    british_re = re.compile(r"\b(" + "|".join(re.escape(w) for w in british_map) + r")\b", re.IGNORECASE)
    latin_it_re = re.compile(
        r"(?<![A-Za-z])(" + "|".join(re.escape(w) for w in rules["latin_must_italicize"]) + r")(?![A-Za-z])"
    )
    latin_rm_re = re.compile(
        r"(?<![A-Za-z])(" + "|".join(re.escape(w) for w in rules["latin_must_roman"]) + r")(?![A-Za-z])"
    )
    phonetic_tib_map: Dict[str, str] = rules["tibetan_phonetic_avoid"]
    phonetic_tib_re = re.compile(r"\b(" + "|".join(re.escape(w) for w in phonetic_tib_map) + r")\b")
    skt_diac_map: Dict[str, str] = rules["sanskrit_diacritic_fixes"]
    skt_diac_re = re.compile(r"\b(" + "|".join(re.escape(w) for w in skt_diac_map) + r")\b", re.IGNORECASE)
    ghost_map: Dict[str, str] = rules["ghost_words"]
    ghost_re = re.compile(r"\b(" + "|".join(re.escape(w) for w in ghost_map) + r")\b")
    ming_gzhi_map: Dict[str, str] = rules["tibetan_common_ming_gzhi_fixes"]
    ming_gzhi_re = re.compile(r"(?<![A-Za-z’])(" + "|".join(re.escape(w) for w in ming_gzhi_map) + r")(?![A-Za-z])")
    place_exonyms: Dict[str, str] = rules["place_exonyms"]
    exonym_re = re.compile(r"\b(" + "|".join(re.escape(w) for w in place_exonyms) + r")\s*:")
    acronym_re = re.compile(
        r"\b(" + "|".join(re.escape(w) for w in rules["source_acronyms_italic"]) + r")(?=\s*[\(,]\s*(?:\\textit\{)?s\.vv?\.)"
    )

    # Track short references cited vs defined in bibliography
    cited_short_refs: Dict[str, int] = {}
    bib_short_refs: Set[str] = set()
    footnote_count = 0
    apparatus_entries = 0

    for seg in segments:
        s = seg.raw
        base = seg.start
        ctx = seg.context
        it_mask = _italic_mask(s)
        p_depth = _paren_depth_mask(s)

        if ctx == "footnote":
            footnote_count += 1
            # HMST §5.3 — Overlong footnote (> 1800 chars ~ half a page)
            stripped_fn = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?", "", s).strip()
            if len(stripped_fn) > 1800:
                add(
                    "HMST-5.3", "§5.3", "warning", base, ctx, stripped_fn[:60],
                    f"Footnote is very long ({len(stripped_fn)} chars, exceeding half a page). Consider splitting or moving discussion to main text.",
                )
            # HMST §5.5 — Paragraph break inside footnote
            for m in re.finditer(r"(\\par\b|\n\s*\n)", s):
                # Allow \fnfigure helper breaks
                before = s[max(0, m.start() - 25):m.start()]
                after = s[m.end():min(len(s), m.end() + 25)]
                if "fnfigure" in before or "fnfigure" in after:
                    continue
                add(
                    "HMST-5.5", "§5.5", "error", base + m.start(), ctx,
                    s[max(0, m.start() - 20):min(len(s), m.end() + 20)],
                    "A footnote must be one continuous paragraph; do not insert paragraph breaks or blank lines inside a footnote.",
                    suggestion=" ",
                    abs_end=base + m.end(),
                    matched_text=m.group(0),
                )

        # HMST §4.11 — Never use ALL-CAPS titles/headings
        if ctx == "heading" and en_mode:
            plain_h = re.sub(r"\\[a-zA-Z]+\*?\{([^}]*)\}", r"\1", s).strip()
            alpha_words = [w for w in re.findall(r"[A-Za-z]{3,}", plain_h) if w not in ("HMST", "IAST", "BDRC", "ITLR", "PDF", "XML")]
            if len(alpha_words) >= 3 and all(w.isupper() for w in alpha_words):
                add(
                    "HMST-4.11", "§4.11", "error", base, ctx, plain_h,
                    "Never use ALL CAPITALS for titles, subtitles, or headings; use Title Case (New York Times maximal capitalization).",
                )

        # HMST §3.1 — American English spelling (en_mode, outside bibliography/blockquote)
        if en_mode and ctx in ("body", "footnote", "heading"):
            for m in british_re.finditer(s):
                word = m.group(1)
                us = british_map[word.lower()]
                if word[0].isupper():
                    us = us.capitalize()
                add(
                    "HMST-3.1", "§3.1", "warning", base + m.start(), ctx, word,
                    f"Use American English spelling '{us}' instead of British '{word}'.",
                    suggestion=us,
                    fixable=True,
                )

        # HMST §3.8 — Avoid e.g., i.e., etc. in flowing English text; require comma after e.g./i.e.
        if ctx in ("body", "footnote"):
            for m in re.finditer(r"(?<![A-Za-z])(e\.g\.|i\.e\.)(?!,)(?=\s+[A-Za-z\\“‘(])", s):
                add(
                    "HMST-3.8b", "§3.8", "error", base + m.start(), ctx,
                    s[m.start():min(len(s), m.end() + 18)],
                    f"Write '{m.group(1)},' with a following comma.",
                    suggestion=m.group(1) + ",",
                    fixable=True,
                    abs_end=base + m.end(),
                    matched_text=m.group(0),
                )
            if en_mode and ctx == "body":
                for m in re.finditer(r"(?<![A-Za-z])(e\.g\.|i\.e\.|etc\.)", s):
                    if p_depth[m.start()] == 0:
                        repl = "for example" if m.group(1) == "e.g." else ("that is" if m.group(1) == "i.e." else "and the like")
                        add(
                            "HMST-3.8a", "§3.8", "warning", base + m.start(), ctx,
                            s[max(0, m.start() - 10):min(len(s), m.end() + 15)],
                            f"Avoid '{m.group(1)}' in flowing English prose; spell it out as '{repl}'.",
                            suggestion=repl,
                            abs_end=base + m.end(),
                            matched_text=m.group(0),
                        )

        # HMST §3.11 — En-dash in numeric ranges, full second number, unspaced em-dash
        if ctx in ("body", "footnote", "bibliography"):
            # Hyphen instead of en-dash in page/folio ranges (e.g. pp. 170-178, fols. 98a4-99b4, 2009: 170-178)
            for m in re.finditer(r"((?:pp?\.|fols?\.|:\s*)\s*\d+[ab]?\d*)-(\d+[ab]?\d*)", s):
                add(
                    "HMST-3.11c", "§3.11", "error", base + m.start(), ctx, m.group(0),
                    "Use an en-dash (–) rather than a hyphen (-) in page, line, or folio ranges.",
                    suggestion=f"{m.group(1)}–{m.group(2)}",
                    fixable=True,
                )
            # Elided second number in page/year range (e.g. 170–78 -> 170–178), excluding folio line ranges like 78.6–15
            for m in re.finditer(r"(?<![.\d])(\d{3,4})–(\d{1,2})(?![.\dab])", s):
                first_n, second_n = m.group(1), m.group(2)
                if len(second_n) < len(first_n):
                    # Reconstruct full second number
                    prefix = first_n[: len(first_n) - len(second_n)]
                    full_second = prefix + second_n
                    if int(full_second) > int(first_n):
                        add(
                            "HMST-3.11a", "§3.11", "error", base + m.start(), ctx, m.group(0),
                            f"Give the second number in full in ranges: '{first_n}–{full_second}' instead of '{m.group(0)}'.",
                            suggestion=f"{first_n}–{full_second}",
                            fixable=True,
                        )
            # Spaced em-dash in English prose (ignore Chinese —— double em-dash)
            if en_mode:
                for m in re.finditer(r" — (?![—])", s):
                    add(
                        "HMST-3.11b", "§3.11", "error", base + m.start(), ctx,
                        s[max(0, m.start() - 12):min(len(s), m.end() + 12)],
                        "An em-dash (—) takes no space before or after it.",
                        suggestion="—",
                        fixable=True,
                        abs_end=base + m.end(),
                        matched_text=m.group(0),
                    )

        # HMST §3.12 & §14.47 — Latin italics vs roman
        if ctx in ("body", "footnote"):
            for m in latin_it_re.finditer(s):
                tok = m.group(1)
                if not it_mask[m.start()]:
                    # Ignore if inside \textsc{\textit{et al.}} or \hmstetal
                    before = s[max(0, m.start() - 20):m.start()]
                    if "\\textit{" in before or "\\emph{" in before or "\\hmstetal" in before:
                        continue
                    add(
                        "HMST-3.12a", "§3.12", "error", base + m.start(), ctx, tok,
                        f"Latin expression/abbreviation '{tok}' must be italicized.",
                        suggestion=f"\\textit{{{tok}}}",
                        fixable=True,
                    )
            for m in latin_rm_re.finditer(s):
                tok = m.group(1)
                if it_mask[m.start()]:
                    add(
                        "HMST-3.12b", "§3.12", "error", base + m.start(), ctx, tok,
                        f"'{tok}' is an exception to Latin italics and must remain in roman type.",
                        suggestion=f"\\textrm{{{tok}}}",
                    )

        # HMST §3.15 — Singular vs plural abbreviations (p./pp., fol./fols.)
        if ctx in ("body", "footnote", "bibliography"):
            # p. followed by multi-page range (no dot before dash: e.g. p. 170–178)
            for m in re.finditer(r"\bp\.\s*(\d+)[–-](\d+)\b", s):
                add(
                    "HMST-3.15", "§3.15", "error", base + m.start(), ctx, m.group(0),
                    f"Use plural 'pp.' for a multi-page range ('pp. {m.group(1)}–{m.group(2)}').",
                    suggestion=f"pp. {m.group(1)}–{m.group(2)}",
                )
            # pp. followed by single-page line range (e.g. pp. 378.3–5)
            for m in re.finditer(r"\bpp\.\s*(\d+\.\d+)[–-](\d+)(?!\.\d)\b", s):
                add(
                    "HMST-3.15", "§3.15", "error", base + m.start(), ctx, m.group(0),
                    f"A line range within a single page takes singular 'p.' ('p. {m.group(1)}–{m.group(2)}').",
                    suggestion=f"p. {m.group(1)}–{m.group(2)}",
                )
            # fol. followed by multi-folio range (e.g. fol. 98a4–99b4)
            for m in re.finditer(r"\bfol\.\s*(\d+)[ab]\d*[–-](\d+)[ab]\d*\b", s):
                if m.group(1) != m.group(2):
                    add(
                        "HMST-3.15", "§3.15", "error", base + m.start(), ctx, m.group(0),
                        "Use plural 'fols.' for a range spanning multiple folios.",
                        suggestion=m.group(0).replace("fol.", "fols.", 1),
                    )
            # fols. followed by single-folio range (e.g. fols. 263a6–b1)
            for m in re.finditer(r"\bfols\.\s*(\d+)a\d*[–-]b\d*\b", s):
                add(
                    "HMST-3.15", "§3.15", "error", base + m.start(), ctx, m.group(0),
                    "Use singular 'fol.' for a range within one folio.",
                    suggestion=m.group(0).replace("fols.", "fol.", 1),
                )

        # HMST §3.16 & §3.17 — Avoid f./ff. and passim
        if ctx in ("body", "footnote", "bibliography"):
            for m in re.finditer(r"\b\d+\s*ff?\.", s):
                add(
                    "HMST-3.16", "§3.16", "error", base + m.start(), ctx, m.group(0),
                    "Avoid 'f.' and 'ff.'; specify the exact page or folio range instead.",
                )
            for m in re.finditer(r"\bpassim\b", s):
                add(
                    "HMST-3.17", "§3.17", "warning", base + m.start(), ctx, m.group(0),
                    "Avoid 'passim'; specify the exact page or folio references.",
                )

        # HMST §6.1, §6.3, §6.4, §6.6 — Quotation marks & punctuation
        if ctx in ("body", "footnote"):
            # §6.3 — Italicized Sanskrit/Tibetan term also enclosed in quotation marks
            for m in re.finditer(r"[“\"]\\(?:textit|emph|iast)\{([^}]{2,60})\}[”\"]", s):
                add(
                    "HMST-6.3", "§6.3", "error", base + m.start(), ctx, m.group(0),
                    "Do not enclose an italicized Sanskrit or Tibetan term in quotation marks; italics already mark it.",
                    suggestion=f"\\textit{{{m.group(1)}}}",
                )
            if en_mode:
                # §6.1 — Straight double quotes in running prose
                for m in re.finditer(r'(?<!\\)"', s):
                    add(
                        "HMST-6.1", "§6.1", "warning", base + m.start(), ctx,
                        s[max(0, m.start() - 10):min(len(s), m.end() + 10)],
                        "Use curly quotation marks (“ ”) instead of straight ASCII quotes (\").",
                        candidates=["“", "”"],
                        abs_end=base + m.end(),
                        matched_text=m.group(0),
                    )
                # §6.4 — Period or comma outside closing double quote
                for m in re.finditer(r"([^“\n]{2,40})”([.,])", s):
                    add(
                        "HMST-6.4", "§6.4", "error", base + m.start(), ctx, m.group(0)[-25:],
                        f"In American punctuation (HMST §6.4), '{m.group(2)}' goes inside the closing quotation mark.",
                        suggestion=f"{m.group(1)}{m.group(2)}”",
                        fixable=True,
                    )
                # §6.6 — Two identical double quotes adjacent
                for m in re.finditer(r"(?:““|””)", s):
                    add(
                        "HMST-6.6", "§6.6", "error", base + m.start(), ctx,
                        s[max(0, m.start() - 15):min(len(s), m.end() + 10)],
                        "Avoid two double quotation marks standing next to each other; use single quotes inside double quotes.",
                        abs_end=base + m.end(),
                        matched_text=m.group(0),
                    )

        # HMST §7.3, §8.10, §12.7 — Avoid phonetic Tibetan spellings in prose
        if en_mode and ctx in ("body", "footnote"):
            for m in phonetic_tib_re.finditer(s):
                w = m.group(1)
                add(
                    "HMST-7.3", "§7.3/§8.10/§12.7", "warning", base + m.start(), ctx, w,
                    f"Prefer Wylie form over phonetic spelling '{w}': use {phonetic_tib_map[w]}.",
                )

        # HMST §7.5 — Tibetan shad formatting (pipe with space before; || with no space; never //)
        if ctx in ("body", "footnote", "edition"):
            # Double slash // inside italicized text or edition
            for m in re.finditer(r"(?<!:)//(?!/)(?=\s|$|[.,;)}\]])", s):
                if ctx == "edition" or it_mask[m.start()]:
                    add(
                        "HMST-7.5", "§7.5", "error", base + m.start(), ctx,
                        s[max(0, m.start() - 12):min(len(s), m.end() + 5)],
                        "Render Tibetan double shad as ' ||' (pipes), never '//'.",
                        suggestion=" ||",
                        abs_end=base + m.end(),
                        matched_text=m.group(0),
                    )
            # Spaced double pipe '| |'
            for m in re.finditer(r"\| \|", s):
                if ctx == "edition" or it_mask[m.start()]:
                    add(
                        "HMST-7.5", "§7.5", "error", base + m.start(), ctx,
                        s[max(0, m.start() - 10):min(len(s), m.end() + 5)],
                        "A Tibetan double shad has no space between the pipes: write ' ||', not '| |'.",
                        suggestion="||",
                        fixable=True,
                        abs_end=base + m.end(),
                        matched_text=m.group(0),
                    )
            # Missing space before shad pipe after Tibetan syllable
            for m in re.finditer(r"([a-z’]{2,})(\|\|?)(?=[\s.,;)}\]]|$)", s):
                if ctx == "edition" or it_mask[m.start()]:
                    add(
                        "HMST-7.5", "§7.5", "warning", base + m.start(), ctx, m.group(0),
                        f"Keep one space before the Tibetan shad: '{m.group(1)} {m.group(2)}'.",
                        suggestion=f"{m.group(1)} {m.group(2)}",
                        fixable=True,
                    )

        # HMST §7.8 — Tibetan ’a MUST be curly apostrophe ’ (U+2019), NEVER ‘ (U+2018) or straight '
        if ctx in ("body", "footnote", "edition", "heading", "bibliography"):
            # Opening single quote ‘ before typical Tibetan ’a-prescript clusters (g, d, b, j, k, p, t, c, r, l, s, m, n, y, z)
            for m in re.finditer(r"(?<![A-Za-z])‘(grel|gyur|brel|byung|dod|du|dzin|gro|jug|khor|khrug|od|phags|phreng|phrul|tsho|das|dre|ga|go|chi|jam|jigs|brom|ba|dar|phags)[a-z]*\b", s, re.IGNORECASE):
                fixed = "’" + m.group(0)[1:]
                add(
                    "HMST-7.8", "§7.8", "error", base + m.start(), ctx, m.group(0),
                    f"Tibetan ’a must be transliterated with curly apostrophe ’ (U+2019), never ‘ (U+2018): write '{fixed}'.",
                    suggestion=fixed,
                    fixable=True,
                )
            # Postscript ‘ after Tibetan vowel (e.g. dga‘, bka‘, bzhi‘i, mtha‘)
            for m in re.finditer(r"\b([a-zA-Z]{2,}[aeiou])‘(i|o|am|ang)?(?![A-Za-z])", s):
                fixed = m.group(1) + "’" + (m.group(2) or "")
                add(
                    "HMST-7.8", "§7.8", "error", base + m.start(), ctx, m.group(0),
                    f"Tibetan postscript ’a must use curly apostrophe ’ (U+2019), never ‘ (U+2018): write '{fixed}'.",
                    suggestion=fixed,
                    fixable=True,
                )
            # Straight ASCII apostrophe in unmistakable Tibetan Wylie words
            for m in re.finditer(r"(?<![A-Za-z])'(grel|gyur|brel|byung|dod|du|dzin|gro|jug|khor|od|phreng|phrul|tsho|das|dre|jam|jigs|brom|bum)[a-z]*\b", s, re.IGNORECASE):
                fixed = "’" + m.group(0)[1:]
                add(
                    "HMST-7.8", "§7.8", "error", base + m.start(), ctx, m.group(0),
                    f"Use curly apostrophe ’ (U+2019) for Tibetan ’a instead of straight ASCII ': write '{fixed}'.",
                    suggestion=fixed,
                    fixable=True,
                )
            for m in re.finditer(r"\b(bka|dga|mtha|bzhi|pa|ba|ma|lha|rtsa|gzhi|rdo|snga|skya|rgya|bstan|rgyud|gsung|mdo)'(i|o|am|ang)?(?![A-Za-z])", s, re.IGNORECASE):
                # Avoid false positives on English contractions like "ma'am"
                if m.group(0).lower() == "ma'am":
                    continue
                fixed = m.group(1) + "’" + (m.group(2) or "")
                add(
                    "HMST-7.8", "§7.8", "error", base + m.start(), ctx, m.group(0),
                    f"Use curly apostrophe ’ (U+2019) for Tibetan ’a instead of straight ASCII ': write '{fixed}'.",
                    suggestion=fixed,
                    fixable=True,
                )
            # Misplaced Tibetan prescript ’ attached to preceding consonant or followed by stray space (e.g. gsung’ bum, ’ byung)
            for m in re.finditer(r"\b([a-zA-Z]*[bcdfghjklmnpqrstvwxyz])’\s+(bum|byung|grus|gyur|grel|brel|dod|du|dzin|gro|jug|khor|od|phags|phreng|phrul|tsho|das|dre|jam|jigs|brom|ba|dar)\b", s, re.IGNORECASE):
                fixed = f"{m.group(1)} ’{m.group(2)}"
                add(
                    "HMST-7.8", "§7.8", "error", base + m.start(), ctx, m.group(0),
                    f"Tibetan prescript ’a belongs directly before the following syllable without a space: write '{fixed}'.",
                    suggestion=fixed,
                    fixable=True,
                    abs_end=base + m.end(),
                    matched_text=m.group(0),
                )
            for m in re.finditer(r"(?<=\s)[‘’]\s+(bum|byung|grus|gyur|grel|brel|dod|du|dzin|gro|jug|khor|od|phags|phreng|phrul|tsho|das|dre|jam|jigs|brom)\b", s, re.IGNORECASE):
                fixed = f"’{m.group(1)}"
                add(
                    "HMST-7.8", "§7.8", "error", base + m.start(), ctx, m.group(0),
                    f"Remove space after Tibetan prescript ’a: write '{fixed}'.",
                    suggestion=fixed,
                    fixable=True,
                    abs_end=base + m.end(),
                    matched_text=m.group(0),
                )

        # HMST §8.1, §8.2, §8.8, §8.11, §8.14 — Tibetan proper names & ming gzhi root-letter capitalization
        if ctx in ("body", "footnote", "heading"):
            for m in ming_gzhi_re.finditer(s):
                bad = m.group(1)
                good = ming_gzhi_map[bad]
                add(
                    "HMST-8.1", "§8.1", "error", base + m.start(), ctx, bad,
                    f"Capitalize the Tibetan core/root letter (ming gzhi): write '{good}', not '{bad}'.",
                    suggestion=good,
                    fixable=True,
                )
            # Algorithmic check on hyphenated Tibetan proper names starting with two letters where first is capitalized prescript/superscript
            for m in re.finditer(r"\b([GDBMRSL])([a-z]{2,})-[a-z’]+(?:-[a-z’]+)*\b", s):
                first_syl = m.group(1) + m.group(2)
                if first_syl in ming_gzhi_map:
                    continue  # Already reported above
                # Only trigger on words that look clearly Tibetan (2+ hyphenated Tibetan syllables)
                parts = m.group(0).split("-")
                if len(parts) >= 2 and all(re.fullmatch(r"[A-Za-z’āīū]+", p) for p in parts):
                    # Verify second syllable looks Tibetan (contains typical Tibetan clusters/codas)
                    if any(
                        p.lower() in {"pa", "ba", "ma", "po", "mo", "chen", "rje", "dpal", "bzang", "rgya", "mtsho", "od", "zer", "chos", "kyi", "gyi", "sde", "rgyal", "sras", "gsal", "rin", "grub", "phrin", "las", "dbang", "phyug", "blo", "gros", "ldan", "brtsegs", "skya", "dge", "sa", "thang", "brag", "skyes", "yul", "spungs", "phu", "sgar", "gling", "bstan", "’dzin", "’od", "’byung", "gnas"}
                        for p in parts[1:]
                    ):
                        expected = compute_tibetan_ming_gzhi_capitalized(first_syl)
                        if expected and expected != first_syl and expected[0].islower():
                            good_full = expected + "-" + "-".join(parts[1:])
                            add(
                                "HMST-8.1", "§8.1", "error", base + m.start(), ctx, m.group(0),
                                f"Capitalize the Tibetan root letter (ming gzhi) in '{m.group(0)}': expected '{good_full}'.",
                                suggestion=good_full,
                            )

            # §8.2 — Two-part personal names & attached titles
            for bad, good in [
                ("Sa-skya Paṇḍita", "Sa-skya-paṇḍita"),
                ("Si-tu Paṇ-chen", "Si-tu-paṇ-chen"),
                ("Śākya-mchog-ldan", "Shākya-mchog-ldan"),
            ]:
                for m in re.finditer(re.escape(bad), s):
                    sec = "§8.8" if bad.startswith("Ś") else "§8.2"
                    rid = "HMST-8.8" if bad.startswith("Ś") else "HMST-8.2"
                    add(
                        rid, sec, "error", base + m.start(), ctx, bad,
                        f"Write '{good}' instead of '{bad}'.",
                        suggestion=good,
                        fixable=True,
                    )

            # §8.11 & §8.14 — Schools, scripts, canon sections must be hyphenated & roman
            for bad, good, sec in [
                ("dBu-ma thal-’gyur-ba", "dBu-ma-thal-’gyur-ba", "§8.11"),
                ("dBu ma rang rgyud pa", "dBu-ma-rang-rgyud-pa", "§8.11"),
                ("dBu ma thal ’gyur ba", "dBu-ma-thal-’gyur-ba", "§8.11"),
                ("dbu can", "dBu-can", "§8.14"),
                ("dbu med", "dBu-med", "§8.14"),
                ("dkon brtsegs", "dKon-brtsegs", "§8.14"),
            ]:
                for m in re.finditer(r"(?<![A-Za-z-])" + re.escape(bad) + r"(?![A-Za-z-])", s):
                    add(
                        "HMST-8.11" if sec == "§8.11" else "HMST-8.14", sec, "warning",
                        base + m.start(), ctx, bad,
                        f"School/script/canon section names are capitalized, hyphenated, and roman: write '{good}'.",
                        suggestion=good,
                    )

        # HMST §9 — Sanskrit IAST, plurals, vehicles, compounds, ghost-words
        if ctx in ("body", "footnote"):
            for m in skt_diac_re.finditer(s):
                w = m.group(1)
                good = skt_diac_map[w.lower()]
                if w == good:
                    continue
                # Don't warn on 'bodhisattva' if already matched correctly
                if w.lower() == good.lower():
                    continue
                add(
                    "HMST-9.2", "§9.2/§9.11/§14.4", "error", base + m.start(), ctx, w,
                    f"Use proper IAST Sanskrit form '{good}' instead of '{w}'.",
                    suggestion=good,
                )

            # §14.4 — Dot-above ṁ instead of dot-below ṃ
            for m in re.finditer(r"[A-Za-zāīūṛṝḷēōśṣṇṭḍṅñ]*ṁ[A-Za-zāīūṛṝḷēōśṣṇṭḍṅñ]*", s):
                good = m.group(0).replace("ṁ", "ṃ")
                add(
                    "HMST-14.4", "§14.4", "error", base + m.start(), ctx, m.group(0),
                    f"Standardize anusvāra to dot-below ṃ: write '{good}' instead of '{m.group(0)}'.",
                    suggestion=good,
                    fixable=True,
                )

            # §9.3 — English plural -s inside italicized Sanskrit noun
            if en_mode:
                for m in re.finditer(r"\\(?:textit|emph|iast)\{(pāda|guṇa|buddha|mantra|sūtra|tantra|kleśa|skandha|dharma|sādhana|maṇḍala|mudrā|kārikā)s\}", s):
                    stem = m.group(1)
                    add(
                        "HMST-9.3", "§9.3", "error", base + m.start(), ctx, m.group(0),
                        f"The English plural 's' on a Sanskrit noun stays roman: write '\\textit{{{stem}}}s'.",
                        suggestion=f"\\textit{{{stem}}}s",
                        fixable=True,
                    )
                # §9.8 — Lowercase vehicle names (-yāna)
                for m in re.finditer(r"\b(śrāvakayāna|pāramitāyāna|mantrayāna|mahāyāna|hīnayāna|vajrayāna)\b", s):
                    w = m.group(1)
                    cap = w[0].upper() + w[1:]
                    add(
                        "HMST-9.8", "§9.8", "error", base + m.start(), ctx, w,
                        f"Names of vehicles (-yāna) take an initial capital: write '{cap}'.",
                        suggestion=cap,
                    )
                # §9.9 — Lowercase 'tantric' or italicized 'saṃsāric'/'nirvāṇic'
                for m in re.finditer(r"\btantric\b", s):
                    add(
                        "HMST-9.9", "§9.9", "warning", base + m.start(), ctx, "tantric",
                        "HMST §9.9 capitalizes 'Tantric' (roman).",
                        suggestion="Tantric",
                    )
                for m in re.finditer(r"\b(saṃsāric|nirvāṇic)\b", s):
                    if it_mask[m.start()]:
                        add(
                            "HMST-9.9", "§9.9", "error", base + m.start(), ctx, m.group(1),
                            f"Anglicized Sanskrit adjective '{m.group(1)}' remains roman and lowercase.",
                        )

            # §9.12 & §12.13 — Split or hyphenated Sanskrit canonical compound titles
            for bad, good in [
                ("Majjhima Nikāya", "Majjhimanikāya"),
                ("Dīrgha Āgama", "Dīrghāgama"),
                ("Laṅkāvatāra Sūtra", "Laṅkāvatārasūtra"),
                ("Guhyasamāja Tantra", "Guhyasamājatantra"),
                ("Hevajra Tantra", "Hevajratantra"),
            ]:
                for m in re.finditer(re.escape(bad), s):
                    add(
                        "HMST-12.13", "§12.13", "warning", base + m.start(), ctx, bad,
                        f"Sanskrit/Pāli compound titles are set solid as one word: write '{good}' (unless quoting a modern publication title).",
                        suggestion=good,
                    )

            # §12.9 — Never include bzhugs so in Tibetan titles
            for m in re.finditer(r"\bbzhugs\s+so\b", s):
                if it_mask[m.start()]:
                    add(
                        "HMST-12.9", "§12.9", "warning", base + m.start(), ctx, m.group(0),
                        "Never include 'bzhugs so' in Tibetan titles (unless quoting an explicit colophon/cover title verbatim).",
                    )

            # §18.1–18.2 & §9.15 — Ghost-word blacklist
            for m in ghost_re.finditer(s):
                w = m.group(1)
                sev = "error" if w.lower().startswith("sūtray") or w.lower().startswith("sutray") else "info"
                add(
                    "HMST-18.1", "§18.1–18.2" if sev == "error" else "§9.15", sev,
                    base + m.start(), ctx, w, ghost_map[w],
                )

            # §10.2 — Wrong Sanskrit–Tibetan equivalent format: (rig gnas; Skt. vidyāsthāna)
            if en_mode:
                for m in re.finditer(r"\([^()]{1,60}(?:;\s*|\b)(?:Skt\.|Tib\.)\s+[^()]{1,60}\)", s):
                    # Allow explicit bilingual citation contexts starting with "Tib." in footnotes
                    if ctx == "footnote" and re.search(r"\bTib\.\s+[PDSV]\d+", m.group(0)):
                        continue
                    add(
                        "HMST-10.2", "§10.2/§12.5", "warning", base + m.start(), ctx, m.group(0),
                        "For Sanskrit–Tibetan equivalents, use 'English (Sanskrit: Tibetan)' without 'Skt.' or 'Tib.' labels; for Indic titles, give the Sanskrit title alone.",
                    )

            # §11.5 — Slash spacing for multisyllabic Tibetan alternatives (e.g. 'pa’i rgyud/bla med')
            for m in re.finditer(r"([a-z’]{2,}\s+[a-z’]{2,})/([a-z’]{2,}\s+[a-z’]{2,})", s):
                if it_mask[m.start()]:
                    add(
                        "HMST-11.5", "§11.5", "error", base + m.start(), ctx, m.group(0),
                        "Leave a space before and after the slash between multisyllabic Tibetan alternatives.",
                        suggestion=f"{m.group(1)} / {m.group(2)}",
                        fixable=True,
                    )

        # HMST §13, §14, §15 — Citations, Apparatus & Resources
        if ctx in ("body", "footnote", "edition"):
            # §13.7 — Short reference with comma + p. (e.g. ALMOGI 2009, p. 170)
            for m in re.finditer(r"((?:\\textsc\{[A-Za-zÀ-ž&.\- ]+\}|[A-ZÀ-Ž]{3,}(?:\s+&\s+[A-ZÀ-Ž]{3,})?)\s+\d{4}(?:[–-]\d{4})?[a-z]?),\s*pp?\.\s*(\d+)", s):
                add(
                    "HMST-13.7", "§13.7", "error", base + m.start(), ctx, m.group(0),
                    f"After a short reference (SURNAME year), use a colon without 'p.'/'pp.': '{m.group(1)}: {m.group(2)}'.",
                    suggestion=f"{m.group(1)}: {m.group(2)}",
                    fixable=True,
                )

            # §13.10 — Bare s.v. without headword or with etc.
            for m in re.finditer(r"(?:\\textit\{)?s\.vv?\.(?:\})?\s*\)", s):
                add(
                    "HMST-13.10", "§13.10", "error", base + m.start(), ctx, m.group(0),
                    "Never write 's.v.' or 's.vv.' without naming the italicized headword(s).",
                )
            for m in re.finditer(r"(?:\\textit\{)?s\.vv?\.(?:\})?\s+[^()]{1,40},\s*etc\.", s):
                add(
                    "HMST-13.10", "§13.10", "error", base + m.start(), ctx, m.group(0),
                    "List the specific headwords after 's.v.'/'s.vv.' rather than appending 'etc.'.",
                )

            # §13.12 — Citing BDRC/rKTS image number as a source
            for m in re.finditer(r"\b(?:BDRC|TBRC)\s*,?\s*W[A-Z0-9]+\s*,\s*image\s+\d+", s, re.IGNORECASE):
                add(
                    "HMST-13.12", "§13.12", "error", base + m.start(), ctx, m.group(0),
                    "Cite the primary source itself (edition/witness with page or folio), never a resource ID or online viewer image number.",
                )

            # §13.13 — Canonical catalog number inside folio citation (e.g. D4020, fol. 15b4–5)
            for m in re.finditer(r"\b([DPSVNCFJGHU])(\d{1,4}),\s*fols?\.\s*\d+[ab]", s):
                add(
                    "HMST-13.13", "§13.13", "error", base + m.start(), ctx, m.group(0),
                    f"Drop the catalog number in folio citations (give it once in the bibliography): write '{m.group(1)}, fol. ...' instead of '{m.group(1)}{m.group(2)}, fol. ...'.",
                    suggestion=m.group(0).replace(m.group(1) + m.group(2), m.group(1), 1),
                )

            # §14.1 — Never call an edition/translation "definitive"
            for m in re.finditer(r"\bdefinitive\s+(?:critical\s+)?(?:edition|translation)\b", s, re.IGNORECASE):
                add(
                    "HMST-14.1", "§1.8/§14.1", "warning", base + m.start(), ctx, m.group(0),
                    "All editions and translations are hypothetical; avoid calling an edition or translation 'definitive'.",
                )

            # §14.5 & Part Two NB — Deprecated Bᴷ / Bᵀ sigla
            for m in re.finditer(r"(?:B[ᴷᵀ]|B\^\{?[KT]\}?|B\\textsuperscript\{[KT]\})", s):
                repl = "PS" if ("K" in m.group(0) or "ᴷ" in m.group(0)) else "DP"
                add(
                    "HMST-14.5", "§14.5/Part Two NB", "warning", base + m.start(), ctx, m.group(0),
                    f"HMST (Nov. 2026) recommends '{repl}' instead of '{m.group(0)}', and cautions against using dPe bsdur ma as a critical-edition witness (§14.7).",
                    suggestion=repl,
                )

            # §14.16 & §14.18 — Two-letter siglum capitalization & period before NGB catalog number
            for m in re.finditer(r"\b(TB|DG|DK|GM|GT|GX|KH|NA|NU|PG|SG|TK|TN|DJ|DZ|DP|TS|PA)\.?\d+\b", s):
                fixed_sig = m.group(1)[0] + m.group(1)[1].lower()
                add(
                    "HMST-14.16", "§14.16", "error", base + m.start(), ctx, m.group(0),
                    f"Never use more than one capital letter in a siglum: use '{fixed_sig}' instead of '{m.group(1)}'.",
                )
            for m in re.finditer(r"\b(Tb|Dg|Dk|Gm|Gt|Gx|Kh|Na|Nu|Pg|Sg|Tk|Tn)(\s*)(\d+)\b", s):
                add(
                    "HMST-14.18", "§14.18", "error", base + m.start(), ctx, m.group(0),
                    f"Place a period between a two-letter rNying ma rgyud ’bum siglum and its catalog number: write '{m.group(1)}.{m.group(3)}'.",
                    suggestion=f"{m.group(1)}.{m.group(3)}",
                    fixable=True,
                )

            # §14.21 — Sharp angle brackets <Dj89b> instead of raised ‹Dj89b›
            for m in re.finditer(r"<([A-Z][a-z]?\d+[ab]?\d*)>", s):
                add(
                    "HMST-14.21", "§14.21", "error", base + m.start(), ctx, m.group(0),
                    f"Use raised single angle brackets ‹{m.group(1)}› (e.g. \\foliomark{{{m.group(1)}}}) rather than sharp '< >'.",
                    suggestion=f"\\foliomark{{{m.group(1)}}}",
                    fixable=True,
                )

            # §14.32 — Spaced/dotted a.c. / p.c. / a.r. / p.r. after witness siglum
            for m in re.finditer(r"\b([A-Z][a-z]?)\s+(a\.c\.|p\.c\.|a\.r\.|p\.r\.)", s):
                code = m.group(2).replace(".", "")
                add(
                    "HMST-14.32", "§14.32", "error", base + m.start(), ctx, m.group(0),
                    f"Write '{code}' italicized and superscripted directly after the siglum without a space: '{m.group(1)}\\textsuperscript{{\\textit{{{code}}}}}'.",
                    suggestion=f"{m.group(1)}\\textsuperscript{{\\textit{{{code}}}}}",
                    fixable=True,
                )

            # §15.2 — ET AL. must be italicized in short references
            for m in re.finditer(r"(\b[A-ZÀ-Ž]{2,}\s+)(ET AL\.)(\s+\d{4})", s):
                if not it_mask[m.start(2)]:
                    add(
                        "HMST-15.2", "§15.2", "error", base + m.start(2), ctx, m.group(0),
                        "In a short reference, 'et al.' must be set in both small caps and italics (\\textsc{\\textit{et al.}}).",
                        suggestion=f"{m.group(1)}\\textsc{{\\textit{{et al.}}}}{m.group(3)}",
                    )

            # §15.3 — Treating short reference as a person
            if en_mode:
                for m in re.finditer(r"(?:\\textsc\{[A-Za-zÀ-ž\- ]+\}|[A-ZÀ-Ž]{3,})\s+\d{4}[a-z]?\s+(?:believes|argues|claims|thinks|says|writes|holds|maintains|proposes)\b", s):
                    add(
                        "HMST-15.3", "§15.3", "warning", base + m.start(), ctx, m.group(0),
                        "A short reference (SURNAME year) denotes a work, not a person. Rephrase as 'Author has argued (SURNAME year: ...) that ...' or 'as shown in SURNAME year'.",
                    )

            # §15.8 — Uppercase year disambiguation suffix (1969A -> 1969a)
            for m in re.finditer(r"((?:\\textsc\{[A-Za-zÀ-ž\- ]+\}|[A-ZÀ-Ž]{3,})\s+\d{4})([A-F])\b", s):
                add(
                    "HMST-15.8", "§15.8", "error", base + m.start(), ctx, m.group(0),
                    f"Year disambiguation letters must be lowercase and not small caps: '{m.group(1)}{m.group(2).lower()}'.",
                    suggestion=f"{m.group(1)}{m.group(2).lower()}",
                    fixable=True,
                )

            # §17.7 — Unitalicized source acronyms (MW, PW, BHSD, SWTF, ITLR, EOD, HWP)
            for m in acronym_re.finditer(s):
                if not it_mask[m.start()]:
                    add(
                        "HMST-17.7", "§17.7", "error", base + m.start(), ctx, m.group(1),
                        f"Acronym of a source/reference work '{m.group(1)}' is treated as a title and must be italicized (\\textit{{{m.group(1)}}}).",
                        suggestion=f"\\textit{{{m.group(1)}}}",
                        fixable=True,
                    )

            # §20.3 — Citing AI as an authority
            for m in re.finditer(r"\b(?:As|According to)\s+(?:ChatGPT|Claude|Gemini|GPT-\d|LLM|an AI)\s+(?:confirms|states|says|explains|shows|translates)\b", s, re.IGNORECASE):
                add(
                    "HMST-20.3", "§20.3", "error", base + m.start(), ctx, m.group(0),
                    "AI is never cited as an authority or source; verify against primary/secondary sources and cite those directly.",
                )

            # §14.30 — Positive apparatus completeness check (when witnesses are declared)
            if declared_witnesses and ctx == "footnote":
                for m in re.finditer(r"([^\]\n]{1,40})\]\s*([^.;\n]+)", s):
                    apparatus_entries += 1
                    readings = m.group(2)
                    present = set(re.findall(r"\b(" + "|".join(re.escape(w) for w in declared_witnesses) + r")\b", readings))
                    # Also handle concatenated single-letter sigla like PND or DC
                    single_w = {w for w in declared_witnesses if len(w) == 1}
                    if single_w:
                        for grp in re.findall(r"\b[" + "".join(sorted(single_w)) + r"]{2,}\b", readings):
                            present.update(list(grp))
                    missing_w = sorted(declared_witnesses - present)
                    if missing_w and present:
                        add(
                            "HMST-14.30", "§14.30", "warning", base + m.start(), ctx, m.group(0),
                            f"Positive apparatus entry omits declared witness(es): {', '.join(missing_w)} (report all witnesses or mark missing witness with 'ø').",
                        )

            # Collect cited short references for bibliography cross-check
            for m in re.finditer(r"\\hmstcite(?:\[[^\]]*\])?\{", s):
                b1 = _find_matching_brace(s, m.end() - 1)
                if b1 != -1 and b1 + 1 < len(s) and s[b1 + 1] == "{":
                    b2 = _find_matching_brace(s, b1 + 1)
                    if b2 != -1:
                        auth = re.sub(r"\\[a-zA-Z]+\{([^}]*)\}", r"\1", s[m.end():b1]).replace(r"\&", "&").strip()
                        yr = s[b1 + 2:b2].strip()
                        key = re.sub(r"\s+", " ", f"{auth} {yr}").upper()
                        cited_short_refs.setdefault(key, base + m.start())
            for m in re.finditer(r"\\textsc\{([A-Za-zÀ-ž&.\\\- ]+)\}\s+(\d{4}(?:[–-]\d{4})?[a-z]?)", s):
                key = re.sub(r"\s+", " ", f"{m.group(1).replace(chr(92) + '&', '&').strip()} {m.group(2).strip()}").upper()
                cited_short_refs.setdefault(key, base + m.start())

        # HMST §16 — Bibliography-specific checks
        if ctx == "bibliography":
            # §16.30 — BDRC bracket & colon format
            for m in re.finditer(r"\(BDRC:\s*(M?W[A-Z0-9]+)\)", s):
                add(
                    "HMST-16.30", "§16.30", "error", base + m.start(), ctx, m.group(0),
                    f"BDRC references stand in square brackets: '[BDRC: {m.group(1)}]'.",
                    suggestion=f"[BDRC: {m.group(1)}]",
                    fixable=True,
                )
            for m in re.finditer(r"\[BDRC\s+(M?W[A-Z0-9]+)\]", s):
                add(
                    "HMST-16.30", "§16.30", "error", base + m.start(), ctx, m.group(0),
                    f"BDRC references require a colon: '[BDRC: {m.group(1)}]'.",
                    suggestion=f"[BDRC: {m.group(1)}]",
                    fixable=True,
                )
            # §16.6 — Exonyms & country added to place of publication
            if en_mode:
                for m in exonym_re.finditer(s):
                    city = m.group(1)
                    add(
                        "HMST-16.6", "§16.6", "error", base + m.start(), ctx, m.group(0),
                        f"Use English exonym '{place_exonyms[city]}:' instead of '{city}:'.",
                        suggestion=f"{place_exonyms[city]}:",
                        fixable=True,
                    )
                for m in re.finditer(r"\b(?:Delhi|New Delhi),\s*India\s*:", s):
                    add(
                        "HMST-16.6", "§16.6", "error", base + m.start(), ctx, m.group(0),
                        "Never add the country to the place of publication (write 'Delhi:' or 'New Delhi:').",
                    )
            # §16.5 & §16.12 — Roman numerals for journal/series volumes
            for m in re.finditer(r"\b([XVI]{2,6})/(\d+)\b", s):
                add(
                    "HMST-16.12", "§16.12", "warning", base + m.start(), ctx, m.group(0),
                    "Give journal volume and issue numbers in Arabic numerals as 'vol (issue)', not Roman numerals with slash.",
                )
            # §16.14 — Missing 'pp.' before page range at end of journal entry
            for m in re.finditer(r",\s*\d{4},\s*(\d+[–-]\d+)\.", s):
                add(
                    "HMST-16.14", "§16.14", "error", base + m.start(), ctx, m.group(0),
                    f"In the bibliography, page ranges must be preceded by 'pp.': ', pp. {m.group(1)}.'",
                )

            # Collect bibliography short references (brace-aware for nested \textsc{...})
            for m in re.finditer(r"\\hmstbibentry\{", s):
                b1 = _find_matching_brace(s, m.end() - 1)
                if b1 != -1:
                    raw_key = s[m.end():b1]
                    norm_key = re.sub(r"\\[a-zA-Z]+\{([^}]*)\}", r"\1", raw_key).replace(r"\&", "&")
                    bib_short_refs.add(re.sub(r"\s+", " ", norm_key).strip().upper())
            for m in re.finditer(r"\\textsc\{([A-Za-zÀ-ž&.\\\- ]+)\}\s+(\d{4}(?:[–-]\d{4})?[a-z]?)", s):
                norm_key = f"{m.group(1).replace(chr(92) + '&', '&').strip()} {m.group(2).strip()}"
                bib_short_refs.add(re.sub(r"\s+", " ", norm_key).upper())

    # Cross-check cited short references vs bibliography (HMST §15.6) when a bibliography is present
    if bib_short_refs and cited_short_refs:
        for ref_key, pos in sorted(cited_short_refs.items(), key=lambda kv: kv[1]):
            if ref_key not in bib_short_refs:
                add(
                    "HMST-15.6", "§15.6", "warning", pos, "body", ref_key,
                    f"Cited short reference '{ref_key}' was not found in the bibliography.",
                )

    # Dynamic Lexicon & Corpus Variant Check (from hmst_lexicon.json + user_hmst_lexicon.json)
    lexicon = load_hmst_lexicon()
    existing_spans = {(i.start, i.end) for i in issues}
    for entry in lexicon.get("entries", []):
        if profile not in entry.get("profiles", ["hmst-en", "hmst-zh"]):
            continue
        variants = [v for v in entry.get("variants", []) if v and len(v) >= 2]
        if not variants:
            continue
        canonical = entry.get("canonical", "")
        sev = entry.get("severity", "warning")
        if sev == "review":
            sev = "info"
        sec = entry.get("hmst_section", "HMST")
        basis = entry.get("apparatus_note", f"HMST {sec}")
        note = entry.get("norm_note", "")
        var_re = re.compile(r"(?<![A-Za-z’\-])(" + "|".join(re.escape(v) for v in variants) + r")(?![A-Za-z\-])")
        for seg in segments:
            if seg.context not in ("body", "footnote", "heading"):
                continue
            for m in var_re.finditer(seg.raw):
                abs_s = seg.start + m.start()
                abs_e = seg.start + m.end()
                if (abs_s, abs_e) in existing_spans:
                    continue
                if any(abs_s < es and abs_e > s0 for s0, es in existing_spans):
                    continue
                existing_spans.add((abs_s, abs_e))
                add(
                    "HMST-LEX", sec, sev, abs_s, seg.context, m.group(1),
                    f"Standardize '{m.group(1)}' to '{canonical}'. {note}",
                    suggestion=canonical,
                    fixable=(sev == "error"),
                    abs_end=abs_e,
                    matched_text=m.group(1),
                    candidates=[canonical],
                    corpus_basis=basis,
                    lexicon_id=entry.get("id"),
                )

    # Legacy Nebesky-Wojkowitz / Indological diacritic Tibetan transliteration check (HMST §7.1)
    for seg in segments:
        if seg.context not in ("body", "footnote", "edition"):
            continue
        for m in re.finditer(r"\b(?:rÑiṅ|Rñiṅ|sñiṅ|gśegs|bśad|sṅags|mñam|ñams|bsTan-ḥgyur|Bkaḥ-ḥgyur|bzaṅ)\b", seg.raw):
            abs_s = seg.start + m.start()
            abs_e = seg.start + m.end()
            if any(abs_s < es and abs_e > s0 for s0, es in existing_spans):
                continue
            w = m.group(0)
            wylie = w.replace("ñ", "ny").replace("Ñ", "Ny").replace("ṅ", "ng").replace("ś", "sh").replace("ḥ", "’")
            add(
                "HMST-7.1", "§7.1", "error", abs_s, seg.context, w,
                f"Use strict Wylie transliteration ('{wylie}') rather than legacy diacritic Tibetan ('{w}').",
                suggestion=wylie,
                fixable=True,
                abs_end=abs_e,
                matched_text=w,
                candidates=[wylie],
                corpus_basis="HMST §7.1 (strict Wylie, not legacy Indological diacritics)",
            )

    issues.sort(key=lambda i: (i.line, i.column, i.rule_id))
    report.stats = {
        "segments": len(segments),
        "footnotes_checked": footnote_count,
        "apparatus_entries_checked": apparatus_entries,
        "cited_short_refs": len(cited_short_refs),
        "bib_short_refs": len(bib_short_refs),
    }
    return report


def autofix_text(text: str, *, profile: str = "hmst-en") -> Tuple[str, int]:
    """
    Apply strictly safe, deterministic HMST autofixes (outside preamble/comments/URLs).
    Returns (fixed_text, num_replacements).
    """
    rules = load_hmst_rules()
    en_mode = profile == "hmst-en"

    # Split preamble so we never touch LaTeX setup
    m_begin = re.search(r"\\begin\{document\}", text)
    if m_begin:
        prefix = text[: m_begin.end()]
        body = text[m_begin.end():]
    else:
        prefix, body = "", text

    # Protect comments, URLs, and paths with placeholders
    placeholders: List[str] = []

    def _stash(m: re.Match) -> str:
        idx = len(placeholders)
        placeholders.append(m.group(0))
        return f"\x00LIPITEX_STASH_{idx}\x00"

    protected = re.sub(
        r"(?<!\\)%[^\n]*|\\url\{[^}]*\}|\\href\{[^}]*\}|\\includegraphics(?:\[[^\]]*\])?\{[^}]*\}|\\(?:label|ref|input|include)\{[^}]*\}",
        _stash,
        body,
    )

    total_fixes = 0

    def _sub(pat: str, repl, s: str, flags: int = 0) -> str:
        nonlocal total_fixes
        new_s, n = re.subn(pat, repl, s, flags=flags)
        total_fixes += n
        return new_s

    # 1. Tibetan ’a apostrophe (HMST §7.8)
    protected = _sub(
        r"(?<![A-Za-z])[‘'](grel|gyur|brel|byung|dod|du|dzin|gro|jug|khor|khrug|od|phags|phreng|phrul|tsho|das|dre|ga|go|chi|jam|jigs|brom|ba|dar|bum)([a-z]*)\b",
        r"’\1\2",
        protected,
        flags=re.IGNORECASE,
    )
    protected = _sub(
        r"\b([a-zA-Z]{2,}[aeiou])‘(i|o|am|ang)?(?![A-Za-z])",
        lambda m: f"{m.group(1)}’{m.group(2) or ''}",
        protected,
    )
    protected = _sub(
        r"\b(bka|dga|mtha|bzhi|pa|ba|ma|lha|rtsa|gzhi|rdo|snga|skya|rgya|bstan|rgyud|gsung|mdo)'(i|o|am|ang)?(?![A-Za-z])",
        lambda m: m.group(0) if m.group(0).lower() == "ma'am" else f"{m.group(1)}’{m.group(2) or ''}",
        protected,
        flags=re.IGNORECASE,
    )
    protected = _sub(
        r"\b([a-zA-Z]*[bcdfghjklmnpqrstvwxyz])’\s+(bum|byung|grus|gyur|grel|brel|dod|du|dzin|gro|jug|khor|od|phags|phreng|phrul|tsho|das|dre|jam|jigs|brom|ba|dar)\b",
        r"\1 ’\2",
        protected,
        flags=re.IGNORECASE,
    )
    protected = _sub(
        r"(?<=\s)[‘’]\s+(bum|byung|grus|gyur|grel|brel|dod|du|dzin|gro|jug|khor|od|phags|phreng|phrul|tsho|das|dre|jam|jigs|brom)\b",
        r"’\1",
        protected,
        flags=re.IGNORECASE,
    )

    # 2. Spaced double shad '| |' -> '||' (HMST §7.5)
    protected = _sub(r"\| \|", "||", protected)

    # 3. Missing comma after e.g. / i.e. (HMST §3.8)
    protected = _sub(r"(?<![A-Za-z])(e\.g\.|i\.e\.)(?!,)(?=\s+[A-Za-z\\“‘(])", r"\1,", protected)

    # 4. Short reference comma + p. -> colon (HMST §13.7)
    protected = _sub(
        r"((?:\\textsc\{[A-Za-zÀ-ž&.\- ]+\}|[A-ZÀ-Ž]{3,}(?:\s+&\s+[A-ZÀ-Ž]{3,})?)\s+\d{4}(?:[–-]\d{4})?[a-z]?),\s*pp?\.\s*(\d+)",
        r"\1: \2",
        protected,
    )

    # 5. Hyphen in page/folio ranges -> en-dash (HMST §3.11)
    protected = _sub(r"((?:pp?\.|fols?\.|:\s*)\s*\d+[ab]?\d*)-(\d+[ab]?\d*)", r"\1–\2", protected)

    # 6. Spaced em-dash in English mode (HMST §3.11)
    if en_mode:
        protected = _sub(r" — (?![—])", "—", protected)

    # 7. BDRC parentheses or missing colon (HMST §16.30)
    protected = _sub(r"\(BDRC:\s*(M?W[A-Z0-9]+)\)", r"[BDRC: \1]", protected)
    protected = _sub(r"\[BDRC\s+(M?W[A-Z0-9]+)\]", r"[BDRC: \1]", protected)

    # 8. Dot-above ṁ -> ṃ (HMST §14.4)
    protected = _sub(r"ṁ", "ṃ", protected)

    # 9. Common Tibetan ming gzhi fixes (HMST §8.1)
    for bad, good in rules["tibetan_common_ming_gzhi_fixes"].items():
        protected = _sub(r"(?<![A-Za-z’])" + re.escape(bad) + r"(?![A-Za-z])", good, protected)

    # 10. Two-letter NGB siglum missing dot before number (HMST §14.18)
    protected = _sub(r"\b(Tb|Dg|Dk|Gm|Gt|Gx|Kh|Na|Nu|Pg|Sg|Tk|Tn)\s*(\d+)\b", r"\1.\2", protected)

    # 11. Sharp angle folio markers <Dj89b> -> \foliomark{Dj89b} (HMST §14.21)
    protected = _sub(r"<([A-Z][a-z]?\d+[ab]?\d*)>", r"\\foliomark{\1}", protected)

    # 12. Witness corrections 'P p.c.' -> 'P\textsuperscript{\textit{pc}}' (HMST §14.32)
    protected = _sub(
        r"\b([A-Z][a-z]?)\s+(a\.c\.|p\.c\.|a\.r\.|p\.r\.)",
        lambda m: f"{m.group(1)}\\textsuperscript{{\\textit{{{m.group(2).replace('.', '')}}}}}",
        protected,
    )

    # Restore placeholders
    for idx, orig in enumerate(placeholders):
        protected = protected.replace(f"\x00LIPITEX_STASH_{idx}\x00", orig)

    return prefix + protected, total_fixes


def lint_file(path: Path, *, profile: str = "hmst-en") -> LintReport:
    text = path.read_text(encoding="utf-8")
    return lint_text(text, filename=str(path), profile=profile)


def format_report_text(report: LintReport) -> str:
    lines = [
        f"LipiTeX HMST Philological Style Audit — {report.file}",
        f"Profile : {report.profile}",
        f"Summary : {report.error_count} error(s), {report.warning_count} warning(s), {report.info_count} info",
    ]
    if not report.issues:
        lines.append("\nOK: No HMST style issues detected!")
        return "\n".join(lines)

    lines.append("")
    for issue in report.issues:
        sev = issue.severity.upper()
        fix_tag = " [fixable]" if issue.fixable else ""
        lines.append(
            f"  L{issue.line}:{issue.column} [{sev}] {issue.rule_id} ({issue.section}, {issue.context}){fix_tag}"
        )
        lines.append(f"    Excerpt : {issue.excerpt}")
        lines.append(f"    Detail  : {issue.message}")
        if issue.suggestion:
            lines.append(f"    Suggest : {issue.suggestion}")
    return "\n".join(lines)


def format_report_markdown(report: LintReport) -> str:
    rules = load_hmst_rules()
    lines = [
        f"# HMST Philological Style Audit — `{Path(report.file).name}`",
        "",
        f"- **Profile**: `{report.profile}`",
        f"- **Findings**: **{report.error_count}** error(s), **{report.warning_count}** warning(s), **{report.info_count}** info",
        "",
    ]
    if not report.issues:
        lines.append("> All automated HMST checks passed with 0 issues.")
    else:
        lines.extend([
            "| Line | Severity | Rule | Context | Excerpt | Guidance |",
            "| ---: | --- | --- | --- | --- | --- |",
        ])
        for i in report.issues:
            ex = i.excerpt.replace("|", "\\|")
            msg = i.message.replace("|", "\\|")
            if i.suggestion:
                msg += f" → `{i.suggestion}`"
            lines.append(f"| {i.line}:{i.column} | {i.severity.upper()} | `{i.rule_id}` ({i.section}) | {i.context} | `{ex}` | {msg} |")

    lines.extend([
        "",
        "## Manual Philological Review Checklist (HMST Principles)",
        "",
    ])
    for item in rules["semantic_review_checklist"]:
        lines.append(f"- [ ] **{item['section']} — {item['title']}**: {item['check']}")
    return "\n".join(lines) + "\n"
