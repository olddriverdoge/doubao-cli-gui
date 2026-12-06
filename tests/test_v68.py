# -*- coding: utf-8 -*-
"""0.1.68：doubao-gui probe 只读观测，不伪造 intent。"""
import io
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBE = io.open(os.path.join(ROOT, "scripts", "live_probe.py"), encoding="utf-8").read()
LAUNCHER = io.open(os.path.join(ROOT, "scripts", "doubao-gui"), encoding="utf-8").read()


class ProbeCase(unittest.TestCase):
    def test_hits_readonly_endpoints(self) -> None:
        for path in ("/api/web/ping", "/api/web/state", "/api/web/models?force=1"):
            self.assertIn(path, PROBE)

    def test_never_fakes_send(self) -> None:
        self.assertNotIn("/api/web/send", PROBE)
        self.assertNotIn("/api/web/intent", PROBE)

    def test_has_watch_mode(self) -> None:
        self.assertIn("--watch", PROBE)
        self.assertIn("现在去页面里点发送", PROBE)

    def test_wired_into_launcher(self) -> None:
        self.assertIn("probe)", LAUNCHER)
        self.assertIn("scripts/live_probe.py", LAUNCHER)


if __name__ == "__main__":
    unittest.main(verbosity=2)
