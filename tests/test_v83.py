# -*- coding: utf-8 -*-
"""0.1.83：云端思考 · 本机执行（exec_relay）。

真机实测：同一句话走 `--runtime local` 要 510 秒（9 次本地往返，约 57 秒/次），
走 `--runtime cloud` 只要 12 秒。于是把「思考」放云端、把「执行」交给本机：
模型只输出 ```run 代码块，桥接在 workspace 里真跑，再把输出回灌同一条会话。
"""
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
    config.update({"bin": sys.executable, "binArgs": ["tests/mock_doubao.py"],
                   "workspace": os.getcwd(), "timeout": 600, "profile": ""})
    config.update(kwargs)
    return config


def make_session(**kwargs):
    return core.Session(make_config(**kwargs), lambda event: None)


class ExtractBlocksCase(unittest.TestCase):
    def test_single_run_block(self):
        text = "我来跑一下。\n```run\nls -la\n```\n稍等。"
        self.assertEqual(core.extract_run_blocks(text), ["ls -la"])

    def test_bash_and_multiple(self):
        text = "```bash\necho a\n```\n中间说明\n```sh\necho b\n```"
        self.assertEqual(core.extract_run_blocks(text), ["echo a", "echo b"])

    def test_plain_fence_is_ignored(self):
        self.assertEqual(core.extract_run_blocks("```python\nprint(1)\n```"), [])

    def test_no_fence(self):
        self.assertEqual(core.extract_run_blocks("已经做完了"), [])


class RunBlocksCase(unittest.TestCase):
    def test_collects_output_and_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = core.run_blocks(tmp, ["echo hi", "exit 3"])
        self.assertIn("hi", out)
        self.assertIn("exit=0", out)
        self.assertIn("exit=3", out)

    def test_runs_in_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = core.run_blocks(tmp, ["pwd"])
        self.assertIn(tmp.rstrip("/"), out)

    def test_timeout_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = core.run_blocks(tmp, ["sleep 3"], timeout=1)
        self.assertIn("超时", out)


class RuntimeFlagCase(unittest.TestCase):
    def test_relay_forces_cloud_runtime(self):
        runner = core.Runner(make_config(exec_relay=True), lambda e: None)
        self.assertEqual(runner._local_flags(), ["--runtime", "cloud"])

    def test_explicit_cloud_runtime(self):
        runner = core.Runner(make_config(runtime="cloud"), lambda e: None)
        self.assertEqual(runner._local_flags(), ["--runtime", "cloud"])

    def test_local_keeps_workspace_and_permission(self):
        runner = core.Runner(make_config(), lambda e: None)
        flags = runner._local_flags()
        self.assertIn("--runtime", flags)
        self.assertIn("local", flags)
        self.assertIn("--workspace", flags)
        self.assertIn("--permission", flags)

    def test_chat_mode_has_no_runtime_flags(self):
        runner = core.Runner(make_config(mode="chat", exec_relay=True), lambda e: None)
        self.assertEqual(runner._local_flags(), [])


class WireTextCase(unittest.TestCase):
    """开了回灌之后，发给 CLI 的文本要带上协议；回灌本身不能再带一遍。"""

    def _capture(self, session):
        seen = {}

        def fake_build(cid, text):
            seen["text"] = text
            return ["true"]

        def fake_create(text):
            seen["text"] = text
            return ["true"]

        session.runner.build_send = fake_build
        session.runner.build_create = fake_create
        session.runner.start = lambda argv, label: None
        return seen

    def test_protocol_appended_for_user_message(self):
        session = make_session(exec_relay=True)
        seen = self._capture(session)
        session.send("帮我看看目录")
        self.assertIn("帮我看看目录", seen["text"])
        self.assertIn(core.EXEC_RELAY_PROTOCOL, seen["text"])
        self.assertEqual(session.relay_count, 0)

    def test_relay_message_counts_and_reminds(self):
        # 0.1.92：回灌消息改为附「精简协议提醒」（不再是完全裸文本）——
        # 长上下文下模型会忘格式，静默停在半路。计数语义不变。
        session = make_session(exec_relay=True)
        seen = self._capture(session)
        session.send("本机执行结果：ok", relay=True)
        self.assertTrue(seen["text"].startswith("本机执行结果：ok"))
        self.assertIn(core.RELAY_REMINDER.strip(), seen["text"])
        self.assertNotIn(core.EXEC_RELAY_PROTOCOL, seen["text"])
        self.assertEqual(session.relay_count, 1)

    def test_protocol_absent_when_disabled(self):
        session = make_session()
        seen = self._capture(session)
        session.send("普通消息")
        self.assertEqual(seen["text"], "普通消息")


class RelayLimitCase(unittest.TestCase):
    def test_stops_at_limit(self):
        session = make_session(exec_relay=True)
        session.relay_count = core.EXEC_RELAY_LIMIT
        calls = []
        session.send = lambda *a, **k: calls.append(a) or {"ok": True}
        session._relay_after("```run\necho hi\n```")
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
