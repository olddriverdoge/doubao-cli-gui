# -*- coding: utf-8 -*-
"""0.1.42：会话选择器平时收起，只在认不出会话 ID 时弹出来。"""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()


class PickerCase(unittest.TestCase):
    def test_version(self) -> None:
        self.assertIn("var SCRIPT_VERSION = '0.1.61';", JS)

    def test_hidden_when_cid_known(self) -> None:
        self.assertIn("chip.style.display = cur ? 'none' : '';", JS)

    def test_auto_open_only_when_unknown(self) -> None:
        self.assertIn("if (!cur && net.ok && !S.cidPrompted) {", JS)
        self.assertIn("if (!currentCid()) openCidPicker();", JS)

    def test_prompt_once_per_load(self) -> None:
        # 只弹一次，不能每次轮询都把下拉顶出来
        self.assertEqual(JS.count("S.cidPrompted = true;"), 1)

    def test_warn_text_short(self) -> None:
        self.assertIn("没认出当前会话 ID，选一个并锁定", JS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
