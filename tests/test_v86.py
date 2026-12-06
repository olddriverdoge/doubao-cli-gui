# -*- coding: utf-8 -*-
"""0.1.86：写文件走 ```write 块（原子落盘 + sha1），回灌结果带序号防重放。

0.1.85 解决了「读」：文件走原生附件，一次读完。0.1.86 补上「写」：模型不用再手写
heredoc、不踩引号转义，写完能拿到 sha1 / 行数 / 字节做校验，长上下文「读写编辑」
到这里闭环。同时回灌头加会话级序号 + 时间，旧结果重放一眼能认出来。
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


class WriteBlockCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_absolute_path(self):
        path = os.path.join(self.dir, "gen.py")
        text = "```write\n%s\nimport os\nprint(1)\n```" % path
        out = core.extract_write_blocks(text, self.dir)
        self.assertEqual(out, [(path, "import os\nprint(1)")])

    def test_relative_path_uses_workspace(self):
        out = core.extract_write_blocks("```write\ngen.py\na = 1\nb = 2\n```", self.dir)
        self.assertEqual(out, [(os.path.join(self.dir, "gen.py"), "a = 1\nb = 2")])

    def test_leading_blank_lines_are_ignored(self):
        out = core.extract_write_blocks("```write\n\n\nx.txt\nhello\n```", self.dir)
        self.assertEqual(out, [(os.path.join(self.dir, "x.txt"), "hello")])

    def test_empty_path_and_empty_body_dropped(self):
        self.assertEqual(core.extract_write_blocks("```write\n\ny\n```", self.dir), [])
        self.assertEqual(core.extract_write_blocks("```write\na.txt\n\n\n```", self.dir), [])

    def test_duplicate_path_written_once(self):
        text = "```write\na.txt\none\n```\n```write\na.txt\ntwo\n```"
        out = core.extract_write_blocks(text, self.dir)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0][1], "one")

    def test_limit(self):
        text = "".join("```write\nf%d.txt\nx\n```\n" % i for i in range(12))
        out = core.extract_write_blocks(text, self.dir, limit=3)
        self.assertEqual(len(out), 3)


class WriteFilesCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_atomic_write_and_sha1(self):
        path = os.path.join(self.dir, "w.py")
        body = "def f():\n    return 1\n"
        summary = core.write_files(self.dir, [(path, body)])
        self.assertIn("sha1=", summary)
        self.assertIn("写入", summary)
        with open(path, "rb") as handle:
            raw = handle.read()
        import hashlib
        self.assertEqual(raw.decode("utf-8"), body)
        self.assertIn(hashlib.sha1(raw).hexdigest(), summary)
        # 不留 .tmp 残渣
        self.assertFalse(os.path.exists(path + ".tmp"))

    def test_missing_dir_is_created(self):
        path = os.path.join(self.dir, "sub", "deep", "x.txt")
        core.write_files(self.dir, [(path, "hi")])
        self.assertTrue(os.path.isfile(path))

    def test_oversize_is_rejected(self):
        path = os.path.join(self.dir, "big.bin")
        summary = core.write_files(self.dir, [(path, "x" * 4096)], limit=100)
        self.assertIn("超限", summary)
        self.assertFalse(os.path.exists(path))


class RelayWriteCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_write_triggers_and_summary(self):
        session = make_session(exec_relay=True, workspace=self.dir)
        session.conversation_id = "38458603496005378"
        session._relay_after("```write\nout.txt\nhello\n```")
        self.assertTrue(any(m.get("text", "").startswith("云端思考")
                            for m in session.messages))
        self.assertIn("1 个写入", session.messages[-1]["text"])

    def test_write_worker_runs_and_returns_seq(self):
        session = make_session(exec_relay=True, workspace=self.dir)
        session.conversation_id = "38458603496005378"
        calls = []
        session.send = lambda text, relay=False: calls.append((text, relay)) or {"ok": True}
        path = os.path.join(self.dir, "ok.py")
        session._relay_worker([], [], [(path, "print(1)\n")])
        self.assertEqual(len(calls), 1)
        text, relay = calls[0]
        self.assertTrue(relay)
        self.assertIn("本机回灌 #1", text)
        self.assertIn("写入结果", text)
        self.assertTrue(os.path.isfile(path))

    def test_write_run_read_order(self):
        # 先写，再跑命令验证刚写的文件，最后读回产物
        session = make_session(exec_relay=True, workspace=self.dir)
        session.conversation_id = "38458603496005378"
        calls = []
        session.send = lambda text, relay=False: calls.append((text, relay, list(session.config.get("attach") or []))) or {"ok": True}
        path = os.path.join(self.dir, "v.py")
        session._relay_worker(["python3 -c 'import v; print(v.x)'"],
                              [path],
                              [(path, "x = 7\n")])
        text = calls[0][0]
        self.assertLess(text.index("写入结果"), text.index("本机执行结果"))
        self.assertLess(text.index("本机执行结果"), text.index("已附上"))
        self.assertEqual(calls[0][2], [path])

    def test_relay_seq_monotonic(self):
        session = make_session(exec_relay=True, workspace=self.dir)
        session.conversation_id = "38458603496005378"
        session.send = lambda *a, **k: {"ok": True}
        path = os.path.join(self.dir, "a.txt")
        session._relay_worker([], [], [(path, "1")])
        first = session.relay_seq
        session._relay_worker([], [], [(path, "2")])
        self.assertEqual(session.relay_seq, first + 1)


class ProtocolCase(unittest.TestCase):
    def test_protocol_documents_all_blocks_and_nonce(self):
        self.assertIn("```run", core.EXEC_RELAY_PROTOCOL)
        self.assertIn("```read", core.EXEC_RELAY_PROTOCOL)
        self.assertIn("```write", core.EXEC_RELAY_PROTOCOL)
        self.assertIn("NONCE", core.EXEC_RELAY_PROTOCOL)
        # 0.1.88：顺序中间插了「取」（对象存储短链），断言跟着改
        self.assertIn("写 → 取 → 改 → 执行 → 读", core.EXEC_RELAY_PROTOCOL)


if __name__ == "__main__":
    unittest.main()
