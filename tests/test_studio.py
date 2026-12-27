"""Tests for LipiTeX Studio helpers and HTTP API."""

import json
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer

from lipitex.studio import compute_code_mtime_ms, create_handler


class TestStudioServer(unittest.TestCase):
    def test_health_check_and_translit_endpoints(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), create_handler(0, 123456, "abc1234"))
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=3) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(data["app"], "lipitex")
            self.assertEqual(data["startedCommit"], "abc1234")

            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/translit",
                data=json.dumps({"scheme": "wylie", "text": "bod skad du /"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=3) as resp:
                tdata = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(tdata["result"], "བོད་སྐད་དུ།")

            # Verify HMST lint & autofix Studio endpoints
            sample_tex = "\\documentclass{article}\n\\begin{document}\nSee ‘grel by kLong-chen-pa.\n\\end{document}\n"
            lint_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/lint",
                data=json.dumps({"content": sample_tex, "profile": "hmst-en"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(lint_req, timeout=3) as resp:
                ldata = json.loads(resp.read().decode("utf-8"))
            self.assertGreaterEqual(ldata["summary"]["errors"], 2)

            fix_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/lint/fix",
                data=json.dumps({"content": sample_tex, "profile": "hmst-en"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(fix_req, timeout=3) as resp:
                fdata = json.loads(resp.read().decode("utf-8"))
            self.assertGreaterEqual(fdata["fixes"], 2)
            self.assertIn("’grel", fdata["content"])
            self.assertIn("Klong-chen-pa", fdata["content"])

            self.assertGreater(compute_code_mtime_ms(), 0)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
