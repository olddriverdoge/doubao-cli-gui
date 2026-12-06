# -*- coding: utf-8 -*-
"""0.1.85：读文件走原生附件，不再靠 4000 字文本搬运。

真机结论：CLI 的 --attach 在 headless 下是纯协议上传（TOS 分片，单文件 100 MiB，
单次 50 个），不需要浏览器。所以模型只要给出路径，桥接就能把整个文件送进上下文，
一次读完一个一千行的文件——这是「长上下文读写」真正落地的那一半。
"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402


def make_session(**kwargs):
    config = dict(core.DEFAULT_CONFIG)
    config.update({"bin": sys.executable, "binArgs": ["tests/mock_doubao.py"],
                   "workspace": os.getcwd(), "timeout": 600, "profile": ""})
    config.update(kwargs)
    return core.Session(config, lambda event: None)


class ReadPathCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        for name, body in (("a.py", "x = 1\n"), ("b.txt", "hello\n"), ("c.log", "log\n")):
            with open(os.path.join(self.dir, name), "w", encoding="utf-8") as f:
                f.write(body)

    def tearDown(self):
        self.tmp.cleanup()

    def test_absolute_path(self):
        path = os.path.join(self.dir, "a.py")
        found = core.extract_read_paths("```read\n%s\n```" % path, self.dir)
        self.assertEqual(found, [path])

    def test_relative_path_uses_workspace(self):
        found = core.extract_read_paths("```read\na.py\n```", self.dir)
        self.assertEqual(found, [os.path.join(self.dir, "a.py")])

    def test_missing_and_dir_are_dropped(self):
        found = core.extract_read_paths("```read\nnope.py\n%s\n```" % self.dir, self.dir)
        self.assertEqual(found, [])

    def test_dedupe_and_quotes(self):
        text = '```read\n"a.py"\n`a.py`\n b.txt \n```'
        found = core.extract_read_paths(text, self.dir)
        self.assertEqual(found, [os.path.join(self.dir, "a.py"),
                                 os.path.join(self.dir, "b.txt")])

    def test_limit(self):
        text = "```read\n" + "\n".join(["a.py", "b.txt", "c.log"] * 4) + "\n```"
        found = core.extract_read_paths(text, self.dir, limit=2)
        self.assertEqual(len(found), 2)

    def test_both_blocks_are_parsed(self):
        text = "```read\na.py\n```\n```attach\nb.txt\n```"
        found = core.extract_read_paths(text, self.dir)
        self.assertEqual(len(found), 2)


class ProtocolCase(unittest.TestCase):
    def test_protocol_documents_read_block(self):
        self.assertIn("```read", core.EXEC_RELAY_PROTOCOL)
        self.assertIn("```run", core.EXEC_RELAY_PROTOCOL)
        self.assertIn("附件", core.EXEC_RELAY_PROTOCOL)

    def test_version_is_final(self):
        # 版本号唯一来源是 core.py / bridge.user.js，由 test_version.py 校验，
        # 这里只确认 VERSION 已被 0.1.85 之后的语义覆盖，不再写死字面量。
        self.assertTrue(core.VERSION.startswith("0.1."))
        self.assertGreaterEqual(int(core.VERSION.split(".")[-1]), 85)


class RelayReadCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "core_dump.py")
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("print('a very long file')\n" * 500)

    def tearDown(self):
        self.tmp.cleanup()

    def test_read_only_relays_with_attach(self):
        session = make_session(exec_relay=True, workspace=self.tmp.name)
        session.conversation_id = "38458603496005378"
        calls = []
        session.send = lambda text, relay=False: calls.append(
            (text, relay, list(session.config.get("attach") or []))) or {"ok": True}
        session._relay_worker([], [self.path])
        self.assertEqual(len(calls), 1)
        text, relay, attach = calls[0]
        self.assertTrue(relay)
        self.assertIn(self.path, attach)
        self.assertIn("已附上 1 个文件", text)
        # 发送失败/成功后都要清掉，否则下一轮会带着旧附件偷跑
        self.assertEqual(session.config.get("attach"), [])

    def test_run_and_read_together(self):
        session = make_session(exec_relay=True, workspace=self.tmp.name)
        session.conversation_id = "38458603496005378"
        calls = []
        session.send = lambda text, relay=False: calls.append(
            (text, relay, list(session.config.get("attach") or []))) or {"ok": True}
        session._relay_worker(["echo hi"], [self.path])
        text, relay, attach = calls[0]
        self.assertIn("本机执行结果", text)
        self.assertIn("已附上", text)
        self.assertEqual(attach, [self.path])

    def test_build_send_carries_attach_flag(self):
        session = make_session(exec_relay=True, attach=[self.path])
        argv = session.runner.build_send("38458603496005378", "读这个")
        self.assertEqual(argv.count("--attach"), 1)
        self.assertIn(self.path, argv)
        # exec_relay 仍然只带 --runtime cloud，不带 workspace/permission
        self.assertEqual(argv[argv.index("--runtime") + 1], "cloud")

    def test_no_blocks_no_thread(self):
        session = make_session(exec_relay=True)
        session.conversation_id = "38458603496005378"
        called = []
        session.send = lambda *a, **k: called.append(a) or {"ok": True}
        session._relay_after("就是一段普通回答，没有代码块")
        self.assertEqual(called, [])

    def test_read_block_triggers_relay_message(self):
        session = make_session(exec_relay=True, workspace=self.tmp.name)
        session.conversation_id = "38458603496005378"
        session._relay_after("```read\ncore_dump.py\n```")
        self.assertTrue(any(m.get("text", "").startswith("云端思考") for m in session.messages))


if __name__ == "__main__":
    unittest.main()
