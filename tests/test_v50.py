# -*- coding: utf-8 -*-
"""0.1.50：「更多」按钮点了没反应（行内 display:none 没复位）；长模型名走马灯。"""
import io
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402


class VersionCase(unittest.TestCase):
    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.55")
        js = io.open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()
        self.assertIn("var SCRIPT_VERSION = '0.1.55';", js)


class DrawerCase(unittest.TestCase):
    def setUp(self) -> None:
        self.js = io.open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()

    def test_inline_display_is_reset_when_shrink_clears(self) -> None:
        # 真因：离线/缺 token/收起时被写成行内 display:none，恢复后没人清回来，
        # 于是「更多」加了 open 类也打不开，里面的工作区/项目配置全看不见。
        self.assertIn("drawerBox.style.display = shrink ? 'none' : '';", self.js)
        self.assertNotIn("if (drawerBox && shrink) drawerBox.style.display = 'none';", self.js)

    def test_open_class_tracks_state(self) -> None:
        self.assertIn("drawerBox.classList.toggle('open', !shrink && !!S.drawer);", self.js)

    def test_drawer_still_toggles(self) -> None:
        self.assertIn("if (act === 'drawer') {", self.js)
        self.assertIn("S.drawer = !S.drawer;", self.js)

    def test_project_input_kept(self) -> None:
        self.assertIn('data-k="project"', self.js)


class MarqueeCase(unittest.TestCase):
    def setUp(self) -> None:
        self.js = io.open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()

    def test_model_names_not_truncated(self) -> None:
        # 0.1.48 及以前是 slice(0, 12)，把「DeepSeek V4.1 Flash」直接截一半
        self.assertNotIn("String(m.name).slice(0, 12)", self.js)
        self.assertIn("make('button', String(m.name)", self.js)

    def test_marquee_css_and_runtime_shift(self) -> None:
        self.assertIn("@keyframes dbg-roll", self.js)
        self.assertIn("--roll", self.js)
        self.assertIn("btn.classList.add('marquee');", self.js)

    def test_remeasure_after_layout(self) -> None:
        # 首帧宽度是 0，量不出溢出；布局完必须再量一次
        self.assertIn("paintModelPicker((S.config || {}).model || '');", self.js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
