"""Smoke tests for the LipiTeX CLI."""

import io
from contextlib import redirect_stdout
from pathlib import Path
import tempfile
import unittest

from lipitex.cli import main


class TestCLI(unittest.TestCase):
    def test_translit_hk_and_wylie(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(["translit", "--from", "hk", "prajJApAramitA"])
        self.assertEqual(rc, 0)
        self.assertEqual(buf.getvalue().strip(), "prajñāpāramitā")

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(["translit", "--from", "wylie", "bod", "skad", "du", "/"])
        self.assertEqual(rc, 0)
        self.assertEqual(buf.getvalue().strip(), "བོད་སྐད་དུ།")

    def test_init_and_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project_dir = Path(tmp) / "paper"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(["init", str(project_dir), "--template", "minimal-multilingual"])
            self.assertEqual(rc, 0)
            self.assertTrue((project_dir / "main.tex").is_file())

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(["check", str(project_dir / "main.tex")])
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            self.assertIn("Tangut / Xixia", out)
            self.assertIn("Classical Tibetan", out)
            self.assertIn("Sanskrit / Devanagari", out)


if __name__ == "__main__":
    unittest.main()
