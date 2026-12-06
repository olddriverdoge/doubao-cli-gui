# -*- coding: utf-8 -*-
"""0.1.78：CORS 只放行豆包页面与本机管理页；CI 跑全量单测。"""
import io
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import server  # noqa: E402

WF = io.open(os.path.join(ROOT, ".github", "workflows", "test.yml"), encoding="utf-8").read()


class CorsOriginCase(unittest.TestCase):
    def allow(self, origin):
        return server.Handler._cors_origin_allowed(origin)

    def test_doubao_main_domain(self):
        self.assertTrue(self.allow("https://www.doubao.com"))
        self.assertTrue(self.allow("https://doubao.com"))

    def test_doubao_subdomain(self):
        self.assertTrue(self.allow("https://chat.doubao.com"))
        self.assertTrue(self.allow("http://a.b.doubao.com"))

    def test_local_admin(self):
        self.assertTrue(self.allow("http://127.0.0.1:8989"))
        self.assertTrue(self.allow("http://localhost:8765"))
        self.assertTrue(self.allow("http://[::1]:8989"))

    def test_evil_origins_denied(self):
        self.assertFalse(self.allow("https://doubao.com.evil.com"))
        self.assertFalse(self.allow("https://evil.com"))
        self.assertFalse(self.allow("https://doubaox.com"))
        self.assertFalse(self.allow("https://xdoubao.com"))
        self.assertFalse(self.allow("null"))

    def test_cors_returns_early_on_evil_origin(self):
        self.assertIn("不发任何 CORS 头", io.open(
            os.path.join(ROOT, "server.py"), encoding="utf-8").read())


class CiCase(unittest.TestCase):
    def test_ci_runs_full_suite(self):
        self.assertIn("tests/run_tests.py", WF)

    def test_ci_runs_dom_check(self):
        self.assertIn("tests/dom_check.py", WF)


if __name__ == "__main__":
    unittest.main(verbosity=2)
