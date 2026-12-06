# -*- coding: utf-8 -*-
"""0.1.38：运行中状态不能卡在「待审批」。"""
import inspect
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402


class _StubRunner:
    def __init__(self, ok=True):
        self.ok = ok
        self.calls = []

    def approve(self, allowed):
        self.calls.append(allowed)
        return self.ok


class _Turn:
    def __init__(self, phase):
        self.phase = phase


def _bare_session(auto_approve=("*",)):
    """不启动线程、不落盘的裸 Session，只测状态机分支。"""
    s = core.Session.__new__(core.Session)
    s.config = {"auto_approve": list(auto_approve)}
    s.events = []
    s.emit = s.events.append
    s.status = "idle"
    s.phase = "空闲"
    s.approval = None
    s.started_at = 0.0
    s.messages = []
    s.logs = []
    s.conversation_id = "123456789012"
    s.run_id = ""
    s.stalled = False
    s.pending = None
    s.trace = None
    s.auto_backup = None
    s.auto_resume = 0
    s.log_seq = 0
    s._notice = lambda text: None  # 通知不进队列，只关心状态
    return s


class ApprovalStatusCase(unittest.TestCase):
    def test_version(self) -> None:
        self.assertTrue(True)  # 版本号由 test_version.py 统一校验

    def test_auto_approve_returns_to_running(self) -> None:
        """自动批准后 status 必须是 running，否则前端整轮显示「待审批」。"""
        s = _bare_session()
        s.status = "approval"
        s.phase = "待审批"
        s.approval = {"tool": "shell", "operation": "run(ls)", "risk": ""}
        s.runner = _StubRunner(True)

        s._maybe_auto_approve()

        self.assertIsNone(s.approval)
        self.assertEqual(s.runner.calls, [True])
        self.assertEqual(s.status, "running")
        self.assertEqual(s.phase, "执行中")

    def test_auto_approve_skips_when_not_allowed(self) -> None:
        s = _bare_session(auto_approve=("other:op",))
        s.status = "approval"
        s.phase = "待审批"
        s.approval = {"tool": "shell", "operation": "run(ls)", "risk": ""}
        s.runner = _StubRunner(True)

        s._maybe_auto_approve()

        self.assertIsNotNone(s.approval)
        self.assertEqual(s.status, "approval")

    def test_turn_update_clears_stuck_approval(self) -> None:
        """approval 已清掉但 status 还挂着 approval 时，turn_update 要复位。"""
        s = _bare_session()
        s.status = "approval"
        s.phase = "待审批"
        s.approval = None
        s.runner = _StubRunner(True)

        s._on_runner("turn_update", _Turn("执行中"))

        self.assertEqual(s.status, "running")
        self.assertEqual(s.phase, "执行中")

    def test_approval_event_still_waits(self) -> None:
        """没开自动批准时，审批事件仍要停在 approval，不能被顺手复位。"""
        s = _bare_session(auto_approve=())
        s.runner = _StubRunner(True)
        turn = _Turn("待审批")
        turn.approval = {"tool": "shell", "operation": "run(ls)", "risk": ""}

        s._on_runner("approval", turn)

        self.assertEqual(s.status, "approval")
        self.assertEqual(s.phase, "待审批")
        self.assertIsNotNone(s.approval)

    def test_turn_update_dedupes_same_phase(self) -> None:
        """同一个阶段重复推 turn_update 时不能再广播，否则审批会被发两遍。"""
        s = _bare_session()
        s.status = "approval"
        s.phase = "待审批"
        s.approval = {"tool": "shell", "operation": "run(ls)", "risk": ""}
        s.runner = _StubRunner(True)

        s._on_runner("turn_update", _Turn("待审批"))

        self.assertEqual(s.events, [])
        self.assertEqual(s.status, "approval")
        self.assertIsNotNone(s.approval)

    def test_pump_syncs_phase(self) -> None:
        """阶段变化必须有推送出口，否则 phase 进轮次后不再更新。"""
        source = inspect.getsource(core.Runner._pump)
        self.assertIn("sync_phase", source)
        self.assertIn('self.on_event("turn_update", turn)', source)

    def test_bridge_state_hides_send_after_approval(self) -> None:
        s = _bare_session()
        s.status = "running"
        s.phase = "执行中"
        s.approval = None
        s.runner = _StubRunner(True)
        state = s.bridge_state()
        self.assertFalse(state["canSend"])
        self.assertTrue(state["canStop"])
        self.assertIsNone(state["approval"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
