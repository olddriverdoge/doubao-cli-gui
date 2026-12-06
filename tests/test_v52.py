# -*- coding: utf-8 -*-
"""0.1.57：官方页面只做展示；发送与多轮交给 CLI，前端不得干扰。"""
import io
import os
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402
import server  # noqa: E402

TOKEN = "0123456789abcdef"


class PolicyCase(unittest.TestCase):
    def setUp(self) -> None:
        core.CONFIG_DIR = tempfile.mkdtemp(prefix="v52-")
        self.tmp = core.CONFIG_DIR
        self.session = core.Session(
            {"bin": os.path.join(self.tmp, "missing-cli"), "workspace": self.tmp,
             "timeout": 20, "bridge_token": TOKEN},
            lambda event: None,
        )
        server.Handler.session = self.session
        server.Handler.broker = server.Broker()
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    def call(self, path: str) -> dict:
        import json
        from urllib.request import Request, urlopen
        req = Request(f"http://127.0.0.1:{self.port}{path}")
        req.add_header("X-Doubao-Bridge", TOKEN)
        with urlopen(req, timeout=15) as response:
            return json.loads(response.read().decode("utf-8"))

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.57")
        js = io.open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()
        self.assertIn("var SCRIPT_VERSION = '0.1.57';", js)

    def test_no_dedupe_left(self) -> None:
        src = io.open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
        for token in ("_dup_send", "_LAST_SEND", "_LAST_ACCEPT", "同一句话不重复发"):
            self.assertNotIn(token, src)

    def test_models_deferred_while_running(self) -> None:
        self.session.status = "running"
        self.session.config["models_cache"] = []
        payload = self.call("/api/web/models")
        self.assertFalse(payload["ok"])
        self.assertIn("任务进行中", payload["error"])
        self.assertEqual(payload["models"], [])

    def test_models_use_cache_while_running(self) -> None:
        self.session.status = "running"
        self.session.config["models_cache"] = ["自动", "DeepSeek V4.1 Flash"]
        payload = self.call("/api/web/models")
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["stale"])
        self.assertEqual(payload["modelsLast"]["source"], "cache-deferred")

    def test_sessions_deferred_while_running(self) -> None:
        self.session.status = "running"
        payload = self.call("/api/web/sessions")
        self.assertTrue(payload.get("deferred") or payload.get("ok") is False)
        if payload.get("ok") is False:
            self.assertIn("任务进行中", payload["error"])


class SwitchCase(unittest.TestCase):
    def test_web_switch_does_not_rebind_cli(self) -> None:
        src = io.open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
        self.assertIn("self.session.switch(cid, probe=True, open_cli=False)", src)
        self.assertIn("session.switch(cid, probe=False, open_cli=False)", src)

    def test_page_mode_is_not_persisted(self) -> None:
        src = io.open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
        self.assertIn("mode_saved = session.config.get(\"mode\")", src)
        self.assertIn("session.config[\"mode\"] = mode_saved", src)

    def test_adopt_probe_is_throttled(self) -> None:
        src = io.open(os.path.join(ROOT, "core.py"), encoding="utf-8").read()
        self.assertIn("_adopt_at", src)


class ScriptCase(unittest.TestCase):
    def setUp(self) -> None:
        self.js = io.open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()

    def test_stop_requires_explicit_cid(self) -> None:
        self.assertIn("if (!cid) return false;", self.js)
        self.assertIn("return text.indexOf(cid) >= 0;", self.js)

    def test_attach_not_too_frequent(self) -> None:
        self.assertIn("< 6000", self.js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
