<p align="center">
  <img src="assets/lipitex-icon.png" alt="LipiTeX" width="120" />
</p>

# LipiTeX

**Multilingual Philological & Linguistic LaTeX Suite** — *Sanskrit (Devanagari & IAST), Classical Tibetan, Tangut (西夏文), Chinese (Traditional/Simplified), IPA, German, English, and Russian.*

**多語古籍排版與語文學／語言學學術論文 LaTeX 工具套件**——原生支援梵文（天城文與 IAST）、藏文、西夏文、漢語（繁簡）、國際音標（IPA）、德語、英語與俄語混排。

---

## Highlights / 核心特色

- **Dual-Engine Design (LuaLaTeX-first, XeLaTeX-compatible)**
  - **LuaLaTeX (Recommended)**: HarfBuzz complex-script shaping for Devanagari & Tibetan, Lua-assisted Tibetan `tsheg` (`་`) / `shad` (`།`) line-breaking, automatic CJK + Tangut (`U+17000–U+18AFF`, `U+18D00–U+18D7F`) routing via `luatexja-fontspec` (on dedicated Range 10 so Western curly quotes, apostrophes `’`, en/em dashes, ellipses, and guillemets `‹ ›` in `luatexja` Range 9 always retain crisp proportional Western spacing), and `babel` `onchar` script detection.
  - **XeLaTeX**: Seamless compatibility via `fontspec` + `xeCJK` + semantic script macros.
- **Zero-Config Cross-Platform Font Cascade (`lipitex-fonts.sty`)**
  - Automatically detects the best installed scholarly fonts across macOS, Linux, and Windows (`Brill`, `Gentium Plus`, `Charis SIL`, `Libertinus Serif`, `Noto Serif Devanagari`, `BabelStone Tibetan` / `Jomolhari` / `Kailasa`, `Tangut Yinchuan` / `BabelStone Tangut` / `Noto Serif Tangut`, `Noto Serif CJK` / `Songti` / `FandolSong`), while allowing per-script overrides via package options.
- **Clean Semantic Philological Macros**
  - Scripts: `\skt{...}`, `\iast{...}`, `\tib{...}`, `\tangut{...}` / `\xixia{...}`, `\zh{...}`, `\ipa{...}`, `\phon{...}`, `\phonem{...}`, `\de{...}`, `\en{...}`, `\ru{...}`
  - Environments: `sanskrit`, `tibetan`, `tangutblock`, `chinese`
  - Philology helpers: `\recon{...}` (`*form`), `\meaningq{...}` (`‘gloss’`), `\folio{...}`, `\lexentry{script}{translit}{gloss}`, `\LipiFontReport`
- **Multi-Layer Critical Edition Apparatus (`lipitex-crit.sty`)**
  - **Layer P (Parallels / Testimonia)**: Paired superscript framing spans `\parspan{text}{note}` (`ᵃ-text-ᵃ`, supports nested critical notes and >26 letters via `alphalph`) and point notes `\parnote{note}`.
  - **Layer A (Critical Apparatus / Variants)**: Numbered apparatus `\critnote{lemma}{variants}` (`lemma⁽¹⁾` with automatic `lemma]` prefix), `\appnote{note}`, and span variants `\critspan{text}{variants}`.
  - **Unlimited Extensible Layers**: Add any number of extra footnote layers in one line with `\LipiNewApparatus{<ID>}{arabic|alph|Alph|roman|Roman|fnsymbol}[plain|paren|bracket]`, with optional compact horizontal apparatus (`para=true`) and per-page counter reset (`perpage=true`).
- **Built-In HMST Philological Style Linter & LaTeX Suite (`lipitex lint`, `lipitex-hmst.sty`)**
  - Modeled on the *Hamburg Manual of Style for Tibetology (HMST)* (Dorji Wangchuk, Universität Hamburg), with two profiles: `hmst-en` (strict English Tibetology/Indology) and `hmst-zh` (Chinese/multilingual Tibetology & Tangutology).
  - Context-aware `.tex`/`.md` analyzer distinguishing body prose, headings, footnotes, block quotations, critical editions, and bibliographies: checks American spelling (§3.1), dash/range completeness (§3.11), Latin italics vs. roman exceptions (§3.12), singular/plural abbreviations (§3.15), curly quotes, Tibetan `’a` (`U+2019`) & misplaced prescript `’a` spacing (`gsung’ bum` → `gsung ’bum`, `’ byung` → `’byung`, §7.8), `shad` spacing (§7.5), algorithmic Tibetan root-letter (*ming gzhi*) capitalization (§8.1), Sanskrit IAST & ghost-word blacklisting (§9, §18), positive apparatus witness completeness (§14.30), raised folio guillemets `‹...›` (§14.21), small-caps citations & bibliography cross-checking (§15–§17), and AI disclosure compliance (§20).
  - Includes safe deterministic `--fix` autofixes, `text` / `json` / `markdown` reports (with a manual philological review checklist), an interactive **HMST Audit** side tab in LipiTeX Studio, `lipitex-hmst.sty` macros (`\hmstequiv`, `\hmstcite`, `\foliomark`, `hmstbib`), and the `hmst-paper` template.
- **Interactive HMST Proofreader & Editable Standards Lexicon Studio (`LipiTeX.app` / `lipitex studio`)**
  - Three-tab scholarly workbench: **格式校對** (inline-highlighted proofreading sheet with bottom action bar, keyboard shortcuts `1`/`2`/`K`/`↑`/`↓`, right-pane sequential or grouped problem list, one-click batch replace/keep, undo/redo, and direct `.tex` / `.md` / `.docx` file loading & export), **規範條目庫** (searchable, filterable, inline-editable HMST + Tibetological corpus lexicon table with review status and JSON import/export), and **TeX 排版預覽** (two-pane LaTeX editor + live PDF preview, macro bar, HK→IAST / Wylie→Tibetan converter, Doctor, and one-click auto-update).
  - `lipitex lint <file|dir> --style hmst [--profile hmst-en|hmst-zh] [--fix] [--format md|json]` — Audit papers against HMST philological conventions.
  - `lipitex doctor` — Diagnose TeX engines, TeX Live packages, and installed fonts for all 8 scripts.
  - `lipitex init <dir>` — Scaffold a ready-to-compile philological paper from bundled templates.
  - `lipitex build [main.tex]` — Compile with LuaLaTeX or XeLaTeX, auto-injecting `TEXINPUTS`/`LUAINPUTS` and auditing logs for missing glyphs.
  - `lipitex check <file.tex>` — Inspect Unicode script counts and flag decomposed (NFD) characters.
  - `lipitex translit --from hk|wylie <text>` — Convert Harvard-Kyoto → IAST or EWTS Wylie → Tibetan Unicode.
  - `lipitex update` — Fast-forward update from `origin/main`.

---

## Project Structure

```text
LipiTeX/
├── tex/latex/lipitex/
│   ├── lipitex.sty             # Core multilingual package (LuaLaTeX & XeLaTeX)
│   ├── lipitex-fonts.sty       # Automatic cross-platform scholarly font cascades
│   ├── lipitex-lua.lua         # LuaLaTeX Tibetan line-breaking & Unicode diagnostics
│   ├── lipitex-crit.sty        # Multi-layer critical apparatus (a-text-a, text(1), extensible layers)
│   ├── lipitex-hmst.sty        # HMST philological layout, citations, positive apparatus & 3-col bibliography
│   └── lipitex-article.cls     # Philological & linguistic article document class
├── templates/
│   ├── hmst-paper/             # HMST-compliant Tibetological paper template
│   ├── philology-article/      # Full 8-script philology & linguistics specimen
│   ├── sanskrit-edition/       # Sanskrit critical edition with 3 independent apparatus layers
│   └── minimal-multilingual/   # Minimal starter template
├── src/lipitex/                # Python CLI (`doctor`, `init`, `build`, `check`, `lint`, `translit`, `studio`)
└── tests/                      # Standard-library unit & CLI smoke tests
```

---

## Quick Start / 快速上手

### 1. Prerequisites
- **TeX Live 2023+** (or MacTeX / MiKTeX) with `lualatex` (recommended) or `xelatex` and `latexmk`.
- **Python 3.9+** (for the optional `lipitex` CLI — zero third-party Python dependencies).

### 2. Install the CLI (editable / local)

```bash
git clone https://github.com/LeonieGUO/LipiTeX.git
cd LipiTeX
python3 -m pip install --user --no-build-isolation -e .
```

> Compatible with both modern `pip` and older macOS system `pip` (21.x) via `setup.py`.

### 3. Install the macOS Dock Launcher (`LipiTeX.app` with Auto-Update)

```bash
python3 scripts/install_macos_app.py --add-dock
```

Clicking the **LipiTeX** icon on your macOS Dock automatically checks for updates on `origin/main`, restarts the local Studio server if any files or commits changed, and opens **LipiTeX Studio** at `http://127.0.0.1:3198`.

### 4. Check your TeX & font environment

```bash
lipitex doctor
```

### 4. Create & compile a multilingual paper

```bash
lipitex init my-paper --template philology-article
lipitex build my-paper/main.tex
```

To test XeLaTeX compatibility:

```bash
lipitex build my-paper/main.tex --engine xelatex
```

### 5. Minimal LaTeX Example

```latex
\documentclass[mainlang=english]{lipitex-article}

\begin{document}
Sanskrit \skt{प्रज्ञा} (\iast{prajñā}),
Tibetan \tib{ཤེས་རབ།},
Tangut \tangut{𗴂𗹭},
Chinese \zh{語文學},
IPA \phon{prɐdʑɲɑː},
German \de{Sprachwissenschaft},
and Russian \ru{филология}.
\end{document}
```

### 6. Custom Font Overrides

```latex
\usepackage[
  mainlang=german,
  mainfont={Brill},
  devanagarifont={Noto Serif Devanagari},
  tibetanfont={BabelStone Tibetan},
  tangutfont={Tangut Yinchuan},
  cjkfont={Noto Serif CJK TC},
  ipafont={Charis SIL}
]{lipitex}
```

### 7. Sanskrit Critical Edition Multi-Layer Footnotes (`lipitex-crit.sty`)

```latex
\documentclass{lipitex-article}
\usepackage[parspanstyle=hyphen,appmarkstyle=paren]{lipitex-crit}

% Add a 3rd independent footnote layer in Roman numerals (i, ii, iii):
\LipiNewApparatus{C}{roman}[plain]

\begin{document}
\parspan{%
  \iast{evaṃ mayā \critnote{śrutam}{śrutaṃ \siglum{A}; śrutam \siglum{B}} ekasmin samaye}%
}{%
  Parallels: Tib.\ \tib{འདི་སྐད་བདག་གིས་ཐོས་པ་དུས་གཅིག་ན།}; Chin.\ \zh{如是我聞，一時}.%
}
\noteC{Standard \iast{nidāna} opening formula.}
\end{document}
```

Use options `perpage=true` (reset numbering on every page) and `para=true` (compact horizontal apparatus) as needed.

### 8. HMST Philological Style Linting (`lipitex lint`)

```bash
# Audit an English Tibetological paper (strict HMST §1–§20)
lipitex lint paper.tex --style hmst --profile hmst-en

# Audit a Chinese/multilingual Tibetology or Tangutology thesis directory
lipitex lint papers/my-thesis/sections --profile hmst-zh

# Apply safe deterministic autofixes (Tibetan ’a, ming gzhi, en-dashes, BDRC brackets, etc.)
lipitex lint paper.tex --fix

# Export a Markdown audit report with the HMST manual philological review checklist
lipitex lint paper.tex --format markdown --output hmst-audit.md
```

---

## Recommended Open-Source Scholarly Fonts

| Script | Recommended Typefaces |
| --- | --- |
| Latin / IAST / German / English / Russian | `Brill`, `Gentium Plus`, `Charis SIL`, `Libertinus Serif`, `Noto Serif` |
| IPA / Phonetics | `Charis SIL`, `Gentium Plus`, `Doulos SIL`, `Brill` |
| Sanskrit (Devanagari) | `Noto Serif Devanagari`, `Shobhika`, `Siddhanta`, `Chandas` |
| Classical Tibetan (Uchen) | `BabelStone Tibetan`, `Jomolhari`, `Monlam Uni OuChan2`, `Noto Serif Tibetan` |
| Tangut (西夏文) | `Tangut Yinchuan`, `BabelStone Tangut`, `Noto Serif Tangut` |
| Chinese (Traditional / Simplified) | `Noto Serif CJK TC/SC`, `Source Han Serif TC/SC`, `FandolSong` |

---

## Roadmap

- **v0.1**: Dual-engine multilingual core (`lipitex.sty`, `lipitex-fonts.sty`, `lipitex-article.cls`), 8-script automatic font cascade, Lua Tibetan line-breaking & Tangut CJK routing, `lipitex` CLI, LipiTeX Studio, and auto-updating macOS Dock app.
- **v0.2**: Multi-layer critical edition footnote apparatus (`lipitex-crit.sty`) with paired parallel spans (`a-text-a`), numbered variant apparatus (`text(1)`), unlimited custom layers (`\LipiNewApparatus`), `perpage`/`para` options, and `sanskrit-edition` template.
- **v0.3**: Built-in **HMST Philological Style Linter** (`lipitex lint`, `hmst_rules.json`, `hmst_lint.py`), `lipitex-hmst.sty`, `hmst-paper` template, Tibetan *ming gzhi* root-letter validator, positive apparatus completeness checking, and safe `--fix` autofixes.
- **v0.4 (Current)**: Interactive **HMST Proofreader & Editable Standards Lexicon Studio** (`studio_ui.html`, `hmst_lexicon.json`): inline-highlighted proofreading view with grouped batch fixes, keyboard shortcuts, undo/redo, `.tex`/`.md`/`.docx` loading, corpus-derived Tibetological lexicon editor, and legacy diacritic Tibetan (`HMST-7.1`) detection.
- **v0.5 (Planned)**: Parallel facing-page bilingual editions (`reledpar`), vertical classical CJK/Tangut commentary (`雙行夾注`), Leipzig Glossing Rules (`expex`), and Vyutpatti / Markdown ` ```gloss ` → LaTeX exporter.

---

## License

MIT License — see [LICENSE](LICENSE).
