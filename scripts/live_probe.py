#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""真机全链路实测：只走 8989 的 HTTP 接口，不猜 DOM、不截屏。

用法：
    doubao-gui probe                 # 只读检查（ping/state/models）
    doubao-gui probe --watch 120     # 观测两分钟：这期间你在页面上点发送

发送必须由页面点（服务端只认页面来的 intent），探测器不会伪造。

输出：每步一行 JSON，便于原样贴回来判断卡在哪一步。
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def base_url() -> str:
    port = os.environ.get("DOUBAO_GUI_PORT") or "8989"
    return "http://127.0.0.1:%s" % port


def token() -> str:
    import core
    return str(core.load_config().get("bridge_token") or "")


def call(path: str, payload=None, timeout: float = 15.0):
    url = base_url() + path
    data = None
    headers = {"X-Doubao-Bridge": token()}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers,
                                     method="POST" if data else "GET")
    began = time.time()
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = json.loads(response.read().decode("utf-8", "replace") or "{}")
    return body, round((time.time() - began) * 1000)


def emit(step: str, ok: bool, **extra) -> None:
    row = {"step": step, "ok": ok}
    row.update(extra)
    print(json.dumps(row, ensure_ascii=False), flush=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--watch", type=float, default=0.0)
    parser.add_argument("--timeout", type=float, default=90.0)
    parser.add_argument("--every", type=float, default=2.0)
    args = parser.parse_args()

    try:
        ping, ms = call("/api/web/ping", timeout=5)
        emit("ping", bool(ping.get("ok")), ms=ms, version=ping.get("version"),
             script=ping.get("script"), capture=ping.get("capture"))
    except Exception as exc:
        emit("ping", False, error=str(exc))
        return 1

    try:
        state, ms = call("/api/web/state", timeout=8)
        data = state.get("data") or {}
        emit("state", True, ms=ms, status=data.get("status"), phase=data.get("phase"),
             cid=data.get("conversationId"), runId=data.get("runId"),
             lastError=data.get("lastError"), pending=len((data.get("pending") or {}).get("items") or []),
             approval=(data.get("approval") or {}).get("tool"))
    except Exception as exc:
        emit("state", False, error=str(exc))

    try:
        models, ms = call("/api/web/models?force=1", timeout=25)
        items = (models.get("data") or {}).get("models") or models.get("models") or []
        names = [str(item.get("name") or item.get("id") or item) for item in items][:6]
        emit("models", bool(items), ms=ms, count=len(items), sample=names)
    except Exception as exc:
        emit("models", False, error=str(exc))

    if not args.watch:
        return 0

    # 不伪造 intent：发送必须由你在页面上点。这里只观测状态迁移。
    print(json.dumps({"step": "watch", "ok": True,
                      "hint": "现在去页面里点发送，我会记录每一步", "seconds": args.watch},
                     ensure_ascii=False), flush=True)
    deadline = time.time() + args.watch
    last = None
    data = {}
    while time.time() < deadline:
        time.sleep(args.every)
        try:
            state, ms = call("/api/web/state", timeout=8)
        except Exception as exc:
            emit("poll", False, error=str(exc))
            continue
        data = state.get("data") or {}
        key = (data.get("status"), data.get("phase"), data.get("runId"), data.get("conversationId"))
        if key != last:
            emit("poll", True, status=data.get("status"), phase=data.get("phase"),
                 runId=data.get("runId"), cid=data.get("conversationId"),
                 pending=len((data.get("pending") or {}).get("items") or []),
                 approval=(data.get("approval") or {}).get("tool"),
                 ms=ms,
                 lastError=(data.get("lastError") or {}).get("text") if isinstance(data.get("lastError"), dict) else data.get("lastError"))
            last = key
        if data.get("status") in ("done", "error", "stopped", "stalled"):
            break

    final = data if isinstance(data, dict) else {}
    emit("final", True, status=final.get("status"), cid=final.get("conversationId"),
         runId=final.get("runId"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
