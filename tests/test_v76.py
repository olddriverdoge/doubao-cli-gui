# -*- coding: utf-8 -*-
"""0.1.76：脚本版本落后要常驻提示；真机一条命令看全量状态。"""
import io
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402

JS = io.open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()
CLI = io.open(os.path.join(ROOT, "scripts", "doubao-gui"), encoding="utf-8").read()


class ScriptStaleCase(unittest.TestCase):
    def test_poll_checks_script_version(self):
        # 不再只在「离线恢复」时提示一次；每次轮询都比对
        self.assertIn("S.scriptStale = !!(serverVer", JS)

    def test_warn_hints_refresh_and_reinject(self):
        self.assertIn("刷新豆包页面并重新注入一次", JS)

    def test_meta_shows_stale_script(self):
        self.assertIn("脚本旧 ' + SCRIPT_VERSION", JS)


class StateCommandCase(unittest.TestCase):
    def test_state_subcommand_exists(self):
        self.assertIn("state_dump()", CLI)
        self.assertIn("  state)\n    state_dump", CLI)

    def test_state_prints_actions_and_audit(self):
        self.assertIn('print("actions")', CLI)
        self.assertIn('print("sendAudit")', CLI)

    def test_usage_mentions_state(self):
        self.assertIn("doubao-gui state", CLI)


if __name__ == "__main__":
    unittest.main(verbosity=2)
