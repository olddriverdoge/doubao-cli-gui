# -*- coding: utf-8 -*-
"""0.1.38：空闲自毁（不常驻 8765）、用户脚本下载、注入端离线态。"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402
import server  # noqa: E402

TOKEN = "test-token-0190"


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


class IdleCase(unittest.TestCase):
    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.45")

    def test_idle_seconds_counts_and_resets(self) -> None:
        """_touch() 之后空闲秒数必须归零，否则 watchdog 会误杀。"""
        self.assertGreaterEqual(server._idle_seconds(), 0.0)
        server.LAST_HIT["at"] = time.time() - 30
        self.assertGreater(server._idle_seconds(), 20)
        server._touch()
        self.assertLess(server._idle_seconds(), 2)

    def test_watchdog_exists(self) -> None:
        self.assertTrue(callable(server._idle_watchdog))


class Http19Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.mkdtemp()
        core.CONFIG_DIR = cls.tmp
        cls.session = core.Session(_config(cls.tmp), lambda event: None)
        server.Handler.session = cls.session
        server.Handler.broker = server.Broker()
        cls.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.httpd.daemon_threads = True
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def _open(self, path: str):
        request = Request("http://127.0.0.1:%d%s" % (self.port, path))
        try:
            with urlopen(request, timeout=10) as response:
                return response.status, response.read().decode("utf-8"), dict(response.headers)
        except HTTPError as exc:
            return exc.code, exc.read().decode("utf-8"), dict(exc.headers)

    def test_userscript_needs_token(self) -> None:
        status, text, _ = self._open("/api/web/userscript")
        self.assertEqual(status, 403)
        self.assertIn("forbidden", text)

    def test_userscript_wrong_token(self) -> None:
        status, _, _ = self._open("/api/web/userscript?t=nope")
        self.assertEqual(status, 403)

    def test_userscript_embeds_token_and_downloads(self) -> None:
        status, text, headers = self._open("/api/web/userscript?t=" + TOKEN)
        self.assertEqual(status, 200)
        self.assertIn('window.__DBG_BRIDGE_TOKEN__ = "%s"' % TOKEN, text)
        self.assertIn("==UserScript==", text)
        self.assertIn("doubao-bridge.user.js", headers.get("Content-Disposition", ""))

    def test_ping_reports_version(self) -> None:
        status, text, _ = self._open("/api/web/ping")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(text)["version"], "0.1.45")


class BridgeFileCase(unittest.TestCase):
    def setUp(self) -> None:
        with open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8") as fh:
            self.text = fh.read()

    def test_version_header(self) -> None:
        self.assertIn("// @version      0.1.45", self.text)

    def test_offline_ui_present(self) -> None:
        """离线时不能抢官方输入框：要有离线块，且 dockGeometry 里判 offline。"""
        self.assertIn("dbg-offline", self.text)
        self.assertIn("!S.offline", self.text)
        self.assertIn("copy-start", self.text)

    def test_base_overridable(self) -> None:
        self.assertIn("dbg.bridge.base", self.text)


if __name__ == "__main__":
    unittest.main()
