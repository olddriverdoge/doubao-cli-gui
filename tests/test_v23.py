# -*- coding: utf-8 -*-
"""0.1.23：默认接管 + 模式按钮挪位置 + 收起状态记住 + 官方停止同步本地。"""
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402


class VersionCase(unittest.TestCase):
    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.23")


class ScriptCase(unittest.TestCase):
    def setUp(self) -> None:
        with open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8") as fh:
            self.text = fh.read()

    def test_default_is_bridge(self) -> None:
        """装完就该是在跑本地 CLI，而不是只抓包。"""
        self.assertIn("return get(K.mode, 'bridge')", self.text)
        self.assertNotIn("return get(K.mode, 'probe')", self.text)

    def test_version_header(self) -> None:
        self.assertIn("// @version      0.1.23", self.text)

    def test_mode_button_moved_out_of_head(self) -> None:
        """模式按钮不能再跟「—」缩起挨在一起，否则点收起容易误触。"""
        head = self.text[self.text.index("'<div class=\"dbg-head\">'"):]
        head = head[: head.index("'<div class=\"dbg-body\">'")]
        self.assertNotIn('data-act="mode"', head)
        chips = self.text[self.text.index("'<div class=\"dbg-chips\">'"):]
        chips = chips[: chips.index("'<div class=\"dbg-auth\"")]
        self.assertIn('data-act="mode"', chips)

    def test_collapse_survives_paint(self) -> None:
        """paint 必须尊重 S.collapsed，否则 1.2 秒一次轮询又把它弹回来。"""
        self.assertIn("S.offline || S.needToken || S.collapsed", self.text)
        self.assertIn("collapsed: 'dbg.bridge.collapsed'", self.text)
        self.assertIn("set(K.collapsed", self.text)

    def test_official_stop_also_stops_local(self) -> None:
        """点官方停止时，本地 CLI 也得停，不能页面停了后台还在跑。"""
        self.assertIn("function isStop(", self.text)
        self.assertIn("function localStop(", self.text)
        self.assertIn("localStop();", self.text)
        # 别把自己调 /api/web/stop 的请求也当成官方停止，否则递归
        self.assertIn("url.indexOf('127.0.0.1') < 0", self.text)

    def test_stop_wired_in_both_fetch_and_xhr(self) -> None:
        self.assertEqual(self.text.count("localStop();"), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
