# -*- coding: utf-8 -*-
"""0.1.49：模型清单不再「看运气」——重试、TTL 缓存、报错回捞、原因可见可重试。"""
import io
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

ERR_TEXT = (
    'doubao: unknown model "person-deepseek-v4-1-flash-261017". '
    "Available models: 自动, 豆包 2.1 Lite, 豆包 2.1 Pro, DeepSeek V4.1 Flash, GLM 5.4"
)


def _cfg(tmp: str) -> dict:
    return {"bin": os.path.join(tmp, "missing-cli"), "workspace": tmp,
            "timeout": 20, "bridge_token": TOKEN}


class ParseCase(unittest.TestCase):
    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.61")
        js = io.open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()
        self.assertIn("var SCRIPT_VERSION = '0.1.61';", js)

    def test_parse_available_models(self) -> None:
        names = core.models_from_error(ERR_TEXT)
        self.assertEqual(names[:2], ["自动", "豆包 2.1 Lite"])
        self.assertIn("DeepSeek V4.1 Flash", names)
        self.assertEqual(len(names), 5)

    def test_parse_ignores_text_without_marker(self) -> None:
        self.assertEqual(core.models_from_error("boom"), [])

    def test_harvest_from_session_file(self) -> None:
        tmp = tempfile.mkdtemp(prefix="v49h-")
        old = core.CONFIG_DIR
        core.CONFIG_DIR = tmp
        try:
            folder = os.path.join(tmp, "sessions")
            os.makedirs(folder)
            with io.open(os.path.join(folder, "3845.json"), "w", encoding="utf-8") as handle:
                json.dump({"messages": [{"role": "error", "content": ERR_TEXT}]}, handle)
            self.assertIn("GLM 5.4", core.harvest_models_from_sessions())
        finally:
            core.CONFIG_DIR = old


class LearnCase(unittest.TestCase):
    def test_finish_learns_models_from_unknown_model(self) -> None:
        core.CONFIG_DIR = tempfile.mkdtemp(prefix="v49l-")
        session = core.Session(_cfg(core.CONFIG_DIR), lambda event: None)
        session.conversation_id = "38456840786070018"
        session.status = "running"
        turn = core.Turn(argv=["true"], label="send")
        turn.error = ERR_TEXT
        turn.phase = "失败"
        turn.finished = True
        turn.conversation_id = "38456840786070018"
        turn.run_id = "run9"
        turn.result = {}
        session._finish(turn)
        self.assertIn("DeepSeek V4.1 Flash", session.config.get("models_cache") or [])
        self.assertEqual((session.models_last or {}).get("source"), "cli-error")
        self.assertEqual(session.bridge_state()["modelsLast"]["count"], 5)


class ModelsEndpointCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="v49e-")
        core.CONFIG_DIR = self.tmp
        core.KNOWN_MODELS = []
        server._MODELS_CACHE.clear()
        self.session = core.Session(_cfg(self.tmp), lambda event: None)
        server.Handler.session = self.session
        server.Handler.broker = server.Broker()
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        server._MODELS_CACHE.clear()

    def call(self, path: str, body=None) -> tuple:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = Request(f"http://127.0.0.1:{self.port}{path}", data=data,
                          method="POST" if data else "GET")
        request.add_header("Content-Type", "application/json")
        request.add_header("X-Doubao-Bridge", TOKEN)
        try:
            with urlopen(request, timeout=15) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8") or "{}")

    def test_cli_failure_reports_reason_and_attempts(self) -> None:
        status, payload = self.call("/api/web/models")
        self.assertEqual(status, 200)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["models"], [])
        last = payload["modelsLast"]
        self.assertFalse(last["ok"])
        self.assertEqual(len(last["attempts"]), 2)   # 失败会重试一次，不再是单次运气
        self.assertTrue(payload["error"])

    def test_cache_fallback_marks_stale_and_source(self) -> None:
        self.session.config["models_cache"] = ["自动", "DeepSeek V4.1 Flash"]
        _, payload = self.call("/api/web/models")
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["stale"])
        self.assertEqual(payload["modelsLast"]["source"], "cache")
        self.assertEqual([m["name"] for m in payload["models"]], ["自动", "DeepSeek V4.1 Flash"])

    def test_session_error_harvest_is_last_resort(self) -> None:
        folder = os.path.join(self.tmp, "sessions")
        os.makedirs(folder, exist_ok=True)
        with io.open(os.path.join(folder, "1.json"), "w", encoding="utf-8") as handle:
            json.dump({"messages": [{"role": "error", "content": ERR_TEXT}]}, handle)
        _, payload = self.call("/api/web/models")
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["modelsLast"]["source"], "session-error")
        self.assertEqual(len(payload["models"]), 5)

    def _fake_cli(self) -> tuple:
        counter = os.path.join(self.tmp, "calls.txt")
        path = os.path.join(self.tmp, "fake-doubao")
        with io.open(path, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\necho x >> %s\n"
                         'echo \'{"models":[{"id":"1","name":"自动"},'
                         '{"id":"2","name":"DeepSeek V4.1 Flash"}]}\'\n' % counter)
        os.chmod(path, 0o755)
        return path, counter

    def test_ttl_cache_and_force_refresh(self) -> None:
        path, counter = self._fake_cli()
        self.session.config["bin"] = path
        _, first = self.call("/api/web/models")
        self.assertTrue(first["ok"], first)
        self.assertEqual([m["name"] for m in first["models"]], ["自动", "DeepSeek V4.1 Flash"])
        # 60 秒内第二次走缓存，不再起进程（以前一刷新就再起一个，登录态还会互抢）
        _, second = self.call("/api/web/models")
        self.assertIn("cachedAt", second)
        self.assertEqual(io.open(counter, encoding="utf-8").read().count("x"), 1)
        # force 真去问
        _, forced = self.call("/api/web/models?force=1")
        self.assertTrue(forced["ok"], forced)
        self.assertEqual(io.open(counter, encoding="utf-8").read().count("x"), 2)


class ScriptCase(unittest.TestCase):
    def setUp(self) -> None:
        self.js = io.open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()

    def test_retry_button(self) -> None:
        self.assertIn("data-act', 'models-retry'", self.js)
        self.assertIn("loadModels(true)", self.js)
        self.assertIn("?force=1", self.js)

    def test_models_loaded_at_boot_not_only_on_drawer(self) -> None:
        # bug：模型下拉要点「更多」才有内容，主行那一格一直空着
        boot = self.js[self.js.index("function boot()"):]
        boot = boot[:boot.index("window.addEventListener('resize'")]
        self.assertIn("loadModels();", boot)
        self.assertNotIn("if (S.drawer) loadModels()", self.js)

    def test_empty_response_does_not_wipe_list(self) -> None:
        # bug：定时刷新一次空回包就把已经拿到的清单刷没
        self.assertIn("if (incoming.length || !S.models.length) S.models = incoming;", self.js)

    def test_list_self_heals_on_slow_tick(self) -> None:
        self.assertIn("if (!S.models.length && !S.modelsLoading) loadModels();", self.js)

    def test_failed_load_is_visible(self) -> None:
        self.assertIn("模型清单没拿到（", self.js)
        self.assertIn("S.modelsError", self.js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
