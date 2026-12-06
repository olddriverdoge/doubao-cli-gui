#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""真浏览器里过一遍浮条：不截图，只看 DOM 结果。

    python3 tests/dom_check.py

检查项：注入成功、模型按钮显示全名（超长会加 .marquee）、点「更多」抽屉真的可见
（0.1.50 的 bug 就是类名加了但行内 display:none 压着）、点模型格能展开清单；
0.1.63 起再加一条：CLI 审批进来必须弹出页面弹窗，四个选项都在，点「拒绝」能调接口。
没有 playwright/chromium 时打印 SKIP 并退出 0。
"""
import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATE = {
    "ok": True,
    "data": {
        "status": "idle", "phase": "空闲", "conversationId": "38456728798990594",
        "runId": "", "canSend": True, "canResume": False, "canStop": False,
        "workspace": "/tmp", "mode": "work", "permission": "ask_risky",
        "model": "DeepSeek V4.1 Flash 超长名字测试用版本号",
        "version": None, "messageCount": 3, "logs": [], "reasoning": "", "timeout": 600,
    },
}


APPROVAL = {
    "tool": "Bash", "operation": "npm run build", "permission": "write", "risk": "medium",
    "full_access": False, "detail": "Approve Bash: npm run build; permission: write; risk: medium",
    "id": "Bash|npm run build|1",
}
APPROVAL_MODE = {"on": False}
ASK_MODE = {"on": False}
APPROVALS = []
ANSWERS = []


def route_handler(route):
    url = route.request.url
    if "/api/web/approve" in url:
        APPROVALS.append(route.request.post_data)
        APPROVAL_MODE["on"] = False
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"ok": True, "allowed": False, "status": "running"}))
        return
    if "/api/web/answer" in url:
        ANSWERS.append(route.request.post_data)
        ASK_MODE["on"] = False
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"ok": True, "answered": True, "following": True}))
        return
    if "/api/web/state" in url:
        body = json.loads(json.dumps(STATE))
        if ASK_MODE["on"]:
            body["data"]["status"] = "input"
            body["data"]["canSend"] = False
            body["data"]["canAnswer"] = True
            body["data"]["runId"] = "run-2"
            body["data"]["pending"] = {"items": [{
                "kind": "input", "clarifyId": "cl-1",
                "questions": [{"text": "要部署到哪个环境？", "options": ["测试", "预发", "生产"]}],
            }]}
        if APPROVAL_MODE["on"]:
            body["data"]["status"] = "approval"
            body["data"]["canSend"] = False
            body["data"]["canStop"] = True
            body["data"]["runId"] = "run-1"
            body["data"]["approval"] = dict(APPROVAL)
    elif "/api/web/models" in url:
        body = {"ok": True, "models": [
            {"id": "1", "name": "自动"},
            {"id": "2", "name": "DeepSeek V4.1 Flash 超长名字测试用版本号"},
            {"id": "3", "name": "豆包 2.1 Pro"},
        ], "modelsLast": {"ok": True, "source": "cli"}}
    elif "/api/web/ping" in url:
        body = {"ok": True, "version": "x", "script": "x"}
    else:
        body = {"ok": True}
    route.fulfill(status=200, content_type="application/json", body=json.dumps(body))


def main() -> int:
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        print("SKIP: 没有 playwright")
        return 0
    exe = os.environ.get("CHROMIUM_BIN") or ""
    for candidate in (exe, "/usr/local/bin/chromium", "/usr/bin/chromium", "/usr/bin/google-chrome"):
        if candidate and os.path.exists(candidate):
            exe = candidate
            break
    if not exe:
        print("SKIP: 没有 chromium")
        return 0
    js = (ROOT / "web" / "bridge.user.js").read_text(encoding="utf-8")
    failures = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 900, "height": 700})
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.route("**/api/web/**", route_handler)
        page.set_content(
            '<html><body style="margin:0"><div id="c" style="position:fixed;bottom:10px;'
            'left:20px;right:20px;height:80px"><textarea placeholder="发消息"></textarea></div></body></html>'
        )
        page.add_script_tag(content=js)
        page.wait_for_timeout(1600)
        if page.locator("#dbg-dock").count() != 1:
            failures.append("浮条没注入")
        if "marquee" not in (page.locator(".dbg-model-btn").first.get_attribute("class") or ""):
            failures.append("超长模型名没有走马灯")
        page.get_by_text("更多", exact=True).click()
        page.wait_for_timeout(300)
        if not page.locator(".dbg-drawer").is_visible():
            failures.append("点「更多」抽屉不可见（0.1.50 的回归点）")
        if not page.locator('input[data-k="project"]').is_visible():
            failures.append("抽屉里的「项目」输入框不可见")
        # 0.1.63：每个配置项都要能点 ? 看用途
        helps = page.locator(".dbg-drawer .dbg-help")
        if helps.count() < 9:
            failures.append("配置项的 ? 按钮不足：%d" % helps.count())
        else:
            helps.first.click()
            page.wait_for_timeout(150)
            box = page.locator("#dbg-dock .dbg-helpbox")
            if not box.is_visible():
                failures.append("点 ? 没弹出用途说明")
            elif len(box.inner_text().strip()) < 10:
                failures.append("用途说明是空的")
            else:
                first_text = box.inner_text().strip()
                helps.nth(1).click()
                page.wait_for_timeout(150)
                if box.inner_text().strip() == first_text:
                    failures.append("换一个配置项，说明没跟着变")
        page.locator(".dbg-model-btn").first.click()
        page.wait_for_timeout(200)
        if not page.locator(".dbg-model-list").is_visible():
            failures.append("模型清单展不开")
        page.locator(".dbg-model-btn").first.click()
        page.wait_for_timeout(200)
        # 0.1.63：CLI 审批 → 页面弹窗
        APPROVAL_MODE["on"] = True
        page.wait_for_timeout(1500)
        if not page.locator("#dbg-approval-modal.open").is_visible():
            failures.append("CLI 审批没有弹出页面弹窗")
        else:
            if page.locator('#dbg-approval-modal .dbg-ap-detail').inner_text().find("npm run build") < 0:
                failures.append("弹窗没显示审批内容（命令）")
            for act in ("once", "turn", "deny"):
                if page.locator('#dbg-approval-modal button[data-ap="%s"]' % act).count() != 1:
                    failures.append("弹窗缺少审批选项：" + act)
            page.locator('#dbg-approval-modal button[data-ap="deny"]').click()
            page.wait_for_timeout(500)
            if not APPROVALS:
                failures.append("点「拒绝」没调用 /api/web/approve")
            else:
                try:
                    sent = json.loads(APPROVALS[-1] or "{}")
                except Exception:
                    sent = {}
                if sent.get("allow") is not False:
                    failures.append("拒绝没有传 allow=false：%s" % (APPROVALS[-1],))
        # 0.1.63：补充信息弹窗
        page.wait_for_timeout(1200)
        ASK_MODE["on"] = True
        page.wait_for_timeout(1500)
        if not page.locator("#dbg-input-modal.open").is_visible():
            failures.append("CLI 补充信息没有弹出页面弹窗")
        else:
            if "要部署到哪个环境" not in page.locator("#dbg-input-modal .dbg-q-text").first.inner_text():
                failures.append("补充信息弹窗没显示问题文本")
            page.locator('#dbg-input-modal .dbg-opt[data-val="预发"]').click()
            page.locator('#dbg-input-modal button[data-ask="submit"]').click()
            page.wait_for_timeout(600)
            if not ANSWERS:
                failures.append("补充信息没有调用 /api/web/answer")
            else:
                try:
                    sent = json.loads(ANSWERS[-1] or "{}")
                except Exception:
                    sent = {}
                if sent.get("answers") != ["预发"]:
                    failures.append("补充信息提交内容不对：%s" % (ANSWERS[-1],))
                if sent.get("clarifyId") != "cl-1":
                    failures.append("补充信息没带 clarifyId")
        page.wait_for_timeout(800)
        # 0.1.63 回归：任何 paint / 弹窗都不许把发送输入框藏掉
        textarea = page.locator("#dbg-dock textarea.dbg-input")
        if textarea.count() != 1:
            failures.append("浮条里没有发送输入框")
        elif not textarea.is_visible():
            failures.append("浮条发送输入框被隐藏了（0.1.54 class 撞名回归）")
        pending = page.locator("#dbg-dock .dbg-pending")
        if pending.count() != 1:
            failures.append("补充信息提示条不存在")
        elif pending.evaluate("el => el.tagName.toLowerCase()") != "div":
            failures.append("补充信息条占了 textarea 的 class")
        if errors:
            failures.append("页面报错：" + "; ".join(errors[:3]))
        browser.close()
    if failures:
        print("FAIL")
        for item in failures:
            print(" -", item)
        return 1
    print("OK: 抽屉可开、发送框可见、配置项有帮助、模型名走马灯、审批弹窗、补充信息提交")
    return 0


if __name__ == "__main__":
    sys.exit(main())
