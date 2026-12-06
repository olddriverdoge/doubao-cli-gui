# -*- coding: utf-8 -*-
"""0.1.89：修复「同轮产物读不回来」。

0.1.88 的四段验收在真机上暴露过一个问题：`read` 指向本轮 `run` 刚生成的文件时，
附件整段静默消失。原因是 `extract_read_paths()` 在**解析阶段**就用 os.path.isfile
过滤，那一刻文件还不存在。于是「写 → 取 → 执行 → 读」只体现在执行上，解析仍然提前。

0.1.89 把读路径拆成两步：解析只收候选（require_exists=False），执行完再由
filter_readable() 确认。确认不上的不再静默丢弃，而是在回灌里写清楚原因。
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


class CandidateCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_require_exists_false_keeps_missing_path(self):
        text = "```read\nnot-yet.txt\n```"
        self.assertEqual(core.extract_read_paths(text, self.dir), [])
        got = core.extract_read_paths(text, self.dir, require_exists=False)
        self.assertEqual(got, [os.path.join(self.dir, "not-yet.txt")])

    def test_require_exists_true_is_default_behaviour(self):
        path = os.path.join(self.dir, "real.txt")
        with open(path, "w") as handle:
            handle.write("x")
        self.assertEqual(core.extract_read_paths("```read\nreal.txt\n```", self.dir), [path])

    def test_candidates_still_dedup_and_limited(self):
        text = "```read\na\nb\na\n```"
        got = core.extract_read_paths(text, self.dir, require_exists=False)
        self.assertEqual(len(got), 2)
        many = "".join("```read\nf%d\n```\n" % i for i in range(12))
        self.assertEqual(len(core.extract_read_paths(many, self.dir, limit=3,
                                                    require_exists=False)), 3)


class FilterCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_keeps_existing_drops_missing_and_dir(self):
        good = os.path.join(self.dir, "good.txt")
        with open(good, "w") as handle:
            handle.write("ok")
        sub = os.path.join(self.dir, "sub")
        os.makedirs(sub)
        missing = os.path.join(self.dir, "nope.txt")
        self.assertEqual(core.filter_readable([good, sub, missing]), [good])

    def test_oversize_dropped(self):
        big = os.path.join(self.dir, "big.bin")
        with open(big, "wb") as handle:
            handle.write(b"x" * 5000)
        self.assertEqual(core.filter_readable([big], max_bytes=1000), [])
        self.assertEqual(core.filter_readable([big], max_bytes=6000), [big])

    def test_order_and_limit_preserved(self):
        paths = []
        for i in range(5):
            path = os.path.join(self.dir, "f%d.txt" % i)
            with open(path, "w") as handle:
                handle.write("x")
            paths.append(path)
        self.assertEqual(core.filter_readable(paths, limit=2), paths[:2])


class SameRoundProductCase(unittest.TestCase):
    """核心回归：run 生成的产物，同一轮的 read 必须能传上去。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_relay_after_keeps_candidate_for_fresh_file(self):
        # 解析阶段文件不存在，也必须算「有一个文件要读」，不能被提前滤掉
        session = make_session(exec_relay=True, workspace=self.dir)
        session.conversation_id = "38458603496005378"
        session.send = lambda *a, **k: {"ok": True}
        session._relay_after("```run\necho hi > fresh.txt\n```\n```read\nfresh.txt\n```")
        self.assertIn("1 个文件", session.messages[-1]["text"])

    def test_worker_attaches_file_generated_this_round(self):
        # 执行完再确认：同轮产物必须真的挂上附件
        session = make_session(exec_relay=True, workspace=self.dir)
        session.conversation_id = "38458603496005378"
        sent = []
        session.send = lambda body, relay=False: sent.append(
            (body, list(session.config.get("attach") or []))) or {"ok": True}
        fresh = os.path.join(self.dir, "fresh.txt")
        session._relay_worker(["echo hi > fresh.txt"], [fresh], [], [])
        body, attach = sent[0]
        self.assertIn("已附上 1 个文件", body)
        self.assertEqual(attach, [fresh])
        self.assertTrue(os.path.isfile(fresh))

    def test_missing_read_is_reported_not_silent(self):
        session = make_session(exec_relay=True, workspace=self.dir)
        session.conversation_id = "38458603496005378"
        sent = []
        session.send = lambda body, relay=False: sent.append(body) or {"ok": True}
        session._relay_worker([], ["ghost.txt"], [], [])
        self.assertIn("没附上", sent[0])
        self.assertIn("ghost.txt", sent[0])
        self.assertEqual(session.config.get("attach"), [])


if __name__ == "__main__":
    unittest.main()
