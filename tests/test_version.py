# -*- coding: utf-8 -*-
"""版本号只在「三处一致 + 语义化 + 不倒退」这一个地方校验。

以前每个 test_vNN 都硬写 `assertEqual(core.VERSION, "0.1.xx")`，一共近百条，
每次 bump 就会把整套测试打红（0.1.64 时我被迫用 sed 全局替换，结果把历史用例
的语义也改了）。版本号属于「全项目唯一真源」，应该集中校验。
"""
import io
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402
import server  # noqa: E402

JS = io.open(os.path.join(ROOT, "web", "bridge.user.js"), encoding="utf-8").read()


def js_version() -> str:
    hit = re.search(r"//\s*@version\s+([0-9.]+)", JS)
    return hit.group(1) if hit else ""


def js_script_version() -> str:
    hit = re.search(r"var\s+SCRIPT_VERSION\s*=\s*'([0-9.]+)'", JS)
    return hit.group(1) if hit else ""


class VersionCase(unittest.TestCase):
    def test_semver(self) -> None:
        self.assertRegex(core.VERSION, r"^\d+\.\d+\.\d+$")

    def test_userscript_meta_matches(self) -> None:
        self.assertEqual(js_version(), core.VERSION)

    def test_userscript_runtime_matches(self) -> None:
        self.assertEqual(js_script_version(), core.VERSION)

    def test_served_script_version_matches(self) -> None:
        self.assertEqual(server._script_version(), core.VERSION)

    def test_not_below_floor(self) -> None:
        # 已发布过 0.1.64，任何回退都算违规
        parts = [int(x) for x in core.VERSION.split(".")]
        self.assertGreaterEqual(tuple(parts), (0, 1, 64))

    def test_no_hardcoded_versions_in_other_tests(self) -> None:
        bad = []
        for name in sorted(os.listdir(os.path.join(ROOT, "tests"))):
            if not (name.startswith("test_v") and name.endswith(".py")):
                continue
            with io.open(os.path.join(ROOT, "tests", name), encoding="utf-8") as handle:
                text = handle.read()
            for line in text.splitlines():
                s = line.strip()
                if s.startswith("self.assert") and re.search(r"0\.1\.\d+", s):
                    bad.append("%s: %s" % (name, s[:60]))
        self.assertEqual(bad, [], "版本号只能写在 core.py / bridge.user.js / test_version.py")


if __name__ == "__main__":
    unittest.main(verbosity=2)
