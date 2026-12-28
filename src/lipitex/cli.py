"""Command-line interface for LipiTeX."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys
from typing import List, Optional

from lipitex import __version__
from lipitex.builder import build_tex, locate_tex_tree
from lipitex.fonts import check_script_fonts, check_tex_packages, detect_engines
from lipitex.hmst_lint import (
    autofix_text,
    format_report_markdown,
    format_report_text,
    lint_file,
)
from lipitex.scripts import SCRIPT_BY_KEY, analyze_file
from lipitex.studio import DEFAULT_PORT, perform_git_update, run_studio
from lipitex.translit import hk_to_iast, wylie_to_tibetan


def _locate_templates_dir() -> Optional[Path]:
    here = Path(__file__).resolve()
    candidate = here.parents[2] / "templates"
    return candidate if candidate.is_dir() else None


def cmd_doctor(_args: argparse.Namespace) -> int:
    print(f"LipiTeX v{__version__} — Environment & Font Doctor\n")

    print("1. TeX Engines & Tooling")
    for eng in detect_engines():
        mark = "OK" if eng.path else "MISSING"
        detail = eng.path or "not found on PATH"
        print(f"   [{mark:<7}] {eng.name:<16} {detail}")

    tex_tree = locate_tex_tree()
    print(f"\n2. LipiTeX Package Tree\n   {'OK: ' + str(tex_tree) if tex_tree else 'NOT FOUND'}")

    print("\n3. Key TeX Live Packages")
    for pkg, ok in check_tex_packages():
        mark = "OK" if ok else "MISSING"
        print(f"   [{mark:<7}] {pkg}")

    print("\n4. Multilingual Script Fonts")
    missing_scripts = 0
    for res in check_script_fonts():
        if res.resolved_font:
            print(f"   [OK     ] {res.script.label:<28} -> {res.resolved_font}")
        else:
            missing_scripts += 1
            recs = ", ".join(res.script.recommended_fonts[:3])
            print(f"   [MISSING] {res.script.label:<28} (install e.g. {recs})")

    if missing_scripts:
        print(f"\nSummary: {missing_scripts} script(s) need a font installed for full coverage.")
        return 1
    print("\nSummary: All 8 philological & linguistic script families are ready!")
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    templates_dir = _locate_templates_dir()
    if templates_dir is None:
        print("Error: bundled templates directory not found.", file=sys.stderr)
        return 2

    src = templates_dir / args.template
    if not src.is_dir():
        available = ", ".join(sorted(p.name for p in templates_dir.iterdir() if p.is_dir()))
        print(f"Error: unknown template '{args.template}'. Available: {available}", file=sys.stderr)
        return 2

    dest = Path(args.target).resolve()
    if dest.exists() and any(dest.iterdir()):
        print(f"Error: target directory is not empty: {dest}", file=sys.stderr)
        return 1

    shutil.copytree(src, dest, dirs_exist_ok=True)
    print(f"Initialized LipiTeX project ({args.template}) at {dest}")
    print(f"Next step: lipitex build {dest / 'main.tex'}")
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    tex_path = Path(args.file)
    try:
        result = build_tex(
            tex_file=tex_path,
            engine=args.engine,
            output_dir=Path(args.outdir) if args.outdir else None,
            use_latexmk=not args.no_latexmk,
        )
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if result.missing_characters:
        print(f"\n[LipiTeX Warning] {len(result.missing_characters)} missing glyph warning(s) in log:")
        for line in result.missing_characters[:20]:
            print(f"  {line}")
        if len(result.missing_characters) > 20:
            print(f"  ... ({len(result.missing_characters) - 20} more)")

    if result.returncode != 0:
        print(f"\nBuild failed (exit code {result.returncode}). Inspect log: {result.log_path}", file=sys.stderr)
        return result.returncode

    print(f"\nBuild succeeded: {result.pdf_path}")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    tex_path = Path(args.file)
    if not tex_path.is_file():
        print(f"Error: file not found: {tex_path}", file=sys.stderr)
        return 2

    analysis = analyze_file(tex_path)
    print(f"LipiTeX Preflight Check: {tex_path}\n")
    print(f"  Uses LipiTeX package/class : {'yes' if analysis.uses_lipitex else 'no'}")
    print(f"  German umlauts/ß detected  : {'yes' if analysis.has_german_umlauts else 'no'}")

    if analysis.counts:
        print("\n  Detected non-ASCII scripts:")
        for key, count in sorted(analysis.counts.items(), key=lambda kv: -kv[1]):
            spec = SCRIPT_BY_KEY[key]
            print(f"    - {spec.label:<28} {count:>5} chars   (macro: {spec.latex_macro})")
    else:
        print("\n  No non-ASCII philological scripts detected.")

    if analysis.nfd_lines:
        sample = ", ".join(str(n) for n in analysis.nfd_lines[:10])
        print(f"\n  [Notice] Non-NFC (decomposed Unicode) characters on line(s): {sample}")
        print("           Normalizing source files to NFC is recommended for consistent diacritic shaping.")

    return 0


def cmd_lint(args: argparse.Namespace) -> int:
    import json

    target = Path(args.target)
    if not target.exists():
        print(f"Error: target not found: {target}", file=sys.stderr)
        return 2

    if target.is_dir():
        files = sorted(
            p for p in target.rglob("*")
            if p.is_file() and p.suffix.lower() in (".tex", ".md") and "preamble" not in p.stem.lower()
        )
    else:
        files = [target]

    if not files:
        print(f"No .tex or .md files found under {target}", file=sys.stderr)
        return 2

    total_errors = 0
    total_fixes = 0
    reports = []
    for fp in files:
        if args.fix:
            orig = fp.read_text(encoding="utf-8")
            fixed, count = autofix_text(orig, profile=args.profile)
            if count > 0 and fixed != orig:
                fp.write_text(fixed, encoding="utf-8")
                total_fixes += count
        rep = lint_file(fp, profile=args.profile)
        total_errors += rep.error_count
        reports.append(rep)

    if args.format == "json":
        payload = reports[0].to_dict() if len(reports) == 1 else {"reports": [r.to_dict() for r in reports]}
        output_text = json.dumps(payload, ensure_ascii=False, indent=2)
    elif args.format == "markdown":
        output_text = "\n---\n\n".join(format_report_markdown(r) for r in reports)
    else:
        chunks = [format_report_text(r) for r in reports]
        if args.fix:
            chunks.append(f"\n[Auto-Fix] Applied {total_fixes} safe HMST replacement(s).")
        output_text = "\n\n".join(chunks)

    if args.output:
        Path(args.output).write_text(output_text, encoding="utf-8")
        print(f"Wrote HMST lint report to {args.output}")
    else:
        print(output_text)

    if args.strict and total_errors > 0:
        return 1
    return 0


def cmd_translit(args: argparse.Namespace) -> int:
    text = " ".join(args.text)
    if args.source == "hk":
        print(hk_to_iast(text))
    elif args.source == "wylie":
        print(wylie_to_tibetan(text))
    else:
        print(f"Error: unsupported transliteration scheme '{args.source}'.", file=sys.stderr)
        return 2
    return 0


def cmd_studio(args: argparse.Namespace) -> int:
    run_studio(port=args.port, host=args.host)
    return 0


def cmd_update(_args: argparse.Namespace) -> int:
    res = perform_git_update()
    print(res.get("message", ""))
    return 0 if res.get("ok") else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lipitex",
        description="LipiTeX — Multilingual philological & linguistic LaTeX toolkit.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    sub = parser.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", help="Check TeX engines, packages, and multilingual script fonts.")
    p_doc.set_defaults(func=cmd_doctor)

    p_init = sub.add_parser("init", help="Create a new LipiTeX paper from a bundled template.")
    p_init.add_argument("target", help="Target directory path.")
    p_init.add_argument(
        "--template",
        default="philology-article",
        help="Template name (default: philology-article; also: uhh-ma-thesis, hmst-paper, sanskrit-edition, minimal-multilingual).",
    )
    p_init.set_defaults(func=cmd_init)

    p_build = sub.add_parser("build", help="Compile a TeX file with LipiTeX on TEXINPUTS.")
    p_build.add_argument("file", nargs="?", default="main.tex", help="Path to main .tex file.")
    p_build.add_argument(
        "--engine",
        choices=("lualatex", "xelatex"),
        default="lualatex",
        help="TeX engine to use (default: lualatex).",
    )
    p_build.add_argument("--outdir", default=None, help="Optional build output directory.")
    p_build.add_argument("--no-latexmk", action="store_true", help="Invoke TeX engine directly instead of latexmk.")
    p_build.set_defaults(func=cmd_build)

    p_check = sub.add_parser("check", help="Inspect scripts, NFC normalization, and LipiTeX usage in a .tex file.")
    p_check.add_argument("file", help="Path to .tex file.")
    p_check.set_defaults(func=cmd_check)

    p_lint = sub.add_parser("lint", help="Audit a .tex/.md paper or directory against HMST philological standards.")
    p_lint.add_argument("target", help="Path to a .tex/.md file or paper directory.")
    p_lint.add_argument("--style", choices=("hmst",), default="hmst", help="Style manual (default: hmst).")
    p_lint.add_argument(
        "--profile",
        choices=("hmst-en", "hmst-zh"),
        default="hmst-en",
        help="Language profile: hmst-en (strict English HMST) or hmst-zh (Chinese/multilingual Tibetology).",
    )
    p_lint.add_argument("--fix", action="store_true", help="Apply safe deterministic autofixes in place before reporting.")
    p_lint.add_argument("--format", choices=("text", "json", "markdown"), default="text", help="Output format.")
    p_lint.add_argument("--output", default=None, help="Optional file path to save the audit report.")
    p_lint.add_argument("--strict", action="store_true", help="Exit with code 1 if any HMST error is found.")
    p_lint.set_defaults(func=cmd_lint)

    p_tr = sub.add_parser("translit", help="Convert Harvard-Kyoto to IAST or EWTS Wylie to Tibetan Unicode.")
    p_tr.add_argument("--from", dest="source", choices=("hk", "wylie"), required=True, help="Source transliteration scheme.")
    p_tr.add_argument("text", nargs="+", help="Text to convert.")
    p_tr.set_defaults(func=cmd_translit)

    p_studio = sub.add_parser("studio", help="Launch the local LipiTeX Studio web interface.")
    p_studio.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Port (default: {DEFAULT_PORT}).")
    p_studio.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1).")
    p_studio.set_defaults(func=cmd_studio)

    p_upd = sub.add_parser("update", help="Fast-forward update LipiTeX from origin/main.")
    p_upd.set_defaults(func=cmd_update)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
