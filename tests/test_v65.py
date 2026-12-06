# -*- coding: utf-8 -*-
"""0.1.65：status 的 PID 必须来自 /proc 实测，且不把 `sh -c "server.py ..."` 外壳算成第二个服务。"""
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAUNCHER = os.path.join(ROOT, "scripts", "doubao-gui")
TEXT = io.open(LAUNCHER, encoding="utf-8").read()


class StaticCase(unittest.TestCase):
    def test_basename_match(self) -> None:
        self.assertIn('os.path.basename(part) == "server.py"', TEXT)

    def test_skip_zombie(self) -> None:
        self.assertIn('if state == "Z"', TEXT)

    def test_status_prefers_proc(self) -> None:
        self.assertIn('LIVE="$(server_pids)"', TEXT)

    def test_version(self) -> None:
        sys.path.insert(0, ROOT)
        import core


def _free_port() -> int:
    import socket
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class LivePidCase(unittest.TestCase):
    # 固定端口会和上一轮残留进程撞车，每次现取空闲端口
    PORT = 0

    def setUp(self) -> None:
        type(self).PORT = _free_port()
        # 外壳进程必须用另一个端口：两个进程抢同一个 listen 端口时，
        # 输的一方 bind 抛异常直接退出，真实进程会死，测试随机挂（bind 竞速）。
        type(self).PORT2 = _free_port()
        self.tmp = tempfile.mkdtemp(prefix="v65-")
        self.conf = os.path.join(self.tmp, "doubao-cli-gui")
        os.makedirs(self.conf)
        io.open(os.path.join(self.conf, "config.json"), "w", encoding="utf-8").write(
            '{"bin": "/bin/true", "bridge_token": "abcdef1234567890", "workspace": "rel-dir"}'
        )
        io.open(os.path.join(self.conf, "gui.pid"), "w", encoding="utf-8").write("99999\n88888\n")
        # 真进程：argv[0]=python3, argv[1]=server.py（在临时目录里造一个同名占位）
        # 真服务：自己占端口（listener_pids 靠内核的 LISTEN inode 认人）
        io.open(os.path.join(self.tmp, "server.py"), "w", encoding="utf-8").write(
            "import socket, sys, time\n"
            "port = int(sys.argv[sys.argv.index('--port') + 1])\n"
            "s = socket.socket()\n"
            "s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)\n"
            "s.bind(('127.0.0.1', port))\n"
            "s.listen(5)\n"
            "while True: time.sleep(1)\n"
        )
        self.real = subprocess.Popen(
            [sys.executable, "server.py", "--port", str(self.PORT)], cwd=self.tmp,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        # 外壳：整条命令是 sh -c 的一个参数，pids 扫描必须忽略它
        self.wrap = subprocess.Popen(
            ["sh", "-c", "%s server.py --port %d" % (sys.executable, self.PORT2)], cwd=self.tmp,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        # 等真进程真的 listen 上再跑断言，别用固定 sleep 赌竞速
        deadline = time.time() + 5
        while time.time() < deadline:
            try:
                import socket
                self.sock = socket.create_connection(("127.0.0.1", self.PORT), timeout=0.2)
                break
            except OSError:
                time.sleep(0.1)
        else:
            self.sock = None
        if self.sock is None:
            raise RuntimeError("fake server 没能在 5 秒内 listen")

    def tearDown(self) -> None:
        for proc in (self.real, self.wrap):
            try:
                proc.kill()
            except Exception:
                pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_status(self) -> str:
        env = dict(os.environ, XDG_CONFIG_HOME=self.tmp, DOUBAO_GUI_PORT=str(self.PORT))
        return subprocess.run(["bash", LAUNCHER, "status"], capture_output=True, text=True, env=env).stdout

    def test_only_real_pid(self) -> None:
        out = self.run_status()
        self.assertIn("PID %d" % self.real.pid, out)
        self.assertNotIn("99999", out.split("提示")[0], "用了旧 pid 文件当 PID")
        self.assertNotIn("88888", out.split("提示")[0])

    def test_stale_pid_file_hint(self) -> None:
        self.assertIn("与实测不一致", self.run_status())

    def test_listener_is_port_owner(self) -> None:
        env = dict(os.environ, XDG_CONFIG_HOME=self.tmp, DOUBAO_GUI_PORT=str(self.PORT))
        out = subprocess.run(["bash", LAUNCHER, "diag"], capture_output=True, text=True, env=env).stdout
        owner = [line for line in out.splitlines() if line.startswith("占端口")][0]
        self.assertIn(str(self.real.pid), owner)
        self.assertNotIn(str(self.wrap.pid), owner, "把 sh -c 外壳当成了服务")

    def test_relative_workspace_warned(self) -> None:
        env = dict(os.environ, XDG_CONFIG_HOME=self.tmp, DOUBAO_GUI_PORT=str(self.PORT))
        out = subprocess.run(["bash", LAUNCHER, "cfg"], capture_output=True, text=True, env=env).stdout
        self.assertIn("相对路径", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
