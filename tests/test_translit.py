"""Unit tests for Harvard-Kyoto -> IAST and Wylie -> Tibetan transliteration."""

import unittest

from lipitex.translit import hk_to_iast, wylie_to_tibetan


class TestTransliteration(unittest.TestCase):
    def test_hk_to_iast(self) -> None:
        self.assertEqual(hk_to_iast("prajJApAramitA"), "prajñāpāramitā")
        self.assertEqual(hk_to_iast("saMskRta"), "saṃskṛta")
        self.assertEqual(hk_to_iast("zUnyatA"), "śūnyatā")
        self.assertEqual(hk_to_iast("duHkha"), "duḥkha")
        self.assertEqual(hk_to_iast("kRShNa"), "kṛṣhṇa")
        self.assertEqual(hk_to_iast("pRR lR lRR"), "pṝ ḷ ḹ")

    def test_wylie_to_tibetan(self) -> None:
        self.assertEqual(wylie_to_tibetan("bod skad du /"), "བོད་སྐད་དུ།")
        self.assertEqual(wylie_to_tibetan("shes rab"), "ཤེས་རབ་")
        self.assertEqual(wylie_to_tibetan("g.yag"), "གཡག་")
        self.assertEqual(wylie_to_tibetan("rgya gar"), "རྒྱ་གར་")


if __name__ == "__main__":
    unittest.main()
