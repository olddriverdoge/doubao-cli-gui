#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""doubao-cli-gui 后端核心。

把社区版 doubao-cli 的 headless 会话跑在一个伪终端里：stdin / stderr 必须是 TTY
（CLI 用 `process.stdin.isTTY && process.stderr.isTTY` 决定是否弹审批），
stdout 在 POSIX 上单独走管道，用来收 `--json` 回执。

伪终端由 `term_io` 提供：POSIX 用标准库 pty，Windows 用 ConPTY（pywinpty）。
本文件不直接 import pty / termios / fcntl / select，保证两个平台同一套逻辑。

上层（HTTP / SSE）只通过 `emit(dict)` 拿事件，不关心命令细节。
"""

from __future__ import annotations

import glob
import hashlib
import io
import json
import os
import queue
import re
import shlex
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

import term_io

VERSION = "0.1.97"

# 0.1.72：CLI 的 --timeout 是「从拉起就开始数」的硬中止，人看审批的时间也算在里面。
# 真机那次是 150 秒里连点四次审批，第四次还没点完，CLI 自己先 timeout 把整轮中止了，
# 表现为「弹窗都点成功了，然后整轮没了」。凡是需要人工确认的权限模式，都给个保底值，
# 别让「人还没看完」变成「任务失败」。FullAccess 没人参与，按配置原值走。
APPROVAL_TIMEOUT_FLOOR = 900
# 0.1.82：一次点击最多连答几条审批。上限是为了防止终端重绘把提示重复计入、
# 多写的 y 漏到后面的真实操作上。
MAX_APPROVAL_BURST = 16

# CLI 每轮开头会给自己写记账文件（trajectory.jsonl / memory / MEMORY.md / attachments），
# 这些不是用户的文件操作，却一样会弹审批。前端据此显示「这是 CLI 自己的记账」提示。
INTERNAL_APPLY_NAMES = {
    # 0.1.72 观测到的 4 个
    "trajectory.jsonl", "memory", "MEMORY.md", "attachments", "sessions", "notes",
    # 0.1.74：真机一轮里实际连问了 12 次，全是 CLI 自己的运行脚手架
    "board.md", "findings.jsonl", "briefing.md", "assignment.md",
    "scratch", "tool-results", "socket", "scripts", "states", "poll-monitors",
}

CONFIG_DIR = os.path.join(
    os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "doubao-cli-gui"
)
def config_path() -> str:
    """配置文件路径。每次调用都按当前 CONFIG_DIR 算。

    0.1.64：以前 CONFIG_PATH 在 import 时算死，测试只改 CONFIG_DIR 时
    save_config 仍然写真实用户目录——跑一遍测试就把 bin/token/workspace
    覆盖成测试桩，真机表现为「发消息 403 / CLI 起不来」，看起来像会话卡死。
    """
    return os.path.join(CONFIG_DIR, "config.json")


CONFIG_PATH = config_path()  # 兼容旧引用；读写一律走 config_path()
SESSION_DIR = os.path.join(CONFIG_DIR, "sessions")

_IS_TERMUX = bool(os.environ.get("PREFIX") and "com.termux" in str(os.environ.get("PREFIX")))

DEFAULT_CONFIG = {
    "bin": "doubao",
    # 有些平台（尤其 Windows）上 `doubao` 只是个 .cmd 脚本，直接当 argv[0] 起不来。
    # 这里允许把它换成“解释器 + 脚本”的形式，例如：
    #   bin = node.exe / python.exe
    #   binArgs = ["...\node_modules\@bytedance\doubao-cli\dist\index.js"]
    "binArgs": [],
    # 0.1.37：以前这里硬写 termux，Windows 上新建的配置也会带着它，
    # 结果两边 --profile 一样、会话状态混在一起。现在按平台给默认值。
    "profile": "termux" if _IS_TERMUX else "",
    "workspace": "",
    "mode": "work",
    # 0.1.83：跑在哪。local=本机 runtime（每步约 57 秒）；cloud=云端（每步约 12 秒，
    # 但碰不到本机文件，要靠 exec_relay 把命令回灌给本机执行）。
    "runtime": "local",
    "exec_relay": False,
    "permission": "ask_risky",
    "timeout": 600,
    "model": "",
    "reasoning": "",
    # 默认不自动放行任何审批：GUI 负责把每个审批交给用户确认，
    # 想省事就用审批卡上的“本轮都允许”。
    "auto_approve": [],
    # 0.1.82：CLI 每轮开头会为自己的运行脚手架（trajectory/MEMORY/board/scratch…）
    # 逐个问审批，首次一轮 14 条。这些不是用户的文件，问人只会把人拖进
    # 「还没点完 CLI 自己就超时」的死局，所以默认放行；真正的文件/命令照旧问人。
    "auto_approve_internal": True,
    # 0.1.12：请求级选项，只作用于本轮消息，不改 CLI 的默认
    "skills": True,
    "enterprise": False,
    "project": "",
    "mcp": [],
    "expect_json": False,
    "reply_schema": "",
    "attach": [],
    # 0.1.88：```write 块默认给正文补收尾换行，让 lines 跟 wc -l 对得上。
    # 要逐字节还原「结尾不带换行」的文件，把它关掉。
    "write_trailing_newline": True,
    # 0.1.12：过程面板
    "show_trace": True,
}

PERM_TO_CLI = {
    "ask_risky": "AskOnRisk",
    "ask_always": "AlwaysAsk",
    "always_allow": "FullAccess",
    "AskOnRisk": "AskOnRisk",
    "AlwaysAsk": "AlwaysAsk",
    "FullAccess": "FullAccess",
}
REASONING_LEVELS = ("low", "medium", "high", "xhigh", "max")

# 0.1.83：本地 runtime 的每次工具往返实测约 57 秒（同一句子走 --runtime cloud 只要 12 秒），
# 长任务被放大成小时级，且 6 次里只有 3 次在真干活。这条模式把「思考」放云端、
# 「执行」交给本机：模型只输出 ```run 代码块，桥接在 workspace 里真的跑，再把输出回灌。
RUN_BLOCK_RE = re.compile(r"```(?:run|bash|sh)[ \t]*\r?\n(.*?)```", re.S)
EXEC_RELAY_LIMIT = 12       # 一条用户消息最多回灌几轮，防模型自激（配置 relay_limit 可覆盖）
EXEC_RELAY_TIMEOUT = 120    # 单条命令超时（秒）
EXEC_RELAY_OUTPUT = 4000    # 回灌输出截断（字符）

# 0.1.92：回灌消息也要带一句协议提醒。以前只有用户第一条消息附完整协议，
# 回灌后的新一轮什么提示都没有；上下文一长模型就忘了格式，改成普通文字叙述，
# 桥接认不出块、静默什么都不做——真机表现为「跑到第 9 轮就不动了」。
RELAY_REMINDER = (
    "\n\n【继续 · 本机执行协议】上面是本机执行结果。要继续操作本机时，"
    "只用下列块之一：run（跑命令）、read（读文件全文）、write（写文件）、"
    "fetch（短链下载）、apply（diff 改文件），格式与最初那条协议相同。"
    "不要用正文假装看到输出。"
)

# 0.1.85：读文件不再靠文本搬运。
# 回灌的输出只有 4000 字，模型读一个一千行的文件要来回十几次、还得自己猜 sed 范围，
# 大文件根本读不完。CLI 的 --attach 走 headless 纯协议上传（TOS 分片，单文件 100 MiB、
# 单次 50 个），不需要浏览器。所以「读」改成：模型只给路径，桥接把文件当附件上传，
# 内容原样进上下文，一次到位。
READ_BLOCK_RE = re.compile(r"```(?:read|attach)[ \t]*\r?\n(.*?)```", re.S)
MAX_READ_FILES = 8                              # 单轮回灌最多带几个附件
MAX_READ_BYTES = 100 * 1024 * 1024              # 跟 CLI 的 100 MiB 上限对齐

# 0.1.86：写文件不再靠 heredoc 转义。
# 模型在 ```write 块里第一行给路径、之后是完整内容，桥接原子写入并回 sha1，
# 写完能校验，避免「exit=0 但内容错了」的盲区。
WRITE_BLOCK_RE = re.compile(r"```(?:write|create)[ \t]*\r?\n(.*?)```", re.S)
MAX_WRITE_FILES = 8
MAX_WRITE_BYTES = 100 * 1024 * 1024             # 与 read 上限对齐，防误传超大正文

# 0.1.88：大文件不再塞消息正文。
# 云端把文件放进平台对象存储，消息里只留短链（aka.doubaocdn.com/s/xxx，匿名可下、
# 实测 7 天有效），桥接按链取回、算 sha1、原子落盘。二进制、带代码围栏的正文、
# 几 MB 的压缩包都走这条，回灌消息体积恒定，不会越聊越胖。
FETCH_BLOCK_RE = re.compile(r"```(?:fetch|download)[ \t]*\r?\n(.*?)```", re.S)
MAX_FETCH_FILES = 8
MAX_FETCH_BYTES = 100 * 1024 * 1024             # 与 read/write 对齐
FETCH_TIMEOUT = 60                              # 单个链接的下载超时（秒）
FETCH_CHUNK = 256 * 1024                        # 边下边算 sha1，不整包进内存
# 0.1.88：write / fetch 的中间文件统一后缀。以前用 path + ".tmp"，跟用户自己的
# *.tmp 混在一起，收尾清理时不敢动，就只能一直留残渣。
RELAY_TMP_SUFFIX = ".relaytmp"
RELAY_TMP_MAX_AGE = 6 * 3600                    # 超过 6 小时的残渣才清，避开并发写

# 0.1.90：改一个 126 KB 的文件不该整份往返。
# 统一 diff 走 ```apply 块：先 `git apply --check` / `patch --dry-run` 试，过了才落盘，
# 失败原样回灌不动文件。「读全文 → 改几行 → 应用 diff → 跑测试」的传输量只跟改动
# 大小有关，跟文件多大无关。顺带绕开一个硬限制：块里不能出现三连续反引号，
# 而带代码围栏的源码整份根本塞不进 write 块。
APPLY_BLOCK_RE = re.compile(r"```(?:apply|patch|diff)[ \t]*\r?\n(.*?)```", re.S)
MAX_APPLY_BLOCKS = 4
MAX_APPLY_BYTES = 4 * 1024 * 1024
APPLY_TIMEOUT = 30

EXEC_RELAY_PROTOCOL = (
    "【本机执行协议】你在云端，无法直接访问用户机器。用代码块提要求，一次只用一种，"
    "不要解释、不要假装看到输出。run 块第一行请带唯一 NONCE（如 "
    "echo NONCE=$$-$(date +%s)，`$$` 在 sh 里一定有值），用于识别是不是旧结果。\n"
    "1) 要执行命令：\n"
    "```run\n<命令>\n```\n"
    "2) 要读文件全文（走原生附件上传，一次最多 8 个）：\n"
    "```read\n<路径：相对 workspace 或绝对，一行一个>\n```\n"
    "3) 要写文件（第一行是目标路径，之后是完整内容，一次最多 8 个，写完回 sha1）：\n"
    "```write\n<路径>\n<内容>\n```\n"
    "4) 要给本机送大文件/二进制/含代码围栏的正文，先把它放进对象存储换成短链，"
    "再给链接（一行一个：URL [目标路径] [sha1=...]，一次最多 8 个）：\n"
    "```fetch\nhttps://aka.doubaocdn.com/s/xxxx  docs/a.zip  sha1=...\n```\n"
    "5) 要改已存在的文件，给统一 diff（`--- a/x` / `+++ b/x` 头，一次最多 4 份）。"
    "先预检再落盘，失败不动文件；路径写相对路径（相对工作区，或代码目录里的文件名），"
    "系统按文件实际在哪选根，回灌只写实测的 sha1 前后值：\n"
    "```apply\n--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-old\n+new\n```\n"
    "块里不要出现三连续反引号（会提前结束块）；要整份写含围栏的文件，走 fetch。\n"
    "系统会在用户机器上按「写 → 取 → 改 → 执行 → 读」的顺序真实落盘 / 下载 / "
    "打补丁 / 跑命令 / 上传附件，结果作为下一条消息回给你。"
)

SESSION_MUTATIONS = ("rename", "pin", "unpin", "archive", "unarchive", "move")
SESSION_ID_RE = re.compile(r"^[1-9]\d{11,23}$")

PERM_LABELS = {
    "ask_risky": "风险操作时确认",
    "ask_always": "始终确认",
    "always_allow": "允许所有操作",
}

ANSI_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))")
OPEN_RE = re.compile(r"\[y/N\]\s*$")
APPROVE_RE = re.compile(r"\[local runtime: (.*?); (.*?)\] (Approve|Deny) (.+?)\? \[y/N\]", re.S)


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def _unwrap(text: str) -> str:
    """把终端硬折行还原成一行。

    折行是终端按列宽自动插的换行，不是内容里的换行，而且折行处不补空格
    （ConPTY 上甚至会把 "[y/N]" 拆成 "[" + 换行 + "y/N]"）。审批提示是单行
    文本，所以匹配前先压掉换行；这个方法只用于“识别提示”，不改动要展示的原文。
    """
    return text.replace("\r\n", "").replace("\r", "").replace("\n", "")


def load_config() -> dict:
    config = dict(DEFAULT_CONFIG)
    try:
        with open(config_path(), "r", encoding="utf-8") as handle:
            config.update(json.load(handle))
    except FileNotFoundError:
        pass
    except Exception:
        pass
    if not config.get("workspace"):
        config["workspace"] = os.getcwd()
    # 0.1.70：「本轮都允许」曾被写进 config["auto_approve"]=["*"] 并落盘，
    # 那轮没正常收尾就一直留着——之后所有审批被静默放行，弹窗再也不出现。
    raw = config.get("auto_approve")
    if isinstance(raw, list) and "*" in raw:
        config["auto_approve"] = [str(x) for x in raw if str(x) != "*"]
    return config


def build_session_action(
    bin_name: str,
    profile: str,
    action: str,
    conversation_id: str,
    value: str = "",
    bin_args: Optional[List[str]] = None,
) -> tuple:
    """构造 sessions rename/pin/... 的命令，参数非法时返回 (None, 错误)。"""
    action = (action or "").strip()
    conversation_id = (conversation_id or "").strip()
    value = (value or "").strip()
    if action not in SESSION_MUTATIONS:
        return None, "不支持的操作"
    if not SESSION_ID_RE.match(conversation_id):
        return None, "会话 ID 不合法"
    if action == "rename":
        if not value:
            return None, "标题不能为空"
        if len(value) > 20:
            return None, "标题最多 20 个字"
    elif action == "move":
        if not value:
            return None, "要指定项目 ID / 名称，或输入 none 清空"
        if len(value) > 64:
            return None, "项目名太长"
    elif value:
        return None, "该操作不接受额外参数"
    argv = [bin_name] + [str(item) for item in (bin_args or [])] + ["headless", "sessions", action, conversation_id]
    if value:
        argv.append(value)
    if profile:
        argv += ["--profile", str(profile)]
    return argv, ""


def save_config(config: dict) -> None:
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        path = config_path()
        temporary = path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(config, handle, ensure_ascii=False, indent=2)
        os.replace(temporary, path)
    except Exception:
        pass


# ---------------------------------------------------------------- pty 运行器


@dataclass
class Turn:
    argv: List[str]
    label: str
    proc: Optional[subprocess.Popen] = None
    term: Optional[term_io.Terminal] = None
    conversation_id: str = ""
    run_id: str = ""
    started_at: float = 0.0
    phase: str = "提交中"
    tail: List[str] = field(default_factory=list)
    raw_err: str = ""
    stdout_buf: str = ""
    merged_buf: str = ""
    result: Optional[dict] = None
    error: str = ""
    exit_code: Optional[int] = None
    approval: Optional[dict] = None
    # 0.1.82：终端里出现过的 [y/N] 总条数 / 已经答过的条数。
    # 旧逻辑只认「缓冲区末尾那一条」，一批提示同时刷出来时前面的直接被丢掉，
    # CLI 那边就是 PERMISSION_DENIED。
    prompts_total: int = 0
    prompts_answered: int = 0
    finished: bool = False
    sent: bool = False
    accepted: bool = False
    merged_stream: bool = False
    log_buf: str = ""
    stopped: bool = False


class Runner:
    """一次 headless 会话调用的生命周期。"""

    def __init__(self, config: dict, on_event: Callable[[str, object], None]):
        self.config = config
        self.on_event = on_event
        self.turn: Optional[Turn] = None
        self.lock = threading.Lock()

    def alive(self) -> bool:
        """当前这一轮还有活进程吗？状态卡在 running 时用它区分「真在跑」和「早就死了」。"""
        turn = self.turn
        if turn is None or getattr(turn, "finished", False):
            return False
        term = getattr(turn, "term", None)
        if term is None:
            return False
        try:
            return term.poll() is None
        except Exception:
            return False

    # -- 命令构建

    def _bin_argv(self, *args: str) -> List[str]:
        """argv[0] 是可执行文件；binArgs 允许把 "解释器 + 脚本" 拼在前面。

        Windows 上 npm 装出来的 `doubao` 是 .cmd 脚本，ConPTY 直接起不来，
        所以支持配置成 `node.exe <cli.js>` 这种形式。
        """
        bin_path = str(self.config["bin"])
        bin_args = [str(item) for item in (self.config.get("binArgs") or [])]
        base = os.path.basename(bin_path).lower()
        if not bin_args and base in ("python.exe", "python", "python3", "py", "python3.exe", "py.exe"):
            raise RuntimeError(
                "配置的 bin 是 Python 解释器但没有 binArgs，命令行会变成 `python headless ...`。"
                "请用 --bin-arg 指定要运行的脚本（例如 --bin-arg tests/mock_doubao.py）。"
            )
        return [bin_path] + bin_args + list(args)

    def _local_flags(self) -> List[str]:
        """本地运行时相关参数。

        headless 的 chat 模式走云端，明确禁止带 --runtime / --workspace /
        --permission（CLI 会报 “requires --mode work”），所以按 mode 分开拼。
        """
        config = self.config
        if str(config.get("mode") or "work") == "chat":
            return []
        # 0.1.83：云端 runtime 只认 --runtime，不能再带 --workspace / --permission
        # （work 模式下它们是本机 runtime 专用的，带了会被 CLI 拒）。
        if config.get("exec_relay") or str(config.get("runtime") or "local") == "cloud":
            return ["--runtime", "cloud"]
        return [
            "--runtime", "local",
            "--workspace", config.get("workspace") or os.getcwd(),
            "--permission", PERM_TO_CLI.get(str(config.get("permission")), "AskOnRisk"),
        ]

    def _profile_flags(self) -> List[str]:
        profile = self.config.get("profile")
        return ["--profile", str(profile)] if profile else []

    def _model_flags(self) -> List[str]:
        flags: List[str] = []
        model = str(self.config.get("model") or "").strip()
        # 0.1.48：三种值一律不当模型名用——
        #   纯数字：网页给的是序号；
        #   person-… ：豆包网页内部的 model_item_key（CLI 会 unknown model）；
        #   已知清单非空且不在清单里：也不认，交给 CLI 用默认。
        if model and model.isdigit():
            model = ""
        elif model.lower().startswith("person-") or model.lower().startswith("person_"):
            model = ""
        elif KNOWN_MODELS and model not in KNOWN_MODELS:
            model = ""
        if model:
            flags += ["--model", model]
        reasoning = str(self.config.get("reasoning") or "").strip()
        if reasoning in REASONING_LEVELS:
            flags += ["--reasoning", reasoning]
        return flags

    def cli_timeout(self) -> int:
        """本轮交给 CLI 的 --timeout（秒）。

        0.1.72：非 FullAccess 模式下审批是人工的，而 CLI 的超时是从拉起就开始数的，
        等人点审批同样消耗这口钟。配置成 150 这种小值时，四个审批还没点完 CLI 就
        自己中止了，用户看到的是「弹窗都点了，然后整轮失败」。这里按审批模式抬保底，
        配置比保底大就按配置。
        """
        configured = int(self.config.get("timeout") or 600)
        # 0.1.82：FullAccess 以前直接返回配置值。但 FullAccess 起手也要人点一次
        # 「Enable FullAccess for this turn」，加上开场的脚手架审批，150 秒这种配置
        # 会被审批吃光。审批是人点的，就得给这口钟留余量，与权限模式无关。
        return max(configured, APPROVAL_TIMEOUT_FLOOR)

    def _wait_flags(self) -> List[str]:
        return ["--wait", "--timeout", str(self.cli_timeout()), "--json"]

    def _request_flags(self) -> List[str]:
        """本轮请求级选项：附件、项目、企业知识、技能开关、MCP、结构化回复。

        这些只对该条消息生效，不写进 CLI 的默认配置。
        """
        config = self.config
        flags: List[str] = []
        for path in config.get("attach") or []:
            path = str(path or "").strip()
            if path:
                flags += ["--attach", path]
        if str(config.get("mode") or "work") == "chat":
            # chat 走云端：项目 / 企业知识 / 技能 / MCP / 权限这些一律不能带，
            # CLI 会直接报 “requires --mode work”。附件例外，它跟模式无关。
            return flags
        project = str(config.get("project") or "").strip()
        if project:
            flags += ["--project", project]
        if config.get("enterprise"):
            flags.append("--enterprise-knowledge")
        for connector in config.get("mcp") or []:
            connector = str(connector or "").strip()
            if connector:
                flags += ["--mcp", connector]
        if config.get("skills") is False:
            flags.append("--no-skills")
        if config.get("expect_json"):
            flags.append("--expect-json")
            schema = str(config.get("reply_schema") or "").strip()
            if schema:
                flags += ["--reply-schema", schema]
        return flags

    def build_create(self, message: str) -> List[str]:
        argv = self._bin_argv("headless", "sessions", "create")
        argv += ["--mode", str(self.config.get("mode") or "work")]
        argv += self._local_flags()
        argv += self._request_flags()
        argv += self._model_flags()
        argv += self._profile_flags()
        argv += self._wait_flags()
        if message.startswith("-"):
            argv.append("--")  # 防止以短横线开头的消息被当成选项
        argv.append(message)
        return argv

    def build_send(self, conversation_id: str, message: str) -> List[str]:
        argv = self._bin_argv("headless", "sessions", "send", conversation_id)
        argv += self._local_flags()
        argv += self._request_flags()
        argv += self._model_flags()
        argv += self._profile_flags()
        argv += self._wait_flags()
        if message.startswith("-"):
            argv.append("--")
        argv.append(message)
        return argv

    def abandon(self) -> bool:
        """0.1.26：强制放弃当前轮。

        网页已经发了新消息，说明这一轮在页面上早结束了（最常见的是卡在审批没人点、
        或者进程僵住）。以前这种情况会把会话永久锁在「上一轮还没结束」，只能重启服务。
        """
        turn = self.turn
        if turn is None or turn.finished:
            return False
        term = getattr(turn, "term", None)
        if term is not None:
            try:
                term.terminate()
            except Exception:
                pass
            deadline = time.time() + 1.0
            while time.time() < deadline:
                if not self.alive():
                    break
                time.sleep(0.05)
            if self.alive():
                try:
                    term.kill()
                except Exception:
                    pass
            try:
                term.close()
            except Exception:
                pass
        turn.stopped = True
        turn.finished = True
        turn.phase = "已结束（强制）"
        self.on_event("turn_end", turn)
        return True

    # -- 启动与收尾

    def start(self, argv: List[str], label: str) -> Optional[Turn]:
        with self.lock:
            if self.turn and not self.turn.finished:
                return None
            self.turn = Turn(argv=argv, label=label)
        turn = self.turn
        try:
            term = term_io.spawn(argv, env=term_io.child_env())
            turn.term = term
            turn.proc = getattr(term, "proc", None)
            turn.merged_stream = bool(term.merged)
            turn.started_at = time.time()
        except FileNotFoundError:
            turn.error = f"找不到命令：{argv[0]}"
            turn.finished = True
            turn.phase = "失败"
            self.on_event("turn_end", turn)
            return turn
        except Exception as exc:
            turn.error = f"启动失败：{exc}"
            turn.finished = True
            turn.phase = "失败"
            self.on_event("turn_end", turn)
            return turn

        threading.Thread(target=self._pump, args=(turn,), daemon=True).start()
        self.on_event("turn_start", turn)
        return turn

    def _emit_log(self, turn: Turn, text: str) -> None:
        """把 CLI 的原始输出按行转给界面。

        JSON 回执和分隔线不转，避免刷屏；截断到 400 字，防止单行日志把界面撑爆。
        """
        turn.log_buf += text
        while "\n" in turn.log_buf:
            line, turn.log_buf = turn.log_buf.split("\n", 1)
            line = strip_ansi(line).strip("\r").rstrip()
            if not line or not line.strip():
                continue
            body = line.lstrip()
            if body.startswith("{") and (
                    '"platform"' in body or '"runId"' in body or '"conversationId"' in body):
                continue
            if not line.strip(" -=*#"):
                continue
            self.on_event("log", {"text": line[-400:]})
        if len(turn.log_buf) > 4000:
            turn.log_buf = turn.log_buf[-2000:]

    def _pump(self, turn: Turn) -> None:
        """读循环：每条流一个阻塞读线程，主循环只消费队列。

        Windows 的 ConPTY 句柄塞不进 select，所以两个平台统一走「线程 + 队列」，
        好处是 POSIX 上的 select 依赖被彻底删掉，逻辑只剩一份。
        """
        term = turn.term
        if term is None:
            self._finalize(turn)
            return
        events: "queue.Queue" = queue.Queue()
        stop_flag = threading.Event()
        err_text = ""

        def ingest(kind: str, chunk: bytes) -> None:
            nonlocal err_text
            text = chunk.decode("utf-8", "replace")
            if kind in ("err", "merged"):
                err_text += text
                turn.raw_err = (turn.raw_err + strip_ansi(text))[-4000:]
                clean = strip_ansi(err_text)
                # 终端的硬折行会在句子中间插换行（ConPTY 尤其明显，可能把
                # "[y/N]" 拆成 "[" + 换行 + "y/N]"），匹配前先把折行还原。
                flow = _unwrap(clean)
                # 0.1.82：以前只在「缓冲区末尾」匹配 [y/N]，一批审批连着刷出来时
                # 只有最后一条能被看到，前面几条没人答 → CLI 直接判 PERMISSION_DENIED
                # → workspace_ready=false → 整轮起不来 → 干等到 --timeout。
                # 现在按出现次数记账，条数一变就说明又来了新提示。
                total = flow.count("[y/N]")
                if total > turn.prompts_total:
                    turn.prompts_total = total
                    if turn.approval is None:
                        turn.approval = self._parse_approval(flow)
                        turn.phase = "待审批"
                        self.on_event("approval", turn)
            if kind == "out":
                turn.stdout_buf += text
            elif kind == "merged":
                turn.merged_buf += text
            self._emit_log(turn, text)

        def reader(channel) -> None:
            while not stop_flag.is_set():
                data = channel.read()
                events.put((channel.kind, data))
                if not data:
                    return

        for channel in term.channels:
            threading.Thread(target=reader, args=(channel,), daemon=True).start()

        # 0.1.20：阶段一变就推一次 turn_update。
        # 之前只有 stop() 会发这个事件，阶段文字进轮次后就冻在「待审批」不动了。
        phase_seen = [turn.phase]

        def sync_phase() -> None:
            if turn.phase != phase_seen[0]:
                phase_seen[0] = turn.phase
                self.on_event("turn_update", turn)

        open_kinds = {channel.kind for channel in term.channels}
        while True:
            try:
                kind, chunk = events.get(timeout=0.2)
            except queue.Empty:
                if term.poll() is not None:
                    break
                continue
            if not chunk:
                open_kinds.discard(kind)
                if not open_kinds and (term.poll() is not None or turn.finished):
                    break
                continue
            ingest(kind, chunk)
            sync_phase()

        # 收尾：把进程退出瞬间还压在队列里的尾巴读掉，避免丢 JSON 回执
        deadline = time.time() + 0.5
        while time.time() < deadline:
            try:
                kind, chunk = events.get(timeout=0.05)
            except queue.Empty:
                if term.poll() is not None:
                    break
                continue
            if chunk:
                ingest(kind, chunk)
                sync_phase()

        stop_flag.set()
        turn.exit_code = term.poll()
        if not turn.finished:
            self._finalize(turn)

    def _finalize(self, turn: Turn) -> None:
        turn.finished = True
        if turn.term is not None:
            try:
                turn.term.close()
            except Exception:
                pass
        payload = self._extract_json(turn.stdout_buf)
        if payload is None and turn.merged_stream:
            # ConPTY 只有一个合并流，回执和提示混在一起，只能从尾巴里抠 JSON
            payload = self._extract_json(turn.merged_buf)
        if payload is not None:
            turn.result = payload
            turn.conversation_id = str(payload.get("conversationId") or turn.conversation_id or "")
            turn.run_id = str(payload.get("runId") or turn.run_id or "")
        text = self._reply_text(payload)
        if text:
            turn.phase = "完成"
        elif payload is not None:
            status = str(payload.get("status") or "")
            turn.phase = {"failed": "失败", "cancelled": "已中止"}.get(status, "未拿到回复")
        elif turn.error:
            turn.phase = "失败"
        else:
            turn.phase = "结束"
        if payload and payload.get("error") and not turn.error:
            turn.error = str(payload["error"])
            # 0.1.97：task_unavailable 真正的原因在 message 里（"Could not confirm task
            # state; … aborted due to timeout"），只取 error 会丢掉「哪一步超时」。
            detail = str(payload.get("message") or "").strip()
            if detail and detail not in turn.error:
                turn.error = (turn.error + " · " + detail)[:300]
            # 0.1.47：CLI 的 error 字段常常只有一句 "unknown model"，
            # 真正有用的（可用模型清单、登录失效细节）在 stderr 那一行，一起带上。
            tail = meaningful_tail(turn.raw_err)
            extra = tail[-1] if tail else ""
            if extra and extra != turn.error and extra.lower().startswith("doubao"):
                turn.error = (turn.error + " · " + extra)[:300]
        turn.tail = meaningful_tail(turn.raw_err)
        # 0.1.72：只要读到了 JSON 回执，退出码非 0 就不该再编一条「退出码 1（没有输出）」。
        # 真机那次是 `sessions wait` 正常返回 {"status":"cancelled"}，退出码 1，
        # 结果用户只看到「退出码 1（没有输出）」，真正的原因（整轮被取消）被盖掉了。
        if payload is None and turn.exit_code not in (0, None) and not turn.error:
            line = turn.tail[-1] if turn.tail else ""
            turn.error = ("退出码 %s · %s" % (turn.exit_code, line))[:300] if line \
                else "命令退出码 %s（没有输出）" % turn.exit_code
        self.on_event("turn_end", turn)

    @staticmethod
    def _extract_json(text: str) -> Optional[dict]:
        if not text.strip():
            return None
        text = strip_ansi(text).strip()
        # 同上：折行会把 JSON 字符串里插进真实换行，JSON 就不合法了
        text = _unwrap(text).strip()
        try:
            value = json.loads(text)
            if isinstance(value, dict):
                return value
        except Exception:
            pass
        candidates: List[dict] = []
        for start, char in enumerate(text):
            if char != "{":
                continue
            depth = 0
            in_str = False
            escaped = False
            for pos in range(start, len(text)):
                ch = text[pos]
                if in_str:
                    if escaped:
                        escaped = False
                    elif ch == "\\":
                        escaped = True
                    elif ch == '"':
                        in_str = False
                    continue
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        try:
                            obj = json.loads(text[start : pos + 1])
                        except Exception:
                            break
                        if isinstance(obj, dict):
                            candidates.append(obj)
                        break
        for obj in candidates:
            if any(key in obj for key in ("conversationId", "runId", "platform", "status")):
                return obj
        return candidates[0] if candidates else None

    @staticmethod
    def _reply_text(payload: Optional[dict]) -> str:
        if not payload:
            return ""
        reply = payload.get("reply")
        if isinstance(reply, dict):
            text = reply.get("text") or ""
            if text:
                return text
        if isinstance(reply, str):
            return reply
        for key in ("answer", "text", "message"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value
        return ""

    def _parse_approval(self, clean: str) -> dict:
        tail = clean[-2000:]
        match = None
        for match in APPROVE_RE.finditer(tail):
            pass
        info = {
            "tool": "",
            "operation": "",
            "risk": "",
            "permission": "",
            "full_access": False,
        }
        if match:
            info["permission"] = match.group(1)
            info["risk"] = match.group(2)
            head = match.group(4).strip().split(";")[0].strip()
            if ":" in head:
                info["tool"], info["operation"] = [part.strip() for part in head.split(":", 1)]
            else:
                info["tool"] = head
                info["operation"] = head
        else:
            if "Enable FullAccess" in tail or "FullAccess for this turn" in tail:
                info["full_access"] = True
                info["tool"] = "FullAccess"
                info["operation"] = "本轮请求完全访问权限"
            elif "Approve " in tail:
                fragment = tail[tail.rfind("Approve ") + len("Approve ") :]
                info["operation"] = fragment.split(";")[0].strip()
                info["tool"] = info["operation"].split(":")[0].strip()
        # 0.1.53：把「到底要批准什么」原样带给前端弹窗，别只给一个工具名。
        # detail 取审批那一行原文，前端弹窗直接展示可读的命令/操作。
        line = ""
        if match:
            line = match.group(0)
        elif tail.strip():
            line = tail.strip().splitlines()[-1]
        info["detail"] = " ".join(str(line).split())[:600]
        # 0.1.72：CLI 自己的记账写入（trajectory/memory/attachments）和用户文件操作
        # 长得一样，但拦下来问人没有意义，还白耗 CLI 的超时。标出来，前端给一句说明。
        info["internal"] = is_internal_apply(info.get("tool") or "", info.get("operation") or "")
        info["id"] = "%s|%s|%d" % (info.get("tool") or "", info.get("operation") or "",
                                    int(time.time() * 1000))
        return info

    def approve(self, allowed: bool) -> bool:
        turn = self.turn
        if not turn or turn.finished or turn.approval is None or turn.term is None:
            return False
        # Windows 的 ConPTY 用 CRLF 交回车；POSIX 上多一个 \r 可能被当成两次回车
        enter = b"\r\n" if term_io.IS_WIN else b"\n"
        # 0.1.82：终端里已经刷出来的提示有几条没答，就答几条（最多一圈）。
        # 只答 1 条时，剩下的提示会一直挂到 CLI 自己的审批超时被拒。
        outstanding = max(0, getattr(turn, "prompts_total", 0)
                          - getattr(turn, "prompts_answered", 0))
        count = min(max(1, outstanding), MAX_APPROVAL_BURST)
        if not turn.term.write(((b"y" if allowed else b"n") + enter) * count):
            return False
        turn.prompts_answered = getattr(turn, "prompts_answered", 0) + count
        turn.approval = None
        turn.phase = "执行中"
        return True

    def stop(self) -> bool:
        turn = self.turn
        if not turn or turn.finished or turn.term is None:
            return False
        if turn.term.poll() is not None:
            return False
        try:
            turn.term.terminate()
        except Exception:
            return False
        self._act("stop")
        turn.stopped = True
        turn.phase = "已中止"
        self.on_event("turn_update", turn)
        return True


# ---------------------------------------------------------------- 会话状态


def now_ms() -> int:
    return int(time.time() * 1000)


TRACE_INTERVAL = 1.2
ROLE_MAP = {"user": "user", "assistant": "assistant", "bot": "assistant", "system": "system"}


def _as_text(value) -> str:
    """receipt 里的 thinking / answer 可能是字符串，也可能是块数组。"""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                parts.append(str(item.get("text") or item.get("content") or ""))
        return "".join(parts)
    if isinstance(value, dict):
        return str(value.get("text") or value.get("content") or "")
    return ""


def cli_turns_dir() -> str:
    """CLI 的 receipt 目录：默认 ~/.config/doubao-cli/turns，可用环境变量覆盖。"""
    root = os.environ.get("DOUBAO_CLI_CONFIG_DIR") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "doubao-cli"
    )
    return os.path.join(root, "turns")


def latest_receipt(conversation_id: str) -> Optional[dict]:
    """同一会话同一时间只有一个 run，取 mtime 最新的那份 receipt。"""
    if not conversation_id:
        return None
    paths = glob.glob(os.path.join(cli_turns_dir(), "*", "%s-*.json" % conversation_id))
    if not paths:
        return None
    try:
        path = max(paths, key=lambda item: os.path.getmtime(item))
    except OSError:
        return None
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    data["_path"] = path
    return data


def parse_receipt(data: dict) -> dict:
    steps = []
    for item in data.get("handoffs") or []:
        if not isinstance(item, dict):
            continue
        steps.append(
            {
                "id": str(item.get("taskId") or ""),
                "scene": item.get("appendScene"),
                "completed": bool(item.get("completed")),
            }
        )
    return {
        "conversationId": str(data.get("conversationId") or ""),
        "runId": str(data.get("runId") or ""),
        "thinking": _as_text(data.get("thinking")),
        "answer": _as_text(data.get("answer")),
        "steps": steps[-12:],
        "completed": bool(data.get("completed")),
        "at": now_ms(),
    }


def models_from_error(text: str) -> List[str]:
    """0.1.49：从 CLI 自己的报错里挖出可用模型清单。

    `unknown model "x". Available models: 自动, 豆包 2.1 Lite, …` 这行是 CLI
    打印的权威名单，比再起一个进程去问 models 更可靠（models 要联网、会超时）。
    """
    body = str(text or "")
    mark = "available models"
    idx = body.lower().find(mark)
    if idx < 0:
        return []
    tail = body[idx + len(mark):].lstrip(" :：")
    tail = tail.split("\n")[0]
    names: List[str] = []
    for raw in re.split(r"[,，、;；]", tail):
        name = raw.strip().strip("`'\"")
        if not name or len(name) > 40:
            continue
        if name.lower().startswith("(or") or "model" in name.lower() and len(name) > 20:
            continue
        if name not in names:
            names.append(name)
    return names[:40]


def harvest_models_from_sessions(limit: int = 40) -> List[str]:
    """从本地会话文件里翻上一次 unknown model 的报错，捞出可用模型。"""
    # 只认当前 config 目录下的会话文件：别去翻别处的旧目录，
    # 否则测试/多实例会把别人的历史当成自己的模型来源。
    folder = os.path.join(CONFIG_DIR, "sessions")
    if not os.path.isdir(folder):
        return []
    files = sorted(
        (os.path.join(folder, name) for name in os.listdir(folder) if name.endswith(".json")),
        key=lambda path: os.path.getmtime(path) if os.path.exists(path) else 0,
        reverse=True,
    )
    for path in files[:20]:
        try:
            with io.open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        except Exception:
            continue
        texts: List[str] = []
        if isinstance(data, dict):
            for row in data.get("messages") or []:
                if isinstance(row, dict) and row.get("role") == "error":
                    texts.append(str(row.get("content") or row.get("text") or ""))
            texts.append(str(data.get("lastError") or ""))
        for text in texts:
            names = models_from_error(text)
            if names:
                return names
    return []


def read_conversation(config: dict, conversation_id: str, limit: int = 60) -> Optional[list]:
    """用 CLI 的 sessions read 回读服务端历史，GUI 不再只有本地那点记录。"""
    if not conversation_id:
        return None
    argv = [str(config["bin"])] + [str(item) for item in (config.get("binArgs") or [])]
    argv += ["headless", "sessions", "read", conversation_id, "--limit", str(int(limit)), "--json"]
    if config.get("profile"):
        argv += ["--profile", str(config["profile"])]
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=40)
    except Exception:
        return None
    if result.returncode != 0:
        return None
    try:
        data = json.loads((result.stdout or "").strip() or "{}")
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    rows = data.get("messages")
    if not isinstance(rows, list):
        inner = data.get("result")
        rows = inner.get("messages") if isinstance(inner, dict) else None
    if not isinstance(rows, list):
        return None
    messages = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        text = str(row.get("text") or row.get("content") or "").strip()
        if not text:
            continue
        role = ROLE_MAP.get(str(row.get("role") or "").lower(), "assistant")
        messages.append(
            {
                "id": str(row.get("messageId") or row.get("id") or uuid.uuid4().hex[:12]),
                "role": role,
                "text": text,
                "ts": 0,
            }
        )
    return messages


# 0.1.48：CLI 认可的模型名清单，由 server 的 /api/web/models 成功后回填。
# 非空时 _model_flags 只认清单里的名字，避免把网页内部 slug 当模型名传下去。
KNOWN_MODELS: List[str] = []

AUTO_RESUME_LIMIT = 3
# 0.1.26：running 超过这么久没有新输出，就允许网页的新消息强制接管
SUPERSEDE_IDLE = 90.0
AUTO_RESUME_DELAY = 2.0


ECHO_LINES = {"y", "n", "yes", "no", "是", "否"}


def is_internal_apply(tool: str, operation: str) -> bool:
    """是不是 CLI 给自己写的记账文件（不是用户要动的文件）。"""
    if str(tool or "").strip() != "local.workspace.apply":
        return False
    match = re.search(r"\(([^)]*)\)", str(operation or ""))
    name = (match.group(1).strip() if match else str(operation or "").strip())
    if not name:
        return False
    # 0.1.82：CLI 有时给的是带路径的目标（.sessions/<cid>/agents/<aid>/MEMORY.md），
    # 旧逻辑拿整串去比对，永远命中不了集合，于是脚手架写入被当成「用户文件」问人，
    # 人还没点完 CLI 就判 PERMISSION_DENIED。
    base = name.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    if base in INTERNAL_APPLY_NAMES or name in INTERNAL_APPLY_NAMES:
        return True
    posix = name.replace("\\", "/")
    # 落在脚手架目录里的一律算（scratch/tool-results/x.json 之类）
    head = posix.lstrip("./").split("/", 1)[0]
    if head in INTERNAL_APPLY_NAMES:
        return True
    # 落在 CLI 自己的 .sessions 目录下的一律算
    return ".sessions/" in posix


def extract_run_blocks(text: str) -> List[str]:
    """0.1.83：取出回答里的 ```run / ```bash / ```sh 代码块（按出现顺序）。"""
    return [block.strip("\n") for block in RUN_BLOCK_RE.findall(text or "") if block.strip()]


def extract_read_paths(text: str, workspace: str = "",
                       limit: int = MAX_READ_FILES,
                       require_exists: bool = True) -> List[str]:
    """0.1.85：取出回答里的 ```read 代码块，解析成绝对路径。

    宽松解析：一行一个路径，允许带引号/反引号；相对路径按 workspace 解析。
    不存在、是目录、超过 100 MiB 的一律丢掉（宁可少传，也不要让整轮因为一个
    写错的路径直接失败）。去重后最多 limit 个。

    0.1.89：require_exists=False 时只收候选、不查存在。真机验出过：同一轮
    里 `run` 刚生成的产物，解析阶段还不存在，会被这里提前滤掉，附件整段跳过
    ——「写 → 取 → 执行 → 读」的顺序就名存实亡了。候选交给 _relay_worker
    在执行之后再确认。
    """
    out: List[str] = []
    seen = set()
    base = workspace or os.getcwd()
    for block in READ_BLOCK_RE.findall(text or ""):
        for line in block.splitlines():
            raw = line.strip().strip("`\"'")
            if not raw or raw.startswith("#"):
                continue
            token = raw.split()[0].strip("`\"'")
            if not token:
                continue
            path = token if os.path.isabs(token) else os.path.join(base, token)
            path = os.path.normpath(os.path.expanduser(path))
            if path in seen:
                continue
            if require_exists:
                if not os.path.isfile(path):
                    continue
                try:
                    if os.path.getsize(path) > MAX_READ_BYTES:
                        continue
                except OSError:
                    continue
            seen.add(path)
            out.append(path)
            if len(out) >= limit:
                return out
    return out


def filter_readable(paths: List[str], limit: int = MAX_READ_FILES,
                    max_bytes: int = MAX_READ_BYTES) -> List[str]:
    """0.1.89：执行完之后再确认附件候选还在不在、能不能传。

    存在的留下，不存在的（没生成 / 写错路径 / 是目录）丢掉，超过 100 MiB 的丢掉。
    返回顺序与入参一致，最多 limit 个。
    """
    out: List[str] = []
    for path in paths or []:
        try:
            if not os.path.isfile(path):
                continue
            if os.path.getsize(path) > max_bytes:
                continue
        except OSError:
            continue
        out.append(path)
        if len(out) >= limit:
            break
    return out


def human_bytes(size: int) -> str:
    """0.1.85：回灌提示里的体积，人看得懂就行。"""
    value = float(size or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return ("%d %s" % (value, unit)) if unit in ("B", "KB") else ("%.1f %s" % (value, unit))
        value /= 1024.0
    return "%.1f GB" % value


def extract_write_blocks(text: str, workspace: str = "",
                         limit: int = MAX_WRITE_FILES) -> List[tuple]:
    """0.1.86：取出 ```write 代码块，解析成 (绝对路径, 正文) 列表。

    第一行是目标路径（相对 workspace 解析），其余行是文件内容，原样保留。
    跳过空路径、空正文；同一路径只写一次（保守：重复路径直接丢弃，避免两个块
    互相覆盖产生歧义）。正文里的 ``` 会终止块，写内容时别在里面放代码围栏。
    """
    out: List[tuple] = []
    seen = set()
    base = workspace or os.getcwd()
    for block in WRITE_BLOCK_RE.findall(text or ""):
        lines = block.splitlines()
        header_idx = None
        for index, line in enumerate(lines):
            if line.strip():
                header_idx = index
                break
        if header_idx is None:
            continue
        raw = lines[header_idx].strip().strip("`\"'")
        if not raw:
            continue
        path = raw if os.path.isabs(raw) else os.path.join(base, raw)
        path = os.path.normpath(os.path.expanduser(path))
        if path in seen:
            continue
        content = "\n".join(lines[header_idx + 1:])
        if not content.strip():
            continue
        seen.add(path)
        out.append((path, content))
        if len(out) >= limit:
            break
    return out


def write_files(workspace: str, writes: List[tuple],
                limit: int = MAX_WRITE_BYTES, trailing_newline: bool = True) -> str:
    """0.1.86：原子写入 ```write 块，返回可回灌的摘要（含 sha1，能校验）。

    0.1.88：默认给正文补一个收尾换行。以前正文最后一行没有 "\\n"，落盘后
    `lines=31` 跟 `wc -l=30` 对不上，git 也会提示 `No newline at end of file`。
    补的是规范收尾，不改内容语义；`lines` 改成真正的换行个数，跟 `wc -l` 一致。
    要逐字节还原不加换行的场景，把 trailing_newline 关掉。
    """
    parts: List[str] = []
    for index, (path, content) in enumerate(writes, 1):
        body = content
        added = False
        if trailing_newline and not body.endswith("\n"):
            body += "\n"
            added = True
        raw = body.encode("utf-8")
        if len(raw) > limit:
            parts.append("[%d] 超限（%d 字节 > %d）：%s" % (index, len(raw), limit, path))
            continue
        tmp = path + RELAY_TMP_SUFFIX
        try:
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(tmp, "wb") as handle:
                handle.write(raw)
            os.replace(tmp, path)
            digest = hashlib.sha1(raw).hexdigest()
            parts.append("[%d] 写入 %s\nsha1=%s\nlines=%d\nbytes=%d%s" % (
                index, path, digest, raw.count(b"\n"), len(raw),
                "\nnewline=已补齐（原文结尾没有换行）" if added else ""))
        except Exception as exc:
            try:
                if os.path.exists(tmp):
                    os.unlink(tmp)
            except OSError:
                pass
            parts.append("[%d] 写入失败 %s：%s" % (index, path, str(exc)[:200]))
    return "\n\n".join(parts)


def extract_fetch_items(text: str, workspace: str = "",
                        limit: int = MAX_FETCH_FILES) -> List[tuple]:
    """0.1.88：取出 ```fetch 代码块，解析成 (url, 目标绝对路径, 期望 sha1) 列表。

    一行一个：URL [目标路径] [sha1=...]。目标路径可省，省了就从 URL 的文件名取；
    相对路径按 workspace 解析；带空格就用引号包住（按 shell 词法切）。
    只认 http/https，别的协议一概不收；同一个 URL 只取一次。
    """
    out: List[tuple] = []
    seen = set()
    base = workspace or os.getcwd()
    for block in FETCH_BLOCK_RE.findall(text or ""):
        for line in block.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                tokens = shlex.split(line, comments=False)
            except ValueError:
                tokens = line.split()
            if not tokens:
                continue
            url = tokens[0].strip("`\"'")
            if not url.lower().startswith(("http://", "https://")):
                continue
            expect = ""
            rest: List[str] = []
            for token in tokens[1:]:
                token = token.strip("`\"'")
                if token.lower().startswith("sha1="):
                    expect = token[5:].strip().lower()
                elif re.fullmatch(r"[0-9a-fA-F]{40}", token):
                    expect = token.lower()
                elif token:
                    rest.append(token)
            raw_path = " ".join(rest).strip()
            if not raw_path:
                name = os.path.basename(url.split("?")[0].split("#")[0]) or "download.bin"
                raw_path = name
            path = raw_path if os.path.isabs(raw_path) else os.path.join(base, raw_path)
            path = os.path.normpath(os.path.expanduser(path))
            if url in seen:
                continue
            seen.add(url)
            out.append((url, path, expect))
            if len(out) >= limit:
                return out
    return out


def fetch_files(workspace: str, items: List[tuple], limit: int = MAX_FETCH_BYTES,
                timeout: int = FETCH_TIMEOUT) -> str:
    """0.1.88：按短链取文件，边下边算 sha1，先落临时文件再原子替换。

    任何一步失败（网络、超限、sha1 不符）都不动目标文件，临时文件当场删掉——
    「下载失败但目标被写成半截」比没下更糟。
    """
    parts: List[str] = []
    for index, (url, path, expect) in enumerate(items, 1):
        tmp = path + RELAY_TMP_SUFFIX
        digest = hashlib.sha1()
        total = 0
        status = 0
        try:
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            request = urllib.request.Request(url, headers={
                "User-Agent": "doubao-cli-gui/%s" % VERSION,
            })
            with urllib.request.urlopen(request, timeout=timeout) as response, \
                    open(tmp, "wb") as handle:
                status = getattr(response, "status", 0) or 0
                while True:
                    chunk = response.read(FETCH_CHUNK)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > limit:
                        raise ValueError("超过 %d 字节上限" % limit)
                    digest.update(chunk)
                    handle.write(chunk)
            got = digest.hexdigest()
            if expect and got != expect:
                raise ValueError("sha1 不匹配（期望 %s）" % expect)
            os.replace(tmp, path)
            parts.append("[%d] 取回 %s\nfrom=%s\nhttp=%s\nsha1=%s\nbytes=%d" % (
                index, path, url, status or "-", got, total))
        except Exception as exc:
            try:
                if os.path.exists(tmp):
                    os.unlink(tmp)
            except OSError:
                pass
            parts.append("[%d] 取回失败 %s\nfrom=%s\n原因：%s" % (
                index, path, url, str(exc)[:200]))
    return "\n\n".join(parts)


def extract_apply_blocks(text: str, limit: int = MAX_APPLY_BLOCKS) -> List[str]:
    """0.1.90：取出 ```apply / ```patch / ```diff 代码块，按出现顺序。

    每个块是一份统一 diff（含 `--- a/x` / `+++ b/x` 头）。空块丢掉；
    含 NUL 字节的直接丢（那是二进制，git apply 也拒）。
    """
    out: List[str] = []
    for block in APPLY_BLOCK_RE.findall(text or ""):
        body = block.strip("\n")
        if not body.strip() or "\x00" in body:
            continue
        out.append(body + "\n")
        if len(out) >= limit:
            break
    return out


def _diff_name(line: str) -> str:
    """从 `--- a/x.txt` / `+++ b/x.txt` 里取路径；`/dev/null` 返回空串。"""
    raw = line.strip().split("\t")[0].strip()
    if len(raw) > 1 and raw.startswith('"') and raw.endswith('"'):
        raw = raw[1:-1]
    if not raw or raw == "/dev/null":
        return ""
    while raw.startswith("./"):
        raw = raw[2:]
    if raw.startswith(("a/", "b/")):
        raw = raw[2:]
    return raw


def patch_targets(patch: str) -> List[str]:
    """0.1.91：这份 diff 会碰到哪些文件。

    改/新增看 `+++ b/path`；删除时 `+++` 是 /dev/null，改看 `--- a/path`。
    只用于选基址和回灌汇报——真正落到哪里由 git apply 决定，这里不做安全拦截。
    """
    out: List[str] = []
    minus = ""
    for line in (patch or "").splitlines():
        if line.startswith("--- "):
            minus = _diff_name(line[4:])
        elif line.startswith("+++ "):
            name = _diff_name(line[4:]) or minus
            if name and name not in out:
                out.append(name)
            minus = ""
    return out


def git_bin() -> str:
    """0.1.91：git 在不在。

    `git apply` 不要求当前目录是仓库——cwd 就是根。所以「是不是 git 仓库」
    从来不该决定走哪条路，只有「有没有 git 这个程序」才该决定。
    """
    return shutil.which("git") or ""


def file_fingerprint(path: str) -> Optional[Dict[str, int]]:
    """0.1.91：文件的 sha1 / 字节 / 行数，不存在返回 None。分块读，不吃内存。"""
    if not os.path.isfile(path):
        return None
    digest = hashlib.sha1()
    size = 0
    newlines = 0
    tail = b""
    try:
        with open(path, "rb") as handle:
            while True:
                chunk = handle.read(256 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
                size += len(chunk)
                newlines += chunk.count(b"\n")
                tail = chunk[-1:]
    except OSError:
        return None
    lines = newlines + (1 if size and tail != b"\n" else 0)
    return {"sha1": digest.hexdigest(), "bytes": size, "lines": lines}


def apply_bases(workspace: str) -> List[str]:
    """0.1.91：补丁可以打在哪几个根上，按优先级排。

    工作区是默认；代码目录排第二，这样 `--- a/core.py` 能直接改项目本身；
    家目录垫底。只留真实存在的目录，去重。
    """
    out: List[str] = []
    for cand in (workspace, os.path.dirname(os.path.abspath(__file__)),
                 os.path.expanduser("~")):
        if not cand:
            continue
        cand = os.path.abspath(cand)
        if os.path.isdir(cand) and cand not in out:
            out.append(cand)
    return out or [os.getcwd()]


def pick_apply_root(targets: List[str], bases: List[str]) -> str:
    """0.1.91：挑一个根，让 diff 里的相对路径落到对的地方。

    每个 target：文件已存在记 2 分，父目录存在记 1 分。取最高分，同分取靠前的
    （工作区优先，不会因为家目录里有个同名文件就把补丁打到别处）。
    """
    if not bases:
        return os.getcwd()
    best = bases[0]
    best_score = -1
    for base in bases:
        score = 0
        for name in targets:
            full = os.path.join(base, name)
            if os.path.isfile(full):
                score += 2
            elif os.path.isdir(os.path.dirname(full) or base):
                score += 1
        if score > best_score:
            best, best_score = base, score
    return best


def _apply_cmd(argv: List[str], root: str) -> subprocess.CompletedProcess:
    return subprocess.run(argv, cwd=root, capture_output=True, text=True,
                          timeout=APPLY_TIMEOUT)


def apply_blocks(workspace: str, patches: List[str],
                 limit: int = MAX_APPLY_BYTES) -> str:
    """0.1.91：按统一 diff 改本机文件，先试后落，失败不动一个字节。

    只用 `git apply`：不要求是仓库，整份 diff 原子生效，且不做模糊匹配
    （`patch` 默认允许 2 级 fuzz，上下文对不上也能硬挪到别处「成功」）。
    机器上真没有 git 才退回 `patch -F0`——零模糊度，同样严格，只是多文件时
    不保证原子，那种情况下失败会实测出哪些文件已被改动。

    基址由 diff 自己决定：target 在哪个根下真实存在，就用哪个根。
    回灌只报实测：落盘后重新算 sha1，写「旧 → 新」，不复述补丁里的字。
    """
    parts: List[str] = []
    default_root = workspace or os.getcwd()
    bases = apply_bases(default_root)
    has_git = bool(git_bin())
    tool = "git apply" if has_git else "patch -F0"
    for index, patch in enumerate(patches, 1):
        raw = patch.encode("utf-8")
        if len(raw) > limit:
            parts.append("[%d] 超限（%d 字节 > %d），没有应用" % (index, len(raw), limit))
            continue
        targets = patch_targets(patch)
        root = pick_apply_root(targets, bases)
        before = {name: file_fingerprint(os.path.join(root, name)) for name in targets}
        tmp = os.path.join(default_root, ".relay-apply-%d%s" % (index, RELAY_TMP_SUFFIX))
        try:
            with open(tmp, "wb") as handle:
                handle.write(raw)
            if has_git:
                check = _apply_cmd(
                    ["git", "apply", "--check", "--whitespace=nowarn", tmp], root)
            else:
                check = _apply_cmd(
                    ["patch", "-p1", "--batch", "--forward", "-F0",
                     "--dry-run", "-i", tmp], root)
            if check.returncode != 0:
                detail = ((check.stderr or "") + (check.stdout or "")).strip()
                parts.append("[%d] 没有应用（预检失败，文件没动）\n基址 %s\n%s" % (
                    index, root, detail[:600] or "（无错误输出）"))
                continue
            if has_git:
                done = _apply_cmd(["git", "apply", "--whitespace=nowarn", tmp], root)
            else:
                done = _apply_cmd(
                    ["patch", "-p1", "--batch", "--forward", "-F0", "-i", tmp], root)
            if done.returncode != 0:
                detail = ((done.stderr or "") + (done.stdout or "")).strip()
                touched = [name for name in targets
                           if file_fingerprint(os.path.join(root, name)) != before.get(name)]
                if touched:
                    note = "已被改动（%s）：%s" % (
                        "patch 不保证原子" if not has_git else "意外", ", ".join(touched))
                else:
                    note = "复核过，一个文件都没动"
                parts.append("[%d] 应用失败\n基址 %s\n%s\n%s" % (
                    index, root, detail[:600] or "（无错误输出）", note))
                continue
            lines = []
            for name in targets:
                old = before.get(name)
                now = file_fingerprint(os.path.join(root, name))
                if now is None:
                    lines.append("  已删除 %s（原 %s）" % (
                        name, (old or {}).get("sha1", "?")[:12]))
                elif old is None:
                    lines.append("  新建 %s  %s  (%d B)" % (
                        name, now["sha1"][:12], now["bytes"]))
                elif old["sha1"] == now["sha1"]:
                    lines.append("  未变 %s  %s  ← 与补丁不符，请核对" % (name, now["sha1"][:12]))
                else:
                    lines.append("  %s  %s → %s  (%d B, %d 行)" % (
                        name, old["sha1"][:12], now["sha1"][:12],
                        now["bytes"], now["lines"]))
            parts.append("[%d] 已应用 %d 个文件（%s，基址 %s）\n%s\npatch_bytes=%d" % (
                index, len(targets), tool, root,
                "\n".join(lines) or "  （补丁里没有可核对的文件头）", len(raw)))
        except Exception as exc:
            parts.append("[%d] 应用异常：%s" % (index, str(exc)[:200]))
        finally:
            try:
                if os.path.exists(tmp):
                    os.unlink(tmp)
            except OSError:
                pass
    return "\n\n".join(parts)


def prune_stale_tmp(workspace: str, max_age: int = RELAY_TMP_MAX_AGE,
                    depth: int = 2) -> int:
    """0.1.88：清掉被中断的取/写留下的 *.relaytmp。

    只认自己的后缀，只清超过 max_age 的，最多向下走 depth 层——
    宁可留几个残渣，也不误删用户自己的 .tmp 或正在写的文件。返回清掉几个。
    """
    root = workspace or os.getcwd()
    now = time.time()
    removed = 0
    base_depth = root.rstrip(os.sep).count(os.sep)
    for current, dirs, files in os.walk(root):
        if current.rstrip(os.sep).count(os.sep) - base_depth >= depth:
            dirs[:] = []
        for name in files:
            if not name.endswith(RELAY_TMP_SUFFIX):
                continue
            path = os.path.join(current, name)
            try:
                if now - os.path.getmtime(path) < max_age:
                    continue
                os.unlink(path)
                removed += 1
            except OSError:
                continue
    return removed


def run_blocks(workspace: str, blocks: List[str], timeout: int = EXEC_RELAY_TIMEOUT,
               limit: int = EXEC_RELAY_OUTPUT) -> str:
    """0.1.83：在 workspace 里顺序执行模型给的命令，把结果拼成可回灌的文本。"""
    parts: List[str] = []
    for index, command in enumerate(blocks, 1):
        head = (command.strip().splitlines() or [""])[0][:80]
        try:
            proc = subprocess.run(command, shell=True, cwd=workspace or None,
                                  capture_output=True, text=True, timeout=timeout)
            body = ((proc.stdout or "") + (proc.stderr or "")).strip()
            parts.append("[%d] $ %s\nexit=%s\n%s" % (
                index, head, proc.returncode, body[:limit] or "(无输出)"))
        except subprocess.TimeoutExpired:
            parts.append("[%d] $ %s\n超时（%d 秒）" % (index, head, timeout))
        except Exception as exc:
            parts.append("[%d] $ %s\n无法执行：%s" % (index, head, str(exc)[:200]))
    return "\n\n".join(parts)


def meaningful_tail(raw: str, limit: int = 6) -> List[str]:
    """0.1.71：从终端尾巴里挑出真正的错误行。

    审批时桥接会往 PTY 里写 `y`，终端把它回显到同一条流里；进程非零退出后
    旧逻辑直接取最后一行，于是 lastError 变成 `{'text': 'y'}`——完全没法定位。
    这里先丢掉纯回显行，再优先挑带 doubao:/error/失败 的行。
    """
    lines = [line.strip() for line in strip_ansi(raw or "").splitlines() if line.strip()]
    cleaned = [line for line in lines if line.lower() not in ECHO_LINES]
    if not cleaned:
        return []
    head = [line for line in cleaned
            if line.lower().startswith("doubao") or "error" in line.lower()
            or "失败" in line or "unknown model" in line.lower()]
    picked = (head or cleaned)[-limit:]
    return [line[:300] for line in picked]


def pending_view(pending) -> Optional[dict]:
    """把 CLI 的 pending 数组收敛成前端能直接渲染的结构。"""
    if not isinstance(pending, list) or not pending:
        return None
    items: List[dict] = []
    for entry in pending[:4]:
        if not isinstance(entry, dict):
            continue
        kind = str(entry.get("kind") or "")
        if kind == "input":
            questions = []
            for question in entry.get("questions") or []:
                if not isinstance(question, dict):
                    continue
                text = question.get("title") or question.get("text") or question.get("question") or ""
                options = []
                for option in question.get("options") or []:
                    if isinstance(option, str):
                        options.append(option)
                    elif isinstance(option, dict):
                        value = option.get("title") or option.get("text") or option.get("label") or option.get("value")
                        if value:
                            options.append(str(value))
                questions.append({"text": str(text or ""), "options": options})
            items.append({"kind": "input", "questions": questions, "clarifyId": entry.get("clarifyId")})
        elif kind == "approval":
            options = []
            for option in entry.get("items") or []:
                if isinstance(option, str):
                    options.append(option)
                elif isinstance(option, dict):
                    value = option.get("title") or option.get("text") or option.get("label")
                    if value:
                        options.append(str(value))
            items.append({"kind": "approval", "scene": entry.get("scene"), "options": options})
    return {"items": items} if items else None


def idle_turn(payload: dict) -> bool:
    """服务端没确认到任何任务节点，也没有进度文本 → 多半是本地执行器断线。"""
    tasks = payload.get("tasks") or {}
    try:
        total = int(tasks.get("total") or 0)
    except (TypeError, ValueError):
        total = 0
    return total == 0 and not str(payload.get("progress") or "").strip()


class Session:
    """一个对话的状态机，对外只发事件。"""

    # 0.1.70：类级默认值——有些测试/兜底路径用 __new__ 造 Session，
    # 没走 __init__，实例属性不存在时也要能安全读到 False。
    turn_allow_all: bool = False

    def __init__(self, config: dict, emit: Callable[[dict], None]):
        self.config = config
        self.emit = emit
        self.runner = Runner(config, self._on_runner)
        self.messages: List[dict] = []
        self.status = "idle"
        self.phase = "空闲"
        self.conversation_id = str(config.get("last_conversation") or "")
        self.run_id = ""
        # 0.1.72：这一轮被 CLI 明确取消过的 runId。续等它会立刻拿回 cancelled，
        # 所以直接拦住，别让人对着一个死轮次反复点「续等」。
        self.cancelled_run = ""
        self.approval_count = 0
        self.started_at = 0.0
        self.approval: Optional[dict] = None
        self.auto_backup: Optional[list] = None
        self.pending: Optional[dict] = None
        # 0.1.70：只在本轮有效的「全部允许」，绝不落盘
        self.turn_allow_all = False
        self.stalled = False
        # 0.1.47：CLI 自己的失败（unknown model / 登录失效 / 参数错）要能被页面看见，
        # 不能只躺在 sessions/<cid>.json 的 role=error 里等人翻文件。
        self.last_error: Optional[dict] = None
        self.models_last: Optional[dict] = None
        # 0.1.44：这一轮是「接」过来的（云端在跑、本地没有执行器）。
        # 这种状态没有本地进程回调，必须自己盯云端，否则永远停在 running。
        self.cloud_only = False
        self._cloud_watch_at = 0.0
        self.auto_resume = 0
        self.last_activity = time.time()   # 0.1.26：判断上一轮是不是真的还在动
        self.trace: Optional[dict] = None
        self._trace_key = ""
        # 0.1.80：运行中实时问 sessions status 拿到的云端进度（progress/tasks/status），
        # 喂给浮条做「实时进度」，避免模型思考期 CLI 终端零输出、看起来像卡死。
        self.live: dict = {}
        self._live_at = 0.0
        self.logs: List[str] = []
        # 0.1.73：每行输出的时间戳 + 最后一次有输出的时刻。
        # 真机上「卡住还是还在想」全靠人猜，就是因为没有这两个数。
        self.log_ts: List[float] = []
        self.last_output_at = 0.0
        self.log_seq = 0
        # 0.1.74：谁在这一轮里干了什么（send / force / stop / resume / allow）。
        # 真机那次「点了审批还是被取消」，就是没有这层记录，只能靠猜。
        self.actions: List[dict] = []
        # 0.1.83：一条用户消息已经回灌过几轮（云端思考 · 本机执行）。
        self.relay_count = 0
        # 0.1.86：会话级回灌序号，只增不减，用来在结果头里识别旧结果重放。
        self.relay_seq = 0
        self._load_history()
        threading.Thread(target=self._ticker, daemon=True).start()
        threading.Thread(target=self._trace_ticker, daemon=True).start()

    # -- 持久化

    def _history_path(self) -> str:
        name = self.conversation_id or "draft"
        return os.path.join(SESSION_DIR, f"{name}.json")

    def _load_history(self) -> None:
        path = self._history_path()
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            self.messages = list(data.get("messages") or [])
            self.conversation_id = str(data.get("conversationId") or self.conversation_id or "")
        except Exception:
            self.messages = []

    def _save_history(self) -> None:
        try:
            os.makedirs(SESSION_DIR, exist_ok=True)
            path = self._history_path()
            temporary = path + ".tmp"
            with open(temporary, "w", encoding="utf-8") as handle:
                json.dump(
                    {"conversationId": self.conversation_id, "messages": self.messages[-200:]},
                    handle,
                    ensure_ascii=False,
                )
            os.replace(temporary, path)
        except Exception:
            pass

    # -- 快照

    def snapshot(self) -> dict:
        return {
            "status": self.status,
            "phase": self.phase,
            # 0.1.90：状态说 running、进程其实早没了，是「界面卡住必须刷新」的主因。
            # 前端拿这个字段自愈：连着两轮 not alive 就调 /api/web/recover 收尾。
            "runnerAlive": self.runner.alive() if self.status in ("running", "approval") else False,
            "conversationId": self.conversation_id,
            "runId": self.run_id,
            "startedAt": self.started_at,
            "elapsed": int(time.time() - self.started_at) if self.started_at else 0,
            "approval": self.approval,
            "approvalCount": self.approval_count,
            # 0.1.83：前端要知道这一轮跑在云端还是本机、以及回灌到第几轮。
            "runtime": ("cloud" if (self.config.get("exec_relay")
                                     or str(self.config.get("runtime") or "local") == "cloud")
                        else "local") if str(self.config.get("mode") or "work") != "chat" else "cloud",
            "execRelay": bool(self.config.get("exec_relay")),
            "relayCount": int(getattr(self, "relay_count", 0) or 0),
            # 0.1.74：最近 10 个动作，用来还原「这一轮到底被谁掐掉的」
            "actions": self.actions[-10:],
            "pending": self.pending,
            "stalled": self.stalled,
            "trace": self.trace,
            "live": self.live,
            "logs": self.logs[-200:],
            "logTs": [int(t) for t in self.log_ts[-200:]],
            "logSeq": self.log_seq,
            # 0.1.73：最后一次有输出的时间差。超过 60 秒还挂着 running/approval，
            # 页面就标「静默 N 秒」，人一眼能分清「还在想」和「已经死了」。
            "lastOutput": self.logs[-1] if self.logs else "",
            "idleFor": int(time.time() - (getattr(self, "last_output_at", 0) or self.started_at or time.time()))
            if self.status in ("running", "approval") else 0,
            "messages": self.messages,
            "version": VERSION,
            "config": {
                "bin": self.config.get("bin"),
                "binArgs": list(self.config.get("binArgs") or []),
                "workspace": self.config.get("workspace"),
                "model": self.config.get("model"),
                "reasoning": self.config.get("reasoning"),
                "permission": self.config.get("permission"),
                "permissionLabel": PERM_LABELS.get(self.config.get("permission"), ""),
                "mode": self.config.get("mode"),
                "profile": self.config.get("profile"),
                "timeout": int(self.config.get("timeout") or 600),
                # 0.1.93：回灌轮次上限，GUI 设置页与网页浮条都读这个值。
                "relayLimit": int(self.config.get("relay_limit") or EXEC_RELAY_LIMIT),
                # 0.1.72：真正传给 CLI 的值（审批模式下有保底），和配置值分开显示，
                # 免得 diag 上写 150、实际跑 900，排查时对不上。
                "timeoutEffective": (self.runner.cli_timeout() if hasattr(self.runner, "cli_timeout")
                                  else int(self.config.get("timeout") or 600)),
                "autoApproveInternal": bool(self.config.get("auto_approve_internal")),
                "skills": self.config.get("skills", True),
                "enterprise": bool(self.config.get("enterprise")),
                "project": self.config.get("project") or "",
                "mcp": list(self.config.get("mcp") or []),
                "expectJson": bool(self.config.get("expect_json")),
                "replySchema": self.config.get("reply_schema") or "",
                "attach": list(self.config.get("attach") or []),
                "showTrace": self.config.get("show_trace", True),
                "bridgeToken": self.config.get("bridge_token") or "",
            },
            "permissions": PERM_LABELS,
        }

    def _cloud_latest_run(self) -> dict:
        """问云端这个会话最近一条 run 是谁。

        用户可能发完几秒就点停止，这时本地还没解析出 runId；去云端反查一次，
        浮动条上的「续等」才不会因为缺 runId 而消失。
        """
        if not self.conversation_id:
            return {}
        argv = self.runner._bin_argv("headless", "sessions", "status", self.conversation_id)
        if self.config.get("profile"):
            argv += ["--profile", str(self.config["profile"])]
        argv += ["--json"]
        try:
            result = subprocess.run(argv, capture_output=True, text=True, timeout=8)
        except Exception:
            return {}
        if result.returncode != 0:
            return {}
        try:
            return json.loads(result.stdout) or {}
        except Exception:
            return {}

    def _cloud_status(self, run_id: str = "") -> dict:
        """问云端这一轮现在什么状态（running / completed / failed / stopped）。"""
        if not self.conversation_id:
            return {}
        argv = self.runner._bin_argv("headless", "sessions", "status", self.conversation_id)
        if run_id:
            argv += ["--run", str(run_id)]
        if self.config.get("profile"):
            argv += ["--profile", str(self.config["profile"])]
        argv += ["--json"]
        try:
            result = subprocess.run(argv, capture_output=True, text=True, timeout=8)
        except Exception:
            return {}
        if result.returncode != 0:
            return {}
        try:
            return json.loads(result.stdout) or {}
        except Exception:
            return {}

    def _watch_cloud_only(self) -> None:
        """0.1.44：接着跑的那一轮结束了要自己发现。

        以前只有本地进程退出才会翻状态；接管过来的 run 没有本地进程，
        云端早就 completed 了，浮条还一直「running」。
        """
        if not self.cloud_only:
            return
        if self.status not in ("running", "approval"):
            self.cloud_only = False
            return
        now = time.time()
        if now - self._cloud_watch_at < 10.0:
            return
        self._cloud_watch_at = now
        payload = self._cloud_status(self.run_id)
        if not payload:
            return
        state = str(payload.get("status") or "")
        if state in ("running", "pending", "queued", "approval"):
            return
        if state in ("completed", "done", "success"):
            reply = Runner._reply_text(payload)
            if reply:
                self._add_message("assistant", reply)
            self.status = "done"
            self.phase = "已完成"
        elif state in ("stopped", "cancelled", "canceled"):
            self.status = "done"
            self.phase = "已中止"
        else:
            self.status = "done"
            self.phase = "失败" if state else "已完成"
        self.cloud_only = False
        self.stalled = False
        self.started_at = 0.0
        self._notice("云端这一轮已结束：" + self.phase)
        self.emit(self._status_event())

    def _poll_live(self) -> None:
        """0.1.80：运行中周期性问 sessions status，把云端 progress/tasks 实时喂给浮条。

        模型思考期 CLI 终端零输出，不靠这个就是「看着卡死、取消后复盘」。这里每 5 秒
        问一次云端（run_id 还没解析出来时就问最新一条 run），把进度亮到页面。
        """
        if self.status not in ("running", "approval", "stalled"):
            if self.live:
                self.live = {}
            return
        now = time.time()
        if now - self._live_at < 5.0:
            return
        self._live_at = now
        payload = self._cloud_status(self.run_id or "")
        if not payload:
            return
        tasks = payload.get("tasks") or {}
        reply = payload.get("reply")
        self.live = {
            "status": str(payload.get("status") or ""),
            "progress": str(payload.get("progress") or ""),
            "reply": (str(reply.get("text") or "") if isinstance(reply, dict) else ""),
            "running": int(tasks.get("running") or 0),
            "completed": int(tasks.get("completed") or 0),
            "failed": int(tasks.get("failed") or 0),
            "at": int(now),
        }
        self.emit({"type": "live", "data": self.live})

    def _cloud_settle(self) -> str:
        """问云端这一轮到底结束了没有。

        CLI 进程退出不等于 run 收尾。云端还报 running 时官方页面会一直转圈，
        所以结束判定以 sessions status 为准，不靠本地猜。
        """
        if not (self.conversation_id and self.run_id):
            return ""
        argv = self.runner._bin_argv("headless", "sessions", "status", self.conversation_id)
        argv += ["--run", self.run_id]
        if self.config.get("profile"):
            argv += ["--profile", str(self.config["profile"])]
        argv += ["--json"]
        try:
            result = subprocess.run(argv, capture_output=True, text=True, timeout=8)
        except Exception:
            return ""
        if result.returncode != 0:
            return ""
        try:
            payload = json.loads(result.stdout)
        except Exception:
            return ""
        if str(payload.get("status") or "") != "completed":
            return ""
        return Runner._reply_text(payload)

    def _learn_models(self, names: List[str], source: str = "cli") -> None:
        """0.1.49：记下可用的模型名（CLI 名单 / 它自己的报错），供下拉与校验用。"""
        clean = [str(name).strip() for name in (names or []) if str(name).strip()]
        if not clean:
            return
        global KNOWN_MODELS
        KNOWN_MODELS = clean
        if list(self.config.get("models_cache") or []) != clean:
            self.config["models_cache"] = clean
            save_config(self.config)
        self.models_last = {
            "ok": True,
            "source": source,
            "count": len(clean),
            "at": int(time.time()),
        }
        self.emit({"type": "snapshot", "data": self.snapshot()})

    def bridge_state(self) -> dict:
        """给网页桥接用的精简状态：够画一条浮动条，不夹带整份历史。"""
        return {
            "status": self.status,
            "phase": self.phase,
            "conversationId": self.conversation_id,
            "runId": self.run_id,
            "stalled": self.stalled,
            "cloudOnly": bool(getattr(self, "cloud_only", False)),
            "lastError": getattr(self, "last_error", None),
            "modelsLast": getattr(self, "models_last", None),
            "approval": self.approval,
            # 0.1.75：之前这几个字段只进了 snapshot()，而页面轮询走的是 bridge_state，
            # 结果「第 N 次审批」「静默 Ns」「动作留痕」在真机浮条上根本显示不出来。
            "approvalCount": getattr(self, "approval_count", 0),
            "actions": (getattr(self, "actions", None) or [])[-10:],
            "pending": self.pending,
            "canAnswer": bool(self.pending),
            "autoAllowTurn": bool(self.turn_allow_all),
            "canSend": self.status not in ("running", "approval"),
            # 0.1.74：这一轮 CLI 已经 cancelled 了，就别再给「续等」按钮；
            # 点下去只会再拿一次 cancelled。
            "canResume": bool(self.conversation_id and self.run_id
                              and self.run_id != (self.cancelled_run or "")),
            "canStop": self.status in ("running", "approval", "stalled"),
            "workspace": self.config.get("workspace"),
            "mode": self.config.get("mode"),
            "permission": self.config.get("permission"),
            "model": self.config.get("model"),
            "profile": self.config.get("profile"),
            "timeout": int(self.config.get("timeout") or 600),
            "timeoutEffective": (self.runner.cli_timeout() if hasattr(self.runner, "cli_timeout")
                                  else int(self.config.get("timeout") or 600)),
            # 0.1.93：回灌轮次上限也要给前端看到，否则用户不知道当前值、
            # 也不知道为什么第 N 轮停下。
            "relayLimit": int(self.config.get("relay_limit") or EXEC_RELAY_LIMIT),
            "relayCount": int(getattr(self, "relay_count", 0) or 0),
            "autoApproveInternal": bool(self.config.get("auto_approve_internal")),
            "answer_via_send": bool(self.config.get("answer_via_send")),
            "version": VERSION,
            "messageCount": len(self.messages),
            "logs": self.logs[-40:],
            "live": getattr(self, "live", {}),
            "logTs": [int(t) for t in (getattr(self, "log_ts", None) or [])[-40:]],
            "lastOutput": self.logs[-1] if self.logs else "",
            "idleFor": int(time.time() - (getattr(self, "last_output_at", 0) or self.started_at or time.time()))
            if self.status in ("running", "approval") else 0,
            # 0.1.18：官方页面里的输入框要把 CLI 全量选项铺出来，所以这里补齐运行时字段
            "reasoning": self.config.get("reasoning") or "",
            "permissionLabel": PERM_LABELS.get(self.config.get("permission"), ""),
            "project": self.config.get("project") or "",
            "mcp": list(self.config.get("mcp") or []),
            "skills": self.config.get("skills", True),
            "enterprise": bool(self.config.get("enterprise")),
            "expectJson": bool(self.config.get("expect_json")),
            "replySchema": self.config.get("reply_schema") or "",
            "attach": list(self.config.get("attach") or []),
            "startedAt": self.started_at,
            "elapsed": int(time.time() - self.started_at) if self.started_at else 0,
        }

    def _status_event(self) -> dict:
        return {
            "type": "status",
            "data": {
                "status": self.status,
                "phase": self.phase,
                "conversationId": self.conversation_id,
                "runId": self.run_id,
                "startedAt": self.started_at,
                "approval": self.approval,
                "pending": self.pending,
                "stalled": self.stalled,
            },
        }

    def _add_message(self, role: str, text: str) -> dict:
        message = {"id": uuid.uuid4().hex[:12], "role": role, "text": text, "ts": now_ms()}
        self.messages.append(message)
        self.messages = self.messages[-200:]
        self._save_history()
        self.emit({"type": "message", "data": message})
        return message

    def _notice(self, text: str) -> None:
        self._add_message("system", text)

    # -- 发送

    def clear_stale(self) -> bool:
        """0.1.25：状态还写着 running/approval，但那一轮其实早没了（页面关了、连接断了）。

        以前这种情况会把会话永久锁死，页面再发消息只会拿到「上一轮还没结束」，只能重启服务。
        """
        if self.status not in ("running", "approval"):
            return False
        if self.runner.alive():
            return False
        self.status = "idle"
        self.phase = "空闲"
        self.approval = None
        self.pending = None
        self.emit(self._status_event())
        return True

    def supersede_if_stuck(self, supersede: bool = False, force: bool = False) -> Optional[dict]:
        """0.1.26：上一轮卡住时决定是接管还是拒绝。

        返回 None 表示可以继续发；返回 dict 就是拒绝原因（直接回给调用方）。
        """
        if self.status not in ("running", "approval"):
            return None
        if self.clear_stale():
            return None
        idle_for = time.time() - float(getattr(self, "last_activity", 0) or 0)
        # 0.1.51：不再因为「90 秒没输出」就顶掉正在跑的一轮。
        # agent 多轮里一次工具调用/长思考安静几分钟很正常，按 idle 抢占会把
        # 正常的 agent 工作流直接砍断。现在只有两种情况允许接管：
        #   1) 卡在审批（进程在等 [y/N]，不结束也不会自己往下走）；
        #   2) 用户显式 force（浮条上的「强制接管」）。
        # 0.1.52：卡在审批也不再自动顶掉——那是 CLI 真在等人点允许，
        # 页面发新消息就把它杀掉等于替人做决定。要跳过就点「强制接管」或「停止」。
        can_take = force
        if not can_take:
            return {
                "ok": False,
                "busy": True,
                "error": "上一轮还没结束",
                "hint": "上一轮 %.0fs 前还有输出（run %s）。等它跑完；或点浮条「停止」；"
                        "确认它已经死了就点「重发强制接管」。" % (
                            idle_for, str(self.run_id or "-")[-8:]),
                "idleFor": round(idle_for, 1),
            }
        why = "用户强制接管"
        self._act("force-takeover")
        self.runner.abandon()
        self.status = "idle"
        self.phase = "空闲"
        self.approval = None
        self.pending = None
        self.stalled = False
        self.emit(self._status_event())
        self._notice("上一轮没有收尾（%s），已强制结束并接管这条新消息。" % why)
        return None

    def send(self, text: str, supersede: bool = False, force: bool = False,
             relay: bool = False) -> dict:
        text = (text or "").strip()
        if not text:
            return {"ok": False, "error": "消息不能为空"}
        # 0.1.83：relay=True 是本机执行结果的回灌，不算用户新消息，不重置计数。
        if relay:
            self.relay_count += 1
        else:
            self.relay_count = 0
        wire = text
        if self._exec_relay():
            # 0.1.92：回灌那一轮也要带精简协议。以前只有用户首条消息附完整协议，
            # 长上下文下模型会忘格式、改用普通文字，桥接认不出块就此静默停住。
            wire = text + (RELAY_REMINDER if relay else "\n\n" + EXEC_RELAY_PROTOCOL)
        blocked = self.supersede_if_stuck(supersede, force)
        if blocked is not None:
            self._act("send-rejected" + ("-force" if force else ""))
            return blocked
        self.pending = None
        self.stalled = False
        self.last_error = None
        self.auto_resume = 0
        self.turn_allow_all = False
        self.approval_count = 0
        self.cancelled_run = ""
        # 0.1.81：新一轮开始必须清掉上一轮的 runId。上一轮收尾后 run_id 还停在旧值，
        # 新一轮 _poll_live()/stop() 会拿旧 runId 问云端，报「not in available
        # conversation history」，页面就永远看不到实时进度、停止也停不对 run。
        self.run_id = ""
        self.trace = None
        self._trace_key = ""
        self.live = {}
        self._live_at = 0.0
        self.logs = []
        self.log_ts = []
        self.last_output_at = time.time()
        self.log_seq = 0
        self._add_message("user", text)
        self.status = "running"
        self.phase = "提交中"
        self.started_at = time.time()
        self.approval = None
        self.emit(self._status_event())
        try:
            if self.conversation_id:
                argv = self.runner.build_send(self.conversation_id, wire)
                label = "send"
            else:
                argv = self.runner.build_create(wire)
                label = "create"
        except RuntimeError as exc:
            # 命令拼不出来（例如 bin 指向解释器却漏了 binArgs）：干净地回到空闲，
            # 把原因交给界面提示，而不是让异常把连接打断。
            if (self.messages and self.messages[-1].get("role") == "user"
                    and self.messages[-1].get("text") == text):
                self.messages.pop()
                self._save_history()
            self.status = "idle"
            self.phase = "空闲"
            self.started_at = None
            self.emit(self._status_event())
            return {"ok": False, "error": str(exc)}
        turn = self.runner.start(argv, label)
        if self.config.get("attach"):
            # 附件只作用于这一条消息，发完就清掉，避免下一轮又偷偷带上
            self.config["attach"] = []
            save_config(self.config)
        if turn is None:
            self.status = "idle"
            self.phase = "空闲"
            self.started_at = 0.0
            self.emit(self._status_event())
            return {"ok": False, "error": "已有任务在跑"}
        self._act("send:" + label)
        return {"ok": True, "conversationId": self.conversation_id}

    def _act(self, kind: str) -> None:
        self.actions.append({
            "at": int(time.time()),
            "action": str(kind)[:40],
            "runId": self.run_id,
            "cid": self.conversation_id,
        })
        self.actions = self.actions[-20:]

    def approve(self, allowed: bool, scope: str = "once") -> dict:
        if self.approval is None:
            return {"ok": False, "error": "没有待审批的请求"}
        detail = self.approval
        self.approval = None
        if allowed and scope == "internal":
            # 0.1.74：只放行「CLI 自己的记账文件」，别的写操作照旧问人。
            # 是真机上点了按钮才写盘，不是我替他决定的。
            self.config["auto_approve_internal"] = True
            save_config(self.config)
            self._notice("以后自动放行 CLI 记账写入（trajectory/memory/attachments 等），其它操作照旧问你")
        if allowed and scope in ("turn", "always"):
            # 0.1.70：以前写进 config 字典，这一轮任何一次 save_config 都会带上磁盘，
            # 下一轮甚至重启后仍然生效，审批弹窗被永久静默。现在只记内存，收轮清掉。
            self.turn_allow_all = True
        self._act(("allow:" if allowed else "deny:") + str(scope))
        if not self.runner.approve(allowed):
            return {"ok": False, "error": "审批已失效"}
        self._notice(("已允许" if allowed else "已拒绝") + " · " + (detail.get("tool") or "操作"))
        self.status = "running"
        self.phase = "执行中"
        self.emit(self._status_event())
        return {"ok": True, "allowed": bool(allowed), "scope": scope,
                "tool": detail.get("tool") or "", "status": self.status}

    def stop(self) -> dict:
        """先让服务端把这一轮标记为停止，再收掉本地执行器。

        只 terminate 本地进程的话，界面上写着“已中止”，服务端那一轮可能还在跑。
        """
        server_note = ""
        if self.conversation_id:
            argv = self.runner._bin_argv("headless", "sessions", "stop", self.conversation_id)
            if self.run_id:
                argv += ["--run", self.run_id]
            # 0.1.80：漏带 --profile 时 sessions stop 用默认 profile 跑，未登录直接报
            # "Doubao login is required"，服务端根本没停掉，只剩本地进程被终止。
            if self.config.get("profile"):
                argv += ["--profile", str(self.config["profile"])]
            argv += ["--json"]
            try:
                result = subprocess.run(argv, capture_output=True, text=True, timeout=20)
                if result.returncode == 0:
                    server_note = "服务端已标记停止"
            except Exception:
                server_note = ""
        self.cloud_only = False
        was_busy = self.status in ("running", "approval", "stalled")
        if not self.runner.stop():
            if server_note:
                self.status = "done"
                self.phase = "已中止"
                self._notice(server_note)
                self.emit(self._status_event())
                return {"ok": True}
            if was_busy:
                # 0.1.41：本地没有执行器（这一轮是别处发起的），服务端又没确认，
                # 就别回 ok——状态留着，人还能再点一次停止。
                return {"ok": False, "error": "服务端没确认停止，稍后再点一次"}
            return {"ok": False, "error": "没有正在运行的任务"}
        self.stalled = False
        threading.Thread(target=self._enforce_stop, daemon=True).start()
        self._notice(server_note or "已请求中止当前轮")
        return {"ok": True}

    def _enforce_stop(self, wait: float = 2.0) -> None:
        """0.1.26：CLI 不理 SIGTERM 时补一刀，别让状态永久卡在 running。"""
        deadline = time.time() + wait
        while time.time() < deadline:
            if not self.runner.alive():
                return
            time.sleep(0.1)
        if self.runner.abandon():
            self.clear_stale()

    def _adopt_cloud_run(self) -> dict:
        """0.1.41：把云端正在跑的那一轮「接」到本地状态上。

        进入一个会话时，这一轮可能是 App / 别的客户端发起的，本地根本不知道
        runId。不知道就画不出「停止」，页面上只能干看着转圈。这里问一次
        `sessions status <cid>`：云端说在跑，就把 runId 和 running 状态收下来，
        让停止、续等都成立。
        """
        if self.status in ("running", "approval"):
            return {}
        # 0.1.52：浏览器每次进会话都会 attach，别每次都起一个 CLI 去问云端；
        # 同一会话 8 秒内只问一次。
        now = time.time()
        if getattr(self, "_adopt_cid", "") == self.conversation_id and now - getattr(self, "_adopt_at", 0.0) < 8.0:
            return {}
        self._adopt_cid = self.conversation_id
        self._adopt_at = now
        payload = self._cloud_latest_run()
        if not payload:
            return {}
        status = str(payload.get("status") or "")
        run_id = str(payload.get("runId") or payload.get("run_id") or "")
        if status in ("running", "pending", "queued", "approval") and run_id:
            self.run_id = run_id
            self.status = "approval" if status == "approval" else "running"
            self.phase = "云端在跑"
            self.stalled = False
            self.cloud_only = True
            self._cloud_watch_at = 0.0
            self.started_at = self.started_at or time.time()
            self.emit(self._status_event())
            return {"runId": run_id, "status": status, "adopted": True}
        return {}

    def switch(self, conversation_id: str, probe: bool = True, open_cli: bool = True) -> dict:
        conversation_id = (conversation_id or "").strip()
        if not re.fullmatch(r"\d{12,24}", conversation_id):
            return {"ok": False, "error": "会话 ID 应为 12–24 位数字"}
        if self.status in ("running", "approval"):
            return {"ok": False, "error": "有任务在跑，先中止"}
        self.conversation_id = conversation_id
        self.run_id = ""
        self.last_error = None
        self.cloud_only = False
        self.status = "idle"
        self.phase = "空闲"
        self.approval = None
        self.logs = []
        self.log_ts = []
        self.last_output_at = 0.0
        self.log_seq = 0
        self.config["last_conversation"] = conversation_id
        save_config(self.config)
        self._load_history()
        self._sync_history()
        # 0.1.43：只是「看一眼这个会话」时不要把 CLI 的当前会话绑过去。
        # 绑了之后，App 在同一个会话里发起的任务会被云端派给本机 local runtime，
        # 看起来就像「本地监听到 App 输入并替它跑了」。
        if open_cli:
            self._cli_open(conversation_id)
        adopted = self._adopt_cloud_run() if probe else {}
        self.emit({"type": "snapshot", "data": self.snapshot()})
        return {"ok": True, "adopted": adopted}

    def new_session(self) -> dict:
        self.cloud_only = False
        if self.status in ("running", "approval"):
            return {"ok": False, "error": "有任务在跑，先中止"}
        self.conversation_id = ""
        self.run_id = ""
        self.status = "idle"
        self.phase = "空闲"
        self.approval = None
        self.messages = []
        self.logs = []
        self.log_ts = []
        self.last_output_at = 0.0
        self.log_seq = 0
        self.emit({"type": "snapshot", "data": self.snapshot()})
        return {"ok": True}

    # -- Runner 回调

    def _on_runner(self, kind: str, payload) -> None:
        if kind == "log":
            text = str((payload or {}).get("text") or "") if isinstance(payload, dict) else ""
            if text:
                self.logs.append(text)
                self.log_ts.append(time.time())
                self.last_output_at = time.time()
                self.logs = self.logs[-400:]
                self.log_ts = self.log_ts[-400:]
                self.log_seq += 1
                self.emit({"type": "log", "data": {"seq": self.log_seq, "text": text}})
            return
        turn = payload
        self.last_activity = time.time()
        # 0.1.26：被强制放弃的上一轮还会吐事件，别让它改掉新一轮的状态
        current = getattr(self.runner, "turn", None)
        if current is not None and kind in ("approval", "turn_update", "turn_end") and turn is not current:
            return
        if kind == "turn_start":
            self.conversation_id = turn.conversation_id or self.conversation_id
            self.status = "running"
            self.phase = "提交中"
            self.emit(self._status_event())
        elif kind == "approval":
            self.approval = turn.approval
            self.approval_count = getattr(self, "approval_count", 0) + 1
            if self.approval is not None:
                # 第几次审批：CLI 每轮开头会连问几次记账文件，前端据此提示「一次放行完」。
                self.approval["ordinal"] = self.approval_count
            self.status = "approval"
            self.phase = "待审批"
            self.emit(self._status_event())
            self._maybe_auto_approve()
        elif kind == "turn_update":
            changed = False
            # 0.1.20：审批已经处理掉（approval 为 None）却还标着 approval 时补一刀
            if self.approval is None and self.status == "approval":
                self.status = "running"
                changed = True
            if turn.phase != self.phase:
                self.phase = turn.phase
                changed = True
            # 0.1.20：阶段没变就不广播。否则每推一次 turn_update 都会带一份
            # 当前 approval，前端会看到同一条审批重复两次、索引错位。
            if changed:
                self.emit(self._status_event())
        elif kind == "turn_end":
            self._finish(turn)

    @staticmethod
    def _workspace_denied(turn) -> str:
        """把「工作区脚手架审批没批全」从终端尾巴里认出来。

        0.1.82：真机上整轮卡死的真身就是这个——journal 里写着
        `PERMISSION_DENIED: Permission approval is required for workspace changes.`
        和 `PARTIAL_FAILURE: 4 of 14 operations failed`，回执却只有一句 timeout，
        于是所有人都在怀疑「是不是推理太久」「是不是 timeout 太短」。
        """
        raw = str(getattr(turn, "raw_err", "") or "")
        low = raw.lower()
        if "operations failed" not in low and "approval is required for workspace changes" not in low:
            return ""
        detail = ""
        m = re.search(r"\d+ of \d+ operations failed", raw)
        if m:
            detail = m.group(0)
        return ("这一轮没有启动：CLI 开头那批工作区操作没拿到审批，被直接判了 "
                "PERMISSION_DENIED（%s），workspace_ready=false，所以一条命令都没跑，"
                "最后只剩 --timeout 到点。\n"
                "0.1.82 起这些脚手架不再弹给人（默认自动放行），并且一次点击会"
                "把已经刷出来的审批全部答完；升级后直接重发即可。"
                % (detail or "部分操作被拒"))

    def _maybe_auto_approve(self) -> None:
        approval = self.approval
        if not approval:
            return
        tool = approval.get("tool") or ""
        operation = approval.get("operation") or ""
        head = operation.split("(")[0].strip()
        key = f"{tool}:{head}"
        allowed = set(self.config.get("auto_approve") or [])
        # 0.1.74：用户在弹窗上点过「记账以后都放行」才走这条；默认关。
        internal_ok = bool(approval.get("internal")) and bool(self.config.get("auto_approve_internal"))
        if not internal_ok and not getattr(self, "turn_allow_all", False) \
                and "*" not in allowed and key not in allowed:
            return
        self.approval = None
        self.runner.approve(True)
        # 0.1.20：自动批准之后状态必须退回 running。
        # 之前只清了 approval，status/phase 还停在「待审批」，
        # 于是整轮运行期间界面一直显示待审批、发送按钮也不解锁。
        if self.status == "approval":
            self.status = "running"
            self.phase = "执行中"
        self._notice(f"自动批准 · {tool} · {head}")
        self.emit(self._status_event())

    def _exec_relay(self) -> bool:
        """0.1.83：是否启用「云端思考 · 本机执行」。"""
        return bool(self.config.get("exec_relay"))

    def _relay_after(self, text: str) -> None:
        """0.1.83：回答里带了 ```run 代码块，就在本机执行并回灌结果。
        0.1.85：```read 代码块走附件上传，把文件全文送回云端，代替文本搬运。
        0.1.86：```write 代码块原子落盘并回 sha1。
        0.1.88：```fetch 代码块按短链取回大文件/二进制，固定按「写 → 取 → 执行 → 读」。
        """
        blocks = extract_run_blocks(text)
        workspace = str(self.config.get("workspace") or os.getcwd())
        # 0.1.88：本会话第一次回灌时清一遍被中断的 *.relaytmp（只清 6 小时前的，
        # 只认自己的后缀，最多往下两层），别让残渣跟着仓库一直滚下去。
        if not getattr(self, "relay_seq", 0):
            try:
                pruned = prune_stale_tmp(workspace)
                if pruned:
                    self._notice("清掉 %d 个上次残留的中间文件" % pruned)
            except Exception:
                pass
        reads = extract_read_paths(text, workspace, require_exists=False)
        writes = extract_write_blocks(text, workspace)
        fetches = extract_fetch_items(text, workspace)
        applies = extract_apply_blocks(text)
        if not blocks and not reads and not writes and not fetches and not applies:
            # 0.1.92：以前这里静默 return，用户只看到「第 N 轮之后不动了」，分不清是
            # 桥接坏了还是模型这轮根本没要求本机执行。回灌途中必须明说。
            if getattr(self, "relay_count", 0) > 0:
                self._notice(
                    "云端这一轮没有给本机执行块（回灌第 %d 轮），可能在等你或已收尾；"
                    "本机没有动作，不是卡死。" % self.relay_count)
            return
        # 0.1.84：拿不到会话号就不回灌。以前会带着空 cid 发出去，CLI 顺手新开一个
        # 会话，执行结果落到别处，人看到的是「新会话待回填」。
        if not self.conversation_id:
            self._notice("这一轮没有会话号，执行结果没有回灌（避免新开会话）")
            return
        # 0.1.92：上限可配（relay_limit），默认 12。真实项目一次改十几处是常态，
        # 硬编码 12 会在半路把人掐停；调大是用户显式选择，仍然保留天花板防自激。
        try:
            limit = int(self.config.get("relay_limit") or EXEC_RELAY_LIMIT)
        except Exception:
            limit = EXEC_RELAY_LIMIT
        if self.relay_count >= limit:
            self._notice("本机执行已到 %d 轮上限，停下让人看一眼（配置 relay_limit 可调整）" % limit)
            return
        if limit - self.relay_count <= 2:
            self._notice("本机回灌接近上限：还剩 %d 轮（relay_limit=%d）"
                         % (limit - self.relay_count, limit))
        label = []
        if writes:
            label.append("%d 个写入" % len(writes))
        if fetches:
            label.append("%d 个下载" % len(fetches))
        if applies:
            label.append("%d 个改动" % len(applies))
        if blocks:
            label.append("%d 条命令" % len(blocks))
        if reads:
            label.append("%d 个文件" % len(reads))
        self._add_message("system", "云端思考 · 本机执行：" + " / ".join(label))
        self._save_history()
        threading.Thread(target=self._relay_worker,
                         args=(blocks, reads, writes, fetches, applies), daemon=True).start()

    def _relay_worker(self, blocks: List[str], reads: List[str] = None,
                      writes: List[tuple] = None, fetches: List[tuple] = None,
                      applies: List[str] = None) -> None:
        time.sleep(0.5)
        workspace = str(self.config.get("workspace") or os.getcwd())
        self.relay_seq = getattr(self, "relay_seq", 0) + 1
        parts: List[str] = ["本机回灌 #%d · %s" % (
            self.relay_seq, time.strftime("%H:%M:%S"))]
        # 0.1.86：固定顺序「写 → 执行 → 读」。先落盘，命令才能验证刚写的文件；
        # 最后读，把产出原样送回云端。顺序写在协议里，模型按这个心智组织。
        # 0.1.88：中间插入「取」——下载来的脚本/数据必须赶在这一轮执行之前到位。
        # 0.1.90：再插「改」——diff 要打在取回的文件上、赶在执行与读之前。
        if writes:
            parts.append("写入结果（工作目录 %s）：\n%s" % (
                workspace,
                write_files(workspace, writes,
                            trailing_newline=bool(self.config.get("write_trailing_newline", True)))))
        if fetches:
            parts.append("下载结果（工作目录 %s）：\n%s" % (
                workspace, fetch_files(workspace, fetches)))
        if applies:
            parts.append("改动结果（工作目录 %s）：\n%s" % (
                workspace, apply_blocks(workspace, applies)))
        if blocks:
            parts.append("本机执行结果（工作目录 %s）：\n%s" % (
                workspace, run_blocks(workspace, blocks)))
        if reads:
            # 0.1.89：候选是在执行前收的，这里执行完再确认——同轮 run 刚生成的产物
            # 才算「存在」。不然 `read` 指向本轮产物时会被静默丢掉，附件整段消失。
            ready = filter_readable(reads)
            missing = [path for path in reads if path not in ready]
            if ready:
                # 0.1.85：附件只作用于这一条回灌消息；send() 里跑起来之后会清掉。
                self.config["attach"] = list(ready)
                total = 0
                for path in ready:
                    try:
                        total += os.path.getsize(path)
                    except OSError:
                        pass
                parts.append(
                    "已附上 %d 个文件（共 %s）：%s\n正文就在附件里，直接读，不用再 cat。"
                    % (len(ready), human_bytes(total),
                       ", ".join(os.path.basename(path) for path in ready)))
                try:
                    save_config(self.config)
                except Exception:
                    pass
            if missing:
                # 明说没附上的原因，别像 0.1.88 那样静默——云端会以为附件丢了。
                parts.append("没附上（本轮执行后仍不存在 / 超过 100 MiB）：%s"
                             % ", ".join(os.path.basename(path) for path in missing))
        sent = self.send("\n\n".join(parts), relay=True)
        if self.config.get("attach"):
            # 发送失败（被顶掉/进程没起来）时也要清，否则下一轮会带着旧附件偷跑
            self.config["attach"] = []
            try:
                save_config(self.config)
            except Exception:
                pass
        if not sent.get("ok"):
            self._notice("回灌失败：%s" % (sent.get("error") or "未知原因"))

    def _finish(self, turn: Turn) -> None:
        self.started_at = 0.0
        self.approval = None
        self.turn_allow_all = False
        if getattr(turn, "stopped", False):
            # 用户点了停止：这不是失败，别显示“失败”让人以为出错了
            self.status = "stopped"
            self.phase = "已停止"
            self.stalled = False
            self.pending = None
            if turn.conversation_id:
                self.conversation_id = turn.conversation_id
            if turn.run_id:
                self.run_id = turn.run_id
            if not self.run_id:
                probe = self._cloud_latest_run()
                if probe.get("runId"):
                    self.run_id = str(probe["runId"])
                if str(probe.get("status") or "") == "running":
                    self.phase = "已停止 · 云端仍在跑"
                    self._add_message(
                        "system",
                        "本地进程已停，云端那一条还在跑。点「续等」继续盯着它，别重发。",
                    )
            self.emit(self._status_event())
            return
        if turn.conversation_id:
            self.conversation_id = turn.conversation_id
            self.config["last_conversation"] = turn.conversation_id
            save_config(self.config)
        if turn.run_id:
            self.run_id = turn.run_id
        self._remember_run()
        if self.auto_backup is not None:
            self.config["auto_approve"] = self.auto_backup
            self.auto_backup = None
        payload = turn.result or {}
        status = str(payload.get("status") or "")
        pending = pending_view(payload.get("pending"))
        if pending or status == "waiting_input":
            self._finish_input(pending)
            return
        text = Runner._reply_text(payload)
        if text:
            self.status = "done"
            self.phase = "完成"
            self.stalled = False
            self.pending = None
            self._add_message("assistant", text)
            # 0.1.83：模型给了可执行块，就交给本机跑，再把输出回灌同一条会话。
            if self._exec_relay():
                self._relay_after(text)
        elif status == "cancelled":
            # 0.1.72/0.1.75：CLI 明确回 status=cancelled，就别再当成「还在跑」。
            # 0.1.75：不再要求「没有 error 字段」——回执可能同时带 error=timeout，
            # 之前会掉进超时分支去自动续等，续等又拿一次 cancelled，来回空转。
            # 真机上这一条被渲染成了「退出码 1（没有输出）」，用户只看到卡住。
            self.status = "error"
            self.phase = "已取消"
            self.stalled = False
            self.cancelled_run = self.run_id
            message = (
                "这一轮被 CLI 取消了（status=cancelled）。\n"
                "可能原因：CLI 超时自己中止（现在非 FullAccess 模式已保底 %d 秒），"
                "或期间有人点了「停止 / 强制接管」。浮条里可看 actions 留痕。\n"
                "直接点「重发」再来一次即可，不用续等——续等也是 cancelled。"
                % APPROVAL_TIMEOUT_FLOOR
            )
            if turn.error and str(turn.error).lower() not in ("cancelled", "status=cancelled"):
                message += "\n回执里的原因：" + str(turn.error)[:160]
            self.last_error = {
                "text": message,
                "exit": getattr(turn, "exit_code", None),
                "tail": list(getattr(turn, "tail", []) or [])[-6:],
                "at": int(time.time()),
                "cid": self.conversation_id,
                "runId": self.run_id,
            }
            self._act("run-cancelled")
            self._add_message("error", message)
        elif turn.error:
            message = turn.error
            lowered = message.lower()
            # 0.1.82：这一轮根本没启动（workspace_ready=false）时，回执只说 timeout，
            # 人会以为是任务跑太久。真正的证据在终端尾巴里：CLI 的工作区操作被拒。
            denied = self._workspace_denied(turn)
            # 只有「连接被掐断」才值得续等；CLI 自己超时中止的那一轮服务端已经收尾，
            # 续等只会拿到 cancelled，反而把人拖在假「还在跑」上。
            # 0.1.97：task_unavailable 是 CLI 读回执时单次 IM 查询超过 10 秒
            # （turns.mjs 里 headless 的 remaining() 上限就是 10000ms），任务本身
            # 并没有被取消，runId 也还在——这种情况必须接管续读，绝不能重发。
            lookup_lost = ("task_unavailable" in lowered
                           or "could not confirm task state" in lowered)
            recoverable = lookup_lost or any(
                key in lowered for key in ("timeout", "terminated", "disconnect", "econnreset"))
            # 整轮没启动的，续等也是白续（服务端那一轮根本没建任务），直接报因。
            if denied:
                recoverable = False
            # 0.1.94：超时/断线时本地常拿不到 runId（0.1.81 起 send 会先清空上一轮的），
            # 于是 canResume=False，浮条根本没有「续等」按钮，提示却让人点它。
            # 这里去云端补一次最新 run：还在跑就挂上「续等」，已收尾就明说直接重发。
            cloud_hint = ""
            if recoverable and not self.run_id and self.conversation_id:
                probe = self._cloud_latest_run() or {}
                rid = str(probe.get("runId") or "")
                cstate = str(probe.get("status") or "")
                if rid and cstate in ("running", "pending", "queued", "approval"):
                    self.run_id = rid
                    cloud_hint = "云端这一轮还在跑（%s），点「续等」用同一 run 接回来，别重发。" % cstate
                elif cstate in ("completed", "done", "success"):
                    cloud_hint = "云端这一轮已经结束（completed），直接重发即可。"
                elif cstate:
                    cloud_hint = "云端这一轮已是 %s，直接重发即可。" % cstate
                else:
                    cloud_hint = "云端查不到这一轮的 run（可能整轮没建起来），直接重发即可。"
            if denied:
                message = denied
            elif lookup_lost:
                # 0.1.97：单次 10 秒上限读不到快照，不是任务结束、更不是风控。
                message = ("CLI 读回执失败（task_unavailable）：单次查询超过 10 秒上限，"
                           "这一轮没有被取消，run 还在服务端。"
                           "正在用同一 runId 续读，不要重发。")
            elif "terminated" in lowered:
                message = "连接中断（terminated）。" + (
                    cloud_hint or "任务仍在服务端：要用「续等」接管，不要重发")
            elif "timeout" in lowered:
                # 0.1.72：CLI 的 --timeout 到点会中止这一轮（等审批的时间也计入）。
                # 0.1.94：先问云端还在不在跑，再决定是「续等」还是「直接重发」，
                # 不再一律让人去点一个可能不存在的按钮。
                message = "CLI 超时（--timeout 到点）。" + (
                    cloud_hint or
                    "先点「续等」用同一 runId 接回来（不要重发）；如果续等回来是 cancelled，再重发。")
                # 0.1.95：本机 runtime 每步约 57 秒、单请求 60 秒无响应就被 CLI 中止，
                # 这是「莫名失败、云端还查不到 run」的常见来源，必须直接说破。
                if not self._exec_relay() and str(self.config.get("runtime") or "local") != "cloud":
                    message += ("\n当前是「本机 runtime」（每步约 57 秒，单请求 60 秒超时）。"
                                "在浮条「更多 → 执行模式」切到「云端思考 + 本机执行」会快很多，"
                                "也会产生云端 run，续等才有意义。")
            if recoverable and self.conversation_id and self.run_id and self.auto_resume < AUTO_RESUME_LIMIT:
                self._schedule_auto_resume(message)
            elif recoverable and self.conversation_id and self.run_id:
                self.status = "stalled"
                self.phase = "执行器断线 · 需接管"
                self.stalled = True
                self._add_message("system", message)
            else:
                self.status = "error"
                self.phase = "失败"
                self.stalled = False
                self.last_error = {
                    "text": message,
                    "exit": getattr(turn, "exit_code", None),
                    "tail": list(getattr(turn, "tail", []) or [])[-6:],
                    "at": int(time.time()),
                    "cid": self.conversation_id,
                    "runId": self.run_id,
                }
                # 0.1.49：这段报错里就带着 CLI 认可的模型清单，顺手把它收下来，
                # 页面下拉立刻就有得选，不用等 /api/web/models 起来。
                self._learn_models(models_from_error(message), "cli-error")
                self._add_message("error", message)
        elif status in ("running", "unknown") and idle_turn(payload):
            # 服务端没建任务节点、也没有进度：本地执行器已经断线（CLI 进程退出或超时）
            if self.conversation_id and self.run_id and self.auto_resume < AUTO_RESUME_LIMIT:
                self._schedule_auto_resume("服务端没确认到任务进度，本地执行器疑似断线")
            else:
                self.status = "stalled"
                self.phase = "执行器断线 · 需接管"
                self.stalled = True
                self._add_message(
                    "system",
                    "本地执行器已断线（服务端没确认到任何任务节点）。\n"
                    "点「续等」用同一个 runId 接管，不要重发这条消息；如果 App 里有待确认卡片，先在 App 点掉。",
                )
        elif status in ("running", "unknown"):
            # 云端还报 running 就说明这一轮没收尾：官方页面会一直显示“运行中”。
            # 记成 done 会让用户以为结束了，不去续等，页面就永远转圈。
            settled = self._cloud_settle()
            if settled:
                self.status = "done"
                self.phase = "完成"
                self.stalled = False
                self.pending = None
                self._add_message("assistant", settled)
            else:
                self.status = "stalled"
                self.phase = "执行器断线 · 云端未收尾"
                self.stalled = True
                self._add_message(
                    "system",
                    "云端仍显示这一轮在运行，本地执行器已经退出。\n"
                    "官方页面会一直转圈：点「续等」用同一 runId 接管收尾，不要重发。",
                )
        else:
            self.status = "done"
            self.phase = turn.phase
            self.stalled = False
            self.pending = None
            self._add_message("system", f"本轮结束 · {turn.phase}")
        # 0.1.84：这一轮已经收尾，审批一定失效了。以前只清 pending 不清 approval，
        # 服务恰好断一下，前端就会挂着一张永远点不动的审批卡。
        self.approval = None
        self._save_history()
        self.emit(self._status_event())

    def _finish_input(self, pending: Optional[dict]) -> None:
        """agent 在等用户回答：展示问题，回答只能回豆包 App。"""
        self.pending = pending
        self.stalled = False
        self.status = "input"
        self.phase = "等你回答"
        lines: List[str] = []
        for item in (pending or {}).get("items") or []:
            if item.get("kind") == "input":
                for question in item.get("questions") or []:
                    text = (question.get("text") or "（CLI 没带出问题文本）").strip()
                    lines.append("· " + text)
                    for option in question.get("options") or []:
                        lines.append("    - " + str(option))
            elif item.get("kind") == "approval":
                lines.append("· 需要你确认的操作：" + ("、".join(item.get("options") or []) or "（选项未带出）"))
        body = "\n".join(lines) or "（CLI 只给出了状态，没有带出问题内容）"
        self._add_message("system", "agent 在等你补充信息：浮条会弹出问题，也能在豆包 App 回答。\n" + body)
        self._save_history()
        self.emit(self._status_event())

    def answer(self, texts: List[str], clarify_id: str = "") -> dict:
        """回答 CLI 的 clarify / input 提问，并在原 run 上继续等。

        CLI 侧形如 `sessions answer <cid> --clarify <id> --answer <文本>`。
        不同版本可能没有这个子命令：失败就如实回报、保留问题，让用户回 App 回答，
        绝不假装答过（假成功会让 agent 永远卡在「等你回答」）。
        """
        texts = [str(item).strip() for item in (texts or []) if str(item).strip()]
        if not self.pending:
            return {"ok": False, "error": "现在没有等你补充的问题"}
        if not texts:
            return {"ok": False, "error": "回答是空的"}
        if not self.conversation_id:
            return {"ok": False, "error": "还不知道会话 ID，答不了"}
        detail = self.pending
        clarify = str(clarify_id or "")
        if not clarify:
            for item in detail.get("items") or []:
                if item.get("kind") == "input" and item.get("clarifyId"):
                    clarify = str(item["clarifyId"])
                    break
        argv = self.runner._bin_argv("headless", "sessions", "answer", self.conversation_id)
        if clarify:
            argv += ["--clarify", clarify]
        for text in texts:
            argv += ["--answer", text]
        if self.run_id:
            argv += ["--run", self.run_id]
        if self.config.get("profile"):
            argv += ["--profile", str(self.config["profile"])]
        argv += ["--json"]
        try:
            result = subprocess.run(argv, capture_output=True, text=True, timeout=60)
        except FileNotFoundError:
            return {"ok": False, "needsApp": True, "error": "本机找不到 doubao CLI，这条回答没送出去"}
        except Exception as exc:
            return {"ok": False, "needsApp": True, "error": "回答没送出去：%s" % exc}
        if result.returncode != 0:
            lines = [line for line in ((result.stderr or "") + "\n" + (result.stdout or "")).splitlines() if line.strip()]
            reason = " / ".join(lines[-2:])[:300] or ("exit %s" % result.returncode)
            lowered = reason.lower()
            if self.config.get("answer_via_send"):
                # 0.1.79：CLI 没有 sessions answer 时，按配置用 send 新开一轮把答案送出去。
                # 语义不同（新开一轮而非原地续答），默认关闭，由用户显式打开。
                self.pending = None
                sent = self.send("\n".join(texts))
                if sent.get("ok"):
                    self._notice("CLI 没有 sessions answer，已按 answer_via_send 用新消息送出答案（新开一轮）")
                    self.emit(self._status_event())
                    return {"ok": True, "answered": True, "following": True, "viaSend": True}
                self.pending = detail
                return {"ok": False, "needsApp": True, "kept": True,
                        "error": "answer_via_send 新开一轮失败：%s" % str(sent.get("error") or "未知原因")}
            if any(key in lowered for key in ("unknown", "no such", "invalid choice", "not found", "usage:")):
                return {"ok": False, "needsApp": True, "kept": True,
                        "error": "这个 CLI 没有 sessions answer，请在豆包 App 回答（问题还在）：%s" % reason}
            return {"ok": False, "needsApp": True, "kept": True,
                    "error": "CLI 没接受这条回答：%s" % reason}
        self.phase = "已补充，继续执行"
        followed = self.resume()
        if not followed.get("ok"):
            self.status = "input"
            self.phase = "等你回答"
            self.emit(self._status_event())
            return {"ok": True, "answered": True, "following": False, "kept": True,
                    "warning": "回答已送达，但没能续上这一轮：%s" % followed.get("error", "")}
        self.pending = None
        self._notice("已补充，继续执行")
        self.emit(self._status_event())
        return {"ok": True, "answered": True, "following": True}

    def shutdown_runner(self) -> None:
        """服务被显式停止时收掉本地执行器，别留下孤儿 doubao 进程。

        只杀本地 PTY 里的进程，不动云端那一轮：重启后 restore_last_run()
        还能用 sessions wait 把云端还在跑的那条接回来。
        """
        try:
            if self.runner.alive():
                self.runner.stop()
                for _ in range(20):
                    if not self.runner.alive():
                        break
                    time.sleep(0.1)
                if self.runner.alive():
                    self.runner.abandon()
        except Exception:
            pass
        self.status = "stopped"
        self.phase = "服务已停止"

    def _remember_run(self) -> None:
        """0.1.55：把会话号与 runId 落到 config。

        服务/手机重启后，`restore_last_run()` 靠它知道「刚才有一轮还在跑」，
        然后用 sessions wait 接上去，而不是等用户重新发一遍。
        """
        changed = False
        if self.conversation_id and self.config.get("last_conversation") != self.conversation_id:
            self.config["last_conversation"] = self.conversation_id
            changed = True
        if self.run_id and self.config.get("last_run") != self.run_id:
            self.config["last_run"] = self.run_id
            changed = True
        if changed:
            save_config(self.config)

    def restore_last_run(self) -> dict:
        """服务启动时接管上一次没跑完的那一轮（只跑一次，失败不吵）。"""
        if getattr(self, "_restored", False):
            return {"ok": False, "skipped": "already"}
        self._restored = True
        if self.status in ("running", "approval", "input", "stalled"):
            return {"ok": False, "skipped": "busy"}
        cid = str(self.config.get("last_conversation") or "")
        if not cid:
            return {"ok": False, "skipped": "no-cid"}
        self.conversation_id = cid
        run = str(self.config.get("last_run") or "")
        if run:
            self.run_id = run
        payload = self._cloud_status(run) or {}
        status = str(payload.get("status") or "")
        if status not in ("running", "waiting_input", "queued", "pending"):
            return {"ok": False, "skipped": "not-running", "status": status}
        if not self.run_id and payload.get("runId"):
            self.run_id = str(payload["runId"])
        self.status = "stalled"
        self.phase = "服务重启，后台接管中"
        self.stalled = True
        self.emit(self._status_event())
        followed = self.resume()
        if not followed.get("ok"):
            self.status = "idle"
            self.phase = "空闲"
            self.stalled = False
            self.emit(self._status_event())
            return {"ok": False, "error": followed.get("error", "接管失败")}
        self._notice("服务重启后接上了上一轮（没重发消息）")
        return {"ok": True, "runId": self.run_id}

    def _schedule_auto_resume(self, reason: str) -> None:
        """超时/断线后自动用同一 runId 接管，绝不重发消息。"""
        self.auto_resume += 1
        attempt = self.auto_resume
        self.status = "stalled"
        self.phase = f"执行器断线 · 自动接管 {attempt}/{AUTO_RESUME_LIMIT}"
        self.stalled = True
        self._add_message("system", f"{reason}。自动接管第 {attempt} 次（不重发消息）")
        self._save_history()
        self.emit(self._status_event())

        def worker() -> None:
            time.sleep(AUTO_RESUME_DELAY)
            result = self.resume(auto=True)
            if not result.get("ok"):
                if result.get("cancelled"):
                    self.cancelled_run = self.run_id
                    self.status = "error"
                    self.phase = "已取消"
                    self.stalled = False
                    self.last_error = {
                        "text": "这一轮已被 CLI 取消（cancelled），续等不会恢复，直接重发。",
                        "exit": None,
                        "tail": [],
                        "at": int(time.time()),
                        "cid": self.conversation_id,
                        "runId": self.run_id,
                    }
                    self._act("run-cancelled")
                    self._add_message("error", self.last_error["text"])
                    self.emit(self._status_event())
                else:
                    self._notice(f"自动接管没起来：{result.get('error') or '未知原因'}")

        threading.Thread(target=worker, daemon=True).start()

    def _ticker(self) -> None:
        """每秒推进 elapsed，并让前端刷新计时。"""
        while True:
            time.sleep(1)
            if self.started_at:
                self.emit({"type": "tick", "data": {"elapsed": int(time.time() - self.started_at)}})
            try:
                self._watch_cloud_only()
            except Exception:
                pass
            try:
                self._poll_live()
            except Exception:
                pass

    def _cli_open(self, conversation_id: str) -> None:
        """让 CLI 的“当前会话”也跟着切，否则 CLI 侧和 GUI 侧会各说各话。"""
        try:
            argv = self.runner._bin_argv("headless", "sessions", "open", conversation_id)
            if self.config.get("profile"):
                argv += ["--profile", str(self.config["profile"])]
            argv += ["--json"]
            subprocess.run(argv, capture_output=True, text=True, timeout=15)
        except Exception:
            pass

    def _sync_history(self) -> None:
        """切到别的会话时，用服务端历史覆盖本地那份（本地只记 GUI 自己发过的）。"""
        if not self.conversation_id:
            return
        remote = read_conversation(self.config, self.conversation_id)
        if not remote:
            return
        self.messages = remote[-120:]
        self._save_history()

    def _trace_ticker(self) -> None:
        """轮询 CLI 的 receipt：里面的 thinking / handoffs 就是 agent 的思考与步骤。

        CLI 的终端只在审批时输出文字，思考流不进 stderr，但会随 checkpoint
        写进 receipt，所以这里按会话 ID 找最新的那份回执来喂过程面板。
        """
        while True:
            time.sleep(TRACE_INTERVAL)
            try:
                if self.status not in ("running", "approval", "input", "stalled"):
                    continue
                if not self.conversation_id:
                    continue
                data = latest_receipt(self.conversation_id)
                if not data:
                    continue
                trace = parse_receipt(data)
                key = "%d|%d|%s" % (len(trace["thinking"]), len(trace["steps"]), trace["completed"])
                if key == self._trace_key:
                    continue
                self._trace_key = key
                self.trace = trace
                self.emit({"type": "trace", "data": trace})
            except Exception:
                continue

    # -- 续等

    def resume(self, auto: bool = False) -> dict:
        if self.status in ("running", "approval"):
            return {"ok": False, "error": "当前有任务在跑"}
        if not auto:
            self.auto_resume = 0
        if not self.conversation_id:
            return {"ok": False, "error": "还没有会话 ID"}
        # 0.1.72：这一轮 CLI 已经明确回 cancelled，续等只会再拿一次 cancelled，
        # 让人对着死轮次反复等。直接说清楚，让他重发。
        if self.run_id and self.cancelled_run and self.cancelled_run == self.run_id:
            return {
                "ok": False,
                "error": "这一轮已被 CLI 取消（cancelled），续等不会恢复，请直接重发",
                "cancelled": True,
            }
        argv = self.runner._bin_argv("headless", "sessions", "wait", self.conversation_id)
        if self.run_id:
            argv += ["--run", self.run_id]
        if self.config.get("profile"):
            argv += ["--profile", str(self.config["profile"])]
        argv += ["--timeout", str(self.runner.cli_timeout()), "--json"]
        self._remember_run()
        self._act("resume" + (":auto" if auto else ""))
        self.status = "running"
        self.phase = "续等" if not auto else "自动接管"
        self.stalled = False
        self.pending = None
        self.started_at = time.time()
        self.last_output_at = time.time()
        self.emit(self._status_event())
        turn = self.runner.start(argv, "wait")
        if turn is None:
            return {"ok": False, "error": "已有任务在跑"}
        return {"ok": True}
