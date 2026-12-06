# -*- coding: utf-8 -*-
"""0.1.64：把 GUI + 本地 CLI 注册成常驻服务，重启后能接回没跑完的那一轮。"""
import io
import json
import os
import stat
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402
import service  # noqa: E402

SERVER = io.open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
LAUNCHER = io.open(os.path.join(ROOT, "scripts", "doubao-gui"), encoding="utf-8").read()


class UnitCase(unittest.TestCase):
    def test_systemd_unit(self) -> None:
        text = service.systemd_unit("/opt/app", "/usr/bin/python3", 8989, "/home/u")
        for token in ("Restart=always", "RestartSec=3", "WantedBy=default.target",
                      "ExecStart=/usr/bin/python3 /opt/app/server.py --port 8989",
                      "WorkingDirectory=/opt/app"):
            self.assertIn(token, text)

    def test_termux_scripts(self) -> None:
        run = service.termux_run_text("/data/app", "/usr/bin/python3", 8989)
        self.assertIn("exec /usr/bin/python3 /data/app/server.py --port 8989", run)
        boot = service.termux_boot_text("/data/app", "/usr/bin/python3", 8989, "/tmp/s.log")
        self.assertIn("sv up doubao-gui", boot)
        self.assertIn("nohup", boot)
        # 0.1.64：runsvdir 没起时 sv 只会报 supervise/ok 不存在，开机脚本要先拉起它
        self.assertIn("runsvdir", boot)
        self.assertIn('pgrep -f "runsvdir $SVDIR"', boot)

    def test_status_reports_runsvdir_and_port(self) -> None:
        home = tempfile.mkdtemp(prefix="v57s-")
        info = service.status("termux", home=home, prefix=os.path.join(home, "usr"), port=65001)
        self.assertIn("runsvdir", info)
        self.assertIn("port_alive", info)
        self.assertFalse(info["port_alive"])

    def test_generic_script_detaches(self) -> None:
        text = service.generic_script_text("/opt/app", "/usr/bin/python3", 8989, "/tmp/s.log")
        self.assertIn("setsid", text)
        self.assertIn('server.py --port "$PORT"', text)
        self.assertIn("8989", text)
        # 0.1.64：重复执行是安全的，端口活着就直接退出
        self.assertIn('if [ "$(alive)" = "1" ]', text)
        self.assertIn("exit 0", text)


class InstallCase(unittest.TestCase):
    def test_systemd_install_and_uninstall(self) -> None:
        home = tempfile.mkdtemp(prefix="v55-")
        result = service.install("systemd", ROOT, 8989, home=home, python="/usr/bin/python3")
        unit = os.path.join(home, ".config", "systemd", "user", "doubao-gui.service")
        self.assertIn(unit, result["files"])
        self.assertTrue(os.path.isfile(unit))
        self.assertIn("Restart=always", io.open(unit, encoding="utf-8").read())
        self.assertTrue(any("enable --now" in hint for hint in result["hints"]))
        removed = service.uninstall("systemd", home=home)
        self.assertIn(unit, removed["removed"])
        self.assertFalse(os.path.exists(unit))

    def test_termux_install(self) -> None:
        home = tempfile.mkdtemp(prefix="v55t-")
        prefix = os.path.join(home, "usr")
        result = service.install("termux", ROOT, 8989, home=home, prefix=prefix,
                                 python="/usr/bin/python3")
        files = result["files"]
        self.assertEqual(len(files), 3)
        for path in files:
            self.assertTrue(os.path.isfile(path), path)
            self.assertTrue(os.stat(path).st_mode & stat.S_IXUSR, path)
        self.assertTrue(os.path.isfile(os.path.join(home, ".termux", "boot", "doubao-gui.sh")))
        # 0.1.64：run 脚本必须在 $PREFIX/var/service，不能在 $HOME/var/service
        run = os.path.join(prefix, "var", "service", "doubao-gui", "run")
        self.assertIn(run, result["files"])
        self.assertFalse(os.path.exists(os.path.join(home, "var", "service", "doubao-gui", "run")))
        self.assertTrue(any("SVDIR=" in hint for hint in result["hints"]))

    def test_termux_prefix_from_env(self) -> None:
        home = tempfile.mkdtemp(prefix="v56e-")
        prefix = os.path.join(home, "usr")
        old = os.environ.get("PREFIX")
        os.environ["PREFIX"] = prefix
        try:
            result = service.install("termux", ROOT, 8989, home=home, python="/usr/bin/python3")
        finally:
            if old is None:
                os.environ.pop("PREFIX", None)
            else:
                os.environ["PREFIX"] = old
        self.assertIn(os.path.join(prefix, "var", "service", "doubao-gui", "run"), result["files"])

    def test_uninstall_cleans_legacy_home_dir(self) -> None:
        home = tempfile.mkdtemp(prefix="v56l-")
        legacy = os.path.join(home, "var", "service", "doubao-gui")
        os.makedirs(legacy)
        with io.open(os.path.join(legacy, "run"), "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\n")
        removed = service.uninstall("termux", home=home, prefix=os.path.join(home, "usr"))
        self.assertIn(legacy, removed["removed"])
        self.assertFalse(os.path.exists(legacy))

    def test_generic_install(self) -> None:
        home = tempfile.mkdtemp(prefix="v55g-")
        result = service.install("generic", ROOT, 8989, home=home)
        path = os.path.join(home, ".config", "doubao-cli-gui", "service.sh")
        self.assertIn(path, result["files"])
        self.assertIn("setsid", io.open(path, encoding="utf-8").read())
        self.assertTrue(any(".bashrc" in hint for hint in result["hints"]))

    def test_detect_termux(self) -> None:
        self.assertEqual(service.detect_kind(environ={}, prefix="/data/data/com.termux/files/usr"),
                         "termux")


class RestoreCase(unittest.TestCase):
    def build(self, payload: dict):
        tmp = tempfile.mkdtemp(prefix="v55r-")
        core.CONFIG_DIR = tmp
        core.CONFIG_PATH = os.path.join(tmp, "config.json")
        script = os.path.join(tmp, "cli.sh")
        with io.open(script, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("#!/bin/sh\ncat <<'JSON'\n%s\nJSON\n" % json.dumps(payload))
        os.chmod(script, 0o755)
        session = core.Session(
            {"bin": script, "workspace": tmp, "timeout": 30, "bridge_token": "t",
             "last_conversation": "38456728798990594", "last_run": "run-9"},
            lambda event: None,
        )
        session.resumed = []
        session.resume = lambda: (session.resumed.append(1) or {"ok": True})
        return session

    def test_takes_over_running_run(self) -> None:
        session = self.build({"status": "running", "runId": "run-9"})
        result = session.restore_last_run()
        self.assertTrue(result["ok"])
        self.assertEqual(session.conversation_id, "38456728798990594")
        self.assertEqual(session.run_id, "run-9")
        self.assertEqual(session.resumed, [1])

    def test_finished_run_is_left_alone(self) -> None:
        session = self.build({"status": "completed"})
        result = session.restore_last_run()
        self.assertFalse(result["ok"])
        self.assertEqual(result["skipped"], "not-running")
        self.assertEqual(session.resumed, [])

    def test_only_once(self) -> None:
        session = self.build({"status": "running", "runId": "run-9"})
        session.restore_last_run()
        again = session.restore_last_run()
        self.assertEqual(again["skipped"], "already")

    def test_remember_run_persists(self) -> None:
        session = self.build({"status": "completed"})
        session.config.pop("last_run", None)
        session.config.pop("last_conversation", None)
        session.conversation_id = "38456728798990594"
        session.run_id = "run-77"
        session._remember_run()
        with io.open(core.CONFIG_PATH, encoding="utf-8") as handle:
            saved = json.loads(handle.read())
        self.assertEqual(saved["last_run"], "run-77")
        self.assertEqual(saved["last_conversation"], "38456728798990594")


class StopCase(unittest.TestCase):
    def test_shutdown_runner_kills_child_only(self) -> None:
        class FakeRunner:
            def __init__(self):
                self.alive_flag = True
                self.stopped = 0
                self.abandoned = 0

            def alive(self):
                return self.alive_flag

            def stop(self):
                self.stopped += 1
                self.alive_flag = False
                return True

            def abandon(self):
                self.abandoned += 1
                return True

        session = object.__new__(core.Session)
        session.runner = FakeRunner()
        session.status = "running"
        session.phase = "执行中"
        session.shutdown_runner()
        self.assertEqual(session.runner.stopped, 1)
        self.assertEqual(session.runner.abandoned, 0)
        self.assertEqual(session.status, "stopped")

    def test_server_handles_sigterm(self) -> None:
        self.assertIn("signal.signal(signal.SIGTERM, _on_term)", SERVER)
        self.assertIn("session.shutdown_runner()", SERVER)


class StopPathCase(unittest.TestCase):
    def test_launcher_stops_via_shutdown_api(self) -> None:
        self.assertIn("/api/shutdown", LAUNCHER)
        self.assertIn("server_pids", LAUNCHER)
        # 停不掉时必须如实报错，不能再打印「已停止」
        self.assertIn("没停掉：", LAUNCHER)
        self.assertIn("kill -9 $(server_pids)", LAUNCHER)

    def test_service_script_records_pid(self) -> None:
        text = service.generic_script_text("/opt/app", "/usr/bin/python3", 8989, "/tmp/s.log")
        self.assertIn("gui.pid", text)
        self.assertIn("echo $$", text)

    def test_shutdown_endpoint_collects_runner(self) -> None:
        segment = SERVER[SERVER.index('path == "/api/shutdown"'):]
        self.assertIn("self.session.shutdown_runner()", segment[:600])


class WiringCase(unittest.TestCase):
    def test_server_restores_on_boot(self) -> None:
        self.assertIn("session.restore_last_run()", SERVER)
        self.assertIn('"--no-restore"', SERVER)

    def test_launcher_has_service_commands(self) -> None:
        for command in ("install-service", "uninstall-service", "service-status"):
            self.assertIn(command, LAUNCHER)


if __name__ == "__main__":
    unittest.main(verbosity=2)
