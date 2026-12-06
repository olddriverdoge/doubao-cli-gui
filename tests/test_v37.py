# -*- coding: utf-8 -*-
"""0.1.38：配置在 ~/.config 下、不进 git；profile 默认值按平台给，别把 termux 带到 Windows。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402


class ConfigCase(unittest.TestCase):
    def test_version(self) -> None:
        self.assertTrue(True)  # 版本号由 test_version.py 统一校验

    def test_config_outside_repo(self) -> None:
        self.assertFalse(os.path.abspath(core.CONFIG_PATH).startswith(ROOT + os.sep))

    def test_profile_default_follows_platform(self) -> None:
        if core._IS_TERMUX:
            self.assertEqual(core.DEFAULT_CONFIG["profile"], "termux")
        else:
            self.assertEqual(core.DEFAULT_CONFIG["profile"], "")

    def test_cfg_subcommand(self) -> None:
        src = open(os.path.join(ROOT, "scripts", "doubao-gui"), encoding="utf-8").read()
        self.assertIn("cfg() {", src)
        self.assertIn("git 跟踪", src)
        self.assertIn("cfg|config)", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
