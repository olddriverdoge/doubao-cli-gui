# -*- coding: utf-8 -*-
"""0.1.63：补充信息条和发送框撞 class，导致浮条输入框被 paint 藏掉。"""
import io
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402

JS = io.open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()


class DockCase(unittest.TestCase):
    def test_send_box_is_textarea(self) -> None:
        self.assertIn('<textarea class="dbg-input"', JS)

    def test_pending_box_has_own_class(self) -> None:
        self.assertIn('<div class="dbg-pending"', JS)
        self.assertNotIn('<div class="dbg-input"', JS)
        self.assertIn("#dbg-dock .dbg-pending{", JS)
        # 旧选择器会把发送框染成告警底色
        self.assertNotIn("#dbg-dock .dbg-input{", JS)

    def test_paint_keeps_send_box_visible(self) -> None:
        self.assertIn("dock.querySelector('textarea.dbg-input')", JS)
        self.assertIn("if (sendBox) sendBox.style.display = '';", JS)

    def test_pending_lookup_uses_new_class(self) -> None:
        self.assertIn("dock.querySelector('.dbg-pending')", JS)

    def test_modal_title_does_not_flap(self) -> None:
        self.assertIn("function otherModalOpen(except)", JS)
        self.assertIn("if (otherModalOpen(AP_ID)) return;", JS)
        self.assertIn("if (otherModalOpen(ASK_ID)) return;", JS)

    def test_modals_hidden_when_bridge_offline(self) -> None:
        self.assertIn("if (S.offline || S.needToken) { hideApprovalModal(); return; }", JS)
        self.assertIn("if (S.offline || S.needToken) { hideInputModal(); return; }", JS)

    def test_update_url_injected(self) -> None:
        server = io.open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
        self.assertIn("@updateURL", server)
        self.assertIn("@downloadURL", server)

    def test_script_version_mismatch_warns(self) -> None:
        self.assertIn("verWarned", JS)
        self.assertIn("请更新用户脚本", JS)

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.63")
        self.assertIn("var SCRIPT_VERSION = '0.1.63';", JS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
