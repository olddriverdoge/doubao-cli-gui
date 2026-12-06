# -*- coding: utf-8 -*-
"""0.1.92：回灌轮次可配、接近上限提醒、回灌消息自带协议、无块不再静默。"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402


def make_config(**kwargs):
    config = dict(core.DEFAULT_CONFIG)
    config.update({
        "bin": sys.executable,
        "binArgs": ["tests/mock_doubao.py"],
        "workspace": os.getcwd(),
        "permission": "ask_risky",
        "timeout": 150,
        "profile": "termux",
        "model": "",
        "exec_relay": True,
    })
    config.update(kwargs)
    return config


class RelayLimitCase(unittest.TestCase):
    def session(self, **kwargs):
        core.CONFIG_DIR = tempfile.mkdtemp(prefix="v92-")
        session = core.Session(make_config(**kwargs), lambda e: None)
        session.conversation_id = "38458603496005378"
        session.notices = []
        session._notice = lambda text: session.notices.append(text)
        session._add_message = lambda role, text: session.notices.append(text)
        session._save_history = lambda: None
        session._relay_worker = lambda *a, **k: session.notices.append("WORKER")
        return session

    def test_default_limit_still_blocks_at_12(self):
        session = self.session()
        session.relay_count = 12
        session._relay_after("```run\nls\n```")
        self.assertFalse(any("WORKER" == n for n in session.notices),
                         "到默认上限 12 轮时不应再起执行线程")
        self.assertTrue(any("上限" in n for n in session.notices))

    def test_configurable_limit_extends(self):
        session = self.session(relay_limit=30)
        session.relay_count = 12
        session._relay_after("```run\nls\n```")
        self.assertIn("WORKER", session.notices,
                      "relay_limit=30 时第 12 轮还应继续执行")

    def test_near_limit_notice(self):
        session = self.session(relay_limit=10)
        session.relay_count = 8
        session._relay_after("```run\nls\n```")
        self.assertTrue(any("还剩 2 轮" in n for n in session.notices),
                        "剩两轮时应提前提示，别无声停住")

    def test_no_block_is_not_silent(self):
        session = self.session()
        session.relay_count = 9
        session._relay_after("这一轮我只说明结论，不再跑命令。")
        messages = " ".join(session.notices)
        self.assertIn("没有给本机执行块", messages)
        self.assertIn("不是卡死", messages)


class RelayWireCase(unittest.TestCase):
    def test_relay_send_carries_reminder(self):
        core.CONFIG_DIR = tempfile.mkdtemp(prefix="v92-")
        session = core.Session(make_config(), lambda e: None)
        session.cancelled_run = ""
        session._add_message = lambda role, text: None
        session._act = lambda kind: None
        session.supersede_if_stuck = lambda supersede=False, force=False: None
        captured = {}
        session.runner.build_send = lambda cid, text: captured.setdefault("wire", text) or ["x"]
        session.runner.start = lambda argv, label: object()
        session.conversation_id = "38458603496005378"
        session.send("本机回灌 #9", relay=True)
        wire = captured.get("wire") or ""
        self.assertIn("继续 · 本机执行协议", wire)
        self.assertIn("run（跑命令）", wire)

    def test_user_send_carries_full_protocol(self):
        core.CONFIG_DIR = tempfile.mkdtemp(prefix="v92-")
        session = core.Session(make_config(), lambda e: None)
        session._add_message = lambda role, text: None
        session._act = lambda kind: None
        session.supersede_if_stuck = lambda supersede=False, force=False: None
        captured = {}
        session.runner.build_send = lambda cid, text: captured.setdefault("wire", text) or ["x"]
        session.runner.start = lambda argv, label: object()
        session.conversation_id = "38458603496005378"
        session.send("开始吧")
        self.assertIn("【本机执行协议】", captured.get("wire") or "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
