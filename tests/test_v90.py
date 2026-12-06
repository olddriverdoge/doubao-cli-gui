# -*- coding: utf-8 -*-
"""0.1.90：diff 走 ```apply 块 + 状态自愈。

两件事挤在一版，因为它们都在「长期开发」这条路上挡道：

1. 改一个 126 KB 的文件不该整份往返。统一 diff 进来，先 `git apply --check` /
   `patch --dry-run` 试，过了才落盘，失败原样回灌不动文件。顺带解决一个硬限制：
   带代码围栏的源码整份根本塞不进 `write` 块。
2. 状态说 running、进程其实早没了 —— 界面就卡在「接管中」，不刷新不恢复。
   现在快照带 runnerAlive，前端连着两轮看到 false 就调 /api/web/recover 收尾；
   官方那条 SSE 空流也在本轮结束时立刻关，不再挂到 timeout 才关。
"""
import io
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402

JS = io.open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()


def make_session(**kwargs):
    config = dict(core.DEFAULT_CONFIG)
    config.update({"bin": sys.executable, "binArgs": ["tests/mock_doubao.py"],
                   "workspace": os.getcwd(), "timeout": 600, "profile": ""})
    config.update(kwargs)
    return core.Session(config, lambda event: None)


def git(root, *args):
    return subprocess.run(["git"] + list(args), cwd=root, capture_output=True, text=True)


class ExtractApplyCase(unittest.TestCase):
    def test_basic_block_kept(self):
        text = ("```apply\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-old\n+new\n```")
        out = core.extract_apply_blocks(text)
        self.assertEqual(len(out), 1)
        self.assertIn("+++ b/x.py", out[0])
        self.assertTrue(out[0].endswith("\n"))

    def test_aliases_and_empty(self):
        for tag in ("patch", "diff"):
            self.assertEqual(len(core.extract_apply_blocks(
                "```%s\n--- a/f\n+++ b/f\n@@ -1 +1 @@\n-a\n+b\n```" % tag)), 1)
        self.assertEqual(core.extract_apply_blocks("```apply\n\n```"), [])

    def test_binary_block_dropped(self):
        self.assertEqual(core.extract_apply_blocks("```apply\n--- a/f\n+a\x00b\n```"), [])

    def test_limit(self):
        one = "```apply\n--- a/f\n+++ b/f\n@@ -1 +1 @@\n-a\n+b\n```\n"
        self.assertEqual(len(core.extract_apply_blocks(one * 8, limit=2)), 2)


class TargetsCase(unittest.TestCase):
    def test_parse_and_normalise(self):
        patch = ("diff --git a/src/a.py b/src/a.py\n--- a/src/a.py\n+++ b/src/a.py\n"
                 "--- /dev/null\n+++ b/new.txt\n+++ b/src/a.py\n")
        self.assertEqual(core.patch_targets(patch), ["src/a.py", "new.txt"])


class ApplyCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _git_repo(self):
        git(self.dir, "init", "-q")
        git(self.dir, "config", "user.email", "t@t")
        git(self.dir, "config", "user.name", "t")
        with open(os.path.join(self.dir, "app.py"), "w") as handle:
            handle.write("value = 1\nprint(value)\n")
        git(self.dir, "add", "app.py")
        git(self.dir, "commit", "-qm", "base")

    def test_git_apply_success(self):
        self._git_repo()
        patch = ("--- a/app.py\n+++ b/app.py\n@@ -1,2 +1,2 @@\n"
                 "-value = 1\n+value = 2\n print(value)\n")
        summary = core.apply_blocks(self.dir, [patch])
        self.assertIn("已应用", summary)
        self.assertIn("app.py", summary)
        with open(os.path.join(self.dir, "app.py")) as handle:
            self.assertEqual(handle.read(), "value = 2\nprint(value)\n")
        # 不留中间文件
        leftovers = [n for n in os.listdir(self.dir) if n.endswith(core.RELAY_TMP_SUFFIX)]
        self.assertEqual(leftovers, [])

    def test_bad_patch_leaves_file_untouched(self):
        self._git_repo()
        patch = ("--- a/app.py\n+++ b/app.py\n@@ -1,2 +1,2 @@\n"
                 "-value = 99\n+value = 100\n print(value)\n")
        summary = core.apply_blocks(self.dir, [patch])
        self.assertIn("没有应用", summary)
        with open(os.path.join(self.dir, "app.py")) as handle:
            self.assertEqual(handle.read(), "value = 1\nprint(value)\n")

    def test_non_git_dir_still_uses_git_apply(self):
        # 0.1.91：不是仓库也走 git apply（cwd 就是根），不再看有没有 .git
        path = os.path.join(self.dir, "note.txt")
        with open(path, "w") as handle:
            handle.write("alpha\nbeta\n")
        patch = "--- a/note.txt\n+++ b/note.txt\n@@ -1,2 +1,2 @@\n-alpha\n+ALPHA\n beta\n"
        summary = core.apply_blocks(self.dir, [patch])
        self.assertIn("已应用", summary)
        self.assertIn("git apply", summary)
        with open(path) as handle:
            self.assertEqual(handle.read(), "ALPHA\nbeta\n")


class OrderCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        git(self.dir, "init", "-q")
        git(self.dir, "config", "user.email", "t@t")
        git(self.dir, "config", "user.name", "t")
        with open(os.path.join(self.dir, "s.py"), "w") as handle:
            handle.write("x = 1\n")
        git(self.dir, "add", "s.py")
        git(self.dir, "commit", "-qm", "base")

    def tearDown(self):
        self.tmp.cleanup()

    def test_write_fetch_apply_run_read(self):
        session = make_session(exec_relay=True, workspace=self.dir)
        session.conversation_id = "38458603496005378"
        sent = []
        session.send = lambda body, relay=False: sent.append(body) or {"ok": True}
        target = os.path.join(self.dir, "log.txt")
        with open(target, "w") as handle:
            handle.write("x\n")
        patch = "--- a/s.py\n+++ b/s.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n"
        session._relay_worker(["python3 -c 'import s'"], [target],
                              [(os.path.join(self.dir, "w.txt"), "hi")],
                              [], [patch])
        text = sent[0]
        self.assertLess(text.index("写入结果"), text.index("改动结果"))
        self.assertLess(text.index("改动结果"), text.index("本机执行结果"))
        self.assertLess(text.index("本机执行结果"), text.index("已附上"))
        with open(os.path.join(self.dir, "s.py")) as handle:
            self.assertEqual(handle.read(), "x = 2\n")


class SelfHealCase(unittest.TestCase):
    def test_snapshot_reports_runner_alive_false_when_idle(self):
        session = make_session()
        self.assertFalse(session.snapshot().get("runnerAlive"))

    def test_clear_stale_resets_running_with_dead_process(self):
        session = make_session()
        session.status = "running"
        session.phase = "执行中"
        self.assertTrue(session.clear_stale())
        self.assertEqual(session.status, "idle")
        self.assertFalse(session.snapshot().get("runnerAlive"))

    def test_js_has_self_heal_and_stream_close(self):
        self.assertIn("/api/web/recover", JS)
        self.assertIn("function reconcileTurn", JS)
        self.assertIn("runnerAlive", JS)
        self.assertIn("function setTakeover", JS)
        self.assertIn("stream closed", JS)


class ProtocolV90Case(unittest.TestCase):
    def test_apply_block_documented(self):
        self.assertIn("```apply", core.EXEC_RELAY_PROTOCOL)
        self.assertIn("写 → 取 → 改 → 执行 → 读", core.EXEC_RELAY_PROTOCOL)

    def test_fence_warning_present(self):
        self.assertIn("三连续反引号", core.EXEC_RELAY_PROTOCOL)


if __name__ == "__main__":
    unittest.main()
