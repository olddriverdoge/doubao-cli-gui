# -*- coding: utf-8 -*-
"""0.1.40：只认页面脚本发起的发送；监听/其它进程一律拒发。"""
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


def _config(tmp: str) -> dict:
    cfg = dict(core.DEFAULT_CONFIG)
    cfg.update({"bin": os.path.join(tmp, "missing-cli"), "workspace": tmp,
                "bridge_token": TOKEN, "timeout": 20})
    return cfg


class SendSourceCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.mkdtemp(prefix="v40-")
        core.CONFIG_DIR = cls.tmp
        cls.session = core.Session(_config(cls.tmp), lambda event: None)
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

    def call(self, path: str, body=None, headers: dict = None, token: str = TOKEN) -> tuple:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = Request(f"http://127.0.0.1:{self.port}{path}", data=data,
                          method="POST" if data else "GET")
        request.add_header("Content-Type", "application/json")
        if token:
            request.add_header("X-Doubao-Bridge", token)
        for key, value in (headers or {}).items():
            request.add_header(key, value)
        if path == "/api/web/send" and isinstance(body, dict) and headers:
            _, minted = self.call("/api/web/intent", {"inst": body.get("inst") or ""},
                                  headers=headers, token=token)
            if minted.get("ok"):
                body = dict(body)
                body["intent"] = minted["intent"]
                request.data = json.dumps(body).encode("utf-8")
        try:
            with urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8") or "{}")

    # -- 代码层断言
    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.62")
        js = open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()
        self.assertIn("var SCRIPT_VERSION = '0.1.62';", js)
        self.assertIn("var SEND_SOURCE = 'userscript';", js)
        self.assertIn("headers['X-Doubao-Bridge-Source'] = SEND_SOURCE;", js)

    # -- 没有来源头：拒发
    def test_no_source_rejected(self) -> None:
        status, payload = self.call("/api/web/send", {"text": "偷偷发一句"})
        self.assertEqual(status, 403)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["rejected"], "no-source")
        self.assertIn("不是页面脚本", payload["error"])
        self.assertEqual(self.session.status, "idle")

    # -- 实例心跳过期只记遥测，不再拒发（0.1.62）
    def test_stale_inst_is_not_a_gate(self) -> None:
        status, payload = self.call("/api/web/send", {"text": "仍然要发", "inst": "ghost"},
                                    headers={"X-Doubao-Bridge-Source": "userscript",
                                             "X-Doubao-Bridge-Inst": "ghost"})
        self.assertNotEqual(status, 409)
        self.assertNotEqual(payload.get("rejected"), "inst-not-live")
        self.session.status = "idle"

    # -- 只有页面脚本先心跳、再发送才放行
    def test_live_inst_allowed(self) -> None:
        inst = "live-inst-1"
        self.call("/api/web/state", headers={"X-Doubao-Bridge-Inst": inst})
        status, payload = self.call("/api/web/send",
                                    {"text": "只回复两个字：收到", "inst": inst},
                                    headers={"X-Doubao-Bridge-Source": "userscript",
                                             "X-Doubao-Bridge-Inst": inst})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["ok"], payload)
        self.session.status = "idle"
        self.session.stalled = False

    # -- 审计能查出「谁想发、被谁拒了」
    def test_audit_trail(self) -> None:
        self.call("/api/web/send", {"text": "审计用"})
        status, payload = self.call("/api/web/audit")
        self.assertEqual(status, 200)
        rows = payload["audit"]
        self.assertTrue(rows)
        self.assertTrue(any(r["reason"] == "no-source" for r in rows), rows)

    def test_state_exposes_audit(self) -> None:
        inst = "live-inst-1"
        self.call("/api/web/state", headers={"X-Doubao-Bridge-Inst": inst})
        status, payload = self.call("/api/web/state")
        self.assertEqual(status, 200)
        self.assertIn("sendAudit", payload["data"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
