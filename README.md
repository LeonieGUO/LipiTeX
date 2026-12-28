<p align="center">
  <img src="assets/lipitex-icon.png" alt="LipiTeX" width="120" />
</p>

# LipiTeX

**Multilingual Philological & Linguistic LaTeX Suite — with Embedded *Hamburg Manual of Style for Tibetology (HMST)* Standards & Built-In Universität Hamburg (AAI) Master’s Thesis Template**

*Sanskrit (Devanagari & IAST), Classical Tibetan, Tangut (西夏文), Chinese (Traditional/Simplified), IPA, German, English, and Russian.*

**多語古籍排版與語文學／語言學學術論文 LaTeX 工具套件（內嵌漢堡藏學體例 HMST 標準 ＋ 漢堡大學亞非學院 AAI 碩士論文標準模板）**——原生支援梵文（天城文與 IAST）、藏文、西夏文、漢語（繁簡）、國際音標（IPA）、德語、英語與俄語混排，整合 CodeMirror 6、雙向 SyncTeX、Obsidian 風格雙機同步筆記工作區與六章可搜尋語文學工具書。

> **Built for Universität Hamburg (AAI) & Tibetology/Indology/Tangutology Scholarship**
> - **Embedded HMST Standard (`lipitex lint`, `lipitex-hmst.sty`, Studio Proofreader)**: Full rule engine and LaTeX package modeled on the *Hamburg Manual of Style for Tibetology (HMST)* (Dorji Wangchuk, Universität Hamburg) with deterministic `--fix` autofixes, interactive Clean Reading View proofreader, and editable HMST standards lexicon.
> - **Built-In Universität Hamburg · Asien-Afrika-Institut (AAI) M.A. Thesis Template (`templates/uhh-ma-thesis/`)**: Ready-to-compile KOMA-Script `scrreprt` *Masterarbeit* template featuring an official Humanities/AAI *Deckblatt* (without unauthorized logos), bilingual Abstract/*Zusammenfassung*, Abbreviations & Sigla table, multi-layer critical apparatus, HMST 3-column bibliography, UHH/AAI AI-Tool Disclosure (HMST §20), and the official bilingual *Eidesstattliche Versicherung* / Statutory Declaration — available directly in LipiTeX Studio's **New Paper Wizard**, **Launchpad**, and `lipitex init my-thesis --template uhh-ma-thesis`.

---

## Highlights / 核心特色

- **Embedded *Hamburg Manual of Style for Tibetology (HMST)* Standard & Universität Hamburg (AAI) M.A. Thesis Template**
  - **HMST Rule Engine & LaTeX Suite (`lipitex lint`, `lipitex-hmst.sty`)**: Modeled on the *Hamburg Manual of Style for Tibetology (HMST)* (Dorji Wangchuk, Universität Hamburg), with two profiles: `hmst-en` (strict English Tibetology/Indology) and `hmst-zh` (Chinese/multilingual Tibetology & Tangutology). Context-aware `.tex`/`.md` analyzer auditing American spelling (§3.1), dash/range completeness (§3.11), Latin italics vs. roman exceptions (§3.12), singular/plural abbreviations (§3.15), curly quotes, Tibetan `’a` (`U+2019`) & misplaced prescript `’a` spacing (`gsung’ bum` → `gsung ’bum`, `’ byung` → `’byung`, §7.8), `shad` spacing (§7.5), algorithmic Tibetan root-letter (*ming gzhi*) capitalization (§8.1), Sanskrit IAST & ghost-word blacklisting (§9, §18), positive apparatus witness completeness (§14.30), raised folio guillemets `‹...›` (§14.21), small-caps citations & bibliography cross-checking (§15–§17), and AI disclosure compliance (§20) — complete with safe `--fix` autofixes, `text`/`json`/`markdown` reports, `\hmstequiv`/`\hmstcite`/`\foliomark`/`hmstbib`, and the `hmst-paper` template.
  - **Universität Hamburg (Fakultät für Geisteswissenschaften · Asien-Afrika-Institut) Master’s Thesis Template (`templates/uhh-ma-thesis/`)**: Official-grade `scrreprt` *Masterarbeit* template (`12pt`, A4, 1.5 line spacing, UHH binding margins) integrating the AAI formal *Deckblatt* (exact Prüfungsamt title, Matrikelnummer, first/second examiners, no unauthorized logos), Roman-numeral bilingual Abstract/*Zusammenfassung* & Sigla table, LipiTeX 8-script + `lipitex-crit` + `lipitex-hmst` chapters, UHH/AAI AI-assisted tools declaration, and the final unnumbered bilingual *Eidesstattliche Versicherung / Statutory Declaration* — compiles cleanly with LuaLaTeX + SyncTeX and passes `lipitex lint --style hmst --strict` with 0 errors and 0 warnings.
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
- **Interactive HMST Proofreader, Launchpad, SyncTeX Live Proof Workbench & Editable Standards Lexicon Studio (`LipiTeX.app` / `lipitex studio`)**
  - **Hallmark Almanac Ruled Workbench UI** (zero AI-slop: OKLCH slate stock + pale printed proof sheet, crisp 1px/2px archival rules, single deep chart-magenta rubrication accent, zero glassmorphism/drop-shadow chrome, `sloplint --scope app` 0 FAIL) with dedicated `@font-face` `unicode-range` complex-script font routing (ensuring crisp Tibetan vertical stacking without macOS CJK font fallback dotted circles, plus Tangut and Devanagari support):
    - **啟動頁 (Launchpad) 與一鍵雲端同步**: Two-column Launchpad showing **LaTeX 論文專案** and **Markdown / Obsidian 專案** side-by-side vertically, with one-click discovery and opening of local paper folders and Obsidian vaults (native macOS Finder folder picker, manual path input, recent workspaces, and starter templates). For Git-backed repositories, **Save & Sync (`儲存並同步`)** automatically saves, commits, rebases, and pushes edits to your private GitHub cloud repo, and auto-pulls the latest cloud version when opening a project.
    - **格式校對**: Unified **Project TOC & Outline (論文目錄)** sidebar + default **Clean Reading View (閱讀檢視)** that folds LaTeX preambles and hides command markup while preserving exact character-offset inline HMST highlights, alongside Raw Source & Direct Edit modes, bottom action bar, keyboard shortcuts (`1`/`2`/`3`/`K`/`↑`/`↓`), grouped batch fixes, undo/redo, and `.tex`/`.md`/`.txt`/`.docx` loading & export.
    - **寫作與排版（CodeMirror 6 + 雙向 SyncTeX + 可選取搜尋 PDF 校樣）**:
      - **Offline CodeMirror 6 LaTeX Editor**: Line-number gutter, LaTeX + LipiTeX semantic syntax highlighting (`\tib`, `\tangut`, `\skt`, `\iast`, `\hmstcite`, `\critnote`, etc.), `\section` / `\begin{env}...\end{env}` code folding, bracket matching & auto-close, smart autocomplete for LipiTeX macros, environments, live workspace `\ref{}` labels & `.bib`/`hmstbib` citations (`/api/symbols`), and inline wavy diagnostics for build errors & HMST warnings.
      - **Offline PDF.js Proof Sheet with TextLayer & Full-Text Search**: Crisp HiDPI canvas rendering with zero-flicker scroll preservation, selectable/copyable **PDF.js TextLayer**, built-in **In-PDF Full-Text Search Bar** with multi-page match highlighting, **Code Selection → PDF Highlight** (`synctex view`), and **Double-Click / `⌘`+Click PDF → Jump to `.tex` Line** (`synctex edit`).
      - **Fast Single-Pass, Chapter-Only Preview (`僅編當前章`) & Font Cache Acceleration**: Pre-resolved system font cache (`lipitex-fontcache.cfg`) skips repeated `\IfFontExistsTF` probes and unused script font loads (cutting English+Tibetan builds from ~2.5s to ~1.2s and Chinese+Tibetan under ~1.9s), optional **Chapter-Only Fast Preview** compiles only the active chapter in multi-file theses without touching `main.pdf`, alongside full `latexmk` mode and debounced **Auto Live-Compile (`自動編譯`)**.
      - Plus **Word-style Formatting Toolbar & Format Painter (`格式刷`)**, **New Paper Wizard**, one-click **Plain-Text/Word → LaTeX Auto-Wrapper**, **Smart Auto-Detect Script Tagging (`自動語種感應`)**, **Guided Multi-Script & Philology Inserter**, built-in searchable 6-chapter **LaTeX & LipiTeX Philology Desk Handbook (`LaTeX 手冊`)** with one-click copy & insert-to-editor code snippets, unified **Project TOC & Outline** sidebar, and plain-language LaTeX error helper.
    - **Obsidian 原生風格 Markdown 筆記與雲端同步工作區**: Mirrors your local Obsidian interface & vault configuration dynamically at runtime via `/api/md/obsidian-config` (reading `.obsidian/appearance.json` font stacks, `community-plugins.json`, and enabled `.obsidian/snippets/*.css` without hardcoding any user paths):
      - **4-Region Obsidian Workspace & Full File/Folder Management**: Left **Ribbon** (File Explorer, Full-Vault Global Search, Quick Switcher `⌘O`, New Note, Today's Daily Note, Obsidian Git Sync, Right Inspector toggle), collapsible **Nested Folder Tree** (with empty folder display, per-folder counts, `+ 筆記` / `+ 資料夾` / `展開全部` toolbar, **drag-and-drop moving** into folders or root, right-click & hover `⋯` **Context Menu**, searchable **Move to Folder** picker, automatic **`[[wikilink]]` updating on rename**, and safe Obsidian **`.trash/` deletion** via `/api/md/folder`, `/api/md/rename`, `/api/md/delete`), **Global Full-Text Search** (`/api/md/search`), **Open Note Tabs Bar** + **Back/Forward navigation history (`←`/`→`, `⌘[`/`⌘]`, browser swipe)** + **Split / Reading / Source** view switcher, and collapsible **Right Inspector** (**Outline** with synced editor+preview jump, **Backlinks & Outgoing Links**, and vault-wide **Tag Pane** via `/api/md/links`).
      - **CodeMirror 6 Editor & 0ms Live Preview**: Obsidian-matched serif prose editor (`var(--ob-font-text)` with Western-before-CJK fallback protection so missing Western fonts never degrade to CJK-embedded Latin glyphs), syntax highlighting, heading/fence folding, live `[[wikilink]]` & `> [!CALLOUT]` autocomplete, Obsidian Inline Title, YAML frontmatter, clickable `[[wikilinks]]`, Callouts, GFM tables & task lists, local embedded vault images `![[...]]`, and official **`ling-gloss` CSS-class-compatible** Leipzig ` ```gloss ` interlinear gloss blocks (upright `\gla` by default, with user `.obsidian/snippets/*.css` loaded after base styles so custom snippets always win the cascade alongside Tibetan/Tangut/Devanagari script routing).
      - One-click **Send to HMST Proofreader**, **Convert to LaTeX**, **Daily Note (`/api/md/daily`)**, and **Private GitHub Cloud Sync (`儲存並同步` / `拉取`)** across multiple Macs.
    - **規範條目庫**: Searchable, filterable, inline-editable HMST + Tibetological corpus lexicon table with review status and JSON import/export.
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
│   ├── uhh-ma-thesis/          # Universität Hamburg (Humanities / AAI) M.A. thesis template (scrreprt + HMST + bilingual declaration)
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

### 5. Create & compile a multilingual paper

```bash
lipitex init my-paper --template philology-article
# Or scaffold a Universität Hamburg (AAI / HMST) Master's thesis:
lipitex init my-ma-thesis --template uhh-ma-thesis
lipitex build my-paper/main.tex
```

To test XeLaTeX compatibility:

```bash
lipitex build my-paper/main.tex --engine xelatex
```

### 6. Minimal LaTeX Example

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

### 7. Custom Font Overrides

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

### 8. Sanskrit Critical Edition Multi-Layer Footnotes (`lipitex-crit.sty`)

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

### 9. HMST Philological Style Linting (`lipitex lint`)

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

- **v0.7.0 (Current)**: **Universität Hamburg (AAI) M.A. Thesis Template, Full Obsidian-Matched Workbench & LaTeX Desk Handbook** — embeds the official-grade **Universität Hamburg (Humanities / Asien-Afrika-Institut) Master’s Thesis (`Masterarbeit`) LaTeX template** (`templates/uhh-ma-thesis/`, `scrreprt` + AAI *Deckblatt* + bilingual Abstract/*Zusammenfassung* + HMST + AI disclosure + bilingual *Eidesstattliche Versicherung*, wired into CLI `lipitex init`, Studio Launchpad, and New Paper Wizard); dynamically loads `.obsidian/appearance.json` fonts (with Western-before-CJK protection and Obsidian serif prose editing), plugins, and `.obsidian/snippets/*.css` (applied after base CSS, upright `\gla` in `ling-gloss`); adds Obsidian's 4-region workspace with full file/folder management (create/rename/move/drag-and-drop/safe `.trash/` + automatic `[[wikilink]]` updates), full-vault Global Search, Quick Switcher `⌘O`, Daily Notes, Open Note Tabs, **Back/Forward navigation history (`←`/`→`, `⌘[`/`⌘]`, trackpad swipe)**, Right Inspector (Outline / Backlinks / Tags), side-by-side vertical Launchpad columns, and a searchable 6-chapter **LaTeX & LipiTeX Philology Desk Handbook (`LaTeX 手冊`)**.
- **v0.6.0**: Dedicated **Markdown & Obsidian Notes Workbench** (`Markdown 筆記` tab + Launchpad vault discovery): CodeMirror 6 Markdown/Obsidian editor (`[[wikilink]]` & Callout autocomplete, heading/code folding), 0ms live preview (YAML frontmatter, clickable wikilinks, Callouts, GFM tables, embedded vault images, and Leipzig ` ```gloss ` interlinear blocks), one-click **Send to HMST Proofreader / Convert to LaTeX**, and one-click private GitHub cloud sync across macOS devices.
- **v0.5.0**: Offline **CodeMirror 6** LaTeX editor (line numbers, syntax highlighting, `\section`/environment folding, auto-brackets, `\tib`/`\hmstcite`/`\ref` autocomplete via `/api/symbols`, inline wavy diagnostics), **Font Cache Acceleration** (`lipitex-fontcache.cfg` + unused-script pruning, ~1.2s–1.8s single-pass compiles), multi-file **Chapter-Only Fast Preview (`僅編當前章`)** without overwriting `main.pdf`, and **PDF.js Selectable TextLayer + In-PDF Full-Text Search Bar**.
- **v0.4.3**: **Hallmark Almanac** ruled scholarly workbench UI redesign (`sloplint --scope app` 0 FAIL), offline bundled **PDF.js** canvas proof viewer with zero-flicker rebuild scroll preservation, **Bidirectional SyncTeX** highlighting (select LaTeX code → highlight exact PDF lines; double-click PDF → jump to `.tex` file & line), **Fast Single-Pass** (`lualatex -synctex=1`) vs **Full `latexmk`** build selector, and debounced **Auto Live-Compile** toggle.
- **v0.4.2**: `@font-face` `unicode-range` Tibetan/Tangut/Devanagari font routing fix (eliminating macOS `Songti TC` dotted-circle hijacking), LaTeX-novice **Clean Reading View**, **New Paper Wizard**, one-click **Plain-Text/Word → LaTeX Wrapper**, **Guided Multi-Script & Philology Inserter**, clickable Document Outline, and plain-language build error helper.
- **v0.4.0–v0.4.1**: Interactive **HMST Proofreader & Editable Standards Lexicon Studio** (`studio_ui.html`, `hmst_lexicon.json`): inline-highlighted proofreading view with grouped batch fixes, keyboard shortcuts, undo/redo, `.tex`/`.md`/`.docx` loading, corpus-derived Tibetological lexicon editor, and legacy diacritic Tibetan (`HMST-7.1`) detection.
- **v0.3**: Built-in **HMST Philological Style Linter** (`lipitex lint`, `hmst_rules.json`, `hmst_lint.py`), `lipitex-hmst.sty`, `hmst-paper` template, Tibetan *ming gzhi* root-letter validator, positive apparatus completeness checking, and safe `--fix` autofixes.
- **v0.2**: Multi-layer critical edition footnote apparatus (`lipitex-crit.sty`) with paired parallel spans (`a-text-a`), numbered variant apparatus (`text(1)`), unlimited custom layers (`\LipiNewApparatus`), `perpage`/`para` options, and `sanskrit-edition` template.
- **v0.1**: Dual-engine multilingual core (`lipitex.sty`, `lipitex-fonts.sty`, `lipitex-article.cls`), 8-script automatic font cascade, Lua Tibetan line-breaking & Tangut CJK routing, `lipitex` CLI, LipiTeX Studio, and auto-updating macOS Dock app.
- **v0.8 (Planned)**: Parallel facing-page bilingual editions (`reledpar`), vertical classical CJK/Tangut commentary (`雙行夾注`), Leipzig Glossing Rules (`expex`), and Vyutpatti / Markdown ` ```gloss ` → LaTeX exporter.

---

## Open-Source Acknowledgements

- **[CodeMirror 6](https://codemirror.net/)** (MIT): Offline LaTeX syntax highlighting, code folding, autocomplete, and inline lint diagnostics in LipiTeX Studio.
- **[Mozilla PDF.js](https://mozilla.github.io/pdf.js/)** (Apache-2.0): Offline HiDPI PDF proof canvas rendering & selectable TextLayer in LipiTeX Studio.
- **[SyncTeX](https://github.com/jlaurens/synctex)** (TeX Live): Bidirectional source-to-PDF coordinate mapping.
- **[Hallmark](https://github.com/nutlope/hallmark)**: Anti-AI-slop UI design system & `sloplint` quality gates (Almanac workbench theme).

---

## License

MIT License — see [LICENSE](LICENSE).
