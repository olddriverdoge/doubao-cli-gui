# -*- coding: utf-8 -*-
"""0.1.22：bridge-only 模式（只开 /api/web/*，默认 8989）+ 注入端端口自动探测。"""
import json
import os
import sys
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402
import server  # noqa: E402

TOKEN = "test-token-0211"


def _config(workspace: str) -> dict:
    return {
        "bin": os.path.join(workspace, "no-such-cli"),
        "binArgs": [],
        "profile": "",
        "workspace": workspace,
        "mode": "work",
        "permission": "ask_risky",
        "timeout": 20,
        "model": "",
        "reasoning": "",
        "skills": True,
        "enterprise": False,
        "project": "",
        "mcp": [],
        "expect_json": False,
        "reply_schema": "",
        "attach": [],
        "auto_approve": [],
        "show_trace": True,
        "bridge_token": TOKEN,
        "last_conversation": "",
    }


class ArgCase(unittest.TestCase):
    def _capture(self, argv):
        captured = {}

        class _Stop(Exception):
            pass

        def fake(*args, **kwargs):
            captured["args"] = args
            captured["kwargs"] = kwargs
            raise _Stop()

        original = server.serve
        server.serve = fake
        try:
            server.main(argv)
        except _Stop:
            pass
        finally:
            server.serve = original
        port = captured["args"][1]
        bridge = captured["kwargs"].get("bridge_only")
        if bridge is None and len(captured["args"]) > 6:
            bridge = captured["args"][6]
        return {"port": port, "bridge": bool(bridge)}

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.22")

    def test_gui_default(self) -> None:
        got = self._capture([])
        self.assertEqual(got["port"], 8765)
        self.assertFalse(got["bridge"])

    def test_bridge_only_default_8989(self) -> None:
        got = self._capture(["--bridge-only"])
        self.assertEqual(got["port"], 8989)
        self.assertTrue(got["bridge"])

    def test_port_override_wins(self) -> None:
        got = self._capture(["--bridge-only", "--port", "9001"])
        self.assertEqual(got["port"], 9001)


class BridgeOnlyHttpCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.mkdtemp()
        core.CONFIG_DIR = cls.tmp
        cls.session = core.Session(_config(cls.tmp), lambda event: None)
        server.Handler.session = cls.session
        server.Handler.broker = server.Broker()
        server.BRIDGE_ONLY = True
        cls.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.httpd.daemon_threads = True
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls) -> None:
        server.BRIDGE_ONLY = False
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def _open(self, path: str):
        request = Request("http://127.0.0.1:%d%s" % (self.port, path))
        try:
            with urlopen(request, timeout=10) as response:
                return response.status, response.read().decode("utf-8")
        except HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    def test_ping_still_works(self) -> None:
        status, text = self._open("/api/web/ping")
        self.assertEqual(status, 200)
        body = json.loads(text)
        self.assertTrue(body.get("bridge"))
        self.assertEqual(body.get("version"), "0.1.22")

    def test_page_is_refused(self) -> None:
        status, text = self._open("/")
        self.assertEqual(status, 404)
        self.assertTrue(json.loads(text).get("bridgeOnly"))

    def test_gui_api_is_refused(self) -> None:
        status, text = self._open("/api/state")
        self.assertEqual(status, 404)
        self.assertTrue(json.loads(text).get("bridgeOnly"))


class AssetCase(unittest.TestCase):
    def test_bridge_js_prefers_8989(self) -> None:
        with open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("// @version      0.1.22", text)
        self.assertIn("http://127.0.0.1:8989", text)
        self.assertIn("rotateBase", text)
        self.assertLess(text.index("8989"), text.index("http://127.0.0.1:8765"))

    def test_wrapper_has_serve(self) -> None:
        with open(os.path.join(ROOT, "scripts", "doubao-gui"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("--bridge-only", text)
        self.assertIn("8989", text)
        self.assertIn("serve)", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
