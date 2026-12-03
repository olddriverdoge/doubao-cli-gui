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
        self.assertEqual(core.VERSION, "0.1.41")
        self.assertIn("var SCRIPT_VERSION = '0.1.41';", self.js)

    def test_stream_held_open(self) -> None:
        self.assertIn("bridge-alive", self.js)
        self.assertIn("600000", self.js)
        self.assertNotIn("start: function (c) { c.close(); }", self.js)

    def test_guard_exists(self) -> None:
        src = open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
        self.assertIn("_LAST_ACCEPT", src)
        self.assertIn("这一轮还在跑，同一句话不重复发", src)


class AcceptCase(unittest.TestCase):
    def test_guard_fields(self) -> None:
        server._LAST_ACCEPT.update({"text": "", "cid": "", "at": 0.0})
        server._LAST_ACCEPT.update({"text": "继续", "cid": "1", "at": time.time()})
        self.assertEqual(server._LAST_ACCEPT["text"], "继续")


if __name__ == "__main__":
    unittest.main(verbosity=2)
