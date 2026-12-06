# -*- coding: utf-8 -*-
"""0.1.43：只认用户点击——手势令牌 + 一次性 intent，静默调用发不出去。"""
import json
import os
import sys
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402
import server  # noqa: E402

TOKEN = "0123456789abcdef"
INST = "inst-v43"


def _cfg(tmp: str) -> dict:
    return {"bin": os.path.join(tmp, "missing-cli"), "workspace": tmp,
            "timeout": 20, "bridge_token": TOKEN}


class IntentGateCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.mkdtemp(prefix="v43-")
        core.CONFIG_DIR = cls.tmp
        cls.session = core.Session(_cfg(cls.tmp), lambda event: None)
        server.Handler.session = cls.session
        server.Handler.broker = server.Broker()
        cls.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.httpd.daemon_threads = True
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def headers(self) -> dict:
        return {"X-Doubao-Bridge": TOKEN,
                "X-Doubao-Bridge-Source": "userscript",
                "X-Doubao-Bridge-Inst": INST}

    def call(self, path: str, body=None, headers: dict = None) -> tuple:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = Request(f"http://127.0.0.1:{self.port}{path}", data=data,
                          method="POST" if data else "GET")
        request.add_header("Content-Type", "application/json")
        for key, value in (headers or self.headers()).items():
            request.add_header(key, value)
        try:
            with urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8") or "{}")

    def live(self) -> None:
        self.call("/api/web/state")

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.58")
        js = open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()
        self.assertIn("var SCRIPT_VERSION = '0.1.58';", js)

    def test_intent_requires_live_script(self) -> None:
        status, payload = self.call("/api/web/intent", {"inst": "ghost"},
                                    headers={"X-Doubao-Bridge": TOKEN,
                                             "X-Doubao-Bridge-Source": "userscript",
                                             "X-Doubao-Bridge-Inst": "ghost"})
        self.assertEqual(status, 403)
        self.assertEqual(payload["rejected"], "intent-needs-live-script")

    def test_send_without_intent_rejected(self) -> None:
        self.live()
        status, payload = self.call("/api/web/send", {"text": "后台偷偷发"})
        self.assertEqual(status, 403)
        self.assertEqual(payload["rejected"], "no-intent")
        self.assertEqual(self.session.status, "idle")

    def test_intent_is_single_use(self) -> None:
        self.live()
        status, minted = self.call("/api/web/intent", {"inst": INST})
        self.assertEqual(status, 200, minted)
        nonce = minted["intent"]
        # 一次真发送
        self.call("/api/web/send", {"text": "点发送才算", "intent": nonce})
        self.session.status = "idle"
        # 同一个令牌再用一次必须失败（静默重放做不到）
        status, payload = self.call("/api/web/send", {"text": "点发送才算", "intent": nonce})
        self.assertEqual(status, 403)
        self.assertEqual(payload["rejected"], "no-intent")

    def test_intent_from_other_inst_rejected(self) -> None:
        self.live()
        _, minted = self.call("/api/web/intent", {"inst": INST})
        status, payload = self.call("/api/web/send", {"text": "串号", "intent": minted["intent"]},
                                    headers={"X-Doubao-Bridge": TOKEN,
                                             "X-Doubao-Bridge-Source": "userscript",
                                             "X-Doubao-Bridge-Inst": "another-inst"})
        self.assertIn(status, (403, 409))
        self.assertFalse(payload["ok"])

    def test_attach_does_not_bind_cli(self) -> None:
        src = open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
        self.assertIn("switch(cid, probe=True, open_cli=False)", src)
        core_src = open(os.path.join(ROOT, "core.py"), encoding="utf-8").read()
        self.assertIn("def switch(self, conversation_id: str, probe: bool = True, open_cli: bool = True)", core_src)


class GestureScriptCase(unittest.TestCase):
    def setUp(self) -> None:
        self.js = open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()

    def test_gesture_required(self) -> None:
        self.assertIn("function gestureFresh(ms)", self.js)
        self.assertIn("if (!gestureFresh(5000)) {", self.js)
        self.assertIn("if (!gestureFresh(4000)) return null;", self.js)

    def test_intent_before_every_send(self) -> None:
        self.assertIn("function withIntent(fn)", self.js)
        self.assertIn("rpc('/api/web/intent'", self.js)
        self.assertGreaterEqual(self.js.count("withIntent(function (intent)"), 2)

    def test_no_silent_force_retry(self) -> None:
        self.assertNotIn("payload.force = true;\n        return postSend(payload, true);", self.js)
        self.assertIn("data-act', 'force-send'", self.js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
