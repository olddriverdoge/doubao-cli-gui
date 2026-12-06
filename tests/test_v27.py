# -*- coding: utf-8 -*-
"""0.1.38：地址栏是唯一可信的会话来源，本地 API 不许发到别的会话。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402


class ScriptCase(unittest.TestCase):
    def setUp(self) -> None:
        with open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8") as fh:
            self.js = fh.read()
        with open(os.path.join(ROOT, "server.py"), encoding="utf-8") as fh:
            self.py = fh.read()

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.58")
        self.assertIn("// @version      0.1.58", self.js)

    def test_url_wins(self) -> None:
        self.assertIn("var urlCid = cidFromUrl();", self.js)
        self.assertIn("var cid = urlCid || p.cid || lockedCid();", self.js)
        self.assertIn("按地址走", self.js)

    def test_expect_cid(self) -> None:
        self.assertIn("payload.expectCid = cid;", self.js)
        self.assertIn("body.expectCid = cid;", self.js)

    def test_mismatch_blocks_jump(self) -> None:
        self.assertIn("本机跑到了别的会话", self.js)
        self.assertIn("String(r.conversationId) !== String(cid)", self.js)

    def test_server_preflight(self) -> None:
        self.assertIn('"ok": False,', self.py)
        self.assertIn("本地会话没切过去", self.py)


if __name__ == "__main__":
    unittest.main(verbosity=2)
