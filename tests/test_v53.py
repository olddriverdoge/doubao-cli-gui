# -*- coding: utf-8 -*-
"""0.1.61：CLI 内部审批必须在页面弹窗里问人；官方前端只作兜底。"""
import io
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
import sys
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402

JS = io.open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()
PY = io.open(os.path.join(ROOT, "core.py"), encoding="utf-8").read()
SERVER = io.open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()


class ParseCase(unittest.TestCase):
    def setUp(self) -> None:
        self.runner = object.__new__(core.Runner)

    def test_parse_has_detail_and_id(self) -> None:
        text = ("[local runtime: write; medium] Approve Bash: npm run build; "
                "writes into ./dist? [y/N]")
        info = self.runner._parse_approval(text)
        self.assertEqual(info["tool"], "Bash")
        self.assertIn("npm run build", info["operation"])
        self.assertEqual(info["risk"], "medium")
        self.assertEqual(info["permission"], "write")
        self.assertIn("npm run build", info["detail"])
        self.assertTrue(info["id"])

    def test_parse_fallback_detail(self) -> None:
        info = self.runner._parse_approval("some noise\nApprove Write: /tmp/a.txt; done? [y/N]")
        self.assertTrue(info["detail"])
        self.assertTrue(info["tool"])

    def test_full_access_flagged(self) -> None:
        info = self.runner._parse_approval("Enable FullAccess for this turn? [y/N]")
        self.assertTrue(info["full_access"])


class ApproveContractCase(unittest.TestCase):
    def test_approve_reports_what_happened(self) -> None:
        for token in ('"allowed": bool(allowed)', '"scope": scope', '"status": self.status'):
            self.assertIn(token, PY)

    def test_web_approve_passes_scope(self) -> None:
        self.assertIn('str(payload.get("scope") or "once")', SERVER)


class ScriptCase(unittest.TestCase):
    def test_modal_exists(self) -> None:
        self.assertIn("function ensureApprovalModal()", JS)
        self.assertIn("function paintApprovalModal(d)", JS)
        self.assertIn("paintApprovalModal(S.data);", JS)

    def test_choices(self) -> None:
        for act in ("once", "turn", "deny"):
            self.assertIn('data-ap="%s"' % act, JS)
        # 「始终允许」会永久静音后续审批，和新方向冲突，弹窗里不给
        self.assertNotIn('data-ap="always"', JS)

    def test_dismiss_is_not_deny(self) -> None:
        head = JS[JS.index("function ensureApprovalModal()"):JS.index("function hideApprovalModal()")]
        self.assertIn("S.ackApproval = key;", head)
        self.assertIn("'已收起审批提示", JS)

    def test_modal_shows_even_when_dock_collapsed(self) -> None:
        # paint 一开始就画弹窗，不经过 collapsed 分支
        head = JS[JS.index("function paint() {"):JS.index("function paint() {") + 700]
        self.assertIn("paintApprovalModal(S.data);", head)
        self.assertTrue(head.index("paintApprovalModal(S.data);") < head.index("dock.className"))

    def test_official_approve_not_intercepted(self) -> None:
        # 官方前端的审批请求原样放行（我们只拦聊天发送/流）
        hook = JS[JS.index("var rawFetch"):JS.index("function takeover")]
        self.assertNotIn("approve", hook)


if __name__ == "__main__":
    unittest.main(verbosity=2)
