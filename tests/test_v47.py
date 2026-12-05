# -*- coding: utf-8 -*-
"""0.1.47：CLI 侧失败进浮条可见；浮条可拖动位置。"""
import os
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402


class LastErrorCase(unittest.TestCase):
    def setUp(self) -> None:
        core.CONFIG_DIR = tempfile.mkdtemp(prefix="v47-")
        self.session = core.Session(
            {"bin": sys.executable, "workspace": "/tmp", "timeout": 30},
            lambda event: None,
        )

    def fake_turn(self, error: str = "", phase: str = "失败") -> "core.Turn":
        turn = core.Turn(argv=["true"], label="send")
        turn.error = error
        turn.phase = phase
        turn.finished = True
        turn.conversation_id = "38456840786070018"
        turn.run_id = "run7"
        turn.result = {}
        return turn

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.52")

    def test_bridge_state_carries_last_error(self) -> None:
        self.session.conversation_id = "38456840786070018"
        self.session.status = "running"
        self.session._finish(self.fake_turn(
            'doubao: unknown model "person-deepseek-v4-1-flash-261017"'))
        state = self.session.bridge_state()
        self.assertEqual(state["status"], "error")
        err = state["lastError"]
        self.assertIsNotNone(err)
        self.assertIn("unknown model", err["text"])
        self.assertEqual(err["cid"], "38456840786070018")
        self.assertLessEqual(abs(int(err["at"]) - int(time.time())), 5)

    def test_new_send_clears_last_error(self) -> None:
        self.session.conversation_id = "38456840786070018"
        self.session.status = "running"
        self.session._finish(self.fake_turn("boom"))
        self.assertIsNotNone(self.session.bridge_state()["lastError"])
        self.session.config["bin"] = os.path.join(core.CONFIG_DIR, "missing-cli")
        # 新的一条开始时先清旧错误；就算新一条也失败，留下的必须是新原因，
        # 不能还挂着上一条 unknown model，否则页面会一直指着旧问题。
        self.session.send("再试一次")
        self.session.clear_stale()
        left = self.session.bridge_state()["lastError"]
        self.assertTrue(left is None or "unknown model" not in left["text"], left)

    def test_switch_drops_stale_error(self) -> None:
        self.session.conversation_id = "38456840786070018"
        self.session.status = "running"
        self.session._finish(self.fake_turn("boom"))
        self.session.status = "idle"
        self.session.switch("38456728798990594", probe=False, open_cli=False)
        self.assertIsNone(self.session.bridge_state()["lastError"])


class BridgeJsCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.js = open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()

    def test_script_version(self) -> None:
        self.assertIn("var SCRIPT_VERSION = '0.1.52';", self.js)
        self.assertIn("// @version      0.1.52", self.js)

    def test_error_banner_wired(self) -> None:
        self.assertIn("d.lastError", self.js)
        self.assertIn("本机 CLI 这一轮失败", self.js)
        self.assertIn("data-act', 'dismiss-error", self.js)
        # 重填只放回输入框，不自动发送
        self.assertIn("refill-last", self.js)

    def test_drag_handle(self) -> None:
        self.assertIn("function wireDrag()", self.js)
        self.assertIn("dbg.bridge.pos", self.js)
        self.assertIn("wireDrag();", self.js)
        self.assertIn("applyPos()", self.js)
        self.assertIn("cursor:move", self.js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
