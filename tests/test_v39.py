# -*- coding: utf-8 -*-
"""0.1.39：会话下拉必须显示「名字 · 尾号」，认不出时明确要求选择。"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()


class SessionLabelCase(unittest.TestCase):
    def test_version(self) -> None:
        self.assertIn("var SCRIPT_VERSION = '0.1.44';", JS)
        self.assertIn("// @version      0.1.44", JS)

    def test_generic_title_guard(self) -> None:
        # CLI 给新会话的默认标题就是「新会话」，不能直接当会话名显示
        self.assertIn("var GENERIC_TITLES = ['新会话'", JS)
        self.assertIn("function isGenericTitle(s)", JS)
        self.assertIn("if (isGenericTitle(name)) name = pageTitle();", JS)

    def test_label_always_has_tail(self) -> None:
        m = re.search(r"function cidLabel\(cid\) \{(.+?)\n  \}", JS, re.S)
        self.assertTrue(m)
        body = m.group(1)
        self.assertIn("slice(-6)", body)
        self.assertIn("' · '", body)

    def test_unrecognized_says_pick(self) -> None:
        self.assertIn("未识别 · 请选择会话", JS)
        # 0.1.44 文案改短：仍然要提示，只是不再写「页面会话」
        self.assertIn("没认出当前会话 ID", JS)

    def test_rescan_button(self) -> None:
        self.assertIn('data-act="rescan"', JS)
        self.assertIn("function cidSelReset()", JS)
        self.assertIn("里没有会话号，请手动选一个", JS)

    def test_current_first_and_dedup(self) -> None:
        self.assertIn("if (cur && String(s.id) === String(cur)) return;", JS)
        self.assertIn("(cidSource() === 'locked' ? '🔒 ' : '✓ ')", JS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
