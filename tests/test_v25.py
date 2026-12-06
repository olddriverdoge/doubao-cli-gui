# -*- coding: utf-8 -*-
"""0.1.38：会话认错（消息落到别的会话）+ 僵死的「上一轮」把会话锁死。"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402


def _config(workspace: str) -> dict:
    return {
        "bin": os.path.join(workspace, "no-such-cli"),
        "binArgs": [],
        "profile": "",
        "workspace": workspace,
        "mode": "work",
        "permission": "ask_risky",
        "timeout": 20,
        "model": "",
        "reasoning": "",
        "skills": True,
        "enterprise": False,
        "project": "",
        "mcp": [],
        "expect_json": False,
        "reply_schema": "",
        "attach": [],
        "auto_approve": [],
        "show_trace": True,
        "bridge_token": "t",
        "last_conversation": "",
    }


class FakeRunner:
    def __init__(self, alive: bool) -> None:
        self.alive_value = alive

    def alive(self) -> bool:
        return self.alive_value


class StaleCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        core.CONFIG_DIR = self.tmp
        self.session = core.Session(_config(self.tmp), lambda event: None)

    def test_dead_turn_is_cleared(self) -> None:
        """进程早没了，就不该继续拦着发消息。"""
        self.session.status = "running"
        self.session.phase = "执行中"
        self.session.approval = {"tool": "bash"}
        self.session.runner = FakeRunner(False)
        self.assertTrue(self.session.clear_stale())
        self.assertEqual(self.session.status, "idle")
        self.assertIsNone(self.session.approval)

    def test_live_turn_keeps_busy(self) -> None:
        self.session.status = "running"
        self.session.runner = FakeRunner(True)
        self.assertFalse(self.session.clear_stale())
        self.assertEqual(self.session.status, "running")

    def test_idle_is_noop(self) -> None:
        self.session.status = "idle"
        self.session.runner = FakeRunner(False)
        self.assertFalse(self.session.clear_stale())


class ScriptCase(unittest.TestCase):
    def setUp(self) -> None:
        with open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8") as fh:
            self.text = fh.read()

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.64")
        self.assertIn("// @version      0.1.64", self.text)

    def test_cid_falls_back_to_url(self) -> None:
        """页面地址里有 /chat/<id> 就必须用它，不能当成新会话。"""
        self.assertIn("function cidFromUrl()", self.text)
        self.assertIn("var cid = urlCid || p.cid || lockedCid();", self.text)
        self.assertIn("else if (S.fresh) payload.fresh = true;", self.text)
        self.assertNotIn("if (p.needCreate || !p.cid) payload.fresh = true;", self.text)

    def test_body_fields_widened(self) -> None:
        self.assertIn("meta.conversationId", self.text)
        self.assertIn('conversation_?[iI]d', self.text)

    def test_jump_back_to_same_cid(self) -> None:
        # 0.1.47：不再自动整页跳，改记下目标会话并给按钮
        self.assertIn("offerJump(r.conversationId || cid)", self.text)
        self.assertIn("function offerJump(", self.text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
