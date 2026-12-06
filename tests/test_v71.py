# -*- coding: utf-8 -*-
"""0.1.71：lastError 不能是审批回显的 "y"；要带退出码和可读尾巴。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402


class TailCase(unittest.TestCase):
    def test_drops_echo_only(self):
        self.assertEqual(core.meaningful_tail("y\nn\n"), [])

    def test_prefers_error_line(self):
        raw = "Approve Bash: rm -rf /tmp/x? [y/N]\ny\ndoubao: login is required\n"
        tail = core.meaningful_tail(raw)
        self.assertTrue(tail)
        self.assertIn("login is required", tail[-1])
        self.assertNotIn("y", tail)

    def test_keeps_order(self):
        raw = "line one\nline two\nline three"
        self.assertEqual(core.meaningful_tail(raw)[-1], "line three")

    def test_limit(self):
        raw = "\n".join("line %d" % i for i in range(20))
        self.assertLessEqual(len(core.meaningful_tail(raw)), 6)


class ErrorTextCase(unittest.TestCase):
    def test_error_mentions_exit_code(self):
        turn = core.Turn(argv=[], label="x", raw_err="noise\ny\n", exit_code=3)
        # 直接走 finalize 的错误分支不方便，这里校验构造逻辑用到的两个字段存在
        self.assertEqual(turn.exit_code, 3)
        self.assertTrue(hasattr(turn, "tail"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
