#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""doubao-cli-gui 的 HTTP 层：静态页面 + REST + SSE。

只依赖标准库。默认绑 127.0.0.1，手机本机访问；SSE 负责把后端事件推给页面。
"""

from __future__ import annotations

import argparse
import atexit
import collections
import json
import os
import queue
import re
import secrets
import signal
import shutil
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

import core
import login_qr

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


# 0.1.52：同文去重 / 同文拒发全部删除。每一条用户点发送的消息都只执行一次，
# 要不要再发由人决定，机器不拿文本相等去打断 agent 多轮。


SIBLINGS: list = []


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def _read_instances(port: int) -> list:
    """只读 lock，不登记。0.1.67：用来在 bind 之前判断「端口是被谁占着」。"""
    lock = os.path.join(core.CONFIG_DIR, "server.lock")
    try:
        with open(lock, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return []
    me = os.getpid()
    return [r for r in data if isinstance(r, dict)
            and int(r.get("pid") or 0) != me
            and _pid_alive(int(r.get("pid") or 0))]


def _register_instance(port: int) -> list:
    """0.1.36：同一台机器上是不是还跑着别的桥接服务。

    App / 桌面客户端在不在线，本地 CLI 看不到；但「同一台机器两份服务」是
    能查的，也是真正会把两边会话搅在一起的那种情况：两个进程都在 --wait，
    谁接到谁就发，用户看到的就是「两个会话同时在动」。
    """
    lock = os.path.join(core.CONFIG_DIR, "server.lock")
    me = {"pid": os.getpid(), "port": int(port), "at": time.time()}
    rows = []
    try:
        with open(lock, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, list):
            rows = [r for r in data if isinstance(r, dict)]
    except (OSError, ValueError):
        rows = []
    alive = [r for r in rows if r.get("pid") != me["pid"] and _pid_alive(int(r.get("pid") or 0))]
    try:
        os.makedirs(core.CONFIG_DIR, exist_ok=True)
        with open(lock, "w", encoding="utf-8") as handle:
            json.dump(alive + [me], handle)
    except OSError:
        pass
    return alive


def _siblings_now() -> list:
    """现读锁文件：后起的服务也能被已经跑着的那个看见。"""
    lock = os.path.join(core.CONFIG_DIR, "server.lock")
    try:
        with open(lock, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return []
    me = os.getpid()
    out = []
    for row in data if isinstance(data, list) else []:
        if not isinstance(row, dict):
            continue
        pid = int(row.get("pid") or 0)
        if pid and pid != me and _pid_alive(pid):
            out.append(row)
    return out


def _unregister_instance() -> None:
    lock = os.path.join(core.CONFIG_DIR, "server.lock")
    try:
        with open(lock, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        rows = [r for r in data if isinstance(r, dict) and r.get("pid") != os.getpid()]
        with open(lock, "w", encoding="utf-8") as handle:
            json.dump(rows, handle)
    except (OSError, ValueError):
        pass


# 0.1.49：模型清单缓存。CLI 的 models 要联网，慢且会超时；页面一刷新就来问一次，
# 并发起多个进程还会互相抢登录态。这里做单飞 + 60 秒 TTL。
_MODELS_CACHE: dict = {}
_MODELS_CACHE_TTL = 60
_MODELS_LOCK = threading.Lock()


def _script_version() -> str:
    """从 bridge.user.js 里抠 SCRIPT_VERSION，ping 时一并返回。"""
    try:
        with open(os.path.join(WEB_DIR, "bridge.user.js"), "r", encoding="utf-8") as handle:
            for line in handle:
                if "SCRIPT_VERSION" in line and "=" in line and "'" in line:
                    return line.split("'")[1]
    except OSError:
        pass
    return ""

# 0.1.40：发送必须能证明「这条是页面脚本里的输入框发出来的」。
# 只有带 X-Doubao-Bridge-Source: userscript、并且该实例在最近 30 秒内
# 轮询过 /api/web/state 的请求才放行。别的进程（CLI 自己的同步、脚本、
# curl、另一个客户端）就算拿到了 token 也发不进来——用户明确要求：
# 哪怕监听到了聊天，也不许替人提交。
SEND_SOURCE_HEADER = "X-Doubao-Bridge-Source"
SEND_INST_HEADER = "X-Doubao-Bridge-Inst"
SEND_SOURCE_VALUE = "userscript"
INST_TTL = 120.0
LIVE_INST = {}
LIVE_INST_LOCK = threading.Lock()
SEND_AUDIT = collections.deque(maxlen=50)

# 0.1.43：用户手势令牌。页面脚本只能在「点发送/回车」那一刻来换一个一次性
# nonce，发送时必须带上它。后台轮询、静默重试、别的进程都拿不到新 nonce，
# 也就发不出去——这是「只认用户点击」落在地面上的做法。
INTENTS = {}
INTENT_TTL = 60.0
INTENT_LOCK = threading.Lock()


def _mint_intent(inst: str) -> str:
    nonce = secrets.token_hex(8)
    now = time.time()
    with INTENT_LOCK:
        for key in [k for k, v in INTENTS.items() if now - v.get("at", 0) > INTENT_TTL * 2]:
            INTENTS.pop(key, None)
        INTENTS[nonce] = {"inst": str(inst or ""), "at": now}
    return nonce


def _take_intent(nonce: str, inst: str) -> bool:
    nonce = str(nonce or "").strip()
    if not nonce:
        return False
    with INTENT_LOCK:
        info = INTENTS.pop(nonce, None)
    if not info:
        return False
    if (time.time() - info.get("at", 0)) > INTENT_TTL:
        return False
    if info.get("inst") and inst and str(info["inst"]) != str(inst):
        return False
    return True

# 0.1.18：注入端心跳。网页脚本每次轮询 /api/web/state 都盖一个时间戳，
# GUI 侧据此显示「官方页面：已连接 · N 秒前」，不用再去页面按 F12。
# 0.1.77：WEB_SEEN 只记「页面脚本」的请求。
# 以前 diag / curl 自己也是请求，会把「页面 0s 前还有请求 · curl/8.x」盖上去，
# 于是「页面到底还活着吗」永远看不出来（看一眼就把证据看没了）。
# 现在页面请求单独记账，另留 WEB_ANY 记全部请求。
WEB_SEEN = {"at": 0.0, "hits": 0, "url": "", "ua": "", "ver": ""}
WEB_ANY = {"at": 0.0, "hits": 0, "ua": ""}
WEB_SEEN_LOCK = threading.Lock()
PAGE_VER_HEADER = "X-Doubao-Bridge-Ver"


def _note_inst(inst: str, headers=None) -> None:
    inst = str(inst or "").strip()
    if not inst:
        return
    ua = ""
    if headers is not None:
        try:
            ua = str(headers.get("User-Agent") or "")[:120]
        except Exception:
            ua = ""
    with LIVE_INST_LOCK:
        LIVE_INST[inst] = {"at": time.time(), "ua": ua}
        if len(LIVE_INST) > 50:
            cutoff = time.time() - 600
            for key in [k for k, v in LIVE_INST.items() if v.get("at", 0) < cutoff]:
                LIVE_INST.pop(key, None)


def _inst_alive(inst: str) -> bool:
    inst = str(inst or "").strip()
    if not inst:
        return False
    with LIVE_INST_LOCK:
        info = LIVE_INST.get(inst)
    return bool(info and (time.time() - info.get("at", 0)) <= INST_TTL)


def _audit_send(status: str, reason: str, payload: dict, extra: dict = None) -> None:
    text = str((payload or {}).get("text") or "")
    row = {
        "at": time.strftime("%H:%M:%S"),
        "status": status,
        "reason": reason,
        "inst": str((payload or {}).get("inst") or "")[:20],
        "cid": str((payload or {}).get("conversationId") or "")[-20:],
        "len": len(text),
        "head": text[:24],
    }
    if extra:
        row.update(extra)
    SEND_AUDIT.append(row)


def _looks_like_page(url: str, inst: str, ver: str) -> bool:
    """只有页面脚本才会带实例头 / 版本头 / doubao.com 的 Referer。

    curl、`doubao-gui diag` 自己的探测、别的本地进程都不带这些，
    于是不会再冒充「页面还在轮询」。
    """
    if inst or ver:
        return True
    return "doubao.com" in (url or "").lower()


def _web_note_seen(headers) -> None:
    try:
        url = str(headers.get("Referer") or "")[:300]
        ua = str(headers.get("User-Agent") or "")[:160]
        inst = str(headers.get(SEND_INST_HEADER) or "")[:40]
        ver = str(headers.get(PAGE_VER_HEADER) or "")[:24]
    except Exception:
        url, ua, inst, ver = "", "", "", ""
    _note_inst(inst, headers)
    now = time.time()
    with WEB_SEEN_LOCK:
        WEB_ANY["at"] = now
        WEB_ANY["hits"] = int(WEB_ANY.get("hits") or 0) + 1
        if ua:
            WEB_ANY["ua"] = ua
        if not _looks_like_page(url, inst, ver):
            return
        WEB_SEEN["at"] = now
        WEB_SEEN["hits"] = int(WEB_SEEN.get("hits") or 0) + 1
        if url:
            WEB_SEEN["url"] = url
        if ua:
            WEB_SEEN["ua"] = ua
        if ver:
            WEB_SEEN["ver"] = ver


def _web_audit_snapshot(limit: int = 20) -> list:
    with LIVE_INST_LOCK:
        insts = [{"inst": k, "age": int(time.time() - v.get("at", 0))} for k, v in LIVE_INST.items()]
    rows = list(SEND_AUDIT)[-limit:]
    if rows is None:
        rows = []
    return rows


def _web_seen_snapshot() -> dict:
    with WEB_SEEN_LOCK:
        data = dict(WEB_SEEN)
        any_data = dict(WEB_ANY)
    age = int(time.time() - data["at"]) if data.get("at") else None
    data["ageSeconds"] = age
    data["alive"] = bool(age is not None and age <= 15)
    # 0.1.77：页面自报的脚本版本 vs 服务端版本。
    # 不等就是「界面还是旧行为」的铁证，不用再让人肉看浮条。
    data["stale"] = bool(data.get("ver") and data["ver"] != core.VERSION)
    data["serverVersion"] = core.VERSION
    data["anyAgeSeconds"] = (
        int(time.time() - any_data["at"]) if any_data.get("at") else None
    )
    return data


# 0.1.19：空闲自毁。GUI 只是「网页桥接的后端」，页面关掉后没必要一直占着 8765。
LAST_HIT = {"at": time.time()}
LAST_HIT_LOCK = threading.Lock()


# 0.1.21：bridge-only。只服务 /api/web/*，不开页面、不开 SSE。
# 这样注入端可以独占 8766，GUI 想用 8765 随时另起，互不干扰。
BRIDGE_ONLY = False


def _touch() -> None:
    """每次请求盖一个时间戳，闲下来才好判断能不能退出。"""
    with LAST_HIT_LOCK:
        LAST_HIT["at"] = time.time()


def _idle_seconds() -> float:
    with LAST_HIT_LOCK:
        return time.time() - float(LAST_HIT.get("at") or 0.0)


def _idle_watchdog(session, seconds: int) -> None:
    """没有请求、也没有在跑的 turn，就安静退出并把端口还回去。"""
    while True:
        time.sleep(5.0)
        try:
            status = str(session.snapshot().get("status") or "")
        except Exception:
            status = "unknown"
        if status in ("running", "approval", "input", "stalled"):
            continue
        idle = _idle_seconds()
        if idle >= seconds:
            try:
                sys.stderr.write("\n空闲 %d 秒，退出并释放端口\n" % int(idle))
                sys.stderr.flush()
            except Exception:
                pass
            os._exit(0)


class Broker:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.queues: list = []

    def subscribe(self) -> queue.Queue:
        target: queue.Queue = queue.Queue(maxsize=500)
        with self.lock:
            self.queues.append(target)
        return target

    def unsubscribe(self, target: queue.Queue) -> None:
        with self.lock:
            if target in self.queues:
                self.queues.remove(target)

    def publish(self, event: dict) -> None:
        with self.lock:
            targets = list(self.queues)
        for target in targets:
            try:
                target.put_nowait(event)
            except queue.Full:
                pass


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    session: core.Session
    broker: Broker

    def log_message(self, fmt: str, *args) -> None:  # 静音访问日志
        return

    # -- 通用响应

    # -- 网页桥接

    def _cors(self) -> None:
        """只有 /api/web/* 开放跨域：网页脚本在 doubao.com 上直连本机 8989。"""
        if not urlparse(self.path).path.startswith("/api/web/"):
            return
        origin = self.headers.get("Origin") or ""
        if origin and not self._cors_origin_allowed(origin):
            # 0.1.78：不是豆包页面 / 本机管理页的跨域请求，不发任何 CORS 头，
            # 浏览器会直接拦掉读取。以前回显任意 Origin，等于任何网站都能
            # 对 127.0.0.1:8989 发起跨域调用（token 还在，但防一层总比不防强）。
            return
        self.send_header("Access-Control-Allow-Origin", origin or "*")
        self.send_header("Access-Control-Allow-Headers",
                         "Content-Type, X-Doubao-Bridge, X-Doubao-Bridge-Source, X-Doubao-Bridge-Inst, "
                         "X-Doubao-Bridge-Ver")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Vary", "Origin")
        # 公网 https 页面访问 127.0.0.1 属于 Private Network Access，
        # Chrome 要求预检显式放行，否则脚本连不上本机。
        self.send_header("Access-Control-Allow-Private-Network", "true")

    @staticmethod
    def _cors_origin_allowed(origin: str) -> bool:
        """只给豆包页面和本机管理页开跨域。

        注意 .doubao.com 的后缀判断会自然排除 doubao.com.evil.com 这类
        反向拼缀的伪域。
        """
        try:
            host = (urlparse(origin).hostname or "").lower()
        except Exception:
            return False
        if host in ("127.0.0.1", "localhost", "::1"):
            return True
        return host == "doubao.com" or host.endswith(".doubao.com")

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._cors()
        self.end_headers()

    def _bridge_token(self) -> str:
        return str(self.session.config.get("bridge_token") or "")

    def _bridge_guard(self) -> bool:
        """写操作必须带 token：端口一旦开放跨域，任何网页都能打过来。"""
        token = self._bridge_token()
        if not token:
            self._json({"ok": False, "error": "服务端还没生成 bridge token，重启一次 doubao-gui"}, 503)
            return False
        if (self.headers.get("X-Doubao-Bridge") or "").strip() != token:
            self._json({"ok": False, "error": "token 不对",
                        "hint": "去 Termux 跑 doubao-gui bridge 取 token，或在页面浮动条里直接粘"}, 401)
            return False
        return True

    def _web_capture(self, payload: dict) -> dict:
        """落盘网页侧样本：请求体、SSE 帧、授权体。

        帧结构只能从真实样本反推，所以先存盘再对齐，不靠猜。
        """
        folder = os.path.join(core.CONFIG_DIR, "web-capture")
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as exc:
            return {"ok": False, "error": str(exc)}
        kind = re.sub(r"[^a-z0-9_-]+", "-", str(payload.get("kind") or "misc").lower())[:40] or "misc"
        name = f"{time.strftime('%Y%m%d-%H%M%S')}-{kind}-{uuid.uuid4().hex[:6]}.json"
        try:
            with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
                handle.write(json.dumps(payload, ensure_ascii=False)[:200000])
        except OSError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "file": name, "folder": folder}

    def _web_send(self, payload: dict) -> dict:
        """网页发来的消息交给本地 CLI 执行。

        Runner.start() 是非阻塞的，所以这里立刻返回受理结果；conversationId
        在新会话里要等 CLI 打印出来，页面侧靠轮询 /api/web/state 补。

        0.1.40：先验明正身。只接受「页面脚本 + 活着的实例」发来的发送请求。
        其它任何来源（CLI 自己捕获到的聊天、别的进程、curl、另一个客户端）
        一律拒发，并把拒因写进审计，绝不替人提交。
        """
        source = str(self.headers.get(SEND_SOURCE_HEADER) or "").strip()
        inst = str(self.headers.get(SEND_INST_HEADER) or payload.get("inst") or "").strip()
        if source != SEND_SOURCE_VALUE:
            _audit_send("rejected", "no-source", payload)
            return {
                "_status": 403,
                "ok": False,
                "rejected": "no-source",
                "error": "这条不是页面脚本发的，已拒发",
                "hint": "只有页面上注入的桥接（X-Doubao-Bridge-Source: userscript）能提交聊天",
            }
        if not inst:
            _audit_send("rejected", "no-inst", payload)
            return {
                "_status": 403,
                "ok": False,
                "rejected": "no-inst",
                "error": "请求没带页面实例 id，已拒发",
                "hint": "刷新页面重新注入脚本（旧脚本不带实例 id）",
            }
        # 0.1.52：页面心跳只当遥测，不再当「能不能发」的门槛。
        # 这一轮活没活由 CLI 自己判断（进程 + sessions status），GUI 只是辅助；
        # 手机锁屏导致定时器被节流，不该反过来把发送卡死。
        if not _inst_alive(inst):
            _audit_send("inst-stale", "inst-not-live", payload)
        if not _take_intent(payload.get("intent"), inst):
            _audit_send("rejected", "no-intent", payload)
            return {
                "_status": 403,
                "ok": False,
                "rejected": "no-intent",
                "error": "没有用户点发送，已拒发",
                "hint": "静默/后台调用一律不发；请在浮动条里点发送或按回车",
            }
        text = str(payload.get("text") or "").strip()
        if not text:
            return {"ok": False, "error": "消息不能为空"}
        # 0.1.52：不再做「同文去重」。每一条用户点发送的消息都只执行一次，
        # 该不该再发一次由人决定；机器不该拿文本相等去替 agent 做决定。
        session = self.session
        # 0.1.52：上一轮是否可被接管，只由 session.send() 里的 supersede_if_stuck 判定，
        # 这里不再重复判一次（两处判定容易互相矛盾）。
        if payload.get("fresh"):
            # 页面开了新会话：chat 会话不能接 work 任务（CLI 会报 requires --mode work）
            session.new_session()
        cid = str(payload.get("conversationId") or "").strip()
        # 0.1.32：带了会话号却没带 expectCid，说明是 0.1.27 之前的旧脚本。
        # 这种请求以前会被默默切过去发掉，页面在 A、消息落到 B 就是这么来的。
        # 宁可这条不发，也不让它落错会话。
        if cid and not str(payload.get("expectCid") or "").strip():
            return {
                "ok": False,
                "error": "脚本没带会话核对信息（expectCid），这条没发，避免落错会话",
                "hint": "页面里跑的是旧版脚本：刷新页面，重新注入 / 重新下载用户脚本",
                "conversationId": cid,
            }
        if cid and cid != session.conversation_id:
            # 0.1.41：这里不探测云端。探测会把「有任务在跑」写进本地状态，
            # 接下来这条就发不出去了；接管发送自己会用 supersede 处理上一轮。
            switched = session.switch(cid, probe=False, open_cli=False)
            if not switched.get("ok"):
                return switched
            # 0.1.27：页面说在 A 会话，本地就必须真的是 A，差一个字符都不发
            if session.conversation_id != cid:
                return {
                    "ok": False,
                    "error": "本地会话没切过去（%s ≠ %s），这一条没发，避免落错会话" % (session.conversation_id, cid),
                    "expectCid": cid,
                    "actualCid": session.conversation_id,
                }
        changed = False
        model_ignored = ""
        if "model" in payload:
            raw_model = payload.get("model")
            raw_model = "" if raw_model is None else str(raw_model).strip()
            if not raw_model:
                # 显式选「默认」：把 config 里那条脏模型清掉，否则会一直沿用旧值
                if self.session.config.get("model"):
                    self.session.config["model"] = ""
                    changed = True
            elif raw_model.isdigit() or raw_model.lower().startswith("person"):
                model_ignored = "网页模型的内部标识（%s）CLI 不认，已忽略" % raw_model[:40]
                payload = dict(payload, model=None)
            elif core.KNOWN_MODELS and raw_model not in core.KNOWN_MODELS:
                model_ignored = "本机没有模型「%s」，已忽略这一项" % raw_model[:40]
                payload = dict(payload, model=None)
        model_value = payload.get("model")
        if isinstance(model_value, str) and model_value.strip().isdigit():
            # 网页传的是模型序号而不是名字，CLI 只认名字，宁可不传
            model_value = None
        # 0.1.52：页面的 mode（work/chat）只对这一条生效，不写进 config。
        # 以前页面一换模式就把 CLI 配置改了，连带影响 agent 下一轮，属于前端干扰后端。
        mode_saved = session.config.get("mode")
        mode_temp = str(payload.get("mode") or "").strip()
        for key, value in (
            ("mode", None),   # 单独处理，见下
            ("workspace", payload.get("workspace")),
            ("permission", payload.get("permission")),
            ("model", model_value),
            ("timeout", payload.get("timeout")),
        ):
            if value in (None, ""):
                continue
            session.config[key] = int(value) if key == "timeout" else str(value)
            changed = True
        if changed:
            core.save_config(session.config)
        if mode_temp in ("work", "chat", "goal"):
            session.config["mode"] = mode_temp
        try:
            result = session.send(text, supersede=bool(payload.get("supersede")), force=bool(payload.get("force")))
        finally:
            if mode_temp in ("work", "chat", "goal") and session.config.get("mode") != mode_saved:
                session.config["mode"] = mode_saved
                core.save_config(session.config)
        if not result.get("ok"):
            # 0.1.75：busy 拒发也要留痕，否则「第二条消息到底有没有被拦」
            # 只能靠猜——真机那次 cancelled 就是缺这一行说不清。
            _audit_send("rejected", ("busy" if result.get("busy") else "send-failed"),
                        payload, {"run": str(getattr(session, "run_id", "") or "")[-8:]})
            return result
        _audit_send("accepted", "userscript", payload,
                    {"run": str(getattr(session, "run_id", "") or "")[-8:]})
        snap = session.bridge_state()
        return {
            "ok": True,
            "accepted": True,
            "modelIgnored": model_ignored,
            "conversationId": snap["conversationId"],
            "runId": snap["runId"],
            "status": snap["status"],
            "pendingCid": not bool(snap["conversationId"]),
        }

    def _web_config(self, payload: dict) -> dict:
        """网页侧改配置：校验走 GUI 同一套 _update_config，回执压薄一点。"""
        result = self._update_config(payload)
        if not result.get("ok"):
            return result
        return {"ok": True, "data": self.session.bridge_state()}

    def _web_sessions(self) -> dict:
        data = self._list_sessions(20, False)
        if not data.get("ok"):
            return data
        rows = []
        for row in data.get("sessions") or []:
            rows.append({"id": str(row.get("id") or ""), "title": str(row.get("title") or row.get("id") or "")[:40]})
        return {"ok": True, "sessions": rows, "current": self.session.conversation_id}

    def _web_models(self, force: bool = False) -> dict:
        data = self._list_models(force=force)
        if not data.get("ok"):
            # 0.1.48：以前这里直接回 {"ok": False}，前端只拿到空列表 →
            # 下拉永远只剩「默认」，看上去像「模型选择坏了」。原因必须带出去。
            return {"ok": False, "models": [], "error": str(data.get("error") or "查询失败")[:200],
                    "modelsLast": data.get("modelsLast")}
        rows = [{"id": str(item.get("id") or ""), "name": str(item.get("name") or "")} for item in data.get("models") or []]
        out = {"ok": True, "models": rows}
        if data.get("stale"):
            out["stale"] = True
            out["error"] = str(data.get("error") or "")[:200]
        if data.get("cachedAt"):
            # 命中 TTL 缓存时告诉前端「这是多久以前问到的」，别再以为刚查过
            out["cachedAt"] = data["cachedAt"]
        out["modelsLast"] = data.get("modelsLast") or getattr(self.session, "models_last", None)
        return out

    def _web_switch(self, payload: dict) -> dict:
        cid = str(payload.get("conversationId") or "").strip()
        if not cid:
            return {"ok": False, "error": "缺少会话 ID"}
        # 0.1.52：GUI 只是辅助，别去改 CLI 的「当前会话」，
        # 否则 App 在同会话里发起的任务会被云端派到本机 local runtime。
        return self.session.switch(cid, probe=True, open_cli=False)

    def _web_token_denied(self) -> None:
        """token 不对时别甩一行裸文本：浏览器里直接给一张照着做就能好的说明页。"""
        hint = ("地址必须是 /api/web/userscript?t=<bridge_token>。"
                "token 在 Termux 里执行 doubao-gui bridge 会打印，"
                "也在服务启动日志的「桥接」那一行。")
        accept = (self.headers.get("Accept") or "").lower()
        if "text/html" in accept:
            port = int(self.server.server_address[1])
            html = (
                "<!doctype html><meta charset='utf-8'>"
                "<title>bridge token 不对</title>"
                "<body style='font:15px/1.7 -apple-system,system-ui,sans-serif;"
                "max-width:740px;margin:8vh auto;padding:0 22px;color:#222'>"
                "<h2 style='margin:0 0 12px'>bridge token 不对</h2>"
                "<p>%s</p>"
                "<p>当前实例版本 <b>%s</b>，端口 <b>%d</b>。拿到 token 后打开：</p>"
                "<pre style='background:#f4f5f7;padding:10px 12px;border-radius:8px;"
                "white-space:pre-wrap'>http://127.0.0.1:%d/api/web/userscript?t=&lt;token&gt;</pre>"
                "<p style='color:#666'>服务重启且 token 没持久化时会换一个，脚本要重新下载，"
                "或在页面左下角的浮动条里重新粘一次。</p>"
                "</body>" % (hint, core.VERSION, port, port)
            )
            body = html.encode("utf-8")
            self.send_response(403)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        self._json({"ok": False, "error": "forbidden: bad bridge token", "hint": hint}, 403)

    def _web_bridge_js(self) -> None:
        """带 token 的桥脚本：书签地址里一次写死，之后不用再手填。

        只认 ?t=<bridge_token>：别的页面即使能连上 127.0.0.1 也拿不到脚本，
        否则开放 CORS 之后等于把 token 公开。
        """
        token = self._bridge_token()
        want = (parse_qs(urlparse(self.path).query).get("t") or [""])[0].strip()
        if not (token and want == token):
            self._web_token_denied()
            return
        target = os.path.join(WEB_DIR, "bridge.user.js")
        try:
            with open(target, "r", encoding="utf-8") as handle:
                script = handle.read()
        except OSError as exc:
            body = ("missing bridge.user.js: %s" % exc).encode("utf-8")
            self.send_response(500)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        script = 'window.__DBG_BRIDGE_TOKEN__ = "%s";\n' % token + script
        body = script.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/javascript; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _web_userscript(self) -> None:
        """下载一份自带 token 的用户脚本。

        装进 Tampermonkey 之后，页面一开就注入；GUI 没起也不影响注入和渲染，
        只是发送时会提示「本地桥接未启动」。这样 8765 就不用常驻。
        """
        token = self._bridge_token()
        want = (parse_qs(urlparse(self.path).query).get("t") or [""])[0].strip()
        if not (token and want == token):
            self._web_token_denied()
            return
        target = os.path.join(WEB_DIR, "bridge.user.js")
        try:
            with open(target, "r", encoding="utf-8") as handle:
                script = handle.read()
        except OSError as exc:
            body = ("missing bridge.user.js: %s" % exc).encode("utf-8")
            self.send_response(500)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        port = int(getattr(self.server, "server_address", ("", 8989))[1] or 8989)
        update_url = "http://127.0.0.1:%d/api/web/userscript?t=%s" % (port, token)
        # 0.1.62：带上 updateURL/downloadURL，Tampermonkey 才能「检查更新」直接升，
        # 不用每次让人重新装一遍——之前脚本版本落后会表现成各种「怎么又没反应」。
        if "// ==/UserScript==" in script and "@updateURL" not in script:
            script = script.replace(
                "// ==/UserScript==",
                "// @updateURL    %s\n// @downloadURL  %s\n// ==/UserScript==" % (update_url, update_url),
                1,
            )
        head = ('// 本地桥接 token 已内置；换 token 后重新下载一次。\n'
                'window.__DBG_BRIDGE_TOKEN__ = "%s";\n' % token)
        body = (head + script).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/javascript; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Disposition", 'attachment; filename="doubao-bridge.user.js"')
        self.end_headers()
        self.wfile.write(body)

    def _web_route(self, path: str, payload: dict) -> None:
        if path == "/api/web/capture":
            if not self._bridge_guard():
                return
            self._json(self._web_capture(payload))
            return
        if not self._bridge_guard():
            return
        if path == "/api/web/intent":
            source = str(self.headers.get(SEND_SOURCE_HEADER) or "").strip()
            inst = str(self.headers.get(SEND_INST_HEADER) or payload.get("inst") or "").strip()
            if source != SEND_SOURCE_VALUE or not inst or not _inst_alive(inst):
                self._json({"ok": False, "rejected": "intent-needs-live-script",
                            "error": "只有活着的页面脚本能换发送令牌"}, 403)
                return
            nonce = _mint_intent(inst)
            self._json({"ok": True, "intent": nonce, "ttl": int(INTENT_TTL)})
            return
        if path == "/api/web/attach":
            cid = str(payload.get("conversationId") or "").strip()
            if not cid:
                self._json({"ok": False, "error": "缺 conversationId"}, 400)
                return
            if cid == self.session.conversation_id:
                adopted = self.session._adopt_cloud_run()
                result = {"ok": True, "adopted": adopted}
            else:
                # 只读地「看一眼」这个会话：不绑定 CLI 当前会话（防止云端把
                # 这个会话里别处发起的任务派给本机 local runtime）
                result = self.session.switch(cid, probe=True, open_cli=False)
            data = self.session.bridge_state()
            data["siblings"] = _siblings_now()
            self._json({"ok": bool(result.get("ok")), "adopted": result.get("adopted") or {},
                        "error": result.get("error"), "data": data})
            return
        if path == "/api/web/send":
            result = self._web_send(payload)
            code = int(result.pop("_status", 200) or 200)
            self._json(result, code)
        elif path == "/api/web/stop":
            self._json(self.session.stop())
        elif path == "/api/web/approve":
            self._json(
                self.session.approve(
                    bool(payload.get("allow")),
                    str(payload.get("scope") or "once"),
                )
            )
        elif path == "/api/web/answer":
            # 0.1.54：补充信息（CLI 的 clarify / input）。answers 按问题顺序给。
            raw = payload.get("answers")
            if isinstance(raw, str):
                raw = [raw]
            if not isinstance(raw, list):
                single = payload.get("answer")
                raw = [single] if single else []
            cleaned = [str(item) for item in raw if str(item or "").strip()]
            self._json(self.session.answer(cleaned, str(payload.get("clarifyId") or "")))
        elif path == "/api/web/resume":
            # 0.1.48：手动点「续等」就是手动，别把 payload 当 auto 传进去
            self._json(self.session.resume())
        elif path == "/api/web/recover":
            # 0.1.90：状态写着 running/approval、可进程已经不在了 → 当场收尾。
            # 前端连着两轮看到 runnerAlive=false 时自动调它，不用人刷新页面。
            cleared = self.session.clear_stale()
            self._json({"ok": True, "cleared": bool(cleared),
                        "status": self.session.status,
                        "runnerAlive": self.session.runner.alive()})
        elif path == "/api/web/config":
            self._json(self._web_config(payload))
        elif path == "/api/web/switch":
            self._json(self._web_switch(payload))
        elif path == "/api/web/sessions":
            self._json(self._web_sessions())
        elif path == "/api/web/models":
            self._json(self._web_models(force=bool(payload.get("force"))))
        else:
            self._json({"ok": False, "error": "未知的桥接接口"}, 404)

    def _json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except Exception:
            return {}

    # -- GET

    def do_GET(self) -> None:
        _touch()
        path = urlparse(self.path).path
        if path == "/api/web/ping":
            self._json({
                "ok": True,
                "bridge": True,
                "version": core.VERSION,
                # 0.1.30：脚本自己的版本，用来判断「前端没变化」是没同步还是没生效
                "script": _script_version(),
                "siblings": _siblings_now(),
                "tokenRequired": bool(self._bridge_token()),
                "capture": True,
            })
            return
        if path == "/api/web/bridge.js":
            self._web_bridge_js()
            return
        if path == "/api/web/userscript":
            self._web_userscript()
            return
        if path == "/api/web/state":
            _web_note_seen(self.headers)
            if not self._bridge_guard():
                return
            data = self.session.bridge_state()
            data["seen"] = _web_seen_snapshot()
            data["siblings"] = _siblings_now()
            data["sendAudit"] = _web_audit_snapshot(12)
            self._json({"ok": True, "data": data})
            return
        if path == "/api/web/audit":
            if not self._bridge_guard():
                return
            self._json({"ok": True, "audit": _web_audit_snapshot(20),
                        "live": sorted(LIVE_INST.keys())})
            return
        if path in ("/api/web/sessions", "/api/web/models"):
            if not self._bridge_guard():
                return
            if path.endswith("sessions"):
                self._json(self._web_sessions())
            else:
                query = parse_qs(urlparse(self.path).query)
                force = str((query.get("force") or ["0"])[0]).lower() in ("1", "true", "yes")
                self._json(self._web_models(force=force))
            return
        if BRIDGE_ONLY:
            # 0.1.21：只跑桥接时，页面/SSE/GUI 接口一律拒绝，避免两个实例抢同一份状态
            self._json({
                "ok": False,
                "bridge": True,
                "bridgeOnly": True,
                "error": "当前是 bridge-only 模式，只提供 /api/web/*",
            }, 404)
            return
        if path == "/api/events":
            self._sse()
            return
        if path == "/api/state":
            data = self.session.snapshot()
            data["bridgeSeen"] = _web_seen_snapshot()
            self._json({"ok": True, "data": data})
            return
        if path == "/api/sessions":
            query = parse_qs(urlparse(self.path).query)
            try:
                limit = int((query.get("limit") or ["20"])[0])
            except ValueError:
                limit = 20
            archived = (query.get("archived") or ["0"])[0].lower() in ("1", "true", "yes")
            self._json(self._list_sessions(limit, archived))
            return
        if path == "/api/session/read":
            query = parse_qs(urlparse(self.path).query)
            conversation_id = (query.get("id") or [""])[0]
            try:
                limit = int((query.get("limit") or ["60"])[0])
            except ValueError:
                limit = 60
            self._json(self._session_read(conversation_id, limit))
            return
        if path == "/api/models":
            self._json(self._list_models())
            return
        if path == "/api/doctor":
            self._json(self._doctor())
            return
        if path == "/api/login":
            _login_ensure_probe(self.session.config)
            self._json({"ok": True, **_login_snapshot()})
            return
        if path == "/api/release":
            force = "force=1" in (urlparse(self.path).query or "")
            self._json(_release_check(force=force))
            return
        self._static(path)

    def _static(self, path: str) -> None:
        if path in ("", "/"):
            path = "/index.html"
        root = os.path.realpath(WEB_DIR)
        target = os.path.realpath(os.path.join(root, path.lstrip("/")))
        if not (target == root or target.startswith(root + os.sep)):
            self._not_found()
            return
        if not os.path.isfile(target):
            self._not_found()
            return
        extension = os.path.splitext(target)[1].lower()
        mime = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".svg": "image/svg+xml",
            ".webmanifest": "application/manifest+json; charset=utf-8",
            ".json": "application/json; charset=utf-8",
            ".png": "image/png",
            ".ico": "image/x-icon",
        }.get(extension, "application/octet-stream")
        try:
            with open(target, "rb") as handle:
                body = handle.read()
        except OSError:
            self._not_found()
            return
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def _not_found(self) -> None:
        body = b"not found"
        self.send_response(404)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _sse(self) -> None:
        target = self.broker.subscribe()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        self.close_connection = True

        def send(event: dict) -> None:
            payload = json.dumps(event, ensure_ascii=False)
            self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
            self.wfile.flush()

        try:
            self.wfile.write(b"retry: 1500\n\n")
            self.wfile.flush()
            send({"type": "snapshot", "data": self.session.snapshot()})
            while True:
                try:
                    event = target.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                send(event)
        except (BrokenPipeError, ConnectionResetError, OSError, ValueError):
            pass
        finally:
            self.broker.unsubscribe(target)

    # -- POST

    def do_POST(self) -> None:
        _touch()
        path = urlparse(self.path).path
        payload = self._read_json()
        if path.startswith("/api/web/"):
            self._web_route(path, payload)
            return
        if BRIDGE_ONLY:
            self._json({"ok": False, "bridgeOnly": True,
                        "error": "当前是 bridge-only 模式，只提供 /api/web/*"}, 404)
            return
        if path == "/api/send":
            try:
                result = self.session.send(str(payload.get("text") or ""))
            except Exception as exc:  # 兜底：接口异常也要回结构化错误
                result = {"ok": False, "error": str(exc)}
            self._json(result)
        elif path == "/api/approve":
            self._json(
                self.session.approve(
                    bool(payload.get("allow")),
                    str(payload.get("scope") or "once"),
                )
            )
        elif path == "/api/stop":
            self._json(self.session.stop())
        elif path == "/api/resume":
            self._json(self.session.resume())
        elif path == "/api/switch":
            self._json(self.session.switch(str(payload.get("id") or "")))
        elif path == "/api/new":
            self._json(self.session.new_session())
        elif path == "/api/config":
            self._json(self._update_config(payload))
        elif path == "/api/session/action":
            self._json(self._session_action(payload))
        elif path == "/api/login":
            try:
                seconds = int(payload.get("timeout") or 180)
            except Exception:
                seconds = 180
            profile = str(payload.get("profile") or "").strip()
            refresh = bool(payload.get("refresh"))
            self._json({"ok": True, **_login_arm(self.session.config, seconds, profile, refresh)})
        elif path == "/api/login/cookie":
            self._json(
                _login_cookie(
                    self.session.config,
                    str(payload.get("path") or ""),
                    str(payload.get("profile") or ""),
                    str(payload.get("text") or ""),
                )
            )
        elif path == "/api/login/cancel":
            self._json(_login_cancel())
        elif path == "/api/logout":
            self._json(_logout(self.session.config))
        elif path == "/api/shutdown":
            self._json({"ok": True})
            # 0.1.60：进程退出前先把本地 CLI 收掉，别留孤儿
            try:
                self.session.shutdown_runner()
            except Exception:
                pass
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        else:
            self._json({"ok": False, "error": "未知接口"}, 404)

    def _model_name(self, value: str) -> str:
        """CLI 的 --model 只认名称（如“自动”），前端可能传数字 id（如 9），这里换回来。"""
        if not value or not value.isdigit():
            return value
        result = self._list_models()
        if not result.get("ok"):
            return value
        for row in result.get("models") or []:
            if str(row.get("id")) == value:
                return str(row.get("name") or value)
        return value

    def _update_config(self, payload: dict) -> dict:
        config = self.session.config
        changed = False
        if "workspace" in payload:
            workspace = os.path.abspath(os.path.expanduser(str(payload["workspace"] or "")))
            if not os.path.isdir(workspace):
                return {"ok": False, "error": "目录不存在"}
            config["workspace"] = workspace
            changed = True
        if "permission" in payload:
            value = str(payload["permission"])
            if value not in core.PERM_LABELS:
                return {"ok": False, "error": "权限模式不合法"}
            config["permission"] = value
            changed = True
        if "mode" in payload:
            value = str(payload["mode"])
            if value not in ("work", "chat", "goal"):
                return {"ok": False, "error": "模式不合法"}
            config["mode"] = value
            changed = True
        # 0.1.83：本地 runtime 每步约 57 秒，云端约 12 秒。exec_relay 打开后
        # 思考走云端、命令回灌给本机执行，这是唯一能压住长任务耗时的组合。
        if "runtime" in payload:
            value = str(payload["runtime"] or "local")
            if value not in ("local", "cloud"):
                return {"ok": False, "error": "运行时只能是 local 或 cloud"}
            config["runtime"] = value
            changed = True
        if "exec_relay" in payload:
            config["exec_relay"] = bool(payload["exec_relay"])
            changed = True
        if "profile" in payload:
            config["profile"] = str(payload["profile"] or "")
            changed = True
        if "model" in payload:
            config["model"] = self._model_name(str(payload["model"] or "").strip())
            changed = True
        if "reasoning" in payload:
            value = str(payload["reasoning"] or "").strip()
            if value and value not in core.REASONING_LEVELS:
                return {"ok": False, "error": "推理档位不合法"}
            config["reasoning"] = value
            changed = True
        if "timeout" in payload:
            try:
                value = int(payload["timeout"])
            except (TypeError, ValueError):
                return {"ok": False, "error": "超时必须是整数秒"}
            if not 30 <= value <= 3600:
                return {"ok": False, "error": "超时范围 30–3600 秒"}
            config["timeout"] = value
            changed = True
        # 0.1.93：回灌轮次上限，前端浮条「更多」里直接改。
        if "relay_limit" in payload:
            try:
                value = int(payload["relay_limit"])
            except (TypeError, ValueError):
                return {"ok": False, "error": "回灌轮次必须是整数"}
            if not 1 <= value <= 200:
                return {"ok": False, "error": "回灌轮次范围 1–200"}
            config["relay_limit"] = value
            changed = True
        if "skills" in payload:
            config["skills"] = bool(payload["skills"])
            changed = True
        if "answer_via_send" in payload:
            # 0.1.79：CLI 缺 sessions answer 时是否用 send 新开一轮续答（默认关，用户显式打开）
            config["answer_via_send"] = bool(payload["answer_via_send"])
            changed = True
        if "enterprise" in payload:
            config["enterprise"] = bool(payload["enterprise"])
            changed = True
        if "project" in payload:
            config["project"] = str(payload["project"] or "").strip()
            changed = True
        if "mcp" in payload:
            config["mcp"] = [str(item) for item in (payload["mcp"] or []) if str(item).strip()]
            changed = True
        if "expect_json" in payload:
            config["expect_json"] = bool(payload["expect_json"])
            changed = True
        if "reply_schema" in payload:
            config["reply_schema"] = str(payload["reply_schema"] or "").strip()
            changed = True
        if "attach" in payload:
            config["attach"] = [str(item) for item in (payload["attach"] or []) if str(item).strip()]
            changed = True
        if "show_trace" in payload:
            config["show_trace"] = bool(payload["show_trace"])
            changed = True
        if changed:
            core.save_config(config)
            self.session.emit({"type": "snapshot", "data": self.session.snapshot()})
        return {"ok": True, "data": self.session.snapshot()}

    def _session_action(self, payload: dict) -> dict:
        config = self.session.config
        argv, error = core.build_session_action(
            config["bin"],
            config.get("profile") or "",
            str(payload.get("action") or ""),
            str(payload.get("id") or ""),
            str(payload.get("value") or ""),
            list(config.get("binArgs") or []),
        )
        if error:
            return {"ok": False, "error": error}
        code, stdout, stderr = self._cli(argv)
        if code != 0:
            return {"ok": False, "error": (stderr or stdout or "操作失败").strip()[:200]}
        return {"ok": True, "detail": (stdout or "").strip()[:200]}

    # -- 只读查询

    def _cli(self, argv: list, timeout: int = 25) -> tuple:
        try:
            result = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
            return result.returncode, result.stdout, result.stderr
        except Exception as exc:
            return 1, "", str(exc)

    def _base_argv(self, *args: str) -> list:
        config = self.session.config
        argv = [config["bin"]] + [str(item) for item in (config.get("binArgs") or [])] + ["headless"] + list(args)
        if config.get("profile"):
            argv += ["--profile", str(config["profile"])]
        return argv

    def _session_read(self, conversation_id: str, limit: int = 60) -> dict:
        conversation_id = (conversation_id or "").strip()
        if not conversation_id:
            return {"ok": False, "error": "缺少会话 ID"}
        limit = max(1, min(int(limit or 60), 100))
        messages = core.read_conversation(self.session.config, conversation_id, limit)
        if messages is None:
            return {"ok": False, "error": "读取会话失败"}
        return {"ok": True, "messages": messages, "conversationId": conversation_id}

    def _list_sessions(self, limit: int = 20, archived: bool = False) -> dict:
        limit = max(1, min(int(limit or 20), 100))
        # 0.1.52：会话下拉是「展示」，不该在 agent 跑的时候反复起 CLI 进程。
        now = time.time()
        cached = getattr(self, "_sessions_cache", None)
        if cached and now - cached["at"] < 15.0:
            return {"ok": True, "sessions": cached["rows"], "cached": True}
        if getattr(self.session, "status", "idle") in ("running", "approval"):
            if cached:
                return {"ok": True, "sessions": cached["rows"], "cached": True, "deferred": True}
            return {"ok": False, "error": "任务进行中，暂不查询会话列表", "deferred": True}
        args = ["sessions", "list", "--limit", str(limit)]
        if archived:
            args.append("--archived")
        args.append("--json")
        code, stdout, stderr = self._cli(self._base_argv(*args))
        if code != 0:
            return {"ok": False, "error": (stderr or stdout or "查询失败").strip()[:200]}
        try:
            data = json.loads(stdout or "{}")
        except Exception:
            return {"ok": False, "error": "返回格式无法解析"}
        rows = []
        for row in data.get("sessions") or []:
            rows.append(
                {
                    "id": str(row.get("id") or row.get("conversationId") or ""),
                    "title": row.get("title") or "未命名",
                    "updatedAt": row.get("updatedAt") or "",
                    "pinned": bool(row.get("pinned")),
                    "archived": row.get("archived") is True,
                }
            )
        self._sessions_cache = {"at": time.time(), "rows": rows}
        return {
            "ok": True,
            "sessions": rows,
            "currentId": self.session.conversation_id,
            "limit": limit,
            "archived": archived,
        }

    def _list_models(self, force: bool = False) -> dict:
        """问 CLI 要模型清单。

        0.1.49：CLI 的 models 要联网/要登录态，实测大部分时候会慢或直接失败。
        所以这里不再是「一次调用决定成败」：
          1. 60 秒内复用上次结果（force 可跳过）；
          2. 失败重试一次，并把超时放宽到 45 秒；
          3. 仍失败就依次回退：上次成功清单 → 本地会话文件里 unknown model 报错附带的清单；
          4. 每次尝试都记进 session.models_last（code/ms/来源/原因），页面能看到为什么。
        """
        config = self.session.config
        key = "|".join([str(config.get("bin") or ""), str(config.get("profile") or ""),
                        ",".join(str(x) for x in (config.get("binArgs") or []))])
        now = time.time()
        with _MODELS_LOCK:
            hit = _MODELS_CACHE.get(key)
        if hit and not force and (now - float(hit.get("at") or 0)) < _MODELS_CACHE_TTL:
            return dict(hit["data"], cachedAt=int(hit["at"]))

        if getattr(self.session, "status", "idle") in ("running", "approval"):
            # 0.1.52：agent 正在跑就别再起一个 CLI 去问模型，避免抢登录态/配置锁
            cached = list(config.get("models_cache") or [])
            if cached:
                core.KNOWN_MODELS = cached
                self.session.models_last = {"ok": True, "source": "cache-deferred",
                                            "count": len(cached), "at": int(time.time()),
                                            "error": "任务进行中，暂不查询 CLI"}
                return {"ok": True, "stale": True,
                        "models": [{"id": n, "name": n, "selected": False} for n in cached],
                        "error": "任务进行中，暂不查询 CLI",
                        "modelsLast": self.session.models_last}
            # 没有缓存也不去起进程：这一轮优先
            self.session.models_last = {"ok": False, "source": "deferred", "at": int(time.time()),
                                        "error": "任务进行中，暂不查询 CLI"}
            return {"ok": False, "models": [], "error": "任务进行中，暂不查询 CLI",
                    "modelsLast": self.session.models_last}

        argv = self._base_argv("models", "--json")
        attempts = []
        code, stdout, stderr = 1, "", "未执行"
        started = time.time()
        for attempt in range(2):
            attempt_at = time.time()
            code, stdout, stderr = self._cli(argv, timeout=45)
            attempts.append({"at": int(attempt_at), "code": code,
                             "ms": int((time.time() - attempt_at) * 1000)})
            if code == 0 and (stdout or "").strip():
                break
            if attempt == 0:
                time.sleep(0.4)
        elapsed = int((time.time() - started) * 1000)
        reason = (stderr or stdout or "查询失败").strip()[:200]
        self.session.models_last = {
            "ok": False, "source": "cli", "code": code, "ms": elapsed,
            "attempts": attempts, "error": reason, "at": int(time.time()),
        }

        if code == 0:
            try:
                data = json.loads(stdout or "{}")
            except Exception:
                data = None
            if isinstance(data, dict):
                rows = []
                for row in data.get("models") or data.get("items") or []:
                    if isinstance(row, str):
                        rows.append({"id": row, "name": row, "selected": False})
                    else:
                        rows.append({"id": str(row.get("id") or row.get("name") or ""),
                                     "name": str(row.get("name") or row.get("id") or ""),
                                     "selected": bool(row.get("selected"))})
                if rows:
                    current = str(config.get("model") or "").strip()
                    if current:
                        names = {row["name"] for row in rows}
                        mapped = next((row["name"] for row in rows if str(row["id"]) == current), "")
                        if mapped and mapped != current and current not in names:
                            config["model"] = mapped
                            core.save_config(config)
                            self.session.emit({"type": "snapshot", "data": self.session.snapshot()})
                    self.session._learn_models([row["name"] for row in rows], "cli")
                    payload = {"ok": True, "models": rows, "reasoning": data.get("reasoning") or ""}
                    with _MODELS_LOCK:
                        _MODELS_CACHE[key] = {"at": time.time(), "data": payload}
                    return payload
            reason = "CLI 返回的清单是空的或格式不认识"

        # 回退 1：上次成功的清单
        cached = list(self.session.config.get("models_cache") or [])
        if cached:
            core.KNOWN_MODELS = cached
            self.session.models_last = dict(self.session.models_last or {},
                                            ok=True, source="cache", error=reason)
            return {
                "ok": True,
                "stale": True,
                "models": [{"id": n, "name": n, "selected": False} for n in cached],
                "error": reason,
                "modelsLast": self.session.models_last,
            }
        # 回退 2：本地会话文件里 unknown model 的报错带着可用模型
        harvested = core.harvest_models_from_sessions()
        if harvested:
            self.session._learn_models(harvested, "session-error")
            self.session.models_last = dict(self.session.models_last or {},
                                            ok=True, source="session-error", error=reason)
            return {
                "ok": True,
                "stale": True,
                "models": [{"id": n, "name": n, "selected": False} for n in harvested],
                "error": reason,
                "modelsLast": self.session.models_last,
            }
        return {"ok": False, "models": [], "error": reason,
                "modelsLast": self.session.models_last}

    def _doctor(self) -> dict:
        config = self.session.config
        checks = []
        checks.append({"name": "工作区存在", "ok": os.path.isdir(config.get("workspace") or ""), "detail": config.get("workspace")})
        code, stdout, stderr = self._cli(self._base_argv("status", "--json"))
        if code == 0:
            try:
                data = json.loads(stdout or "{}")
                checks.append({"name": "账号已登录", "ok": bool(data.get("loggedIn")), "detail": f"accountId {data.get('accountId') or '-'}"})
            except Exception:
                checks.append({"name": "账号已登录", "ok": False, "detail": "返回格式无法解析"})
        else:
            checks.append({"name": "账号已登录", "ok": False, "detail": (stderr or stdout or "查询失败").strip()[:120]})
        code, stdout, stderr = self._cli(self._base_argv("runtimes", "--json"))
        if code == 0:
            try:
                data = json.loads(stdout or "{}")
                rows = data.get("runtimes") or data.get("items") or []
                local = next((row for row in rows if (row.get("name") or row.get("id")) == "local"), None)
                if local:
                    checks.append(
                        {
                            "name": "本地执行通道",
                            "ok": bool(local.get("available", True)),
                            "detail": f"{local.get('engine') or ''} / {local.get('hostPlatform') or ''}".strip(" /"),
                        }
                    )
                else:
                    checks.append({"name": "本地执行通道", "ok": False, "detail": "runtimes 里没有 local"})
            except Exception:
                checks.append({"name": "本地执行通道", "ok": False, "detail": "返回格式无法解析"})
        else:
            checks.append({"name": "本地执行通道", "ok": False, "detail": (stderr or stdout or "查询失败").strip()[:120]})
        return {"ok": all(item["ok"] for item in checks), "checks": checks}


# -- 扫码登录

RELEASE_API = os.environ.get("DOUBAO_GUI_RELEASE_API") or (
    "https://api.github.com/repos/olddriverdoge/doubao-cli-gui/releases/latest"
)
RELEASE_URL = "https://github.com/olddriverdoge/doubao-cli-gui/releases"
RELEASE_TTL = float(os.environ.get("DOUBAO_GUI_RELEASE_TTL") or "60")
RELEASE_LOCK = threading.Lock()
RELEASE_CACHE: dict = {}


def _version_key(text: str) -> tuple:
    """把 v0.1.9 / 0.1.9-beta 之类压成可比较的数字元组。"""
    return tuple(int(item) for item in re.findall(r"\d+", text or "")[:4])


def _release_fetch() -> dict:
    request = Request(RELEASE_API)
    request.add_header("Accept", "application/vnd.github+json")
    request.add_header("User-Agent", "doubao-cli-gui")
    with urlopen(request, timeout=8) as response:
        body = response.read().decode("utf-8", "replace")
    return json.loads(body or "{}")


def _release_payload(data: dict, now: float) -> dict:
    current = str(core.VERSION)
    latest = str(data.get("tag_name") or data.get("name") or "").strip()
    assets = []
    for item in data.get("assets") or []:
        if not isinstance(item, dict):
            continue
        assets.append(
            {
                "name": str(item.get("name") or ""),
                "size": item.get("size") or 0,
                "url": str(item.get("browser_download_url") or ""),
            }
        )
    return {
        "ok": True,
        "current": current,
        "latest": latest,
        "latestName": str(data.get("name") or ""),
        "publishedAt": str(data.get("published_at") or ""),
        "url": str(data.get("html_url") or RELEASE_URL),
        "notes": str(data.get("body") or "")[:800],
        "hasUpdate": bool(_version_key(latest) > _version_key(current)),
        "assets": assets[:6],
        "checkedAt": int(now),
    }


def _release_check(force: bool = False) -> dict:
    now = time.time()
    with RELEASE_LOCK:
        cached = RELEASE_CACHE.get("payload")
        if cached and not force and now - float(RELEASE_CACHE.get("at") or 0) < RELEASE_TTL:
            return dict(cached, cached=True)
    try:
        payload = _release_payload(_release_fetch(), now)
    except HTTPError as exc:
        if int(getattr(exc, "code", 0) or 0) == 404:
            payload = {
                "ok": True,
                "current": str(core.VERSION),
                "latest": "",
                "latestName": "",
                "publishedAt": "",
                "url": RELEASE_URL,
                "notes": "",
                "hasUpdate": False,
                "assets": [],
                "empty": True,
                "hint": "仓库还没发布 Release，先去 Releases 页看看，或者直接 git pull",
                "checkedAt": int(now),
            }
        else:
            payload = {
                "ok": False,
                "error": f"取不到 Release：{exc}",
                "current": str(core.VERSION),
                "url": RELEASE_URL,
                "checkedAt": int(now),
            }
    except (URLError, json.JSONDecodeError, OSError, ValueError) as exc:
        payload = {
            "ok": False,
            "error": f"取不到 Release：{exc}",
            "current": str(core.VERSION),
            "url": RELEASE_URL,
            "checkedAt": int(now),
        }
    with RELEASE_LOCK:
        RELEASE_CACHE["payload"] = payload
        RELEASE_CACHE["at"] = now
    return dict(payload, cached=False)


LOGIN_LOCK = threading.Lock()
LOGIN = {
    "state": "idle",
    "qr": "",
    "qrAt": 0.0,
    "detail": "",
    "accountId": "",
    "loggedIn": False,
    "probed": False,
    "profile": "",
    "proc": None,
    "startedAt": 0.0,
}


def _login_snapshot() -> dict:
    with LOGIN_LOCK:
        now = time.time()
        return {
            "state": LOGIN["state"],
            "qr": LOGIN["qr"],
            "qrAge": int(now - LOGIN["qrAt"]) if LOGIN["qrAt"] else 0,
            "detail": LOGIN["detail"],
            "accountId": LOGIN["accountId"],
            "loggedIn": bool(LOGIN["loggedIn"]),
            "probed": bool(LOGIN["probed"]),
            "profile": LOGIN["profile"],
            "elapsed": int(now - LOGIN["startedAt"]) if LOGIN["startedAt"] else 0,
        }


def _login_tail(text: str) -> str:
    """从登录输出里挑一句人话当失败原因（跳过字符画）。"""
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if any(ch in line for ch in "\u2580\u2584\u2588"):
            continue
        rows.append(line)
    return (rows[-1] if rows else "")[:200]


def _login_status(config: dict) -> tuple:
    """跑一次 headless status，返回 (loggedIn, accountId)。"""
    argv = [str(config["bin"])] + [str(item) for item in (config.get("binArgs") or [])]
    argv += ["headless", "status", "--json"]
    if config.get("profile"):
        argv += ["--profile", str(config["profile"])]
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=25)
        data = json.loads((result.stdout or "").strip() or "{}")
        return bool(data.get("loggedIn")), str(data.get("accountId") or "")
    except Exception:
        return False, ""


def _login_probe(config: dict) -> None:
    """启动后在后台问一次登录态，不拖慢首屏。"""
    logged_in, account = _login_status(config)
    with LOGIN_LOCK:
        LOGIN["probed"] = True
        LOGIN["loggedIn"] = logged_in
        LOGIN["accountId"] = account or ""
        LOGIN["profile"] = str(config.get("profile") or "")
        if logged_in and LOGIN["state"] == "idle":
            LOGIN["detail"] = "已登录"


def _login_ensure_probe(config: dict) -> None:
    with LOGIN_LOCK:
        if LOGIN["probed"] or LOGIN["proc"] is not None:
            return
        LOGIN["probed"] = True  # 先占位，避免并发重复探测
    threading.Thread(target=_login_probe, args=(config,), daemon=True).start()


def _login_pump(proc: subprocess.Popen, config: dict) -> None:
    buffer = ""
    last_sig = None
    try:
        while True:
            line = proc.stdout.readline() if proc.stdout else b""
            if not line:
                break
            buffer += line.decode("utf-8", errors="replace")
            if len(buffer) > 60000:
                buffer = buffer[-60000:]
            # 只有字符画有变化才重算，避免每次 readline 都跑一遍 PNG 编码
            sig = (len(buffer), buffer.count("\u2588"), buffer.count("\u2580"), buffer.count("\u2584"))
            if sig == last_sig:
                continue
            last_sig = sig
            # 终端会把多张码/进度行堆在一起：只取最近一段连续的字符画行
            block_chars = set(" \u2588\u2580\u2584")
            rows = []
            for line in reversed(buffer.splitlines()):
                if len(line) >= 21 and all(ch in block_chars for ch in line):
                    rows.append(line)
                elif rows:
                    break
            url = ""
            if rows:
                candidates = ["\n".join(reversed(rows))]
                for size in (11, 12, 21, 22, 25, 26):
                    if len(rows) > size:
                        candidates.append("\n".join(reversed(rows[-size:])))
                for text in candidates:
                    url = login_qr.data_url(text)
                    if url:
                        break
            if url:
                with LOGIN_LOCK:
                    if url != LOGIN["qr"]:
                        LOGIN["qr"] = url
                        LOGIN["qrAt"] = time.time()
                        LOGIN["detail"] = "等待手机扫码确认"
    except Exception:
        pass
    try:
        code = proc.wait()
    except Exception:
        code = 1
    logged_in, account = _login_status(config) if code == 0 else (False, "")
    detail = _login_tail(buffer)
    with LOGIN_LOCK:
        if LOGIN.get("proc") is not proc:
            return  # 已被刷新或取消接管，不要覆盖新状态
        LOGIN["proc"] = None
        LOGIN["state"] = "ok" if code == 0 else "failed"
        LOGIN["loggedIn"] = logged_in
        if account:
            LOGIN["accountId"] = account
        if code == 0:
            LOGIN["detail"] = "已登录" if logged_in else "扫码流程结束，但状态仍未登录"
            LOGIN["qr"] = ""
            LOGIN["qrAt"] = 0.0
        else:
            LOGIN["detail"] = _login_hint(detail or "登录未完成")


MFA_HINT = (
    "扫码被风控拦下了（errorCode 2156，新设备常见）。"
    "改用「粘贴 Cookie」登录：在已登录的浏览器里把整段 document.cookie 复制过来。"
)


def _login_hint(detail: str) -> str:
    """把 CLI 的原始报错翻成一句能照着做的提示。"""
    text = detail or ""
    if any(key in text for key in ("2156", "QR status check failed", "MFA", "mfa")):
        return MFA_HINT
    return text


def _cookie_payload(text: str) -> str:
    """把粘贴进来的内容整理成 CLI 认的 `name=value; ...` 串。

    CLI 的 --cookie-file 接受 Cookie 头、`{"cookie": "..."}` 或导出的数组，
    这里先把它们统一成一行，落盘后再交给 CLI。
    """
    raw = (text or "").strip()
    if not raw:
        return ""
    if raw[:1] in ("[", "{"):
        try:
            data = json.loads(raw)
        except Exception:
            data = None
        if isinstance(data, dict):
            for key in ("cookie", "cookieHeader", "cookie_header"):
                if data.get(key):
                    return str(data[key]).strip()
        if isinstance(data, list):
            pairs = []
            for item in data:
                if isinstance(item, dict) and item.get("name"):
                    pairs.append("%s=%s" % (item["name"], item.get("value", "")))
            if pairs:
                return "; ".join(pairs)
    if raw.lower().startswith("cookie:"):
        raw = raw[7:].strip()
    return " ".join(raw.split())


def _login_cookie(config: dict, path: str = "", profile: str = "", text: str = "") -> dict:
    """用 Cookie 登录：既收文件路径，也收直接粘贴的整段 Cookie。

    新设备扫码基本一定会撞 MFA（errorCode 2156），Cookie 是唯一可靠的路，
    所以单给一个入口，不走二维码那条链路。
    """
    source = "file"
    payload = _cookie_payload(text)
    if payload:
        if "=" not in payload:
            return {"ok": False, "error": "粘贴的内容不像 Cookie：至少要 name=value; name=value",
                    **_login_snapshot()}
        target = os.path.join(core.CONFIG_DIR, "login-cookie.txt")
        try:
            folder = os.path.dirname(target)
            if folder:
                os.makedirs(folder, exist_ok=True)
            with open(target, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(payload + "\n")
            try:
                os.chmod(target, 0o600)
            except Exception:
                pass
        except Exception as exc:
            return {"ok": False, "error": "Cookie 落盘失败：" + str(exc), **_login_snapshot()}
        path = target
        source = "text"
    raw_path = (path or "").strip()
    if not raw_path:
        return {"ok": False, "error": "请粘贴 Cookie 或填写 Cookie 文件路径", **_login_snapshot()}
    path = os.path.abspath(os.path.expanduser(raw_path))
    if not os.path.isfile(path):
        return {"ok": False, "error": "Cookie 文件不存在：" + path, **_login_snapshot()}
    with LOGIN_LOCK:
        proc = LOGIN.get("proc")
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:
            pass
    if profile:
        config["profile"] = profile
        core.save_config(config)
    argv = [str(config["bin"])] + [str(item) for item in (config.get("binArgs") or [])]
    argv += ["headless", "login", "--cookie-file", path, "--json"]
    if config.get("profile"):
        argv += ["--profile", str(config["profile"])]
    detail = ""
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=90)
        code = result.returncode
        detail = _login_tail((result.stdout or "") + (result.stderr or "")) if code != 0 else ""
    except Exception as exc:
        code = 1
        detail = str(exc)
    logged_in, account = _login_status(config)
    with LOGIN_LOCK:
        LOGIN.update(
            {
                "state": "ok" if logged_in else "failed",
                "qr": "",
                "qrAt": 0.0,
                "proc": None,
                "loggedIn": bool(logged_in),
                "accountId": account or "",
                "probed": True,
                "detail": "" if logged_in else (detail or "Cookie 未能登录"),
            }
        )
    snapshot = _login_snapshot()
    if not logged_in:
        return {"ok": False, "error": _login_hint(detail or "Cookie 未能登录"),
                "source": source, **snapshot}
    return {"ok": True, "source": source, **snapshot}


def _login_arm(config: dict, seconds: int, profile: str = "", refresh: bool = False) -> dict:
    """起一个 headless login 进程后立即返回，二维码由后台线程抓给页面轮询。"""
    if profile:
        config["profile"] = profile
        core.save_config(config)
        with LOGIN_LOCK:
            LOGIN["profile"] = profile
    with LOGIN_LOCK:
        proc = LOGIN.get("proc")
        if proc is not None and proc.poll() is None and not refresh:
            return _login_snapshot()
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:
            pass
    argv = [str(config["bin"])] + [str(item) for item in (config.get("binArgs") or [])]
    argv += ["headless", "login", "--timeout", str(max(30, int(seconds)))]
    if config.get("profile"):
        argv += ["--profile", str(config["profile"])]
    try:
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except Exception as exc:
        with LOGIN_LOCK:
            LOGIN.update({"state": "failed", "detail": str(exc), "qr": "", "qrAt": 0.0,
                          "proc": None, "loggedIn": False, "probed": True})
        return _login_snapshot()
    with LOGIN_LOCK:
        LOGIN.update({
            "state": "waiting", "qr": "", "qrAt": 0.0, "detail": "正在向 CLI 申请二维码…",
            "accountId": "", "loggedIn": False, "proc": proc,
            "startedAt": time.time(), "probed": True,
        })
    threading.Thread(target=_login_pump, args=(proc, config), daemon=True).start()
    return _login_snapshot()


def _login_cancel() -> dict:
    with LOGIN_LOCK:
        proc = LOGIN.get("proc")
        LOGIN.update({"state": "idle", "qr": "", "qrAt": 0.0, "detail": "", "proc": None,
                      "accountId": "", "startedAt": 0.0})
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:
            pass
    return {"ok": True, **_login_snapshot()}


def _logout(config: dict) -> dict:
    """退出登录：先停掉还在跑的登录进程，再执行 headless logout。"""
    with LOGIN_LOCK:
        proc = LOGIN.get("proc")
        LOGIN.update({"state": "idle", "qr": "", "qrAt": 0.0, "proc": None, "startedAt": 0.0})
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:
            pass
    argv = [str(config["bin"])] + [str(item) for item in (config.get("binArgs") or [])]
    argv += ["headless", "logout"]
    if config.get("profile"):
        argv += ["--profile", str(config["profile"])]
    detail = ""
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=30)
        if result.returncode != 0:
            detail = _login_tail((result.stdout or "") + (result.stderr or "")) or "退出登录失败"
    except Exception as exc:
        detail = str(exc)
    with LOGIN_LOCK:
        LOGIN["loggedIn"] = False
        LOGIN["accountId"] = ""
        LOGIN["probed"] = True
        LOGIN["detail"] = "已退出登录" if not detail else detail
    return {"ok": not detail, "error": detail, **_login_snapshot()}


def _entry_from_cmd(path: str) -> str:
    """从 npm 生成的 .cmd 里抠出真正的入口脚本。

    npm 在 Windows 上生成的 `doubao.cmd` 形如：
        "%_prog%"  "%dp0%\\node_modules\\@bytedance\\doubao-cli\\scripts\\run.cjs" %*
    ConPTY 不能直接起 .cmd，所以把它拆成 `node.exe + 入口脚本`。
    """
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError:
        return ""
    match = re.search(r'%dp0%\\([^"]+\.(?:cjs|mjs|js))', text)
    if not match:
        return ""
    return os.path.join(os.path.dirname(os.path.abspath(path)), match.group(1).replace("/", os.sep))


def resolve_bin(config: dict) -> tuple:
    """把配置里的 bin 解成一个能直接 spawn 的 (bin, binArgs)。"""
    configured = str(config.get("bin") or "doubao")
    bin_args = [str(item) for item in (config.get("binArgs") or [])]
    path = shutil.which(configured) or (configured if os.path.isfile(configured) else "")
    if not path:
        return "", [], ""
    if os.name == "nt" and path.lower().endswith((".cmd", ".bat")) and not bin_args:
        entry = _entry_from_cmd(path)
        if entry and os.path.isfile(entry):
            node = os.path.join(os.path.dirname(path), "node.exe")
            if not os.path.isfile(node):
                node = shutil.which("node") or ""
            if node:
                return node, [entry], ""
    return path, bin_args, ""


def serve(host: str, port: int, open_url: bool, bin_override: str = "", bin_args_override=None,
          idle_exit: int = 0, bridge_only: bool = False, restore: bool = True) -> int:
    global BRIDGE_ONLY
    BRIDGE_ONLY = bool(bridge_only)
    config = core.load_config()
    if bin_override:
        config["bin"] = bin_override
        config["binArgs"] = list(bin_args_override or [])
    bin_path, bin_args, _ = resolve_bin(config)
    if not bin_path:
        sys.stderr.write(
            "找不到 doubao 命令。先安装并登录 CLI：\n"
            "  社区版（Termux / Linux / macOS）：npm i -g doubao-cli@0.23.3\n"
            "  官方版（Windows / macOS / Linux）：npm i -g @bytedance/doubao-cli\n"
            "然后 doubao headless login --profile termux\n"
            "也可以显式指定：--bin <node.exe> --bin-arg <cli入口脚本>\n"
        )
        return 2
    config["bin"] = bin_path
    config["binArgs"] = bin_args

    token = str(config.get("bridge_token") or "")
    if not token:
        token = secrets.token_hex(8)
        config["bridge_token"] = token
        core.save_config(config)

    global SIBLINGS
    # 0.1.67：先看兄弟，绑定成功后才把自己写进 lock。
    # 以前先登记再 bind：端口被占时这个「没起来」的进程也留在 lock 里，
    # 下次启动的日志就会出现「还有桥接服务在跑 pid=<自己>」，看着像两份互抢。
    earlier = _read_instances(port)
    broker = Broker()
    session = core.Session(config, broker.publish)
    Handler.session = session
    Handler.broker = broker

    try:
        server = ThreadingHTTPServer((host, port), Handler)
    except OSError as exc:
        sys.stderr.write(f"端口 {port} 起不来：{exc}\n")
        if earlier:
            sys.stderr.write(
                "占着这个端口的是已有实例 pid=%s，先 doubao-gui stop 再起。\n"
                % ",".join(str(r.get("pid")) for r in earlier)
            )
        else:
            sys.stderr.write(f"换个端口：--port {port + 1}\n")
        return 1
    SIBLINGS = _register_instance(port)
    atexit.register(_unregister_instance)
    if SIBLINGS:
        sys.stderr.write(
            "警告：同一台机器上还有桥接服务在跑 pid=%s port=%s。\n"
            "两个都活着会互相接管同一账号的消息，建议只留一个。\n"
            % (",".join(str(r.get("pid")) for r in SIBLINGS),
               ",".join(str(r.get("port")) for r in SIBLINGS))
        )
    server.daemon_threads = True

    if restore:
        # 0.1.55：常驻服务重启后，先把上一次还在跑的那一轮接回来。
        # 放后台线程，起服务本身不被 CLI 联网探测拖慢。
        def _restore_last() -> None:
            time.sleep(2.0)
            try:
                result = session.restore_last_run()
                if result.get("ok"):
                    sys.stderr.write("已接管上一轮 run=%s（后台继续）\n" % result.get("runId", ""))
            except Exception as exc:
                sys.stderr.write("接管上一轮失败（不影响使用）：%s\n" % exc)

        threading.Thread(target=_restore_last, daemon=True).start()

    address = f"http://{host}:{port}"
    print("doubao-cli-gui 已启动" + ("（仅桥接）" if BRIDGE_ONLY else ""))
    print(f"  地址    {address}")
    print(f"  工作区  {config.get('workspace')}")
    print(f"  profile {config.get('profile') or 'default'} · 权限 {config.get('permission')}")
    print(f"  桥接    {config.get('bridge_token')}（网页脚本里填这个）")
    if BRIDGE_ONLY:
        print("  仅桥接  只提供 /api/web/*，不提供页面与 SSE；GUI 可另起一个实例")
        print("  用户脚本  %s/api/web/userscript?t=<token>" % address)
    if idle_exit:
        print("  空闲退出  无请求 %ds 后自动退出并释放端口" % idle_exit)
    print("  Ctrl+C 停止")

    if open_url and not BRIDGE_ONLY:
        opener = shutil.which("termux-open-url")
        try:
            if opener:
                subprocess.Popen([opener, address])
            else:
                webbrowser.open(address)
        except Exception:
            pass

    def _on_term(signum, frame) -> None:
        # 0.1.59：Ctrl+C / kill 时先收掉本地 CLI，再退出，别留孤儿进程占着网关
        try:
            session.shutdown_runner()
        except Exception:
            pass
        try:
            _unregister_instance()
        except Exception:
            pass
        sys.stderr.write("已停止（本地执行器已收）\n")
        os._exit(0)

    try:
        signal.signal(signal.SIGTERM, _on_term)
    except Exception:
        pass
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        _on_term(0, None)
    finally:
        server.server_close()
    return 0


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(description="doubao-cli-gui")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=None,
                        help="默认 8989；GUI 与桥接共用同一个端口，想换就显式传")
    parser.add_argument("--bridge-only", action="store_true",
                        help="只提供 /api/web/*（注入端用），不服务页面与 SSE")
    parser.add_argument("--open", action="store_true", help="启动后用浏览器打开")
    parser.add_argument("--no-restore", action="store_true",
                        help="启动时不自动接管上一次还在跑的那一轮")
    parser.add_argument("--idle-exit", type=int, default=0,
                        help="无请求 N 秒后自动退出并释放端口（0=不退出）")
    parser.add_argument("--bin", default="", help="CLI 可执行文件路径（默认读配置里的 bin）")
    parser.add_argument("--bin-arg", action="append", default=[], help="bin 前面的固定参数，可重复，例如入口脚本")
    args = parser.parse_args(argv)
    port = args.port or 8989   # 0.1.24：不再按模式分端口，GUI 和桥接都走 8989
    return serve(args.host, port, args.open, args.bin, args.bin_arg, args.idle_exit,
                 args.bridge_only, not args.no_restore)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
