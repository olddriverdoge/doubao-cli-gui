# -*- coding: utf-8 -*-
"""0.1.74：CLI 记账写入可以一键以后放行；关键动作要留痕。"""
import os
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402


def make_config(**kwargs):
    config = dict(core.DEFAULT_CONFIG)
    config.update({"bin": sys.executable, "binArgs": ["tests/mock_doubao.py"],
                   "workspace": os.getcwd(), "timeout": 600, "profile": ""})
    config.update(kwargs)
    return config


def make_session(**kwargs):
    session = core.Session(make_config(**kwargs), lambda e: None)
    session.runner.approve = lambda allowed: True
    return session


class InternalNameCase(unittest.TestCase):
    def test_runtime_scaffolding_is_internal(self):
        for name in ("board.md", "findings.jsonl", "poll-monitors", "socket",
                     "briefing.md", "assignment.md", "tool-results"):
            self.assertTrue(core.is_internal_apply("local.workspace.apply", "ensure_dir (%s)" % name), name)

    def test_user_file_is_not(self):
        self.assertFalse(core.is_internal_apply("local.workspace.apply", "write_file (main.py)"))


class InternalAllowCase(unittest.TestCase):
    def test_default_on_since_0_1_82(self):
        # 0.1.74 时默认关；0.1.82 起默认开——CLI 骨架文件的审批不该问人，
        # 问人就会撞上 CLI 自己的审批超时，整轮直接起不来。
        self.assertTrue(make_session().config.get("auto_approve_internal"))

    def test_approve_internal_sets_config(self):
        session = make_session()
        session.approval = {"tool": "local.workspace.apply", "internal": True}
        result = session.approve(True, "internal")
        self.assertTrue(result["ok"])
        self.assertTrue(session.config.get("auto_approve_internal"))
        self.assertEqual(session.actions[-1]["action"], "allow:internal")

    def test_flag_auto_approves_only_internal(self):
        session = make_session(auto_approve_internal=True)
        session.status = "approval"
        session.approval = {"tool": "local.workspace.apply", "operation": "ensure_dir (memory)", "internal": True}
        session._maybe_auto_approve()
        self.assertIsNone(session.approval)

    def test_flag_leaves_user_file_alone(self):
        session = make_session(auto_approve_internal=True)
        session.status = "approval"
        session.approval = {"tool": "local.workspace.apply", "operation": "write_file (main.py)", "internal": False}
        session._maybe_auto_approve()
        self.assertIsNotNone(session.approval)


class ActionCase(unittest.TestCase):
    def test_force_takeover_recorded(self):
        session = make_session()
        session.status = "running"
        session.last_activity = time.time()
        session.run_id = "9"
        session.runner.alive = lambda: True
        session.runner.abandon = lambda: None
        self.assertIsNone(session.supersede_if_stuck(False, True))
        self.assertIn("force-takeover", [a["action"] for a in session.actions])

    def test_busy_reject_recorded(self):
        session = make_session()
        session.status = "running"
        session.last_activity = time.time()
        session.runner.alive = lambda: True
        blocked = session.send("测试", supersede=True)
        self.assertFalse(blocked["ok"])
        self.assertIn("send-rejected", [a["action"] for a in session.actions])

    def test_snapshot_exposes_actions(self):
        session = make_session()
        session._act("send:send")
        snap = session.snapshot()
        self.assertEqual(snap["actions"][-1]["action"], "send:send")
        self.assertIn("autoApproveInternal", snap["config"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
