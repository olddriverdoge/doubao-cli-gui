# -*- coding: utf-8 -*-
"""0.1.44：接过来的 run 结束后要自己回空闲；切会话要立刻接入。"""
import os
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402

MOCK = os.path.join(ROOT, "tests", "mock_doubao.py")
CID = "38456840786070018"
JS = open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()


class CloudWatchCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="v44-")
        core.CONFIG_DIR = self.tmp
        self.session = core.Session(
            {"bin": sys.executable, "binArgs": [MOCK], "workspace": self.tmp, "timeout": 30},
            lambda event: None,
        )

    def tearDown(self) -> None:
        os.environ.pop("MOCK_CLOUD_STATUS", None)

    def test_adopt_marks_cloud_only(self) -> None:
        os.environ["MOCK_CLOUD_STATUS"] = "running"
        self.session.switch(CID)
        self.assertTrue(self.session.cloud_only)
        self.assertEqual(self.session.status, "running")
        self.assertTrue(self.session.bridge_state()["cloudOnly"])

    def test_completion_flips_to_idle(self) -> None:
        os.environ["MOCK_CLOUD_STATUS"] = "running"
        self.session.switch(CID)
        self.assertEqual(self.session.status, "running")
        # 云端跑完了：没人回调，得靠自己的眼睛
        os.environ["MOCK_CLOUD_STATUS"] = "completed"
        self.session._cloud_watch_at = 0.0
        self.session._watch_cloud_only()
        self.assertEqual(self.session.status, "done")
        self.assertEqual(self.session.phase, "已完成")
        self.assertFalse(self.session.cloud_only)
        self.assertFalse(self.session.bridge_state()["cloudOnly"])
        self.assertTrue(any("云端这一轮已结束" in str(m.get("text")) for m in self.session.messages))

    def test_stopped_marks_cancelled(self) -> None:
        os.environ["MOCK_CLOUD_STATUS"] = "running"
        self.session.switch(CID)
        os.environ["MOCK_CLOUD_STATUS"] = "stopped"
        self.session._cloud_watch_at = 0.0
        self.session._watch_cloud_only()
        self.assertEqual(self.session.status, "done")
        self.assertEqual(self.session.phase, "已中止")

    def test_still_running_keeps_state(self) -> None:
        os.environ["MOCK_CLOUD_STATUS"] = "running"
        self.session.switch(CID)
        self.session._cloud_watch_at = 0.0
        self.session._watch_cloud_only()
        self.assertEqual(self.session.status, "running")
        self.assertTrue(self.session.cloud_only)

    def test_stop_clears_cloud_only(self) -> None:
        os.environ["MOCK_CLOUD_STATUS"] = "running"
        self.session.switch(CID)
        self.session.stop()
        self.assertFalse(self.session.cloud_only)


class FastAttachCase(unittest.TestCase):
    def test_version(self) -> None:
        self.assertIn("var SCRIPT_VERSION = '0.1.52';", JS)
        self.assertEqual(core.VERSION, "0.1.52")

    def test_history_hooks(self) -> None:
        self.assertIn("function hookHistory()", JS)
        self.assertIn("['pushState', 'replaceState']", JS)
        self.assertIn("window.addEventListener('popstate', onLocationChanged);", JS)
        self.assertIn("setTimeout(onLocationChanged, 30);", JS)

    def test_maybe_attach_extracted(self) -> None:
        self.assertIn("function maybeAttach()", JS)
        # 轮询里一次、路由变化里一次（在 setTimeout 中调用）
        self.assertGreaterEqual(JS.count("maybeAttach"), 3)

    def test_throttle_shorter(self) -> None:
        self.assertIn("< 2000) return;", JS)
        self.assertNotIn("< 5000) return;", JS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
