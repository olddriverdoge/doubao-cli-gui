# -*- coding: utf-8 -*-
"""0.1.79：answer_via_send 可选降级；安装器默认分支修正；兼容性声明。"""
import io
import json
import os
import stat
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402
import server  # noqa: E402

JS = io.open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()
CLI = io.open(os.path.join(ROOT, "install.sh"), encoding="utf-8").read()
SRV = io.open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
README = io.open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()

PENDING = {"items": [{
    "kind": "input",
    "clarifyId": "cl-1",
    "questions": [{"text": "部署到哪个环境？", "options": ["测试", "预发"]}],
}]}


def make_cli(tmp: str, body: str, code: int) -> str:
    path = os.path.join(tmp, "fake-cli.sh")
    with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("#!/bin/sh\nprintf '%s\\n' \"$@\" > " + os.path.join(tmp, "args.txt") + "\n" + body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
    return path


class AnswerViaSendCase(unittest.TestCase):
    def build(self, via_send=False):
        self.tmp = tempfile.mkdtemp(prefix="v79-")
        core.CONFIG_DIR = self.tmp
        cli = make_cli(self.tmp, "echo \"error: unknown command 'answer'\" >&2\nexit 2\n", 2)
        session = core.Session(
            {"bin": cli, "workspace": self.tmp, "timeout": 60, "bridge_token": "t",
             "answer_via_send": via_send},
            lambda event: None,
        )
        session.conversation_id = "38456728798990594"
        session.run_id = "run-1"
        session.pending = json.loads(json.dumps(PENDING))
        session.status = "input"
        session.resumed = []
        session.resume = lambda: (session.resumed.append(1) or {"ok": True})
        session.sent = []
        session.send = lambda text: (session.sent.append(text) or {"ok": True, "runId": "run-2"})
        return session

    def test_off_by_default_keeps_needsapp(self):
        session = self.build(via_send=False)
        result = session.answer(["预发"])
        self.assertFalse(result["ok"])
        self.assertTrue(result["needsApp"])
        self.assertEqual(session.sent, [])
        self.assertIsNotNone(session.pending)

    def test_via_send_falls_back(self):
        session = self.build(via_send=True)
        result = session.answer(["预发"])
        self.assertTrue(result["ok"])
        self.assertTrue(result.get("viaSend"))
        self.assertEqual(session.sent, ["预发"])
        self.assertIsNone(session.pending)

    def test_via_send_failure_restores_pending(self):
        session = self.build(via_send=True)
        session.send = lambda text: {"ok": False, "error": "上一轮还没结束"}
        result = session.answer(["预发"])
        self.assertFalse(result["ok"])
        self.assertTrue(result["needsApp"])
        self.assertTrue(result["kept"])
        self.assertIsNotNone(session.pending, "送不出去要把问题放回去")


class ConfigSurfaceCase(unittest.TestCase):
    def test_server_accepts_key(self):
        self.assertIn('"answer_via_send" in payload', SRV)

    def test_bridge_state_exposes(self):
        self.assertIn('"answer_via_send": bool(self.config.get("answer_via_send"))',
                      io.open(os.path.join(ROOT, "core.py"), encoding="utf-8").read())

    def test_drawer_row(self):
        self.assertIn('data-k="answer_via_send"', JS)
        self.assertIn("用新消息续答", JS)

    def test_change_converts_bool(self):
        self.assertIn("|| key === 'answer_via_send') value = value === '1';", JS)


class InstallerBranchCase(unittest.TestCase):
    def test_default_branch_is_feature(self):
        self.assertIn('BRANCH="${DOUBAO_GUI_BRANCH:-feat/login-ui}"', CLI)

    def test_readme_one_liner_matches(self):
        self.assertIn("/feat/login-ui/install.sh | bash", README)

    def test_readme_compat_statement(self):
        self.assertIn("兼容性声明", README)
        self.assertIn("0.23.x", README)


if __name__ == "__main__":
    unittest.main(verbosity=2)
