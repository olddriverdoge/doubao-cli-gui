# -*- coding: utf-8 -*-
"""0.1.38：单测必须跑在临时配置目录里，不许写真实 ~/.config。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402


class SandboxCase(unittest.TestCase):
    def test_runner_sets_xdg(self) -> None:
        src = open(os.path.join(ROOT, "tests", "run_tests.py"), encoding="utf-8").read()
        self.assertIn('os.environ["XDG_CONFIG_HOME"] = SANDBOX', src)
        self.assertIn("tempfile.mkdtemp", src)

    def test_before_core_import(self) -> None:
        src = open(os.path.join(ROOT, "tests", "run_tests.py"), encoding="utf-8").read()
        self.assertLess(src.index('os.environ["XDG_CONFIG_HOME"]'), src.index("if __name__"))

    def test_config_outside_repo(self) -> None:
        self.assertFalse(os.path.abspath(core.CONFIG_PATH).startswith(ROOT + os.sep))


if __name__ == "__main__":
    unittest.main(verbosity=2)
