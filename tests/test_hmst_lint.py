"""Comprehensive unit tests for LipiTeX HMST Philological Style Linter."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from lipitex.cli import main as cli_main
from lipitex.hmst_lint import (
    autofix_text,
    compute_tibetan_ming_gzhi_capitalized,
    format_report_markdown,
    lint_file,
    lint_text,
)


def _wrap_doc(body: str) -> str:
    return "\\documentclass{article}\n\\begin{document}\n" + body + "\n\\end{document}\n"


class TestHMSTLinter(unittest.TestCase):
    def test_tibetan_ming_gzhi_algorithm(self) -> None:
        cases = {
            "dpal": "dPal",
            "klong": "Klong",
            "lha": "lHa",
            "bstan": "bsTan",
            "rdzogs": "rDzogs",
            "rnying": "rNying",
            "gsar": "gSar",
            "sde": "sDe",
            "dbu": "dBu",
            "bka’": "bKa’",
            "rgyal": "rGyal",
            "mchog": "mChog",
        }
        for syl, expected in cases.items():
            self.assertEqual(compute_tibetan_ming_gzhi_capitalized(syl), expected, f"Failed for {syl}")

    def test_british_spelling_and_prose_abbreviations(self) -> None:
        bad = _wrap_doc("We analyse the colour of this catalogue, e.g. in Tibetan texts.")
        rep = lint_text(bad, profile="hmst-en")
        ids = {i.rule_id for i in rep.issues}
        self.assertIn("HMST-3.1", ids)
        self.assertIn("HMST-3.8a", ids)
        self.assertIn("HMST-3.8b", ids)

        # In Chinese profile, British English spelling is skipped
        rep_zh = lint_text(_wrap_doc("We analyse this colour."), profile="hmst-zh")
        self.assertNotIn("HMST-3.1", {i.rule_id for i in rep_zh.issues})

    def test_dashes_ranges_and_latin_italics(self) -> None:
        bad = _wrap_doc(
            "See \\textsc{Almogi} 2009: 170–78 and pp. 170-178. "
            "The author — if he is indeed the author — argues de facto using \\textit{e.g.,} texts."
        )
        rep = lint_text(bad, profile="hmst-en")
        ids = {i.rule_id for i in rep.issues}
        self.assertIn("HMST-3.11a", ids)
        self.assertIn("HMST-3.11b", ids)
        self.assertIn("HMST-3.11c", ids)
        self.assertIn("HMST-3.12a", ids)
        self.assertIn("HMST-3.12b", ids)

    def test_singular_plural_f_ff_and_passim(self) -> None:
        bad = _wrap_doc("See p. 170–178, pp. 378.3–5, fol. 98a4–99b4, fols. 263a6–b1, 170ff., and passim.")
        rep = lint_text(bad, profile="hmst-en")
        ids = {i.rule_id for i in rep.issues}
        self.assertIn("HMST-3.15", ids)
        self.assertIn("HMST-3.16", ids)
        self.assertIn("HMST-3.17", ids)

        good = _wrap_doc("See pp. 170–178, p. 378.3–5, fols. 98a4–99b4, and fol. 263a6–b1.")
        rep_good = lint_text(good, profile="hmst-en")
        self.assertNotIn("HMST-3.15", {i.rule_id for i in rep_good.issues})

    def test_quotation_punctuation_and_footnote_breaks(self) -> None:
        bad = _wrap_doc(
            "The term “\\textit{dpang po}” means “witness”.\\footnote{First line.\n\nSecond paragraph.}"
        )
        rep = lint_text(bad, profile="hmst-en")
        ids = {i.rule_id for i in rep.issues}
        self.assertIn("HMST-6.3", ids)
        self.assertIn("HMST-6.4", ids)
        self.assertIn("HMST-5.5", ids)

    def test_tibetan_a_chung_shad_and_proper_names(self) -> None:
        bad = _wrap_doc(
            "In ‘grel and dga‘, see \\textit{gsol // bstan to | |} by kLong-chen-pa in Lha-sa, "
            "Sa-skya Paṇḍita, and Śākya-mchog-ldan of dBu ma rang rgyud pa."
        )
        rep = lint_text(bad, profile="hmst-en")
        ids = {i.rule_id for i in rep.issues}
        self.assertIn("HMST-7.8", ids)
        self.assertIn("HMST-7.5", ids)
        self.assertIn("HMST-8.1", ids)
        self.assertIn("HMST-8.2", ids)
        self.assertIn("HMST-8.8", ids)
        self.assertIn("HMST-8.11", ids)

    def test_sanskrit_iast_plurals_vehicles_and_ghost_words(self) -> None:
        bad = _wrap_doc(
            "In nirvana and dvandva, \\textit{pādas} of śrāvakayāna and Sūtrayāna discuss "
            "tantric bodhisatva in Laṅkāvatāra Sūtra (\\textit{saṃsāric})."
        )
        rep = lint_text(bad, profile="hmst-en")
        ids = {i.rule_id for i in rep.issues}
        self.assertIn("HMST-9.2", ids)
        self.assertIn("HMST-9.3", ids)
        self.assertIn("HMST-9.8", ids)
        self.assertIn("HMST-9.9", ids)
        self.assertIn("HMST-12.13", ids)
        self.assertIn("HMST-18.1", ids)

    def test_citations_apparatus_bibliography_and_ai_disclosure(self) -> None:
        bad = _wrap_doc(
            "% hmst-witnesses: P, D, N, C\n"
            "See ALMOGI 2009, p. 170; D4020, fol. 15b4–5; BDRC, W3CN5893, image 157; "
            "MW (\\textit{s.v.}); BECHERT ET AL. 1994–2014; SCHMITHAUSEN 1969A; "
            "ALMOGI 2009 believes this is a definitive edition.\n"
            "In <Dj89b> and Tb37 and Bᴷ, As ChatGPT confirms this.\\footnote{bshes gnyen] P p.c. ND.}\n"
            "\\begin{hmstbib}\n"
            "\\hmstbibentry{\\textsc{Test} 2000}{Author, \\textit{Title}. Köln: Press, 2000 (BDRC: W3PD1002).}\n"
            "\\end{hmstbib}"
        )
        rep = lint_text(bad, profile="hmst-en")
        ids = {i.rule_id for i in rep.issues}
        for expected_id in (
            "HMST-13.7",
            "HMST-13.10",
            "HMST-13.12",
            "HMST-13.13",
            "HMST-14.1",
            "HMST-14.5",
            "HMST-14.18",
            "HMST-14.21",
            "HMST-14.30",
            "HMST-14.32",
            "HMST-15.2",
            "HMST-15.3",
            "HMST-15.8",
            "HMST-16.6",
            "HMST-16.30",
            "HMST-17.7",
            "HMST-20.3",
        ):
            self.assertIn(expected_id, ids, f"Expected rule {expected_id} to trigger; got {sorted(ids)}")

    def test_autofix_roundtrip(self) -> None:
        dirty = _wrap_doc(
            "See ‘grel, dga‘, \\textit{gsol | |}, kLong-chen-pa, ALMOGI 2009, p. 170, "
            "pp. 170-178, <Dj89b>, Tb37, P p.c. ND, saṁsāra, (BDRC: W3PD1002)."
        )
        fixed, n_fixes = autofix_text(dirty, profile="hmst-en")
        self.assertGreaterEqual(n_fixes, 10)
        self.assertIn("’grel", fixed)
        self.assertIn("dga’", fixed)
        self.assertIn("gsol ||", fixed)
        self.assertIn("Klong-chen-pa", fixed)
        self.assertIn("ALMOGI 2009: 170", fixed)
        self.assertIn("pp. 170–178", fixed)
        self.assertIn("\\foliomark{Dj89b}", fixed)
        self.assertIn("Tb.37", fixed)
        self.assertIn("P\\textsuperscript{\\textit{pc}}", fixed)
        self.assertIn("saṃsāra", fixed)
        self.assertIn("[BDRC: W3PD1002]", fixed)

    def test_hmst_paper_template_is_clean(self) -> None:
        tpl = Path(__file__).resolve().parents[1] / "templates" / "hmst-paper" / "main.tex"
        self.assertTrue(tpl.is_file())
        rep = lint_file(tpl, profile="hmst-en")
        self.assertEqual(rep.error_count, 0, f"Template has HMST errors: {rep.issues}")
        self.assertEqual(rep.warning_count, 0, f"Template has HMST warnings: {rep.issues}")

    def test_cli_lint_json_and_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tex = Path(tmp) / "sample.tex"
            out_json = Path(tmp) / "audit.json"
            tex.write_text(_wrap_doc("See ‘grel and Sūtrayāna."), encoding="utf-8")
            rc = cli_main(["lint", str(tex), "--profile", "hmst-en", "--format", "json", "--output", str(out_json), "--strict"])
            self.assertEqual(rc, 1)
            data = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertGreaterEqual(data["summary"]["errors"], 2)
            md = format_report_markdown(lint_file(tex, profile="hmst-en"))
            self.assertIn("Manual Philological Review Checklist", md)

    def test_lexicon_variants_legacy_diacritics_and_exact_spans(self) -> None:
        doc = _wrap_doc("Rong zom pa discussed alayavijnana and sñiṅ po in rÑiṅ-ma.")
        rep = lint_text(doc, profile="hmst-en")
        ids = {i.rule_id for i in rep.issues}
        self.assertIn("HMST-LEX", ids)
        self.assertIn("HMST-7.1", ids)
        # Every issue must carry an exact document slice matching its matched_text
        for issue in rep.issues:
            self.assertGreater(issue.end, issue.start)
            self.assertEqual(doc[issue.start:issue.end], issue.matched_text)

    def test_misplaced_tibetan_prescript_apostrophe(self) -> None:
        doc = _wrap_doc("See gsung’ bum, brtson’ grus, and chos ’ byung.")
        rep = lint_text(doc, profile="hmst-en")
        self.assertEqual(sum(1 for i in rep.issues if i.rule_id == "HMST-7.8"), 3)
        fixed, n = autofix_text(doc, profile="hmst-en")
        self.assertEqual(n, 3)
        self.assertIn("gsung ’bum", fixed)
        self.assertIn("brtson ’grus", fixed)
        self.assertIn("chos ’byung", fixed)


if __name__ == "__main__":
    unittest.main()
