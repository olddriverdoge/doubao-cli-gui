# -*- coding: utf-8 -*-
"""0.1.93：回灌轮次上限可在前端配置（浮条「更多」+ GUI 设置页）。"""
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
SERVER = io.open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
BRIDGE = io.open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()
APP = io.open(os.path.join(ROOT, "web", "app.js"), encoding="utf-8").read()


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
        "exec_relay": True,
    })
    config.update(kwargs)
    return config


class RelayLimitConfigCase(unittest.TestCase):
    def test_backend_accepts_relay_limit(self):
        self.assertIn('if "relay_limit" in payload:', SERVER)
        self.assertIn('config["relay_limit"] = value', SERVER)
        self.assertIn("回灌轮次范围 1–200", SERVER)

    def test_state_exposes_limit(self):
        core.CONFIG_DIR = tempfile.mkdtemp(prefix="v93-")
        session = core.Session(make_config(relay_limit=30), lambda e: None)
        self.assertEqual(session.bridge_state()["relayLimit"], 30)
        self.assertEqual(session.snapshot()["config"]["relayLimit"], 30)

    def test_bridge_dock_has_field(self):
        self.assertIn('data-k="relay_limit"', BRIDGE)
        self.assertIn("key === 'relay_limit'", BRIDGE)
        self.assertIn("fill('relay_limit'", BRIDGE)
        self.assertIn("回灌 ' + d.relayCount", BRIDGE)

    def test_gui_settings_has_field(self):
        self.assertIn("回灌轮次上限", APP)
        self.assertIn("relay_limit: Number(relayLimit.value)", APP)


if __name__ == "__main__":
    unittest.main(verbosity=2)
