# -*- coding: utf-8 -*-
"""0.1.38：不再自动整页跳会话——跳转会把书签注入的脚本一起刷掉。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402


class JumpCase(unittest.TestCase):
    def setUp(self) -> None:
        with open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8") as fh:
            self.js = fh.read()

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.57")
        self.assertIn("var SCRIPT_VERSION = '0.1.57';", self.js)
        self.assertIn("// @version      0.1.57", self.js)

    def test_no_auto_navigation_after_send(self) -> None:
        self.assertNotIn("setTimeout(function () { jump(r.conversationId || cid); }", self.js)
        self.assertNotIn("setTimeout(function () { jump(picked); }", self.js)

    def test_offer_jump(self) -> None:
        self.assertIn("function offerJump(cid)", self.js)
        self.assertIn("offerJump(r.conversationId || cid);", self.js)
        self.assertIn("这里不自动跳，免得脚本被刷掉", self.js)

    def test_explicit_open_button(self) -> None:
        self.assertIn("data-act', 'open-cid'", self.js)
        self.assertIn("if (act === 'open-cid') {", self.js)

    def test_jump_is_only_click_driven(self) -> None:
        # jump() 里只剩显式跳转，没有 location.reload()
        start = self.js.index("function jump(cid)")
        body = self.js[start:start + 200]
        self.assertNotIn("location.reload", body)


if __name__ == "__main__":
    unittest.main(verbosity=2)
