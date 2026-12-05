# -*- coding: utf-8 -*-
"""0.1.38：一份页面只跑一份脚本；同一句话被两份脚本各发一次时只放行一次。"""
import io
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402
import server  # noqa: E402


class DupCase(unittest.TestCase):
    """0.1.55 起不再做「同文去重」：该不该重发由人决定，机器不替 agent 判断。"""

    def test_dedupe_removed(self) -> None:
        import server
        self.assertFalse(hasattr(server, "_dup_send"))
        self.assertFalse(hasattr(server, "_LAST_SEND"))

    def test_same_text_twice_is_two_sends(self) -> None:
        src = io.open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
        self.assertNotIn("同一句话不重复发", src)
        self.assertNotIn("_LAST_ACCEPT[\"text\"]", src)


class ScriptCase(unittest.TestCase):
    def setUp(self) -> None:
        with open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8") as fh:
            self.js = fh.read()

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.55")
        self.assertIn("var SCRIPT_VERSION = '0.1.55';", self.js)

    def test_single_instance_guard(self) -> None:
        self.assertIn("if (window.__DBG_BRIDGE_VER__) {", self.js)
        self.assertIn("本次注入已跳过", self.js)

    def test_duplicate_response_still_tolerated(self) -> None:
        # 服务端已不再产生 duplicate，但旧回执如果出现也不能当成失败
        self.assertIn("if (r && r.duplicate) {", self.js)

    def test_instance_id_in_payload(self) -> None:
        self.assertIn("payload.inst = INSTANCE_ID;", self.js)
        self.assertIn("var INSTANCE_ID = ", self.js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
