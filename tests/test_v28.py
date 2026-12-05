# -*- coding: utf-8 -*-
"""0.1.38：认不出会话就让用户选，选完锁定并按名字显示，不再默认「新会话」。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402


class ScriptCase(unittest.TestCase):
    def setUp(self) -> None:
        with open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8") as fh:
            self.js = fh.read()

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.55")
        self.assertIn("// @version      0.1.55", self.js)

    def test_lock_key_and_resolution(self) -> None:
        self.assertIn("cid: 'dbg.bridge.cid'", self.js)
        self.assertIn("function lockedCid()", self.js)
        self.assertIn("return cidFromUrl() || learnedCid || lockedCid();", self.js)

    def test_prompt_when_unknown(self) -> None:
        self.assertIn("function openCidPicker()", self.js)
        self.assertIn("没认出当前会话，先在「会话」里选一个（选完会锁定）", self.js)
        self.assertIn("未识别 · 请选择", self.js)

    def test_no_silent_fresh(self) -> None:
        """认不出会话时不许偷偷 fresh，只有明确点「新会话」才新建。"""
        self.assertIn("else if (S.fresh) payload.fresh = true;", self.js)
        self.assertIn("if (S.fresh) body.fresh = true;", self.js)

    def test_show_title(self) -> None:
        self.assertIn("function cidTitle(cid)", self.js)
        # 0.1.47：顶部改用统一标签，「名字 · 尾号」，不再单独拼 title
        self.assertIn("else parts.push('会话 ' + cidLabel(showCid));", self.js)
        self.assertIn("会话 未识别", self.js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
