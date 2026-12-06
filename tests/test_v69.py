# -*- coding: utf-8 -*-
"""0.1.69：diag 报告页面是否还在轮询；清掉 _list_models 的不可达分支。"""
import io
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAUNCHER = io.open(os.path.join(ROOT, "scripts", "doubao-gui"), encoding="utf-8").read()
SERVER = io.open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()


class DiagPageCase(unittest.TestCase):
    def test_reports_page_seen(self) -> None:
        self.assertIn("还没有页面连上来", LAUNCHER)
        self.assertIn("data.get(\"seen\")", LAUNCHER)

    def test_no_unreachable_tail(self) -> None:
        self.assertNotIn("走到这里说明上面已经 return 过了", SERVER)


if __name__ == "__main__":
    unittest.main(verbosity=2)
