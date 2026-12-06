# -*- coding: utf-8 -*-
"""0.1.91：apply 的判定不再依赖环境残留。

0.1.90 用 `workspace/.git` 是否存在决定走 `git apply` 还是 `patch`。两边语义不等价：
`patch` 默认 2 级 fuzz，上下文写错也能硬挪到别处「成功」——同一份 diff、同一个文件，
结果取决于工作区里有没有那个跟代码无关的 `.git`。这一版把这条路收敛成一条：

1. 只看「有没有 git 这个程序」，不看「是不是仓库」（git apply 不要求是仓库）。
2. 基址由 diff 自己决定：target 在哪个根下真实存在就用哪个根（工作区 → 代码目录 → 家目录）。
3. 回灌只报实测：落盘后重算 sha1，写「旧 → 新」，不复述补丁里的字。
"""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402


def git(root, *args):
    return subprocess.run(["git"] + list(args), cwd=root, capture_output=True, text=True)


class DiffNameCase(unittest.TestCase):
    def test_strips_prefix_quote_and_tab(self):
        self.assertEqual(core._diff_name(" b/src/a.py"), "src/a.py")
        self.assertEqual(core._diff_name(' "b/src/a b.py"\t2024'), "src/a b.py")
        self.assertEqual(core._diff_name(" /dev/null"), "")
        self.assertEqual(core._diff_name(" ./a/x.py"), "x.py")

    def test_delete_takes_minus_side(self):
        patch = ("--- a/gone.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-bye\n")
        self.assertEqual(core.patch_targets(patch), ["gone.txt"])

    def test_add_and_modify(self):
        patch = ("--- /dev/null\n+++ b/new.txt\n@@ -0,0 +1 @@\n+hi\n"
                 "--- a/old.txt\n+++ b/old.txt\n@@ -1 +1 @@\n-a\n+b\n")
        self.assertEqual(core.patch_targets(patch), ["new.txt", "old.txt"])


class BaseCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.work = os.path.join(self.dir, "work")
        self.code = os.path.join(self.dir, "code")
        os.makedirs(self.work)
        os.makedirs(self.code)

    def tearDown(self):
        self.tmp.cleanup()

    def test_bases_order_and_dedup(self):
        bases = core.apply_bases(self.work)
        self.assertEqual(bases[0], self.work)
        self.assertIn(os.path.dirname(os.path.abspath(core.__file__)), bases)
        self.assertEqual(len(bases), len(set(bases)))

    def test_picks_dir_where_target_exists(self):
        with open(os.path.join(self.code, "core.py"), "w") as handle:
            handle.write("x\n")
        root = core.pick_apply_root(["core.py"], [self.work, self.code])
        self.assertEqual(root, self.code)

    def test_workspace_wins_tie(self):
        for base, text in ((self.code, "code\n"), (self.work, "work\n")):
            with open(os.path.join(base, "same.txt"), "w") as handle:
                handle.write(text)
        root = core.pick_apply_root(["same.txt"], [self.work, self.code])
        self.assertEqual(root, self.work)

    def test_unknown_target_falls_back_to_first_base(self):
        root = core.pick_apply_root(["deep/nowhere/x.txt"], [self.work, self.code])
        self.assertEqual(root, self.work)


class StrictApplyCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, name, text):
        path = os.path.join(self.dir, name)
        with open(path, "w") as handle:
            handle.write(text)
        return path

    def test_git_bin_detected(self):
        self.assertTrue(core.git_bin())

    def test_applies_without_repo(self):
        path = self._write("note.txt", "alpha\nbeta\ngamma\n")
        # 确认这目录真不是仓库
        self.assertNotEqual(git(self.dir, "rev-parse", "--show-toplevel").returncode, 0)
        patch = ("--- a/note.txt\n+++ b/note.txt\n@@ -1,3 +1,3 @@\n"
                 " alpha\n-beta\n+BETA\n gamma\n")
        summary = core.apply_blocks(self.dir, [patch])
        self.assertIn("已应用", summary)
        self.assertIn("git apply", summary)
        with open(path) as handle:
            self.assertEqual(handle.read(), "alpha\nBETA\ngamma\n")

    def test_fuzzy_context_rejected(self):
        """上下文写错两位：patch 会 fuzz 通过，git apply 必须拒绝。"""
        path = self._write("y.txt", "alpha\nbeta\ngamma\n")
        patch = ("--- a/y.txt\n+++ b/y.txt\n@@ -1,3 +1,3 @@\n"
                 " alphaXX\n-beta\n+BETA\n gammaXX\n")
        summary = core.apply_blocks(self.dir, [patch])
        self.assertIn("没有应用", summary)
        with open(path) as handle:
            self.assertEqual(handle.read(), "alpha\nbeta\ngamma\n")

    def test_report_is_measured(self):
        self._write("m.txt", "one\ntwo\n")
        patch = "--- a/m.txt\n+++ b/m.txt\n@@ -1,2 +1,2 @@\n-one\n+ONE\n two\n"
        summary = core.apply_blocks(self.dir, [patch])
        before = core.file_fingerprint(os.path.join(self.dir, "m.txt"))["sha1"]
        self.assertIn("→", summary)
        self.assertIn(before[:12], summary)
        self.assertIn("基址 " + self.dir, summary)

    def test_failed_patch_reports_nothing_moved(self):
        self._write("k.txt", "one\ntwo\n")
        patch = "--- a/k.txt\n+++ b/k.txt\n@@ -1,2 +1,2 @@\n-nope\n+NOPE\n two\n"
        summary = core.apply_blocks(self.dir, [patch])
        self.assertIn("没有应用", summary)
        self.assertNotIn("已被改动", summary)

    def test_delete_and_create(self):
        self._write("bye.txt", "bye\n")
        patch = ("--- a/bye.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-bye\n"
                 "--- /dev/null\n+++ b/hi.txt\n@@ -0,0 +1 @@\n+hi\n")
        summary = core.apply_blocks(self.dir, [patch])
        self.assertIn("已删除 bye.txt", summary)
        self.assertIn("新建 hi.txt", summary)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "bye.txt")))
        with open(os.path.join(self.dir, "hi.txt")) as handle:
            self.assertEqual(handle.read(), "hi\n")

    def test_no_leftovers(self):
        self._write("l.txt", "a\n")
        patch = "--- a/l.txt\n+++ b/l.txt\n@@ -1 +1 @@\n-a\n+b\n"
        core.apply_blocks(self.dir, [patch])
        self.assertEqual([n for n in os.listdir(self.dir)
                          if n.endswith(core.RELAY_TMP_SUFFIX)], [])

    def test_patch_fallback_is_strict_too(self):
        """没有 git 时退回 patch，但必须 -F0：同样的模糊补丁要拒绝。"""
        path = self._write("z.txt", "alpha\nbeta\ngamma\n")
        original = core.git_bin
        core.git_bin = lambda: ""
        try:
            patch = ("--- a/z.txt\n+++ b/z.txt\n@@ -1,3 +1,3 @@\n"
                     " alphaXX\n-beta\n+BETA\n gammaXX\n")
            summary = core.apply_blocks(self.dir, [patch])
            self.assertIn("没有应用", summary)
            with open(path) as handle:
                self.assertEqual(handle.read(), "alpha\nbeta\ngamma\n")
            ok = "--- a/z.txt\n+++ b/z.txt\n@@ -1,3 +1,3 @@\n alpha\n-beta\n+BETA\n gamma\n"
            summary = core.apply_blocks(self.dir, [ok])
            self.assertIn("patch -F0", summary)
            with open(path) as handle:
                self.assertEqual(handle.read(), "alpha\nBETA\ngamma\n")
        finally:
            core.git_bin = original


class NoIsGitCase(unittest.TestCase):
    def test_decision_no_longer_reads_dot_git(self):
        import inspect
        src = inspect.getsource(core.apply_blocks)
        self.assertNotIn('".git"', src)
        self.assertNotIn("is_git", src)


if __name__ == "__main__":
    unittest.main()
