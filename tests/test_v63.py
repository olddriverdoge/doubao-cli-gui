# -*- coding: utf-8 -*-
"""0.1.63：「更多」里每个配置项都能点 ? 看用途说明。"""
import io
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402

JS = io.open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()


class HelpCase(unittest.TestCase):
    def drawer(self) -> str:
        start = JS.index('<div class="dbg-drawer">')
        return JS[start:JS.index('<div class="dbg-pending"', start)]

    def test_every_field_has_help(self) -> None:
        block = self.drawer()
        keys = set(re.findall(r'data-k="([a-z_]+)"', block))
        helps = set(re.findall(r'data-help="([a-z_]+)"', block))
        self.assertTrue(keys)
        self.assertEqual(keys, helps, "有配置项没有 ? 说明")

    def test_help_texts_exist(self) -> None:
        for key in re.findall(r'data-help="([a-z_]+)"', self.drawer()):
            self.assertRegex(JS, r"%s:\s*'[^']{10,}'" % key)

    def test_click_toggles_box(self) -> None:
        self.assertIn("function toggleHelp(key, button)", JS)
        self.assertIn("box.textContent = text;", JS)
        self.assertIn("var helpKey = target.getAttribute && target.getAttribute('data-help');", JS)

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.63")
        self.assertIn("var SCRIPT_VERSION = '0.1.63';", JS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
