# -*- coding: utf-8 -*-
"""0.1.80：停止命令补 --profile；运行中实时轮询 sessions status 喂浮条。"""
import io
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402

CORE = io.open(os.path.join(ROOT, "core.py"), encoding="utf-8").read()
JS = io.open(os.path.join(ROOT, "web", "app.js"), encoding="utf-8").read()


def make_config(**kwargs):
    config = dict(core.DEFAULT_CONFIG)
    config.update({
        "bin": sys.executable,
        "binArgs": ["tests/mock_doubao.py"],
        "workspace": os.getcwd(),
        "permission": "ask_risky",
        "timeout": 150,
        "profile": "termux",
        "model": "",
    })
    config.update(kwargs)
    return config


class StopProfileCase(unittest.TestCase):
    def test_stop_includes_profile(self):
        """0.1.80：漏带 --profile 时 sessions stop 用默认 profile，未登录直接失败。"""
        tmp = tempfile.mkdtemp(prefix="v80-")
        core.CONFIG_DIR = tmp
        session = core.Session(make_config(profile="termux"), lambda e: None)
        session.conversation_id = "38456728798990594"
        session.run_id = "42"
        session.status = "running"
        session.runner.stop = lambda: True
        session.runner.alive = lambda: False
        captured = {}

        real_run = core.subprocess.run

        def fake_run(argv, **kwargs):
            captured["argv"] = list(argv)

            class Result:
                returncode = 0
                stdout = ""
            return Result()

        core.subprocess.run = fake_run
        try:
            result = session.stop()
        finally:
            core.subprocess.run = real_run
        self.assertTrue(result.get("ok"))
        argv = captured.get("argv") or []
        self.assertIn("--profile", argv)
        self.assertIn("termux", argv)

    def test_stop_source_has_profile_block(self):
        self.assertIn('argv += ["--profile", str(self.config["profile"])]', CORE)


class LivePollCase(unittest.TestCase):
    def session(self):
        tmp = tempfile.mkdtemp(prefix="v80-")
        core.CONFIG_DIR = tmp
        return core.Session(make_config(), lambda e: None)

    def test_poll_live_populates_state(self):
        session = self.session()
        session.status = "running"
        session.conversation_id = "38456728798990594"
        session._live_at = 0.0
        session._cloud_status = lambda rid: {
            "status": "running",
            "progress": "正在读取文件",
            "tasks": {"running": 2, "completed": 1, "failed": 0},
        }
        session._poll_live()
        self.assertEqual(session.live["progress"], "正在读取文件")
        self.assertEqual(session.live["running"], 2)
        self.assertEqual(session.live["completed"], 1)
        self.assertEqual(session.live["status"], "running")

    def test_poll_live_throttled(self):
        session = self.session()
        session.status = "running"
        session.conversation_id = "38456728798990594"
        calls = []
        session._cloud_status = lambda rid: calls.append(1) or {"status": "running"}
        session._poll_live()
        self.assertEqual(len(calls), 1)
        session._poll_live()
        self.assertEqual(len(calls), 1, "5 秒内不应重复查询")

    def test_poll_live_clears_when_idle(self):
        session = self.session()
        session.status = "idle"
        session.live = {"progress": "残留"}
        session._poll_live()
        self.assertEqual(session.live, {})

    def test_bridge_state_exposes_live(self):
        session = self.session()
        session.live = {"progress": "x"}
        self.assertIn("live", session.bridge_state())


class FrontendLiveCase(unittest.TestCase):
    def test_app_reads_live_and_idle(self):
        self.assertIn("state.live = data.live", JS)
        self.assertIn("state.idleFor = data.idleFor", JS)
        self.assertIn('"静默 " + state.idleFor', JS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
