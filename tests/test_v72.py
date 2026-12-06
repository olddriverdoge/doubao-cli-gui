# -*- coding: utf-8 -*-
"""0.1.72：审批等待不能把 CLI 超时耗光；cancelled 不能再报成「退出码 1（没有输出）」。"""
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
    config.update({
        "bin": sys.executable,
        "binArgs": ["tests/mock_doubao.py"],
        "workspace": os.getcwd(),
        "permission": "ask_risky",
        "timeout": 150,
        "profile": "",
        "model": "",
    })
    config.update(kwargs)
    return config


class TimeoutFloorCase(unittest.TestCase):
    def test_raise_small_timeout_when_approval_needed(self):
        runner = core.Runner(make_config(timeout=150), lambda e: None)
        self.assertEqual(runner.cli_timeout(), core.APPROVAL_TIMEOUT_FLOOR)

    def test_keep_configured_value_when_larger(self):
        runner = core.Runner(make_config(timeout=2400), lambda e: None)
        self.assertEqual(runner.cli_timeout(), 2400)

    def test_full_access_also_gets_floor(self):
        # 0.1.82：FullAccess 起手也要人点一次 Enable FullAccess，加上开场脚手架审批，
        # 150 秒会被审批吃光，所以保底对所有权限模式生效。
        runner = core.Runner(make_config(timeout=150, permission="always_allow"), lambda e: None)
        self.assertEqual(runner.cli_timeout(), core.APPROVAL_TIMEOUT_FLOOR)

    def test_wait_flags_use_effective_value(self):
        runner = core.Runner(make_config(timeout=150), lambda e: None)
        flags = runner._wait_flags()
        self.assertEqual(flags[flags.index("--timeout") + 1], str(core.APPROVAL_TIMEOUT_FLOOR))

    def test_snapshot_reports_both_values(self):
        session = core.Session(make_config(timeout=150), lambda e: None)
        snap = session.snapshot()
        self.assertEqual(snap["config"]["timeout"], 150)
        self.assertEqual(snap["config"]["timeoutEffective"], core.APPROVAL_TIMEOUT_FLOOR)


class InternalApplyCase(unittest.TestCase):
    def test_bookkeeping_is_internal(self):
        self.assertTrue(core.is_internal_apply("local.workspace.apply", "write_file (trajectory.jsonl)"))
        self.assertTrue(core.is_internal_apply("local.workspace.apply", "ensure_dir (memory)"))
        self.assertTrue(core.is_internal_apply("local.workspace.apply", "ensure_file (MEMORY.md)"))

    def test_other_tools_are_not(self):
        self.assertFalse(core.is_internal_apply("Bash", "rm -rf build"))
        self.assertFalse(core.is_internal_apply("local.workspace.apply", "write_file (main.py)"))
        self.assertFalse(core.is_internal_apply("", ""))


class FinalizeCase(unittest.TestCase):
    def test_payload_wins_over_exit_code(self):
        runner = core.Runner(make_config(), lambda kind, turn: None)
        turn = core.Turn(argv=[], label="wait")
        turn.stdout_buf = json.dumps({
            "platform": "headless",
            "conversationId": "38456728798990594",
            "runId": "1",
            "status": "cancelled",
        })
        turn.exit_code = 1
        runner._finalize(turn)
        self.assertFalse(turn.error)

    def test_no_payload_still_reports_exit_code(self):
        runner = core.Runner(make_config(), lambda kind, turn: None)
        turn = core.Turn(argv=[], label="send")
        turn.raw_err = ""
        turn.exit_code = 1
        runner._finalize(turn)
        self.assertIn("退出码 1", turn.error or "")


class CancelledCase(unittest.TestCase):
    def finish(self, payload, **kwargs):
        session = core.Session(make_config(**kwargs), lambda e: None)
        session.run_id = "42"
        session.conversation_id = "38456728798990594"
        turn = core.Turn(argv=[], label="wait", run_id="42", conversation_id="38456728798990594")
        turn.result = payload
        turn.exit_code = 1
        session._finish(turn)
        return session

    def test_cancelled_is_named(self):
        session = self.finish({"status": "cancelled", "runId": "42"})
        self.assertEqual(session.status, "error")
        self.assertEqual(session.phase, "已取消")
        self.assertIn("取消", session.last_error["text"])
        self.assertNotIn("没有输出", session.last_error["text"])
        self.assertEqual(session.cancelled_run, "42")

    def test_resume_refused_for_cancelled_run(self):
        session = self.finish({"status": "cancelled", "runId": "42"})
        result = session.resume()
        self.assertFalse(result["ok"])
        self.assertTrue(result.get("cancelled"))

    def test_cli_timeout_goes_to_resume(self):
        session = core.Session(make_config(), lambda e: None)
        session.run_id = "43"
        session.conversation_id = "38456728798990594"
        turn = core.Turn(argv=[], label="send", run_id="43",
                         conversation_id="38456728798990594")
        turn.result = {"status": "unknown", "runId": "43", "error": "timeout"}
        turn.error = "timeout"
        session._finish(turn)
        # 契约不变：timeout 仍先走「续等」；真被取消时由 cancelled 分支收口。
        self.assertIn(session.status, ("running", "stalled"))
        self.assertGreaterEqual(session.auto_resume, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
