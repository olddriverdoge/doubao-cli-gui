# -*- coding: utf-8 -*-
"""0.1.48：模型名收口（网页内部 slug 不再透传）、选默认能清脏值、续等常驻可见。"""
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
INST = "inst-v48"
SLUG = "person-deepseek-v4-1-flash-261017"


def _cfg(tmp: str) -> dict:
    return {"bin": os.path.join(tmp, "missing-cli"), "workspace": tmp,
            "timeout": 20, "bridge_token": TOKEN}


class ModelFlagCase(unittest.TestCase):
    def setUp(self) -> None:
        core.CONFIG_DIR = tempfile.mkdtemp(prefix="v48-")
        core.KNOWN_MODELS = []
        self.session = core.Session(_cfg(core.CONFIG_DIR), lambda event: None)

    def tearDown(self) -> None:
        core.KNOWN_MODELS = []

    def flags(self, model: str) -> list:
        self.session.config["model"] = model
        return self.session.runner._model_flags()

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.58")
        js = open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()
        self.assertIn("var SCRIPT_VERSION = '0.1.58';", js)

    def test_internal_slug_never_becomes_model_flag(self) -> None:
        # 正是把上一轮搞成 unknown model 的那个值
        self.assertEqual(self.flags(SLUG), [])
        self.assertEqual(self.flags("person_xxx"), [])

    def test_plain_number_still_dropped(self) -> None:
        self.assertEqual(self.flags("3"), [])

    def test_known_model_passes_through(self) -> None:
        core.KNOWN_MODELS = ["自动", "DeepSeek V4.1 Flash"]
        self.assertEqual(self.flags("DeepSeek V4.1 Flash"), ["--model", "DeepSeek V4.1 Flash"])
        # 清单拿到后，清单外的名字也不认了
        self.assertEqual(self.flags("幽灵模型"), [])

    def test_empty_model_means_no_flag(self) -> None:
        self.assertEqual(self.flags(""), [])


class SendModelCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.mkdtemp(prefix="v48s-")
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

    def send(self, model) -> dict:
        self.call("/api/web/state")
        _, minted = self.call("/api/web/intent", {"inst": INST})
        body = {"text": "模型收口", "intent": minted["intent"], "conversationId": "38456840786070018",
                "expectCid": "38456840786070018", "supersede": True, "model": model}
        status, payload = self.call("/api/web/send", body)
        self.session.status = "idle"
        self.session.runner.stop_all() if hasattr(self.session.runner, "stop_all") else None
        return payload

    def test_empty_model_clears_dirty_config(self) -> None:
        # 选「默认」必须真的清掉旧值，否则一直沿用 person-… 继续报错
        self.session.config["model"] = SLUG
        self.send("")
        self.assertEqual(self.session.config.get("model"), "")

    def test_internal_slug_in_payload_is_ignored(self) -> None:
        self.session.config["model"] = "DeepSeek V4.1 Flash"
        payload = self.send(SLUG)
        self.assertTrue(payload.get("ok"), payload)
        self.assertIn("person", payload.get("modelIgnored") or "")
        self.assertEqual(self.session.config["model"], "DeepSeek V4.1 Flash")

    def test_omitted_model_keeps_config(self) -> None:
        self.session.config["model"] = "DeepSeek V4.1 Flash"
        self.call("/api/web/state")
        _, minted = self.call("/api/web/intent", {"inst": INST})
        _, payload = self.call("/api/web/send", {"text": "不传模型", "intent": minted["intent"],
                                                 "conversationId": "38456840786070018",
                                                 "expectCid": "38456840786070018"})
        self.assertTrue(payload.get("ok"), payload)
        self.assertEqual(self.session.config["model"], "DeepSeek V4.1 Flash")
        self.session.status = "idle"

    def test_models_falls_back_to_cache(self) -> None:
        # CLI 查询失败时用上次成功的清单，别让下拉只剩「默认」
        core.KNOWN_MODELS = []
        self.session.config["models_cache"] = ["自动", "DeepSeek V4.1 Flash"]
        status, payload = self.call("/api/web/models")
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"], payload)
        self.assertTrue(payload.get("stale"))
        self.assertEqual([m["name"] for m in payload["models"]], ["自动", "DeepSeek V4.1 Flash"])


class ResumeScriptCase(unittest.TestCase):
    def setUp(self) -> None:
        self.js = open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()

    def test_resume_chip_is_persistent(self) -> None:
        # 只靠「卡住」红条露出来的话，用户根本没见过这个按钮
        self.assertIn("data-resume-chip", self.js)
        self.assertIn("d.canResume && !live", self.js)

    def test_model_whitelist_on_page_send(self) -> None:
        self.assertIn("function modelKnown(name)", self.js)
        self.assertIn("if (modelKnown(p.modelKey)) payload.model = p.modelKey;", self.js)

    def test_default_is_sent_explicitly(self) -> None:
        self.assertIn("body.model = S.config.model || '';", self.js)

    def test_bad_current_model_is_flagged(self) -> None:
        # 0.1.49 起模型改成自定义下拉，脏值仍是不可点的红字项
        self.assertIn("CLI 不认", self.js)
        self.assertIn("make('div', '⚠ ' + current", self.js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
