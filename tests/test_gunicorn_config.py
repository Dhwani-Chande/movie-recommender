"""Start the real gunicorn configuration and check connection handling."""

import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class GunicornConfigTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        model = Path(cls.directory.name) / "model.json"
        model.write_text(json.dumps({"popular_movies": ["a+2000"], "recommendations": {"1": ["b+2001"]}}), encoding="utf-8")
        cls.port = free_port()
        env = dict(os.environ, MODEL_PATH=str(model), BIND=f"127.0.0.1:{cls.port}",
                   COLD_START_CATALOG=str(Path(cls.directory.name) / "none.json"))
        cls.server = subprocess.Popen(
            [sys.executable, "-m", "gunicorn", "--config", "gunicorn.conf.py", "wsgi:app"],
            cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", cls.port), timeout=1):
                    return
            except OSError:
                time.sleep(0.1)
        cls.tearDownClass()
        raise RuntimeError("gunicorn did not start")

    @classmethod
    def tearDownClass(cls):
        cls.server.terminate()
        cls.server.wait(timeout=30)
        cls.directory.cleanup()

    def test_server_closes_connections_so_clients_never_reuse_a_stale_one(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", "/recommend/1")
        response = conn.getresponse()
        self.assertEqual(response.read(), b"b+2001")
        self.assertEqual(response.getheader("Connection"), "close")
        conn.close()

    def test_request_after_an_idle_gap_succeeds(self):
        # A pooled client that waits longer than gunicorn's old 2 s keep-alive must still get an answer.
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", "/recommend/1")
        conn.getresponse().read()
        time.sleep(2.5)
        conn.request("GET", "/recommend/2")
        response = conn.getresponse()
        self.assertEqual((response.status, response.read()), (200, b"a+2000"))
        conn.close()


if __name__ == "__main__":
    unittest.main()
