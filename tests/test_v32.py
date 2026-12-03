# -*- coding: utf-8 -*-
"""0.1.38：旧脚本带了会话号却没带 expectCid，宁可拒发也不落错会话。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402
import server  # noqa: E402


class RailCase(unittest.TestCase):
    def setUp(self) -> None:
        server._LAST_SEND.update({"text": "", "cid": "", "inst": "", "at": 0.0})

    def test_source_has_rail(self) -> None:
        src = open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
        self.assertIn("脚本没带会话核对信息（expectCid）", src)

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.40")
        js = open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()
        self.assertIn("var SCRIPT_VERSION = '0.1.40';", js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
