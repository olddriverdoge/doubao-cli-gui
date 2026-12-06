# -*- coding: utf-8 -*-
"""0.1.46：撤掉「一键书签页」，改成启动即打印手机 Chrome 要填的那一行。"""
import os
import subprocess
import sys
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.request import urlopen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402

TOKEN = "aaaabbbbccccdddd"


class StartPrintsBookmarkCase(unittest.TestCase):
    def setUp(self) -> None:
        self.home = tempfile.mkdtemp(prefix="v46-")
        cfg = os.path.join(self.home, "doubao-cli-gui")
        os.makedirs(cfg, exist_ok=True)
        with open(os.path.join(cfg, "config.json"), "w", encoding="utf-8") as fh:
            fh.write('{"bin":"python3","workspace":"/tmp","timeout":60,'
                     '"bridge_token":"%s"}' % TOKEN)

    def run_script(self, *args: str) -> str:
        env = dict(os.environ, XDG_CONFIG_HOME=self.home)
        proc = subprocess.run(["bash", os.path.join(ROOT, "scripts", "doubao-gui")] + list(args),
                              capture_output=True, text=True, env=env, timeout=60)
        return proc.stdout + proc.stderr

    def test_version(self) -> None:
        self.assertEqual(core.VERSION, "0.1.60")

    def test_bridge_prints_ready_bookmark(self) -> None:
        out = self.run_script("bridge")
        self.assertIn("javascript:(function(){", out)
        self.assertIn("var t='%s'" % TOKEN, out)
        self.assertIn("/api/web/bridge.js?t=", out)
        self.assertIn("/api/web/userscript?t=%s" % TOKEN, out)
        # 不能再让用户手填 token，也不能出现被 URL 编码坏的引号
        self.assertNotIn("prompt(", out)
        self.assertNotIn("%27", out)

    def test_start_hint_mentions_chrome(self) -> None:
        src = open(os.path.join(ROOT, "scripts", "doubao-gui"), encoding="utf-8").read()
        self.assertIn("hint_inject", src)
        self.assertIn("手机 Chrome", src)
        self.assertIn("Chrome for Android 不执行", src)

    def test_bookmark_page_removed(self) -> None:
        src = open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
        self.assertNotIn("/api/web/bookmark", src)
        self.assertNotIn("_web_bookmarklet", src)

    def test_bridge_js_version(self) -> None:
        js = open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()
        self.assertIn("var SCRIPT_VERSION = '0.1.60';", js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
