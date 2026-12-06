# -*- coding: utf-8 -*-
"""0.1.95：执行模式（exec_relay）可在前端切；超时文案点破「本机 runtime」。"""
import io
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402

BRIDGE = io.open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()
APP = io.open(os.path.join(ROOT, "web", "app.js"), encoding="utf-8").read()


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


class ExecModeUiCase(unittest.TestCase):
    def test_bridge_has_switch(self):
        self.assertIn('data-k="exec_relay"', BRIDGE)
        self.assertIn("key === 'exec_relay'", BRIDGE)
        self.assertIn("fill('exec_relay'", BRIDGE)
        self.assertIn("d.runtime === 'cloud'", BRIDGE)

    def test_gui_has_switch(self):
        self.assertIn("执行模式", APP)
        self.assertIn("exec_relay: runtimeSel.value", APP)


class TimeoutHintCase(unittest.TestCase):
    def test_local_runtime_timeout_mentions_mode(self):
        core.CONFIG_DIR = tempfile.mkdtemp(prefix="v95-")
        session = core.Session(make_config(), lambda e: None)
        session.conversation_id = "38458603496005378"
        session.run_id = ""
        session.auto_resume = 0
        session._cloud_latest_run = lambda: {}
        session._add_message = lambda role, text: None
        session._act = lambda kind: None
        turn = core.Turn(argv=["x"], label="send")
        turn.error = "CLI 超时（timeout）"
        turn.result = None
        turn.conversation_id = "38458603496005378"
        turn.run_id = ""
        turn.stopped = False
        session._finish(turn)
        text = (session.last_error or {}).get("text") or ""
        self.assertIn("本机 runtime", text)
        self.assertIn("执行模式", text)

    def test_relay_mode_has_no_mode_hint(self):
        core.CONFIG_DIR = tempfile.mkdtemp(prefix="v95-")
        session = core.Session(make_config(exec_relay=True, runtime="cloud"), lambda e: None)
        session.conversation_id = "38458603496005378"
        session.run_id = ""
        session.auto_resume = 0
        session._cloud_latest_run = lambda: {}
        session._add_message = lambda role, text: None
        session._act = lambda kind: None
        turn = core.Turn(argv=["x"], label="send")
        turn.error = "CLI 超时（timeout）"
        turn.result = None
        turn.conversation_id = "38458603496005378"
        turn.run_id = ""
        turn.stopped = False
        session._finish(turn)
        text = (session.last_error or {}).get("text") or ""
        self.assertNotIn("本机 runtime", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
