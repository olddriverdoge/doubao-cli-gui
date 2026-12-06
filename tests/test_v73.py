# -*- coding: utf-8 -*-
"""0.1.73：状态里要能看出「多久没输出了」，页面才分得清卡住和还在跑。"""
import os
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402


def make_config():
    config = dict(core.DEFAULT_CONFIG)
    config.update({"bin": sys.executable, "binArgs": ["tests/mock_doubao.py"],
                   "workspace": os.getcwd(), "timeout": 600, "profile": ""})
    return config


class IdleCase(unittest.TestCase):
    def make(self, status):
        session = core.Session(make_config(), lambda e: None)
        session.status = status
        session.logs = ["Approve Bash: ls? [y/N]", "工具返回 12 行"]
        now = time.time()
        session.log_ts = [now - 30, now - 12]
        session.started_at = now - 100
        session.last_output_at = now - 12
        return session, now

    def test_running_reports_quiet_seconds(self):
        session, now = self.make("running")
        snap = session.snapshot()
        self.assertGreaterEqual(snap["idleFor"], 10)
        self.assertLessEqual(snap["idleFor"], 14)
        self.assertEqual(snap["lastOutput"], "工具返回 12 行")

    def test_idle_has_no_quiet_counter(self):
        session, _ = self.make("idle")
        self.assertEqual(session.snapshot()["idleFor"], 0)

    def test_log_timestamps_are_seconds(self):
        session, now = self.make("running")
        snap = session.snapshot()
        self.assertEqual(len(snap["logTs"]), 2)
        for value in snap["logTs"]:
            self.assertIsInstance(value, int)
            self.assertLessEqual(value, int(now))


class LogAppendCase(unittest.TestCase):
    def test_log_event_stamps_time(self):
        session = core.Session(make_config(), lambda e: None)
        session.logs_t0 = 0
        session._on_runner("log", {"text": "启动 local runtime"})
        self.assertEqual(session.logs[-1], "启动 local runtime")
        self.assertEqual(len(session.log_ts), len(session.logs))
        self.assertGreater(session.last_output_at, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
