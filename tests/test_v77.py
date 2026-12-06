# -*- coding: utf-8 -*-
"""0.1.77：页面自报脚本版本（diag/state 直接可查）；
diag 不再被自己的 curl 冒充成「页面还活着」；浮条新增审计弹窗。"""
import io
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402
import server  # noqa: E402

JS = io.open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()
CLI = io.open(os.path.join(ROOT, "scripts", "doubao-gui"), encoding="utf-8").read()
SRV = io.open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()


class ReportVersionCase(unittest.TestCase):
    def test_js_sends_version_header(self):
        self.assertIn("headers['X-Doubao-Bridge-Ver'] = SCRIPT_VERSION;", JS)

    def test_cors_allows_version_header(self):
        allow = SRV.split("Access-Control-Allow-Headers", 1)[1].split(")", 1)[0]
        self.assertIn("X-Doubao-Bridge-Ver", allow)

    def test_note_seen_records_version(self):
        server.WEB_SEEN.update({"at": 0.0, "hits": 0, "url": "", "ua": "", "ver": ""})
        server._web_note_seen({
            "User-Agent": "Mozilla/5.0 Chrome",
            "Referer": "https://www.doubao.com/chat/123",
            "X-Doubao-Bridge-Inst": "abc",
            "X-Doubao-Bridge-Ver": "old-ver",
        })
        snap = server._web_seen_snapshot()
        self.assertEqual(snap["ver"], "old-ver")
        self.assertTrue(snap["alive"])
        self.assertTrue(snap["stale"])

    def test_observer_effect_fixed(self):
        server.WEB_SEEN.update({"at": 0.0, "hits": 0, "url": "", "ua": "", "ver": ""})
        server.WEB_SEEN["at"] = 1.0
        server._web_note_seen({"User-Agent": "curl/8.23.0"})
        self.assertEqual(server.WEB_SEEN["at"], 1.0, "curl 把页面活跃时间冲掉了")
        self.assertGreater(server.WEB_ANY["at"], 1.0, "任何请求仍应记进 WEB_ANY")

    def test_same_version_not_stale(self):
        server.WEB_SEEN.update({"at": 0.0, "hits": 0, "url": "", "ua": "", "ver": ""})
        server._web_note_seen({
            "Referer": "https://www.doubao.com/chat/1",
            "X-Doubao-Bridge-Inst": "i",
            "X-Doubao-Bridge-Ver": core.VERSION,
        })
        self.assertFalse(server._web_seen_snapshot()["stale"])


class CliCase(unittest.TestCase):
    def test_state_prints_page_script(self):
        self.assertIn('print("pageScript', CLI)

    def test_diag_warns_stale(self):
        self.assertIn("页面脚本 %s 落后于服务 %s", CLI)

    def test_diag_marks_missing_version(self):
        self.assertIn("未上报版本(旧脚本)", CLI)


class AuditUiCase(unittest.TestCase):
    def test_audit_chip_exists(self):
        self.assertIn('data-act="audit"', JS)

    def test_audit_click_opens_modal(self):
        self.assertIn("if (act === 'audit')", JS)

    def test_audit_modal_component(self):
        self.assertIn("function ensureAuditModal()", JS)
        self.assertIn("function fillAuditModal()", JS)
        self.assertIn("var AU_ID = 'dbg-audit-modal';", JS)

    def test_audit_renders_rows(self):
        self.assertIn("dbg-au-sec", JS)
        self.assertIn("sendAudit", JS)
        self.assertIn("d.actions", JS)

    def test_audit_escapes_html(self):
        self.assertIn("function esc(", JS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
