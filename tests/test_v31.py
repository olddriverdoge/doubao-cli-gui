# -*- coding: utf-8 -*-
"""0.1.38：一份页面只跑一份脚本；同一句话被两份脚本各发一次时只放行一次。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402
import server  # noqa: E402


class DupCase(unittest.TestCase):
    def setUp(self) -> None:
        server._LAST_SEND.update({"text": "", "cid": "", "inst": "", "at": 0.0})

    def test_first_send_passes(self) -> None:
        self.assertIsNone(server._dup_send("继续", "38456840786070018", "iaaa"))

    def test_other_instance_dropped(self) -> None:
        server._dup_send("继续", "38456840786070018", "iaaa")
        hit = server._dup_send("继续", "38456840786070018", "ibbb")
        self.assertIsNotNone(hit)
        self.assertTrue(hit["duplicate"])
        self.assertFalse(hit["ok"])
        self.assertEqual(hit["lastCid"], "38456840786070018")

    def test_same_instance_retry_passes(self) -> None:
        server._dup_send("继续", "38456840786070018", "iaaa")
        self.assertIsNone(server._dup_send("继续", "38456840786070018", "iaaa"))

    def test_different_text_passes(self) -> None:
        server._dup_send("继续", "38456840786070018", "iaaa")
        self.assertIsNone(server._dup_send("停一下", "38456840786070018", "ibbb"))

    def test_old_script_without_inst_is_its_own_bucket(self) -> None:
        server._dup_send("继续", "38456840786070018", None)
        self.assertIsNotNone(server._dup_send("继续", "38456840786070018", "iaaa"))


class ScriptCase(unittest.TestCase):
    def setUp(self) -> None:
        with open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8") as fh:
            self.js = fh.read()

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.49")
        self.assertIn("var SCRIPT_VERSION = '0.1.49';", self.js)

    def test_single_instance_guard(self) -> None:
        self.assertIn("if (window.__DBG_BRIDGE_VER__) {", self.js)
        self.assertIn("本次注入已跳过", self.js)

    def test_duplicate_treated_as_sent(self) -> None:
        self.assertIn("if (r && r.duplicate) {", self.js)
        self.assertIn("另一份脚本的重复提交已忽略", self.js)

    def test_instance_id_in_payload(self) -> None:
        self.assertIn("payload.inst = INSTANCE_ID;", self.js)
        self.assertIn("var INSTANCE_ID = ", self.js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
