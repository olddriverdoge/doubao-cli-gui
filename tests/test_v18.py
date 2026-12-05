# -*- coding: utf-8 -*-
"""0.1.18：带 token 的桥脚本、网页侧全量配置、注入端心跳、输入框 DOM。"""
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

TOKEN = "test-token-0180"


def _config(workspace: str) -> dict:
    return {
        "bin": os.path.join(workspace, "no-such-cli"),
        "binArgs": [],
        "profile": "",
        "workspace": workspace,
        "mode": "work",
        "permission": "ask_risky",
        "timeout": 20,
        "model": "",
        "reasoning": "",
        "skills": True,
        "enterprise": False,
        "project": "",
        "mcp": [],
        "expect_json": False,
        "reply_schema": "",
        "attach": [],
        "auto_approve": [],
        "show_trace": True,
        "bridge_token": TOKEN,
        "last_conversation": "",
    }


class Core18Case(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        core.SESSION_DIR = os.path.join(self.tmp, "sessions")
        self.session = core.Session(_config(self.tmp), lambda event: None)

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.54")

    def test_bridge_state_carries_cli_options(self) -> None:
        """输入框要靠这些字段把 CLI 全量选项铺出来。"""
        self.session.config.update({
            "reasoning": "high",
            "project": "proj-1",
            "mcp": ["fs"],
            "skills": False,
            "enterprise": True,
            "expect_json": True,
            "reply_schema": '{"a":1}',
            "attach": ["D:\\tmp\\a.pdf"],
        })
        state = self.session.bridge_state()
        for key in ("reasoning", "project", "mcp", "skills", "enterprise",
                    "expectJson", "replySchema", "attach", "startedAt", "elapsed",
                    "permissionLabel", "timeout", "profile", "model", "canSend"):
            self.assertIn(key, state)
        self.assertEqual(state["reasoning"], "high")
        self.assertEqual(state["mcp"], ["fs"])
        self.assertFalse(state["skills"])
        self.assertTrue(state["enterprise"])
        self.assertTrue(state["expectJson"])
        self.assertEqual(state["attach"], ["D:\\tmp\\a.pdf"])
        self.assertTrue(state["permissionLabel"])

    def test_bridge_script_dom(self) -> None:
        path = os.path.join(ROOT, "web", "bridge.user.js")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("@version      0.1.54", text)
        self.assertIn("__DBG_BRIDGE_TOKEN__", text)
        for marker in ("dbg-dock", "dbg-input", 'data-act="model-menu"', 'data-k="reasoning"',
                       'data-k="permission"', 'data-k="workspace"', 'data-k="timeout"',
                       'data-k="attach"', 'dbg-approve', 'dbg-drawer'):
            self.assertIn(marker, text, marker)
        self.assertNotIn("prompt('用本地 CLI 发一条", text)


class Bridge18HttpCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.mkdtemp()
        core.CONFIG_DIR = cls.tmp
        cls.session = core.Session(_config(cls.tmp), lambda event: None)
        cls.session.config["bin"] = os.path.join(cls.tmp, "missing-cli")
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

    def _open(self, path: str, body=None, token: str = TOKEN, method: str = ""):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = Request("http://127.0.0.1:%d%s" % (self.port, path), data=data,
                          method=method or ("POST" if data else "GET"))
        request.add_header("Content-Type", "application/json")
        if token:
            request.add_header("X-Doubao-Bridge", token)
        try:
            with urlopen(request, timeout=10) as response:
                return response.status, response.read().decode("utf-8")
        except HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    def call(self, path: str, body=None, token: str = TOKEN) -> tuple:
        status, text = self._open(path, body, token)
        try:
            return status, json.loads(text or "{}")
        except ValueError:
            return status, {"raw": text}

    # -- 桥脚本

    def test_bridge_js_needs_token(self) -> None:
        status, text = self._open("/api/web/bridge.js", token="")
        self.assertEqual(status, 403)
        self.assertIn("forbidden", text)

    def test_bridge_js_wrong_token(self) -> None:
        status, _ = self._open("/api/web/bridge.js?t=nope", token="")
        self.assertEqual(status, 403)

    def test_bridge_js_injects_token(self) -> None:
        status, text = self._open("/api/web/bridge.js?t=" + TOKEN, token="")
        self.assertEqual(status, 200)
        self.assertTrue(text.startswith('window.__DBG_BRIDGE_TOKEN__ = "%s";' % TOKEN))
        self.assertIn("dbg-dock", text)

    # -- 网页侧配置

    def test_config_mode(self) -> None:
        status, payload = self.call("/api/web/config", {"mode": "chat"})
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"], payload)
        self.assertEqual(self.session.config["mode"], "chat")
        self.call("/api/web/config", {"mode": "work"})

    def test_config_rejects_bad_permission(self) -> None:
        status, payload = self.call("/api/web/config", {"permission": "yolo"})
        self.assertEqual(status, 200)
        self.assertFalse(payload["ok"])

    def test_config_rejects_bad_timeout(self) -> None:
        status, payload = self.call("/api/web/config", {"timeout": 5})
        self.assertTrue(payload["ok"] is False)

    def test_config_rejects_bad_workspace(self) -> None:
        status, payload = self.call("/api/web/config", {"workspace": "Z:\\nope\\nope"})
        self.assertFalse(payload["ok"])

    def test_config_roundtrip_reasoning(self) -> None:
        status, payload = self.call("/api/web/config", {"reasoning": "high"})
        self.assertTrue(payload["ok"], payload)
        self.assertEqual(payload["data"]["reasoning"], "high")
        self.call("/api/web/config", {"reasoning": ""})

    def test_config_attach_and_mcp(self) -> None:
        status, payload = self.call("/api/web/config", {"mcp": ["fs", " "], "attach": ["D:\\a.pdf"]})
        self.assertTrue(payload["ok"], payload)
        self.assertEqual(self.session.config["mcp"], ["fs"])
        self.assertEqual(self.session.config["attach"], ["D:\\a.pdf"])
        self.call("/api/web/config", {"mcp": [], "attach": []})

    # -- 会话切换

    def test_switch_needs_id(self) -> None:
        status, payload = self.call("/api/web/switch", {"conversationId": ""})
        self.assertFalse(payload["ok"])

    # -- 心跳

    def test_heartbeat_visible_in_gui_state(self) -> None:
        self.call("/api/web/state")
        status, payload = self.call("/api/state", token="")
        self.assertEqual(status, 200)
        seen = payload["data"]["bridgeSeen"]
        self.assertTrue(seen["alive"], seen)
        self.assertLessEqual(seen["ageSeconds"], 15)
        self.assertGreaterEqual(seen["hits"], 1)

    def test_state_reports_seen_too(self) -> None:
        status, payload = self.call("/api/web/state")
        self.assertEqual(status, 200)
        self.assertIn("seen", payload["data"])
        self.assertTrue(payload["data"]["seen"]["alive"])

    # -- 会话/模型在无 CLI 时也要给结构化结果

    def test_sessions_shape(self) -> None:
        status, payload = self.call("/api/web/sessions")
        self.assertEqual(status, 200)
        self.assertIn("ok", payload)
        if payload["ok"]:
            self.assertIn("sessions", payload)

    def test_models_shape(self) -> None:
        status, payload = self.call("/api/web/models")
        self.assertEqual(status, 200)
        self.assertIn("ok", payload)
        if payload["ok"]:
            self.assertIn("models", payload)


if __name__ == "__main__":
    unittest.main(verbosity=2)
