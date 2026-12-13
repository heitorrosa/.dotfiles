"""Tests for the OpenCode HTTP client against a fake in-process server."""

from __future__ import annotations

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from orchestrator.opencode import OpenCodeClient, OpenCodeError


class FakeOpenCode:
    """Minimal OpenCode API double; records every request it sees."""

    def __init__(self):
        self.requests: list[tuple[str, str, dict, dict | None]] = []
        self.prompt_500s = 0
        self.session_polls = 0
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _body(self) -> dict:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                return json.loads(raw) if raw else {}

            def _send(self, code: int, payload: dict) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                parsed = urlsplit(self.path)
                outer.requests.append(("GET", parsed.path, dict(self.headers), None))
                if parsed.path == "/session/ses_1":
                    outer.session_polls += 1
                    status = "busy" if outer.session_polls < 3 else "idle"
                    return self._send(200, {"id": "ses_1", "status": status})
                if parsed.path == "/session/ses_1/message":
                    query = parse_qs(parsed.query)
                    return self._send(
                        200,
                        {
                            "messages": [{"id": "msg_1"}],
                            "after": query.get("after", [None])[0],
                            "follow": query.get("follow", ["false"])[0],
                        },
                    )
                return self._send(404, {"error": "not found"})

            def do_POST(self):
                parsed = urlsplit(self.path)
                body = self._body()
                outer.requests.append(("POST", parsed.path, dict(self.headers), body))
                if parsed.path == "/session":
                    return self._send(
                        200,
                        {
                            "id": "ses_1",
                            "directory": body.get("directory"),
                            "title": body.get("title"),
                        },
                    )
                if parsed.path == "/session/ses_1/message":
                    if outer.prompt_500s > 0:
                        outer.prompt_500s -= 1
                        return self._send(500, {"error": "boom"})
                    return self._send(200, {"id": "msg_1", "parts": body.get("parts")})
                if parsed.path == "/session/ses_1/abort":
                    return self._send(200, {"aborted": True})
                return self._send(404, {"error": "not found"})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def start(self) -> "FakeOpenCode":
        self.thread.start()
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


class OpenCodeClientTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeOpenCode().start()
        self.addCleanup(self.fake.stop)
        self.client = OpenCodeClient(self.fake.url, retries=2, backoff=0.01, timeout=5)

    def _posts(self, path: str):
        return [r for r in self.fake.requests if r[0] == "POST" and r[1] == path]

    def test_roundtrip_with_5xx_retry(self):
        session = self.client.create_session(directory="C:/work", title="lane")
        self.assertEqual(session["id"], "ses_1")
        create_posts = self._posts("/session")
        self.assertEqual(create_posts[0][3], {"directory": "C:/work", "title": "lane"})

        self.fake.prompt_500s = 1
        result = self.client.prompt("ses_1", "hello")
        self.assertEqual(result["id"], "msg_1")
        self.assertEqual(result["parts"], [{"type": "text", "text": "hello"}])

        prompt_posts = self._posts("/session/ses_1/message")
        self.assertEqual(len(prompt_posts), 2)  # one 500, one success
        keys = {
            {k.lower(): v for k, v in post[2].items()}.get("idempotency-key")
            for post in prompt_posts
        }
        self.assertEqual(len(keys), 1)  # same key across retries
        self.assertIsNotNone(keys.pop())

        waited = self.client.wait("ses_1", timeout=5)
        self.assertEqual(waited["status"], "idle")
        self.assertGreaterEqual(self.fake.session_polls, 3)

        log = self.client.session_log("ses_1", after="msg_0", follow=True)
        self.assertEqual(log["after"], "msg_0")
        self.assertEqual(log["follow"], "true")
        self.assertEqual(log["messages"], [{"id": "msg_1"}])

        self.assertTrue(self.client.interrupt("ses_1")["aborted"])
        self.assertEqual(self.client.get_session("ses_1")["id"], "ses_1")

    def test_5xx_retry_exhaustion_raises(self):
        self.fake.prompt_500s = 10
        with self.assertRaises(OpenCodeError) as caught:
            self.client.prompt("ses_1", "hello")
        self.assertEqual(caught.exception.status, 500)
        self.assertEqual(len(self._posts("/session/ses_1/message")), 3)  # retries + 1

    def test_wait_times_out(self):
        self.fake.session_polls = -1000  # always busy
        with self.assertRaises(TimeoutError):
            self.client.wait("ses_1", timeout=0.3)

    def test_connection_error_raises(self):
        client = OpenCodeClient("http://127.0.0.1:1", retries=1, backoff=0.01, timeout=0.5)
        with self.assertRaises(OpenCodeError):
            client.get_session("ses_1")


if __name__ == "__main__":
    unittest.main()
