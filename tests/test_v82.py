# -*- coding: utf-8 -*-
"""0.1.82：整轮起不来（workspace_ready=false）的三处根因。

真机证据（journal cli-7c1c40fc）：
    PERMISSION_DENIED: Permission approval is required for workspace changes.
    PARTIAL_FAILURE: 4 of 14 operations failed
回执只有 timeout，于是所有人都在怀疑「推理慢 / timeout 短」。
"""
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
                   "workspace": os.getcwd(), "timeout": 600, "profile": ""})
    config.update(kwargs)
    return config


class FakeTerm:
    def __init__(self):
        self.writes = []

    def write(self, data):
        self.writes.append(data)
        return True


def make_turn(**kwargs):
    turn = core.Turn(argv=[], label="t")
    turn.term = FakeTerm()
    turn.approval = {"tool": "local.workspace.apply", "operation": "write_file (MEMORY.md)"}
    for key, value in kwargs.items():
        setattr(turn, key, value)
    return turn


class InternalPathCase(unittest.TestCase):
    """CLI 有时给带路径的目标，旧逻辑拿整串比对，永远命中不了集合。"""

    def test_full_path_target_is_internal(self):
        op = "write_file (.sessions/38458603496005378/agents/m_abc/MEMORY.md)"
        self.assertTrue(core.is_internal_apply("local.workspace.apply", op))

    def test_relative_path_target_is_internal(self):
        self.assertTrue(core.is_internal_apply("local.workspace.apply",
                                               "write_file (scratch/tool-results/x.json)"))

    def test_user_file_still_asks(self):
        self.assertFalse(core.is_internal_apply("local.workspace.apply", "write_file (main.py)"))

    def test_other_tool_still_asks(self):
        self.assertFalse(core.is_internal_apply("local.shell.run", "write_file (MEMORY.md)"))


class BurstApproveCase(unittest.TestCase):
    """一批提示刷出来时，一次点击要把没答的几条都答掉。"""

    def test_one_click_answers_all_outstanding(self):
        runner = core.Runner(make_config(), lambda e: None)
        turn = make_turn(prompts_total=4, prompts_answered=0)
        runner.turn = turn
        self.assertTrue(runner.approve(True))
        enter = b"\r\n" if core.term_io.IS_WIN else b"\n"
        self.assertEqual(turn.term.writes, [(b"y" + enter) * 4])
        self.assertEqual(turn.prompts_answered, 4)

    def test_single_prompt_still_writes_one(self):
        runner = core.Runner(make_config(), lambda e: None)
        turn = make_turn(prompts_total=1, prompts_answered=0)
        runner.turn = turn
        self.assertTrue(runner.approve(True))
        self.assertEqual(turn.prompts_answered, 1)
        self.assertEqual(len(turn.term.writes), 1)

    def test_burst_is_capped(self):
        runner = core.Runner(make_config(), lambda e: None)
        turn = make_turn(prompts_total=999, prompts_answered=0)
        runner.turn = turn
        self.assertTrue(runner.approve(True))
        self.assertEqual(turn.prompts_answered, core.MAX_APPROVAL_BURST)


class WorkspaceDeniedCase(unittest.TestCase):
    def test_denial_is_explained(self):
        turn = make_turn()
        turn.raw_err = ("PERMISSION_DENIED: Permission approval is required for workspace changes.\n"
                        "PARTIAL_FAILURE: 4 of 14 operations failed")
        text = core.Session._workspace_denied(turn)
        self.assertIn("4 of 14 operations failed", text)
        self.assertIn("没有启动", text)

    def test_plain_timeout_is_not_mistaken(self):
        turn = make_turn()
        turn.raw_err = '{"status": "unknown", "error": "timeout"}'
        self.assertEqual(core.Session._workspace_denied(turn), "")


class DefaultConfigCase(unittest.TestCase):
    def test_scaffolding_auto_approved_by_default(self):
        self.assertTrue(core.DEFAULT_CONFIG.get("auto_approve_internal"))

    def test_full_access_timeout_has_floor(self):
        runner = core.Runner(make_config(timeout=150, permission="always_allow"), lambda e: None)
        self.assertEqual(runner.cli_timeout(), core.APPROVAL_TIMEOUT_FLOOR)


if __name__ == "__main__":
    unittest.main()
