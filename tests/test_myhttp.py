import http.client
import os
import socket
import threading
import unittest
import urllib.parse
from http.server import ThreadingHTTPServer

os.environ.setdefault("YACV_DISABLE_SERVER", "1")

from yacv_server.myhttp import HTTPHandler  # noqa: E402


class FakeYacv:
    def export(self, name):
        if name in {"model", "evil\r\nX-Injected: yes"}:
            return b"GLB", "hash"
        return None


class TestHTTPHandler(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            lambda *args: HTTPHandler(*args, yacv=FakeYacv()),
        )
        cls.port = cls.server.server_port
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def request(self, method, path, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, headers=headers or {})
            response = conn.getresponse()
            body = response.read()
            return response, body
        finally:
            conn.close()

    def raw_request(self, path):
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            sock.sendall(
                f"GET {path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode()
            )
            chunks = []
            while chunk := sock.recv(65536):
                chunks.append(chunk)
        return b"".join(chunks)

    def test_error_message_cannot_inject_headers(self):
        payload = "a\r\nContent-Type: text/html\r\n\r\n<h1>injected</h1>"
        raw = self.raw_request("/?api_object=" + urllib.parse.quote(payload, safe=""))
        self.assertTrue(raw.startswith(b"HTTP/1.0 404 Object not found\r\n"))
        self.assertNotIn(b"\r\nContent-Type: text/html\r\n", raw)
        self.assertNotIn(b"<h1>injected</h1>", raw)

    def test_content_disposition_escapes_object_name(self):
        name = "evil\r\nX-Injected: yes"
        response, _ = self.request(
            "GET", "/?api_object=" + urllib.parse.quote(name, safe="")
        )
        self.assertEqual(response.status, 200)
        self.assertIsNone(response.getheader("X-Injected"))
        self.assertEqual(
            response.getheader("Content-Disposition"),
            "attachment; filename*=UTF-8''evil%0D%0AX-Injected%3A%20yes.glb",
        )

    def test_cors_allows_configured_origins(self):
        response, _ = self.request(
            "HEAD",
            "/api/updates",
            {"Origin": "https://yeicor-3d.github.io"},
        )
        self.assertEqual(response.status, 200)
        self.assertEqual(
            response.getheader("Access-Control-Allow-Origin"),
            "https://yeicor-3d.github.io",
        )
        self.assertIn("Origin", response.getheader("Vary", ""))

    def test_cors_rejects_unknown_origins(self):
        response, _ = self.request(
            "HEAD", "/api/updates", {"Origin": "https://example.com"}
        )
        self.assertEqual(response.status, 200)
        self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))


if __name__ == "__main__":
    unittest.main()
