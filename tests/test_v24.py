# -*- coding: utf-8 -*-
"""0.1.38（在 0.1.22 基线上重做）：默认接管、模式按钮离缩起键远一点、官方停止同步本地、端口统一 8989。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402
import server  # noqa: E402


class ArgCase(unittest.TestCase):
    def _capture(self, argv):
        captured = {}

        class _Stop(Exception):
            pass

        def fake(*args, **kwargs):
            captured["args"] = args
            captured["kwargs"] = kwargs
            raise _Stop()

        original = server.serve
        server.serve = fake
        try:
            server.main(argv)
        except _Stop:
            pass
        finally:
            server.serve = original
        port = captured["args"][1]
        bridge = captured["kwargs"].get("bridge_only")
        if bridge is None and len(captured["args"]) > 6:
            bridge = captured["args"][6]
        return {"port": port, "bridge": bool(bridge)}

    def test_gui_and_bridge_share_8989(self) -> None:
        """GUI 和桥接不再分端口，都是 8989。"""
        self.assertEqual(self._capture([])["port"], 8989)
        self.assertEqual(self._capture(["--bridge-only"])["port"], 8989)

    def test_port_override_still_wins(self) -> None:
        self.assertEqual(self._capture(["--port", "9001"])["port"], 9001)


class ScriptCase(unittest.TestCase):
    def setUp(self) -> None:
        with open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8") as fh:
            self.text = fh.read()

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.50")
        self.assertIn("// @version      0.1.50", self.text)

    def test_single_port(self) -> None:
        self.assertIn("var DEFAULT_BASES = ['http://127.0.0.1:8989'];", self.text)
        self.assertNotIn("127.0.0.1:8765", self.text)

    def test_default_is_bridge(self) -> None:
        self.assertIn("return get(K.mode, 'bridge')", self.text)
        self.assertNotIn("return get(K.mode, 'probe')", self.text)

    def test_mode_button_not_next_to_collapse(self) -> None:
        head = self.text[self.text.index("'<div class=\"dbg-head\">'"):]
        head = head[: head.index("'<div class=\"dbg-body\">'")]
        self.assertNotIn('data-act="mode"', head)
        chips = self.text[self.text.index("'<div class=\"dbg-chips\">'"):]
        chips = chips[: chips.index("'<div class=\"dbg-auth\"")]
        self.assertIn('data-act="mode"', chips)

    def test_stop_sync_is_guarded(self) -> None:
        """停止要同步到本地，但不能把自己调 /api/web/stop 的请求再当成官方停止。"""
        self.assertIn("function isStop(", self.text)
        self.assertIn("function localStop(", self.text)
        self.assertIn("u.indexOf('/api/web/') >= 0", self.text)
        # 0.1.47：多了一个「■ 停止」按钮也调 localStop，所以是三处
        self.assertEqual(self.text.count("localStop();"), 3)

    def test_collapse_not_reopened_by_paint(self) -> None:
        self.assertIn("S.offline || S.needToken || S.collapsed", self.text)


class WrapperCase(unittest.TestCase):
    def test_default_port_8989(self) -> None:
        with open(os.path.join(ROOT, "scripts", "doubao-gui"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn('PORT="${DOUBAO_GUI_PORT:-8989}"', text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
