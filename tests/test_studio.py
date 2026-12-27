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

            self.assertGreater(compute_code_mtime_ms(), 0)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
