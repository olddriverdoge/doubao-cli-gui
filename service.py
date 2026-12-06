#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 doubao-cli-gui 注册成常驻服务（0.1.55）。

目标：让「第三方 CLI + GUI」具备官方 CLI 那种「后台一直在、随时调用本地环境」的体验——
终端关了、手机锁屏、甚至重启后，服务自己起来，agent 那一轮继续跑。

支持三种落地方式：
  systemd（Linux 桌面/服务器，用户级 unit + linger）
  termux（Termux + termux-services + Termux:Boot）
  generic（没有服务管理器的环境：给一段 nohup 脚本 + crontab 提示）

本模块只负责「生成/安装/查询/卸载」，不擅自 enable/start；`--apply` 才执行。
"""
import argparse
import os
import shutil
import subprocess
import sys

SERVICE = "doubao-gui"
UNIT_NAME = SERVICE + ".service"


def _port_alive(port: int, host: str = "127.0.0.1") -> bool:
    import socket
    probe = socket.socket()
    probe.settimeout(0.6)
    try:
        probe.connect((host, int(port)))
        return True
    except Exception:
        return False
    finally:
        probe.close()


def detect_kind(environ=None, prefix: str = "") -> str:
    env = environ if environ is not None else os.environ
    prefix = prefix or env.get("PREFIX", "")
    if "com.termux" in prefix:
        return "termux"
    if shutil.which("systemctl"):
        return "systemd"
    return "generic"


def systemd_unit(app_dir: str, python: str, port: int, home: str = "") -> str:
    home = home or os.path.expanduser("~")
    return """[Unit]
Description=doubao-cli-gui bridge (local CLI as a long-running service)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory={app}
Environment=PYTHONUNBUFFERED=1
Environment=HOME={home}
ExecStart={python} {app}/server.py --port {port}
Restart=always
RestartSec=3
KillMode=mixed
TimeoutStopSec=15

[Install]
WantedBy=default.target
""".format(app=app_dir, python=python, port=int(port), home=home)


def termux_run_text(app_dir: str, python: str, port: int) -> str:
    return """#!/data/data/com.termux/files/usr/bin/sh
# doubao-cli-gui · termux-services run 脚本
exec 2>&1
termux-wake-lock 2>/dev/null || true
exec {python} {app}/server.py --port {port}
""".format(app=app_dir, python=python, port=int(port))


def termux_boot_text(app_dir: str, python: str, port: int, log_path: str) -> str:
    return """#!/data/data/com.termux/files/usr/bin/sh
# Termux:Boot 开机自启（放在 ~/.termux/boot/ 并 chmod +x）
termux-wake-lock 2>/dev/null || true
SVDIR="${{PREFIX:-/data/data/com.termux/files/usr}}/var/service"
export SVDIR
# runsvdir 不在的话 sv up 只会报 supervise/ok 不存在，这里先把它拉起来
if [ -d "$SVDIR" ] && ! pgrep -f "runsvdir $SVDIR" >/dev/null 2>&1; then
  if command -v runsvdir >/dev/null 2>&1; then
    nohup runsvdir "$SVDIR" >/dev/null 2>&1 &
    sleep 1
  fi
fi
if command -v sv >/dev/null 2>&1 && [ -d "$SVDIR/doubao-gui" ]; then
  sv up doubao-gui 2>/dev/null && exit 0
fi
nohup {python} {app}/server.py --port {port} >> "{log}" 2>&1 &
""".format(app=app_dir, python=python, port=int(port), log=log_path)


def generic_script_text(app_dir: str, python: str, port: int, log_path: str) -> str:
    return """#!/usr/bin/env bash
# 没有 systemd / termux-services 时的兜底：setsid + nohup，终端关掉也不退。
# 0.1.58：可以安全地放进 ~/.bashrc —— 端口已经有人监听就直接退出，不会起第二份。
set -u
PORT="${{DOUBAO_GUI_PORT:-{port}}}"
mkdir -p "$(dirname "{log}")"

alive() {{
  {python} - "$PORT" <<'PY' 2>/dev/null
import socket, sys
s = socket.socket(); s.settimeout(0.6)
try:
    s.connect(("127.0.0.1", int(sys.argv[1]))); print(1)
except Exception:
    print(0)
finally:
    s.close()
PY
}}

if [ "$(alive)" = "1" ]; then
  exit 0
fi

if command -v termux-wake-lock >/dev/null 2>&1; then termux-wake-lock 2>/dev/null || true; fi
# exec 之后 pid 不变，先在 pid 文件里写下自己，doubao-gui stop 才有确定的落点
echo $$ > "$(dirname "{log}")/gui.pid"
exec setsid {python} {app}/server.py --port "$PORT" >> "{log}" 2>&1 < /dev/null
""".format(app=app_dir, python=python, port=int(port), log=log_path)


def termux_prefix() -> str:
    """Termux 的 $PREFIX（例如 /data/data/com.termux/files/usr）。

    sv 只认 $PREFIX/var/service，装到 $HOME/var/service 会报
    「unable to change to service directory」。这里按 PREFIX → 解释器路径 → 兜底 找。
    """
    env_prefix = os.environ.get("PREFIX", "")
    if "com.termux" in env_prefix:
        return env_prefix
    exe = sys.executable or ""
    if "com.termux" in exe:
        return os.path.dirname(os.path.dirname(exe))
    return env_prefix or "/data/data/com.termux/files/usr"


def svdir(prefix: str = "") -> str:
    return os.path.join(prefix or termux_prefix(), "var", "service")


def paths(kind: str, home: str, prefix: str) -> dict:
    if kind == "systemd":
        base = os.path.join(home, ".config", "systemd", "user")
        return {"unit": os.path.join(base, UNIT_NAME)}
    if kind == "termux":
        prefix = prefix or termux_prefix()
        return {
            "run": os.path.join(prefix, "var", "service", SERVICE, "run"),
            "boot": os.path.join(home, ".termux", "boot", SERVICE + ".sh"),
            "generic": os.path.join(home, ".config", "doubao-cli-gui", "service.sh"),
        }
    return {"generic": os.path.join(home, ".config", "doubao-cli-gui", "service.sh")}


def _write(path: str, text: str, mode: int = 0o755) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    try:
        os.chmod(path, mode)
    except Exception:
        pass
    return path


def install(kind: str, app_dir: str, port: int, home: str = "", prefix: str = "",
            python: str = "") -> dict:
    home = home or os.path.expanduser("~")
    if kind == "termux" and not prefix:
        prefix = termux_prefix()
    python = python or sys.executable or "python3"
    app_dir = os.path.abspath(app_dir)
    log_path = os.path.join(home, ".config", "doubao-cli-gui", "server.log")
    target = paths(kind, home, prefix)
    written = []
    hints = []
    if kind == "systemd":
        written.append(_write(target["unit"], systemd_unit(app_dir, python, port, home), 0o644))
        hints += [
            "systemctl --user daemon-reload",
            "systemctl --user enable --now " + UNIT_NAME,
            "loginctl enable-linger %s   # 没登录也让它跑" % (os.environ.get("USER") or "$USER"),
            "systemctl --user status " + UNIT_NAME,
        ]
    elif kind == "termux":
        written.append(_write(target["run"], termux_run_text(app_dir, python, port)))
        written.append(_write(target["boot"], termux_boot_text(app_dir, python, port, log_path)))
        written.append(_write(target["generic"], generic_script_text(app_dir, python, port, log_path)))
        service_dir = svdir(prefix)
        hints += [
            "pkg install termux-services termux-boot   # 没装服务/开机自启才需要",
            # 0.1.57：runsvdir 没起时 sv 只会说 supervise/ok 不存在，先把 runit 拉起来
            'pgrep -f "runsvdir %s" >/dev/null || nohup runsvdir %s >/dev/null 2>&1 &' % (service_dir, service_dir),
            "SVDIR=%s sv up doubao-gui" % service_dir,
            "SVDIR=%s sv status doubao-gui" % service_dir,
            "不想用 sv：bash %s  # setsid 兜底，不依赖 runsvdir（重复执行是安全的）" % target["generic"],
            "装 Termux:Boot 后，开机脚本已放到 ~/.termux/boot/（记得在系统里打开 Termux:Boot 一次）",
        ]
    else:
        written.append(_write(target["generic"], generic_script_text(app_dir, python, port, log_path)))
        hints += [
            "直接运行：bash %s" % target["generic"],
            "每次开终端自启：往 ~/.bashrc 加一行  pgrep -f 'server.py --port %d' >/dev/null || nohup bash %s >/dev/null 2>&1 &"
            % (int(port), target["generic"]),
            "要开机自启：crontab -e 加一行  @reboot %s" % target["generic"],
        ]
    return {"ok": True, "kind": kind, "files": written, "hints": hints}


def uninstall(kind: str, home: str = "", prefix: str = "") -> dict:
    home = home or os.path.expanduser("~")
    target = paths(kind, home, prefix)
    removed = []
    for path in target.values():
        try:
            if os.path.isfile(path):
                os.unlink(path)
                removed.append(path)
        except Exception:
            pass
    if kind == "termux":
        # 0.1.56：0.1.55 把 run 脚本错写到 ~/var/service（sv 只认 $PREFIX/var/service），清掉
        legacy = os.path.join(home, "var", "service", SERVICE)
        if os.path.isdir(legacy):
            try:
                for name in ("run", "down", "finish"):
                    path = os.path.join(legacy, name)
                    if os.path.isfile(path):
                        os.unlink(path)
                os.rmdir(legacy)
                removed.append(legacy)
            except Exception:
                pass
    hints = []
    if kind == "systemd":
        hints = ["systemctl --user disable --now " + UNIT_NAME, "systemctl --user daemon-reload"]
    elif kind == "termux":
        hints = ["SVDIR=%s sv down doubao-gui 2>/dev/null || true" % svdir(prefix)]
    return {"ok": True, "kind": kind, "removed": removed, "hints": hints}


def status(kind: str, home: str = "", prefix: str = "", port: int = 8989) -> dict:
    home = home or os.path.expanduser("~")
    target = paths(kind, home, prefix)
    installed = any(os.path.isfile(path) for path in target.values())
    active = ""
    extra = {}
    if kind == "systemd":
        try:
            active = subprocess.run(["systemctl", "--user", "is-active", UNIT_NAME],
                                    capture_output=True, text=True, timeout=5).stdout.strip()
        except Exception:
            active = "unknown"
    elif kind == "termux":
        env = dict(os.environ, SVDIR=svdir(prefix))
        try:
            active = subprocess.run(["sv", "status", SERVICE], capture_output=True,
                                    text=True, timeout=5, env=env).stdout.strip()
        except Exception:
            active = "unknown"
        try:
            running_dirs = subprocess.run(["pgrep", "-af", "runsvdir"],
                                          capture_output=True, text=True, timeout=5).stdout
            extra["runsvdir"] = svdir(prefix) in running_dirs
        except Exception:
            extra["runsvdir"] = None
        extra["port_alive"] = _port_alive(int(port))
    result = {"kind": kind, "installed": installed, "active": active, "files": target,
              "port": int(port)}
    result.update(extra)
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="把 doubao-cli-gui 注册成常驻服务")
    parser.add_argument("action", choices=["install", "uninstall", "status", "print"])
    parser.add_argument("--kind", default="auto", choices=["auto", "systemd", "termux", "generic"])
    parser.add_argument("--app", default=os.path.dirname(os.path.abspath(__file__)))
    parser.add_argument("--port", type=int, default=8989)
    parser.add_argument("--python", default="")
    parser.add_argument("--prefix", default="")
    parser.add_argument("--apply", action="store_true", help="install/uninstall 后真的执行提示里的命令")
    args = parser.parse_args(argv)
    kind = detect_kind(prefix=args.prefix) if args.kind == "auto" else args.kind
    if args.action == "install":
        result = install(kind, args.app, args.port, prefix=args.prefix, python=args.python)
        print("已写入（%s）：" % kind)
        for path in result["files"]:
            print("  " + path)
        print("接下来：")
        for line in result["hints"]:
            print("  " + line)
        if args.apply:
            for line in result["hints"]:
                if line.strip().startswith("#"):
                    continue
                subprocess.run(line, shell=True)
        return 0
    if args.action == "uninstall":
        result = uninstall(kind, prefix=args.prefix)
        print("已删除：" if result["removed"] else "没有找到已安装的文件")
        for path in result["removed"]:
            print("  " + path)
        for line in result["hints"]:
            print("  " + line)
        return 0
    if args.action == "status":
        print(status(kind, prefix=args.prefix, port=args.port))
        return 0
    # print：只打印内容，方便人自己贴
    print(systemd_unit(args.app, args.python or sys.executable, args.port))
    return 0


if __name__ == "__main__":
    sys.exit(main())
