# -*- coding: utf-8 -*-
"""0.1.38：流不再秒断（页面不会把它当成失败自动重发）；同一句话在跑时不重复起任务。"""
import os
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402
import server  # noqa: E402


class StreamCase(unittest.TestCase):
    def setUp(self) -> None:
        with open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8") as fh:
            self.js = fh.read()

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.60")
        self.assertIn("var SCRIPT_VERSION = '0.1.60';", self.js)

    def test_stream_held_open(self) -> None:
        self.assertIn("bridge-alive", self.js)
        self.assertIn("600000", self.js)
        self.assertNotIn("start: function (c) { c.close(); }", self.js)

    def test_same_text_guard_removed(self) -> None:
        # 0.1.60：这条防重会吃掉 agent 多轮的「继续」，已删除
        src = open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
        self.assertNotIn("这一轮还在跑，同一句话不重复发", src)


class AcceptCase(unittest.TestCase):
    def test_no_accept_guard_state(self) -> None:
        self.assertFalse(hasattr(server, "_LAST_ACCEPT"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
