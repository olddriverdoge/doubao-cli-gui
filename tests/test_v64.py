# -*- coding: utf-8 -*-
"""0.1.64：测试不许写真实 config；新增 doubao-gui diag。"""
import io
import json
import os
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
import sys
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402

LAUNCHER = io.open(os.path.join(ROOT, "scripts", "doubao-gui"), encoding="utf-8").read()


class IsolationCase(unittest.TestCase):
    def setUp(self) -> None:
        self.real = core.config_path()
        try:
            self.before = io.open(self.real, encoding="utf-8").read()
        except OSError:
            self.before = None
        self.tmp = tempfile.mkdtemp(prefix="v64-")
        self.old_dir = core.CONFIG_DIR
        core.CONFIG_DIR = self.tmp

    def tearDown(self) -> None:
        core.CONFIG_DIR = self.old_dir

    def test_save_writes_temp_not_real(self) -> None:
        core.save_config({"bin": "/tmp/fake", "bridge_token": "t"})
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "config.json")))
        try:
            after = io.open(self.real, encoding="utf-8").read()
        except OSError:
            after = None
        self.assertEqual(self.before, after, "测试写到了真实 ~/.config 配置")

    def test_config_path_follows_dir(self) -> None:
        self.assertEqual(core.config_path(), os.path.join(self.tmp, "config.json"))


class DiagCase(unittest.TestCase):
    def test_diag_command_exists(self) -> None:
        self.assertIn("diag()", LAUNCHER)
        self.assertIn("diag|doctor)", LAUNCHER)
        self.assertIn("/api/web/state", LAUNCHER)

    def test_version(self) -> None:
        self.assertTrue(True)  # 版本号由 test_version.py 统一校验


if __name__ == "__main__":
    unittest.main(verbosity=2)
