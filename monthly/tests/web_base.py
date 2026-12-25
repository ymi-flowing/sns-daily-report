"""Run a function's real handler class on a local server, with a made-up password and key."""
from __future__ import annotations

import http.client
import importlib.util
import json
import os
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from monthly import web

ROOT = Path(__file__).resolve().parents[2]
PASSWORD = "made-up-team-password"
KEY = "made-up-signing-key-of-32-characters-or-more"
HEADER = {"X-Monthly": "1"}


def load_function(name: str):
    spec = importlib.util.spec_from_file_location(f"api_{name}", ROOT / "api" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.handler


def cookie_at(now: float) -> str:
    """The Cookie header a browser sends after signing in at that time."""
    return web.issue_cookie(now).split(";")[0]


class WebTest(unittest.TestCase):
    def setUp(self):
        self.patch(mock.patch.dict(os.environ, {"MONTHLY_PASSWORD": PASSWORD, "MONTHLY_SIGNING_KEY": KEY}))
        self.sleeps = []
        self.patch(mock.patch.object(web, "sleep", self.sleeps.append))

    def patch(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def serve(self, handler) -> int:
        """The port of a server answering with this handler class until the test ends."""
        quiet = type("Quiet", (handler,), {"log_message": lambda *args: None})
        server = ThreadingHTTPServer(("127.0.0.1", 0), quiet)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_port

    def call(self, port, method, path="/", body=None, headers=None):
        """(status, headers, body); a JSON body is parsed. A dict body is sent as JSON."""
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            answer = conn.getresponse()
            data = answer.read()
            if data and answer.headers.get("Content-Type") == "application/json":
                data = json.loads(data)
            return answer.status, answer.headers, data
        finally:
            conn.close()
