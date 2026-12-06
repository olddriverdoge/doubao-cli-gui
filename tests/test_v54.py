# -*- coding: utf-8 -*-
"""0.1.58：补充信息（CLI clarify / input）能在页面弹窗里回答。"""
import io
import json
import os
import stat
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402
import server  # noqa: E402

JS = io.open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()
PY = io.open(os.path.join(ROOT, "core.py"), encoding="utf-8").read()
SERVER = io.open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()

PENDING = {"items": [{
    "kind": "input",
    "clarifyId": "cl-1",
    "questions": [{"text": "要部署到哪个环境？", "options": ["测试", "预发", "生产"]}],
}]}


def make_cli(tmp: str, body: str, code: int) -> str:
    path = os.path.join(tmp, "fake-cli.sh")
    with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("#!/bin/sh\nprintf '%s\\n' \"$@\" > " + os.path.join(tmp, "args.txt") + "\n" + body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
    return path


class AnswerCase(unittest.TestCase):
    def build(self, body: str = "exit 0", code: int = 0):
        self.tmp = tempfile.mkdtemp(prefix="v54-")
        core.CONFIG_DIR = self.tmp
        cli = make_cli(self.tmp, body, code)
        session = core.Session(
            {"bin": cli, "workspace": self.tmp, "timeout": 60, "bridge_token": "t"},
            lambda event: None,
        )
        session.conversation_id = "38456728798990594"
        session.run_id = "run-1"
        session.pending = json.loads(json.dumps(PENDING))
        session.status = "input"
        session.resumed = []
        session.resume = lambda: (session.resumed.append(1) or {"ok": True})
        return session

    def args(self) -> str:
        with io.open(os.path.join(self.tmp, "args.txt"), encoding="utf-8") as handle:
            return handle.read()

    def test_sends_answer_with_clarify(self) -> None:
        session = self.build()
        result = session.answer(["预发"])
        self.assertTrue(result["ok"])
        sent = self.args()
        self.assertIn("sessions", sent)
        self.assertIn("answer", sent)
        self.assertIn("--clarify", sent)
        self.assertIn("cl-1", sent)
        self.assertIn("--answer", sent)
        self.assertIn("预发", sent)
        self.assertIn("--run", sent)
        self.assertEqual(session.resumed, [1])
        self.assertIsNone(session.pending)

    def test_unknown_subcommand_keeps_questions(self) -> None:
        session = self.build(body="echo \"error: unknown command 'answer'\" >&2\nexit 2\n", code=2)
        result = session.answer(["预发"])
        self.assertFalse(result["ok"])
        self.assertTrue(result["needsApp"])
        self.assertTrue(result["kept"])
        self.assertIsNotNone(session.pending)
        self.assertEqual(session.resumed, [])

    def test_empty_answer_rejected(self) -> None:
        session = self.build()
        self.assertFalse(session.answer(["  "])["ok"])

    def test_no_pending_rejected(self) -> None:
        session = self.build()
        session.pending = None
        self.assertFalse(session.answer(["x"])["ok"])

    def test_resume_failure_keeps_pending(self) -> None:
        session = self.build()
        session.resume = lambda: {"ok": False, "error": "已有任务在跑"}
        result = session.answer(["预发"])
        self.assertTrue(result["ok"])
        self.assertFalse(result["following"])
        self.assertIsNotNone(session.pending)


class HttpCase(unittest.TestCase):
    def setUp(self) -> None:
        core.CONFIG_DIR = tempfile.mkdtemp(prefix="v54h-")
        self.session = core.Session({"bin": "/bin/true", "workspace": core.CONFIG_DIR,
                                     "timeout": 10, "bridge_token": "tok"}, lambda e: None)
        self.seen = {}

        def fake_answer(texts, clarify_id=""):
            self.seen["texts"] = texts
            self.seen["clarify"] = clarify_id
            return {"ok": True, "answered": True}

        self.session.answer = fake_answer
        server.Handler.session = self.session
        server.Handler.broker = server.Broker()
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    def post(self, payload: dict) -> dict:
        from urllib.request import Request, urlopen
        req = Request("http://127.0.0.1:%d/api/web/answer" % self.port,
                      data=json.dumps(payload).encode("utf-8"), method="POST")
        req.add_header("X-Doubao-Bridge", "tok")
        req.add_header("content-type", "application/json")
        with urlopen(req, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))

    def test_answers_are_forwarded(self) -> None:
        body = self.post({"clarifyId": "cl-1", "answers": ["预发"]})
        self.assertTrue(body["ok"])
        self.assertEqual(self.seen["texts"], ["预发"])
        self.assertEqual(self.seen["clarify"], "cl-1")

    def test_single_string_answer(self) -> None:
        self.post({"answer": "生产"})
        self.assertEqual(self.seen["texts"], ["生产"])


class ScriptCase(unittest.TestCase):
    def test_modal_and_endpoint(self) -> None:
        self.assertIn("function ensureInputModal()", JS)
        self.assertIn("function paintInputModal(d)", JS)
        self.assertIn("'/api/web/answer'", JS)
        self.assertIn("data-ask=\"submit\"", JS)

    def test_options_are_clickable(self) -> None:
        self.assertIn("dbg-opt", JS)
        self.assertIn("data-val", JS)

    def test_pending_exposed(self) -> None:
        self.assertIn('"canAnswer": bool(self.pending)', PY)
        self.assertIn('/api/web/answer', SERVER)


if __name__ == "__main__":
    unittest.main(verbosity=2)
