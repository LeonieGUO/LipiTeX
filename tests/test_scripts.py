"""Unit tests for Unicode script classification and TeX document analysis."""

import unittest

from lipitex.scripts import analyze_text, classify_char


class TestScriptClassification(unittest.TestCase):
    def test_classify_all_supported_scripts(self) -> None:
        self.assertEqual(classify_char("ध"), "devanagari")
        self.assertEqual(classify_char("ā"), "iast")
        self.assertEqual(classify_char("ṣ"), "iast")
        self.assertEqual(classify_char("བ"), "tibetan")
        self.assertEqual(classify_char("𗴂"), "tangut")
        self.assertEqual(classify_char("漢"), "cjk")
        self.assertEqual(classify_char("ə"), "ipa")
        self.assertEqual(classify_char("ʈ"), "ipa")
        self.assertEqual(classify_char("ф"), "cyrillic")
        self.assertIsNone(classify_char("A"))

    def test_analyze_multilingual_tex(self) -> None:
        sample = r"""
        \documentclass{lipitex-article}
        \begin{document}
        % Comment with 漢 should be ignored
        \skt{धर्म} \iast{prajñā} \tib{བོད་} \tangut{𗴂𗹭} \zh{夏} \phon{ʈʰə} \de{Über} \ru{язык}
        \end{document}
        """
        result = analyze_text(sample)
        self.assertTrue(result.uses_lipitex)
        self.assertTrue(result.has_german_umlauts)
        self.assertEqual(result.counts["devanagari"], 4)
        self.assertEqual(result.counts["iast"], 2)  # ñ, ā
        self.assertEqual(result.counts["tibetan"], 4)
        self.assertEqual(result.counts["tangut"], 2)
        self.assertEqual(result.counts["cjk"], 1)  # comment ignored
        self.assertEqual(result.counts["ipa"], 3)  # ʈ, ʰ, ə
        self.assertEqual(result.counts["cyrillic"], 4)

    def test_detect_nfd_normalization(self) -> None:
        decomposed = "a\u0304"  # NFD for ā
        result = analyze_text(f"Line 1\n{decomposed}\n")
        self.assertEqual(result.nfd_lines, [2])


if __name__ == "__main__":
    unittest.main()
