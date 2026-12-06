# -*- coding: utf-8 -*-
"""0.1.38：上一轮卡死不该把人锁死——能接管就接管，能杀就杀，按钮颜色不许骗人。"""
import os
import sys
import tempfile
import time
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
        self.abandoned = False

    def alive(self) -> bool:
        return self.alive_value

    def abandon(self) -> bool:
        self.abandoned = True
        self.alive_value = False
        return True


class SupersedeCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        core.CONFIG_DIR = self.tmp
        self.session = core.Session(_config(self.tmp), lambda event: None)

    def test_approval_not_taken_without_force(self) -> None:
        """0.1.64：审批是 CLI 真在等人点允许，页面发新消息不该把它杀掉。"""
        self.session.status = "approval"
        self.session.approval = {"tool": "bash"}
        self.session.runner = FakeRunner(True)
        blocked = self.session.supersede_if_stuck(supersede=True)
        self.assertIsNotNone(blocked)
        self.assertTrue(blocked.get("busy"))
        self.assertFalse(self.session.runner.abandoned)
        self.assertEqual(self.session.status, "approval")

    def test_live_turn_not_superseded(self) -> None:
        """真在输出就别抢，返回可读的拒绝原因。"""
        self.session.status = "running"
        self.session.last_activity = time.time()
        self.session.runner = FakeRunner(True)
        blocked = self.session.supersede_if_stuck(supersede=True)
        self.assertIsNotNone(blocked)
        self.assertTrue(blocked.get("busy"))
        self.assertIn("idleFor", blocked)
        self.assertFalse(self.session.runner.abandoned)

    def test_idle_running_turn_is_not_superseded(self) -> None:
        """0.1.51 起：跑着的一轮再久没输出也不自动顶掉（agent 多轮会安静好几分钟）。"""
        self.session.status = "running"
        self.session.last_activity = time.time() - core.SUPERSEDE_IDLE - 5
        self.session.runner = FakeRunner(True)
        blocked = self.session.supersede_if_stuck(supersede=True)
        self.assertIsNotNone(blocked)
        self.assertTrue(blocked.get("busy"))
        self.assertFalse(self.session.runner.abandoned)

    def test_force_wins(self) -> None:
        self.session.status = "running"
        self.session.last_activity = time.time()
        self.session.runner = FakeRunner(True)
        self.assertIsNone(self.session.supersede_if_stuck(False, True))
        self.assertTrue(self.session.runner.abandoned)

    def test_dead_turn_no_abandon(self) -> None:
        """进程早没了：清状态就行，不用真的去杀。"""
        self.session.status = "running"
        self.session.runner = FakeRunner(False)
        self.assertIsNone(self.session.supersede_if_stuck())
        self.assertFalse(self.session.runner.abandoned)

    def test_idle_passthrough(self) -> None:
        self.session.status = "idle"
        self.session.runner = FakeRunner(True)
        self.assertIsNone(self.session.supersede_if_stuck(True, True))
        self.assertFalse(self.session.runner.abandoned)


class ScriptCase(unittest.TestCase):
    def setUp(self) -> None:
        with open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8") as fh:
            self.text = fh.read()

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.64")
        self.assertIn("// @version      0.1.64", self.text)

    def test_force_retry(self) -> None:
        self.assertIn("function postSend(payload, retried)", self.text)
        self.assertIn("supersede: true", self.text)
        # 0.1.47：强制接管不再自动重发，必须由用户点「强制接管」按钮
        self.assertIn("S.forceNext = true;", self.text)
        self.assertIn("data-act', 'force-send'", self.text)

    def test_button_color_is_honest(self) -> None:
        """模式键不许只看 mode()，断线和回退都要变灰/变黄。"""
        self.assertIn("接管中·上次失败", self.text)
        self.assertIn("S.lastFallback", self.text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
