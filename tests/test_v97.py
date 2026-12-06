# -*- coding: utf-8 -*-
"""0.1.97：task_unavailable（读快照单次超 10 秒）按可接管处理，不误判成失败。"""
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
        "permission": "always_allow",
        "timeout": 900,
        "profile": "termux",
        "model": "",
    })
    config.update(kwargs)
    return config


def make_session(**kwargs):
    core.CONFIG_DIR = tempfile.mkdtemp(prefix="v97-")
    session = core.Session(make_config(exec_relay=True, runtime="cloud", **kwargs), lambda e: None)
    session.conversation_id = "38454051142355970"
    session.run_id = ""
    session.auto_resume = 0
    session._cloud_latest_run = lambda: {}
    session._add_message = lambda role, text: None
    session._act = lambda kind: None
    return session


def make_turn(error, run_id):
    turn = core.Turn(argv=["x"], label="send")
    turn.error = error
    turn.result = None
    turn.conversation_id = "38454051142355970"
    turn.run_id = run_id
    turn.stopped = False
    return turn


class TaskUnavailableCase(unittest.TestCase):
    def test_plain_task_unavailable_is_resumable(self):
        """error 里只有 task_unavailable、没有 timeout 字样，也要接管。"""
        session = make_session()
        calls = []
        session._schedule_auto_resume = lambda reason: calls.append(reason)
        session._finish(make_turn("task_unavailable", "63911697509951234"))
        self.assertEqual(len(calls), 1)
        self.assertIn("task_unavailable", calls[0])
        self.assertIsNone(session.last_error)

    def test_without_run_id_reports_cause(self):
        session = make_session()
        session._finish(make_turn("task_unavailable", ""))
        text = (session.last_error or {}).get("text") or ""
        self.assertIn("task_unavailable", text)
        self.assertIn("10 秒", text)
        self.assertEqual(session.status, "error")

    def test_message_survives_finalize(self):
        payload = {
            "error": "task_unavailable",
            "message": "Could not confirm task state; the task was not cancelled. "
                       "The operation was aborted due to timeout",
        }

        class Fake:
            _extract_json = staticmethod(lambda text: payload)
            _reply_text = staticmethod(core.Runner._reply_text)

            def on_event(self, *a, **k):
                pass

        turn = make_turn("", "")
        turn.stdout_buf = "{}"
        turn.merged_buf = ""
        turn.merged_stream = False
        turn.term = None
        turn.exit_code = 0
        turn.raw_err = ""
        core.Runner._finalize(Fake(), turn)
        self.assertIn("Could not confirm task state", turn.error)


if __name__ == "__main__":
    unittest.main(verbosity=2)
