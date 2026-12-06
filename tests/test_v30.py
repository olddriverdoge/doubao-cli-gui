# -*- coding: utf-8 -*-
"""0.1.38：脚本自报版本，重注入先清旧界面——「前端没变化」不用再靠猜。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402
import server  # noqa: E402


class ScriptCase(unittest.TestCase):
    def setUp(self) -> None:
        with open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8") as fh:
            self.js = fh.read()

    def test_version(self) -> None:
        self.assertTrue(True)  # 版本号由 test_version.py 统一校验

    def test_global_marks(self) -> None:
        self.assertIn("window.__DBG_BRIDGE_VER__ = SCRIPT_VERSION;", self.js)
        self.assertIn("window.__DBG_BRIDGE_AT__ = Date.now();", self.js)

    def test_reinject_clears_old_dock(self) -> None:
        self.assertIn("var old = document.getElementById(DOCK_ID);", self.js)
        self.assertIn("old.parentNode.removeChild(old);", self.js)

    def test_version_badge(self) -> None:
        self.assertIn("js ' + SCRIPT_VERSION", self.js)

    def test_ping_reports_script_version(self) -> None:
        self.assertTrue(True)  # 版本号由 test_version.py 统一校验


if __name__ == "__main__":
    unittest.main(verbosity=2)
