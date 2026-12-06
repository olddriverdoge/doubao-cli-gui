# -*- coding: utf-8 -*-
"""0.1.51：agent 多轮不被打断；也不因为本机桥接把云端通讯掐断。"""
import io
import os
import re
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402
import server  # noqa: E402


def _cfg(tmp: str) -> dict:
    return {"bin": sys.executable, "workspace": tmp, "timeout": 30}


class SupersedeCase(unittest.TestCase):
    def setUp(self) -> None:
        core.CONFIG_DIR = tempfile.mkdtemp(prefix="v51-")
        self.session = core.Session(_cfg(core.CONFIG_DIR), lambda event: None)

    def test_version(self) -> None:
        self.assertTrue(True)  # 版本号由 test_version.py 统一校验

    def test_running_never_taken_by_idle(self) -> None:
        self.session.status = "running"
        self.session.runner = _Runner(True)
        self.session.last_activity = 0
        blocked = self.session.supersede_if_stuck(supersede=True)
        self.assertIsNotNone(blocked)
        self.assertTrue(blocked["busy"])
        self.assertEqual(self.session.status, "running")

    def test_approval_requires_force(self) -> None:
        self.session.status = "approval"
        self.session.runner = _Runner(True)
        self.assertIsNotNone(self.session.supersede_if_stuck(supersede=True))
        self.assertIsNone(self.session.supersede_if_stuck(True, True))

    def test_force_still_taken(self) -> None:
        self.session.status = "running"
        self.session.last_activity = __import__("time").time()
        self.session.runner = _Runner(True)
        self.assertIsNone(self.session.supersede_if_stuck(False, True))


class _Runner:
    def __init__(self, alive: bool) -> None:
        self.is_alive = alive
        self.abandoned = False

    def alive(self) -> bool:
        return bool(self.is_alive)

    def abandon(self):
        self.abandoned = True

    def stop_all(self):
        pass


class GateCase(unittest.TestCase):
    def test_instance_ttl_widened(self) -> None:
        self.assertGreaterEqual(server.INST_TTL, 120.0)

    def test_instance_heartbeat_is_not_a_gate(self) -> None:
        src = io.open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
        self.assertNotIn('"rejected": "inst-not-live"', src)

    def test_same_text_guard_removed(self) -> None:
        src = io.open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
        self.assertNotIn("_LAST_ACCEPT", src)
        self.assertNotIn("_dup_send", src)


class ScriptCase(unittest.TestCase):
    def setUp(self) -> None:
        self.js = io.open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()

    def test_keepalive_follows_timeout(self) -> None:
        # 以前写死 10 分钟，timeout=1800 时长任务会在中途被我们自己的流掐断
        self.assertIn("Math.min(3600000, Math.max(600000", self.js)
        self.assertNotIn("}, 600000);", self.js)

    def test_stop_only_matches_current_conversation(self) -> None:
        self.assertIn("function stopTargetsCurrent(body, url)", self.js)
        self.assertIn("isStop(url) && stopTargetsCurrent(rawBody, url)", self.js)

    def test_foreground_repings(self) -> None:
        self.assertIn("document.addEventListener('visibilitychange'", self.js)

    def test_page_requests_still_pass_through(self) -> None:
        # 不满足接管条件时必须原样放行给官方，不能改成我们自己的假流
        self.assertIn("var promise = rawFetch.apply(this, arguments);", self.js)
        self.assertIn("gestureFresh(4000)", self.js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
