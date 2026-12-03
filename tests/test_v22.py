# -*- coding: utf-8 -*-
"""0.1.29：token 体验（页面里直接填，服务端 403 给可照做的说明页）。"""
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

TOKEN = "test-token-0220"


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


class TokenPageCase(unittest.TestCase):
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

    def _open(self, path: str, accept: str = "*/*"):
        request = Request("http://127.0.0.1:%d%s" % (self.port, path))
        request.add_header("Accept", accept)
        try:
            with urlopen(request, timeout=10) as response:
                return response.status, response.read().decode("utf-8"), dict(response.headers)
        except HTTPError as exc:
            return exc.code, exc.read().decode("utf-8"), dict(exc.headers)

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.29")

    def test_browser_gets_explanation_page(self) -> None:
        status, text, headers = self._open("/api/web/userscript", "text/html,application/xhtml+xml")
        self.assertEqual(status, 403)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertIn("bridge token 不对", text)
        self.assertIn("doubao-gui bridge", text)
        self.assertIn("0.1.29", text)

    def test_script_fetch_gets_json(self) -> None:
        status, text, headers = self._open("/api/web/userscript", "application/json")
        self.assertEqual(status, 403)
        body = json.loads(text)
        self.assertFalse(body.get("ok"))
        self.assertIn("hint", body)

    def test_right_token_still_serves(self) -> None:
        status, text, headers = self._open("/api/web/userscript?t=" + TOKEN)
        self.assertEqual(status, 200)
        self.assertIn("doubao-bridge.user.js", headers.get("Content-Disposition", ""))

    def test_state_401_carries_hint(self) -> None:
        status, text, _ = self._open("/api/web/state", "application/json")
        self.assertEqual(status, 401)
        body = json.loads(text)
        self.assertIn("hint", body)
        self.assertIn("doubao-gui bridge", body["hint"])


class BridgeTokenUiCase(unittest.TestCase):
    def setUp(self) -> None:
        with open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8") as fh:
            self.text = fh.read()

    def test_version_header(self) -> None:
        self.assertIn("// @version      0.1.29", self.text)

    def test_inline_token_panel(self) -> None:
        """缺 token 要在浮动条里就能填，不能只靠 window.prompt 或者看日志。"""
        self.assertIn("dbg-auth", self.text)
        self.assertIn("save-token", self.text)
        self.assertIn("needToken", self.text)
        self.assertIn("!S.needToken", self.text)

    def test_token_state_separate_from_offline(self) -> None:
        self.assertIn("tokenWrong", self.text)
        self.assertIn("status === 401 || status === 403", self.text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
