# -*- coding: utf-8 -*-
"""0.1.41：进入会话就接上；云端在跑要能看见、能停；下拉里不再出现「新会话」。"""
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

MOCK = os.path.join(ROOT, "tests", "mock_doubao.py")
CID = "38456840786070018"
TOKEN = "0123456789abcdef"


def _cfg(tmp: str) -> dict:
    return {"bin": sys.executable, "binArgs": [MOCK], "workspace": tmp,
            "timeout": 30, "bridge_token": TOKEN}


class CloudAdoptCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="v41-")
        core.CONFIG_DIR = self.tmp
        os.environ["MOCK_CLOUD_STATUS"] = "running"
        self.session = core.Session(_cfg(self.tmp), lambda event: None)

    def tearDown(self) -> None:
        os.environ.pop("MOCK_CLOUD_STATUS", None)
        os.environ.pop("MOCK_CLOUD_RUN", None)

    def test_switch_adopts_running_run(self) -> None:
        result = self.session.switch(CID)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["adopted"], result)
        self.assertEqual(self.session.run_id, "42900000000000001")
        self.assertEqual(self.session.status, "running")
        self.assertEqual(self.session.phase, "云端在跑")
        self.assertTrue(self.session.bridge_state()["canStop"])

    def test_switch_without_probe_does_not_adopt(self) -> None:
        result = self.session.switch(CID, probe=False)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["adopted"], {})
        self.assertEqual(self.session.status, "idle")
        self.assertFalse(self.session.bridge_state()["canStop"])

    def test_idle_cloud_stays_idle(self) -> None:
        os.environ["MOCK_CLOUD_STATUS"] = "idle"
        result = self.session.switch(CID)
        self.assertEqual(result["adopted"], {})
        self.assertEqual(self.session.status, "idle")


class AttachHttpCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.mkdtemp(prefix="v41h-")
        core.CONFIG_DIR = cls.tmp
        os.environ["MOCK_CLOUD_STATUS"] = "running"
        cls.session = core.Session(_cfg(cls.tmp), lambda event: None)
        server.Handler.session = cls.session
        server.Handler.broker = server.Broker()
        cls.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.httpd.daemon_threads = True
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls) -> None:
        os.environ.pop("MOCK_CLOUD_STATUS", None)
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def call(self, path: str, body=None, token: str = TOKEN) -> tuple:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = Request(f"http://127.0.0.1:{self.port}{path}", data=data,
                          method="POST" if data else "GET")
        request.add_header("Content-Type", "application/json")
        if token:
            request.add_header("X-Doubao-Bridge", token)
        try:
            with urlopen(request, timeout=15) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8") or "{}")

    def test_attach_needs_token(self) -> None:
        status, payload = self.call("/api/web/attach", {"conversationId": CID}, token="")
        self.assertEqual(status, 401)

    def test_attach_adopts_and_reports_can_stop(self) -> None:
        status, payload = self.call("/api/web/attach", {"conversationId": CID})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["ok"], payload)
        self.assertTrue(payload["adopted"].get("runId"), payload)
        self.assertTrue(payload["data"]["canStop"])
        self.assertEqual(payload["data"]["status"], "running")

    def test_attach_without_cid(self) -> None:
        status, payload = self.call("/api/web/attach", {})
        self.assertEqual(status, 400)


class ScriptCase(unittest.TestCase):
    def setUp(self) -> None:
        self.js = open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()
        self.src = open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()

    def test_version(self) -> None:
        self.assertIn("var SCRIPT_VERSION = '0.1.55';", self.js)

    def test_attach_wired(self) -> None:
        self.assertIn("function attach(cid)", self.js)
        self.assertIn("rpc('/api/web/attach'", self.js)
        self.assertIn('if path == "/api/web/attach":', self.src)

    def test_stop_is_visible_while_running(self) -> None:
        self.assertIn('data-stop-chip', self.js)
        self.assertIn('data-act="stop"', self.js)
        self.assertIn("本会话正在执行", self.js)

    def test_new_session_wording_gone_from_picker(self) -> None:
        # 下拉和新建按钮里都不许再出现「新会话」，免得和会话名混在一起
        self.assertNotIn("'＋ 新会话'", self.js)
        self.assertNotIn(">新会话</button>", self.js)
        self.assertIn("'＋ 新建'", self.js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
