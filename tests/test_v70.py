# -*- coding: utf-8 -*-
"""0.1.70：「本轮都允许」只能是内存态，任何路径都不许写进配置。"""
import io
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402


def _session(tmp):
    core.CONFIG_DIR = os.path.join(tmp, "conf")
    os.makedirs(core.CONFIG_DIR, exist_ok=True)
    cfg = {"bin": "/bin/true", "workspace": tmp, "auto_approve": []}
    return core.Session(cfg, lambda event: None)


class TurnAllowCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="v70-")
        self.old = core.CONFIG_DIR
        core.CONFIG_DIR = os.path.join(self.tmp, "conf")
        os.makedirs(core.CONFIG_DIR, exist_ok=True)
        self.session = core.Session({"bin": "/bin/true", "workspace": self.tmp,
                                     "auto_approve": []}, lambda event: None)

    def tearDown(self):
        core.CONFIG_DIR = self.old

    def test_turn_scope_does_not_touch_config(self):
        self.session.approval = {"tool": "Bash", "operation": "x"}
        self.session.runner.approve = lambda allowed: True
        self.session.approve(True, "turn")
        self.assertEqual(self.session.config.get("auto_approve"), [])
        self.assertTrue(self.session.turn_allow_all)

    def test_finish_resets(self):
        self.session.turn_allow_all = True
        self.session._finish(core.Turn(argv=[], label="x"))
        self.assertFalse(self.session.turn_allow_all)

    def test_save_config_then_reload_has_no_star(self):
        self.session.turn_allow_all = True
        core.save_config(self.session.config)
        raw = io.open(os.path.join(core.CONFIG_DIR, "config.json"), encoding="utf-8").read()
        self.assertNotIn('"*"', raw)

    def test_poisoned_config_is_cleaned(self):
        io.open(os.path.join(core.CONFIG_DIR, "config.json"), "w", encoding="utf-8").write(
            json.dumps({"auto_approve": ["*"]})
        )
        self.assertEqual(core.load_config().get("auto_approve"), [])


class HintCase(unittest.TestCase):
    def test_refusal_mentions_run_and_force(self):
        text = io.open(os.path.join(ROOT, "core.py"), encoding="utf-8").read()
        self.assertIn("重发强制接管", text)
        self.assertIn("autoAllowTurn", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
