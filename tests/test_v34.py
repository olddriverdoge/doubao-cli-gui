# -*- coding: utf-8 -*-
"""0.1.38：会话识别多源（路径/hash/query/页面请求），且绝不拿 CLI 会话冒充本页。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402


class CidCase(unittest.TestCase):
    def setUp(self) -> None:
        with open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8") as fh:
            self.js = fh.read()

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.47")
        self.assertIn("var SCRIPT_VERSION = '0.1.47';", self.js)

    def test_multi_source(self) -> None:
        self.assertIn("String(location.pathname || '') + String(location.hash || '') + String(location.search || '')", self.js)
        self.assertIn("conversation_?id|cid|chat_?id|session_?id", self.js)

    def test_learn_from_page_request(self) -> None:
        self.assertIn("function learnCid(cid)", self.js)
        self.assertIn("if (seen.cid) learnCid(seen.cid);", self.js)
        self.assertIn("return cidFromUrl() || learnedCid || lockedCid();", self.js)

    def test_no_cli_session_fallback(self) -> None:
        self.assertNotIn("currentCid() || (S.data && S.data.conversationId)", self.js)
        self.assertNotIn("currentCid() || (d && d.conversationId)", self.js)

    def test_unidentified_shows_path(self) -> None:
        self.assertIn("会话 未识别 ' + String(location.pathname || '/')", self.js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
