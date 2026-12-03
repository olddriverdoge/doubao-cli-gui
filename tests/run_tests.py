#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跑全部单测，并把配置目录切到临时目录。

0.1.38：以前直接 `python3 -m unittest discover -s tests` 时，用例里的
`core.save_config()` 写的是真实的 ~/.config/doubao-cli-gui/config.json。
Windows 上那份配置就是这么被覆盖成 bin=missing-cli、token=test-token-0180 的。

这里在 import core 之前把 XDG_CONFIG_HOME 指到临时目录，跑完即弃。
用法：python3 tests/run_tests.py
"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.join(ROOT, "tests")
for path in (ROOT, TESTS):
    if path not in sys.path:
        sys.path.insert(0, path)

SANDBOX = tempfile.mkdtemp(prefix="dbg-test-cfg-")
os.environ["XDG_CONFIG_HOME"] = SANDBOX

if __name__ == "__main__":
    print("测试配置目录：%s（真实配置不会被动）" % SANDBOX)
    program = unittest.main(
        module=None,
        argv=["run_tests", "discover", "-s", TESTS, "-p", "test_*.py"],
        exit=False,
    )
    sys.exit(0 if program.result.wasSuccessful() else 1)
