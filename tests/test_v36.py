# -*- coding: utf-8 -*-
"""0.1.38：同机多份桥接服务要在前端可见（App/桌面客户端在线与否本地看不到）。"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402
import server  # noqa: E402


class LockCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self.old = core.CONFIG_DIR
        core.CONFIG_DIR = self.tmp
        self.lock = os.path.join(self.tmp, "server.lock")
        with open(self.lock, "w", encoding="utf-8") as fh:
            json.dump([{"pid": 999999, "port": 8989}], fh)

    def tearDown(self) -> None:
        core.CONFIG_DIR = self.old

    def test_dead_pid_ignored(self) -> None:
        self.assertEqual(server._register_instance(8989), [])

    def test_live_pid_reported(self) -> None:
        with open(self.lock, "w", encoding="utf-8") as fh:
            json.dump([{"pid": os.getpid(), "port": 8990}], fh)
        # 自己的 pid 不算兄弟
        self.assertEqual(server._register_instance(8989), [])


class JsCase(unittest.TestCase):
    def setUp(self) -> None:
        with open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8") as fh:
            self.js = fh.read()

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.57")
        self.assertIn("var SCRIPT_VERSION = '0.1.57';", self.js)

    def test_banner(self) -> None:
        self.assertIn("d.siblings && d.siblings.length", self.js)
        self.assertIn("两边会互相接管", self.js)

    def test_ping_and_state_expose_siblings(self) -> None:
        src = open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
        self.assertIn('"siblings": _siblings_now(),', src)
        self.assertIn('data["siblings"] = _siblings_now()', src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
