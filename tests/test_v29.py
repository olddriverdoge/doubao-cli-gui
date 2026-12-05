# -*- coding: utf-8 -*-
"""0.1.38：接管失败绝不回退官方——同一句话不许在云端再跑一遍。"""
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

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.52")
        self.assertIn("// @version      0.1.52", self.js)

    def test_no_fallback_inside_takeover(self) -> None:
        """takeover 里一次都不许把请求转回官方。"""
        self.assertEqual(self.js.count("rawFetch.apply(ctx, args)"), 0)
        self.assertNotIn("已回退官方", self.js)

    def test_failure_surfaces(self) -> None:
        self.assertIn("function failSend(reason, text)", self.js)
        self.assertIn("这条没有发出去：", self.js)
        self.assertIn("data-act', 'retry-send'", self.js)

    def test_only_intercept_when_connected(self) -> None:
        """离线时官方输入框已经放回，就别把消息吃掉。"""
        self.assertIn("mode() === 'bridge' && net.ok", self.js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
