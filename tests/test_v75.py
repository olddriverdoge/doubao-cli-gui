# -*- coding: utf-8 -*-
"""0.1.75：页面轮询的 bridge_state 必须带齐诊断字段；cancelled 优先级高于 error。"""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402


def make_config(**kwargs):
    config = dict(core.DEFAULT_CONFIG)
    config.update({"bin": sys.executable, "binArgs": ["tests/mock_doubao.py"],
                   "workspace": os.getcwd(), "timeout": 150, "profile": ""})
    config.update(kwargs)
    return config


class BridgeStateCase(unittest.TestCase):
    def test_diag_fields_visible_to_page(self):
        session = core.Session(make_config(), lambda e: None)
        session.status = "running"
        session._act("send:send")
        session._on_runner("log", {"text": "Approve Bash: ls? [y/N]"})
        state = session.bridge_state()
        for key in ("idleFor", "lastOutput", "logTs", "approvalCount",
                    "actions", "timeoutEffective", "autoApproveInternal"):
            self.assertIn(key, state, key)
        self.assertEqual(state["actions"][-1]["action"], "send:send")
        self.assertEqual(state["timeoutEffective"], core.APPROVAL_TIMEOUT_FLOOR)

    def test_switch_clears_log_timestamps(self):
        session = core.Session(make_config(), lambda e: None)
        session._on_runner("log", {"text": "旧会话输出"})
        session.status = "idle"
        session.switch("12345678901234", probe=False, open_cli=False)
        self.assertEqual(session.logs, [])
        self.assertEqual(session.log_ts, [])


class CancelledPrecedenceCase(unittest.TestCase):
    def test_cancelled_beats_error_field(self):
        session = core.Session(make_config(), lambda e: None)
        session.run_id = "42"
        session.conversation_id = "38456728798990594"
        turn = core.Turn(argv=[], label="wait", run_id="42",
                         conversation_id="38456728798990594")
        turn.result = {"status": "cancelled", "runId": "42", "error": "timeout"}
        turn.error = "timeout"
        session._finish(turn)
        self.assertEqual(session.phase, "已取消")
        self.assertIn("run-cancelled", [a["action"] for a in session.actions])
        # 不能掉进超时分支去自动续等
        self.assertEqual(session.auto_resume, 0)
        self.assertFalse(session.stalled)

    def test_cancelled_sets_cancelled_run(self):
        session = core.Session(make_config(), lambda e: None)
        session.run_id = "42"
        session.conversation_id = "38456728798990594"
        turn = core.Turn(argv=[], label="wait", run_id="42",
                         conversation_id="38456728798990594")
        turn.result = {"status": "cancelled", "runId": "42"}
        session._finish(turn)
        self.assertEqual(session.cancelled_run, "42")
        self.assertFalse(session.bridge_state()["canResume"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
