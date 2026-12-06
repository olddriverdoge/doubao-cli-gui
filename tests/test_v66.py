# -*- coding: utf-8 -*-
"""0.1.66：diag 顺手报 CLI 版本 / 是否支持原生服务 / 有没有更新。"""
import io
import os
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAUNCHER = os.path.join(ROOT, "scripts", "doubao-gui")
TEXT = io.open(LAUNCHER, encoding="utf-8").read()


class StaticCase(unittest.TestCase):
    def test_reports_cli_version(self) -> None:
        self.assertIn('"$BIN" --version', TEXT)

    def test_detects_native_service(self) -> None:
        self.assertIn("--service-start", TEXT)
        self.assertIn("原生服务", TEXT)

    def test_reports_update(self) -> None:
        self.assertIn("headless update check", TEXT)

    def test_runs_with_fake_cli(self) -> None:
        import tempfile
        tmp = tempfile.mkdtemp(prefix="v66-")
        conf = os.path.join(tmp, "doubao-cli-gui")
        os.makedirs(conf)
        fake = os.path.join(tmp, "fakecli")
        with io.open(fake, "w", encoding="utf-8") as handle:
            handle.write(
                "#!/bin/sh\n"
                "case \"$1\" in\n"
                "  --version) echo 'doubao 9.9.9' ;;\n"
                "  --help) echo '  --service-start  后台服务' ;;\n"
                "  headless) echo '{\"current\":\"9.9.9\",\"latest\":\"9.9.9\"}' ;;\n"
                "esac\n"
            )
        os.chmod(fake, 0o755)
        with io.open(os.path.join(conf, "config.json"), "w", encoding="utf-8") as handle:
            handle.write('{"bin": "%s", "bridge_token": "abcdef1234567890", "workspace": "/tmp"}' % fake)
        env = dict(os.environ, XDG_CONFIG_HOME=tmp, DOUBAO_GUI_PORT="8994")
        out = subprocess.run(["bash", LAUNCHER, "diag"], capture_output=True, text=True, env=env).stdout
        self.assertIn("doubao 9.9.9", out)
        self.assertIn("原生服务  有", out)
        self.assertIn("9.9.9", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
