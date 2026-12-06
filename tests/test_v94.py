# -*- coding: utf-8 -*-
"""0.1.94：超时后本地没 runId 时，去云端补；补不到就别让人找不存在的「续等」。"""
import os
import sys
import tempfile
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
        "timeout": 900,
        "profile": "termux",
        "model": "",
        "exec_relay": True,
    })
    config.update(kwargs)
    return config


class TimeoutResumeCase(unittest.TestCase):
    def session(self):
        core.CONFIG_DIR = tempfile.mkdtemp(prefix="v94-")
        session = core.Session(make_config(), lambda e: None)
        session.conversation_id = "38458603496005378"
        session.run_id = ""
        session.status = "running"
        session.auto_resume = 0
        session.resumed = []
        session._schedule_auto_resume = lambda reason: session.resumed.append(reason)
        session._add_message = lambda role, text: None
        session._act = lambda kind: None
        return session

    def turn(self, error):
        turn = core.Turn(argv=["x"], label="send")
        turn.error = error
        turn.result = None
        turn.conversation_id = "38458603496005378"
        turn.run_id = ""
        turn.stopped = False
        return turn

    def test_cloud_running_fills_run_id(self):
        session = self.session()
        session._cloud_latest_run = lambda: {"runId": "63896985942760194", "status": "running"}
        session._finish(self.turn("CLI 超时（timeout）"))
        self.assertEqual(session.run_id, "63896985942760194")
        self.assertTrue(session.resumed, "云端还在跑应能续等（自动或按钮）")

    def test_cloud_done_says_resend(self):
        session = self.session()
        session._cloud_latest_run = lambda: {"runId": "42", "status": "completed"}
        session._finish(self.turn("CLI 超时（timeout）"))
        self.assertEqual(session.run_id, "")
        self.assertEqual(session.status, "error")
        text = (session.last_error or {}).get("text") or ""
        self.assertIn("已经结束", text)
        self.assertNotIn("续等", text)

    def test_cloud_empty_says_resend(self):
        session = self.session()
        session._cloud_latest_run = lambda: {}
        session._finish(self.turn("CLI 超时（timeout）"))
        self.assertEqual(session.status, "error")
        text = (session.last_error or {}).get("text") or ""
        self.assertIn("查不到这一轮", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
