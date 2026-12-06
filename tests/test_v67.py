# -*- coding: utf-8 -*-
"""0.1.67：Termux 扫不到 socket 归属时按进程推定；端口被占要说清是谁；没起来的实例不许进 lock。"""
import io
import os
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAUNCHER = io.open(os.path.join(ROOT, "scripts", "doubao-gui"), encoding="utf-8").read()
SERVER = io.open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()


class LauncherCase(unittest.TestCase):
    def test_diag_fallback_label(self) -> None:
        self.assertIn("扫不到 socket 归属", LAUNCHER)

    def test_start_reports_foreign_owner(self) -> None:
        self.assertIn("已被别的进程占用", LAUNCHER)

    def test_busy_port_without_our_process(self) -> None:
        tmp = tempfile.mkdtemp(prefix="v67-")
        conf = os.path.join(tmp, "doubao-cli-gui")
        os.makedirs(conf)
        with io.open(os.path.join(conf, "config.json"), "w", encoding="utf-8") as handle:
            handle.write('{"bin": "/bin/true", "bridge_token": "abcdef1234567890"}')
        import socket
        sock = socket.socket()
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", 8996))
        sock.listen(1)
        try:
            env = dict(os.environ, XDG_CONFIG_HOME=tmp, DOUBAO_GUI_PORT="8996")
            proc = subprocess.run(["bash", "-c", "printf 'y\\n' | bash %s start" % os.path.join(ROOT, "scripts", "doubao-gui")],
                                  capture_output=True, text=True, env=env, timeout=30)
            out = proc.stdout + proc.stderr
            self.assertIn("已被别的进程占用", out)
            self.assertEqual(proc.returncode, 1)
        finally:
            sock.close()


class ServerCase(unittest.TestCase):
    def test_bind_before_register(self) -> None:
        bind = SERVER.index("ThreadingHTTPServer(")
        register = SERVER.index("SIBLINGS = _register_instance(port)")
        self.assertLess(bind, register, "还没绑定端口就把自己登记进 lock 了")

    def test_read_instances_exists(self) -> None:
        self.assertIn("def _read_instances", SERVER)
        self.assertIn("占着这个端口的是已有实例", SERVER)


if __name__ == "__main__":
    unittest.main(verbosity=2)
