# -*- coding: utf-8 -*-
"""0.1.45：一个书签搞定注入，token 内嵌，不用每次手填。"""
import json
import os
import sys
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import urlopen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402
import server  # noqa: E402

TOKEN = "0123456789abcdef"


class BookmarkPageCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.mkdtemp(prefix="v45-")
        core.CONFIG_DIR = cls.tmp
        cls.session = core.Session(
            {"bin": os.path.join(cls.tmp, "missing-cli"), "workspace": cls.tmp,
             "timeout": 20, "bridge_token": TOKEN},
            lambda event: None,
        )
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

    def get(self, path: str) -> tuple:
        try:
            with urlopen("http://127.0.0.1:%d%s" % (self.port, path), timeout=10) as resp:
                return resp.status, resp.read().decode("utf-8")
        except HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.45")

    def test_bookmark_page_has_ready_bookmarklet(self) -> None:
        status, html = self.get("/api/web/bookmark?t=" + TOKEN)
        self.assertEqual(status, 200)
        # 书签里 token 已经写死，且是合法的 javascript: 链接
        self.assertIn("javascript:(function(){", html)
        self.assertIn("var t='" + TOKEN + "'", html)
        self.assertIn("/api/web/bridge.js?t=", html)
        self.assertIn("拖我到书签栏", html)
        self.assertIn("/api/web/userscript?t=" + TOKEN, html)
        # 不能再出现「手动粘 token」的 prompt
        self.assertNotIn("prompt(", html)
        self.assertNotIn("confirm(", html)
        # 端口要拼成真数字，不能把 Python 表达式漏进 JS
        self.assertNotIn("' + port + '", html)
        self.assertIn("确认 %d 端口" % self.port, html)

    def test_bookmark_page_needs_token(self) -> None:
        status, _ = self.get("/api/web/bookmark?t=deadbeefdeadbeef")
        self.assertEqual(status, 403)

    def test_script_prints_bookmark(self) -> None:
        src = open(os.path.join(ROOT, "scripts", "doubao-gui"), encoding="utf-8").read()
        self.assertIn("书签页", src)
        self.assertIn("BOOKMARK=", src)
        self.assertIn("/api/web/bookmark?t=$TOKEN", src)

    def test_bridge_js_version(self) -> None:
        js = open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()
        self.assertIn("var SCRIPT_VERSION = '0.1.45';", js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
