# doubao-cli-gui

**把官方豆包网页变成你自己的客户端**：在 `doubao.com` 里注入一段 JS，页面上的「发送 / 停止 / 审批」不再交给云端前端，而是转给 Termux 里已经登录好的 `doubao-cli` 在本地跑。

界面、字体、输入框、快捷键全是你熟悉的官方页面；真正干活的是本机的 CLI —— 能读本地文件、能跑命令、能接 MCP，而且不装 App、不上传工作区。

---

## 亮点：网页注入，而不是再造一个前端

项目里有两套东西，重点是第二套：

| | 自建前端 | **网页注入（推荐）** |
|---|---|---|
| 入口 | `http://127.0.0.1:8989` | 官方 `doubao.com` 页面本身 |
| 视觉 | 自己写的 HTML/CSS | 官方原版，永远跟着官方更新 |
| 谁在跑 | 本机 CLI | 本机 CLI |
| 会话历史 | 本机落盘 | 官方云端（页面本来怎么显示就怎么显示） |

```
┌──────────────────────────────┐
│  doubao.com（官方网页，视觉层） │
│   └─ bridge.user.js（注入）    │  拦截 发送 / 停止 / 批准
└───────────────┬──────────────┘
                │  HTTP（127.0.0.1，CORS 只开 /api/web/*）
                ▼
        server.py（本地，8989 或空闲即退）
                │  fork + 伪终端
                ▼
   doubao headless sessions send --wait …（Termux 里的 CLI）
                │
                ▼
            豆包服务端
```

### 为什么是「注入 + 转发」而不是「换皮重写」

三条真机结论决定了这个架构，踩过的坑都记在这里：

1. **页面上的画面来自云端 run 状态**。云端那一轮是真在跑的，页面会自己刷出进程和结果。所以注入端不需要伪造任何消息气泡，也不需要把 CLI 的输出重排成聊天气泡——只负责把「你按了发送」这件事换成 CLI 去执行。
2. **CLI 不带 `--wait` 会进 detached worker**，那一轮在本地没人管，审批会被自动拒绝。所以桥接必须以 `--wait` 前台跑，pty 挂在 server 进程上。
3. **`sessions status <conversationId> --run <runId>` 能对账**。页面跑的是哪一轮、本地跑的是哪一轮，用这条命令一比就知道有没有错位。

一句话：**官方网页做视觉层，本地 CLI 做执行层，注入脚本只做转接头。**

### 注入端做了什么 / 不做什么

做：

- 接管官方输入框的发送（回车 / 发送按钮），把文本、模型、推理档位、附件路径转给本地 `/api/web/send`
- 运行中把发送按钮换成停止，走 `/api/web/stop`
- 出现审批时弹自己的确认条（允许一次 / 本轮都允许 / 拒绝），走 `/api/web/approve`
- 左下角一条常驻状态条：CLI 版本、往返延迟、profile、当前阶段、run 尾号
- 服务没起时自动缩成小条：一键复制启动命令、填 token、1.2 秒一次自动重连

不做：

- 不伪造聊天历史，不改官方 DOM 结构，不替换页面
- 不接管登录 —— 页面该登就登，CLI 该登就登
- 不把 cookie 互相灌（`sessionid` 是 HttpOnly，JS 根本写不进去）

---

## 装上注入（三步）

```bash
# 1) 起服务（Termux 里）——两种都行，注入端会自己挑活着的那个
doubao-gui start   # 完整服务：自建前端页 + 桥接接口，都在 127.0.0.1:8989
doubao-gui serve   # 只跑桥接接口（不开页面），同一个 8989
```

```bash
# 2) 下载自带 token 的用户脚本
# 浏览器打开：http://127.0.0.1:8989/api/web/userscript?t=<你的 token>
# 端口统一 8989，start 和 serve 都是它，不用换
# 直接落盘成 doubao-bridge.user.js
```

`<你的 token>` 在启动日志和设置页里都有（配置项 `bridge_token`，首次启动自动生成），`doubao-gui bridge` 会把 token 和带 token 的地址一起打印出来。脚本头部会把 token 内联进 `window.__DBG_BRIDGE_TOKEN__`，所以从这个地址装的脚本不用再手填。

要是打开脚本地址看到的是一行 `forbidden: bad bridge token`——那是把 `?t=` 丢了、token 过期，或者服务重启后换了 token。0.1.22 起这种地址在浏览器里会直接回一页说明（写着 token 从哪拿、该访问哪个 URL），不会只留一行裸文本。

3) 油猴里安装 `doubao-bridge.user.js`（Kiwi / Edge / Firefox / Quetta 任选一个支持用户脚本的浏览器），然后打开 `https://www.doubao.com`。左下角出现状态条就说明接管成功。

### 书签小工具（不装任何扩展，一次搞定）

0.1.45 起书签**自带 token**，不用再手填，也不会因为手写引号把 URL 写坏：

1. 打开 `http://127.0.0.1:8989/api/web/bookmark?t=<token>`（`doubao-gui bridge` 会打印完整地址）。
2. 把页面上的**「拖我到书签栏 · 豆包桥接」**拖进书签栏（或右键「添加到书签」）。
3. 打开 `doubao.com`，点一下这个书签，左下角出现状态条就接上了。

`doubao-gui bridge` 同时会打印整条书签源码，想手动建书签就复制那一行：

```js
javascript:(function(){if(window.__DBG_BRIDGE_VER__)return;var t='<token>';var s=document.createElement('script');s.src='http://127.0.0.1:8989/api/web/bridge.js?t='+encodeURIComponent(t)+'&_='+Date.now();s.onerror=function(){alert('没加载上：确认 8989 有服务、token 对')};document.documentElement.appendChild(s)})()
```

行为约定：已经在跑就静默返回（连点几次不会重复注入）；加载失败会明确弹窗提示端口或 token；token 变了回那页重新拖一次即可。

三条限制，先看清楚再选它：

- **Chrome for Android 不执行 `javascript:` 书签**。Chrome 自己移掉了这个能力，粘进去只会当普通网址打开。手机上要用 Kiwi、Firefox for Android 这类还支持书签小工具的浏览器；桌面 Chromium 系正常。
- **每次刷新页面都要再点一次**。书签只对当前这次页面加载生效，不是装一次就长期在。要刷新还在，用用户脚本 `/api/web/userscript?t=<token>`（同样自带 token，装一次长期有效）。
- 页面的 CSP 如果挡住指向 `127.0.0.1` 的外链脚本，书签会静默失败（连状态条都不出现），这时也还是走用户脚本。

### 端口：GUI 和桥接都在 8989

不再按模式分端口。`doubao-gui start` 是「页面 + 桥接接口」，`doubao-gui serve` 是「只有桥接接口」，两者都监听 **127.0.0.1:8989**，只是接口子集不同，想换端口就显式传：

```bash
doubao-gui start                          # 页面 + /api/web/*，8989
doubao-gui serve                          # 只有 /api/web/*，还是 8989
python3 server.py --port 9001             # 手动换端口
```

同一个端口意味着**同一时间只跑一个实例**：`start` 起着就别再 `serve`，否则第二个会报端口占用。注入端只连 `8989`，要改的话在页面里写死：

```js
localStorage['dbg.bridge.base'] = 'http://127.0.0.1:8989'
```

怕它一直占着端口，就加 `--idle-exit N`（bridge-only 也认）：无请求 N 秒自动退出。注入端发现服务没了会缩成小条，点「复制启动命令」拉起来，1.2 秒内自动接上，不用刷新页面。

`--bridge-only` 下访问 `/`、`/api/state`、`/api/events` 一律 404（带 `bridgeOnly: true`），避免两个实例抢同一份会话状态。

### 桥接接口（都在 `/api/web/*`，只对本机开放）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/web/ping` | 免 token 探活，返回版本、是否要 token、是否在抓屏 |
| GET | `/api/web/userscript?t=` | 下载内嵌 token 的用户脚本 |
| GET | `/api/web/bookmark?t=` | 一键书签页：可拖拽书签（token 已内嵌）+ 用户脚本下载 |
| GET | `/api/web/bridge.js?t=` | 直接下发脚本（给书签版用） |
| GET/POST | `/api/web/state` | 浮动条要的精简状态（需 `X-Doubao-Bridge`） |
| POST | `/api/web/send` \| `stop` \| `approve` \| `resume` \| `switch` \| `config` | 发送、停止、审批、续等、切会话、改配置 |

CORS 只对 `/api/web/*` 回显 Origin，允许 `Content-Type` 与 `X-Doubao-Bridge` 两个头，并带 `Access-Control-Allow-Private-Network: true`（Chrome 的私网访问预检）。

---

## 自建前端（另一套入口，仍在维护）

`http://127.0.0.1:8989` 打开的是项目自带的页面，能力等价：流式消息、逐条审批、中止、续等、切历史会话、改工作区与权限、扫码/粘贴 Cookie 登录、体检、检查 Release。

它和注入版的区别只有一个：**视觉是自己写的**。想完全不依赖官方页面、或者要在 WebView/APK 里跑，用这套。

```bash
doubao-gui run      # 起服务并打开
doubao-gui status
doubao-gui logs
doubao-gui stop
DOUBAO_GUI_PORT=8766 doubao-gui start
```

---

## 安装（Termux）

```bash
# 一键安装：装 python/node、装 CLI、铺代码、挂命令和桌面快捷方式
curl -fsSL https://raw.githubusercontent.com/olddriverdoge/doubao-cli-gui/main/install.sh | bash

# 还没登录就登录一次
doubao headless login --profile termux
```

`install.sh` 做的事：缺 python/node 就 `pkg install`、缺 CLI 就 `npm i -g`、代码铺到 `~/doubao-cli-gui`、`$PREFIX/bin` 放 `doubao-gui`、`~/.shortcuts/` 生成「豆包CLI.sh」、最后自检起停一次。`DOUBAO_GUI_HOME`、`DOUBAO_GUI_BRANCH`、`DOUBAO_GUI_CLI_VERSION` 可覆盖默认值。

### aarch64 注意

官方 CLI 的 `artifacts.json` 只有 `win32-x64` / `darwin-arm64` / `linux-x64`，**没有 linux-arm64**，`install.cjs` 里是硬编码的。Termux（aarch64）能跑，靠的是项目里的兼容层，别手动去跑官方 `install.cjs` 升级运行时。

---

## 在 Windows 桌面跑

同一套 `server.py` + `web/`，只有进程层不同：POSIX 用标准库 `pty`，Windows 用 ConPTY（`pywinpty`）。差异收敛在 `term_io.py`，上层只认 `write / read / poll / terminate`。

```powershell
python -m venv .venv
.\.venv\Scripts\pip install pywinpty
.\.venv\Scripts\python.exe server.py --port 8766 --bin "D:\path\to\node.exe" --bin-arg "D:\path\to\doubao.mjs"
```

三个 Windows 细节：

- `doubao.cmd` 不能直接当进程启动（ConPTY 只认真实可执行文件），`server.py` 会自动拆成 `node.exe + 入口脚本`。
- ConPTY 只有一个合并流，`--json` 回执要从合并流里抠（`_finalize` 在 `stdout_buf` 取不到时回退 `merged_buf`）。
- 终端按列宽硬折行，会把 `[y/N]` 拆成两行。匹配前先做折行还原（`_unwrap`），并把宽度开到 200 列。

---

## 权限模式

| 界面 | CLI 参数 | 行为 |
|---|---|---|
| 风险操作时确认 | `--permission AskOnRisk` | 只有写文件、跑命令这类才弹 |
| 始终确认 | `--permission AlwaysAsk` | 每个工具调用都弹 |
| 允许所有操作 | `--permission FullAccess` | 不弹，全放行 |

默认「风险操作时确认」，不做静默自动放行。`auto_approve` 可以按 `tool:操作` 配白名单，命中就自动批，状态会立刻从「待审批」退回「执行中」。

`chat` 模式走云端、不碰本机文件，所以发消息时不带本地运行时参数——这是 CLI 的硬约束（`--mode chat` 与 `--workspace` / `--permission` / `--runtime` 互斥），本项目按模式自动切换。

---

## 常见问题

**审批一直不弹 / 一发送就失败**
社区 CLI 用 `Boolean(process.stdin.isTTY && process.stderr.isTTY)` 判断要不要走交互审批，非 TTY 会**静默拒绝**所有审批。本项目已经把 stdin/stderr 接到伪终端（POSIX pty / Windows ConPTY），改代码时别把这两个接到管道。

**状态条一直显示「待审批」**
0.1.20 之前有这毛病：自动批准后只清了 `approval`，没把 `status` 从 `approval` 退回 `running`，而且整轮里只有 `stop()` 会推 `turn_update`，阶段文字进轮次后就冻住了。现在三处都收口了：自动批准时复位、`turn_update` 兜底复位、泵循环阶段一变化就推送（同阶段不重复广播，避免审批被发两遍）。

**`forbidden: bad bridge token` / 脚本没自动填 token**

三种原因，按顺序排：① 打开脚本地址时没带 `?t=<token>`；② 下的是 GitHub 上的裸 `bridge.user.js`，里面没有内联 token；③ 服务重启后 token 变了，旧脚本还在用旧的。

0.1.22 起注入端会区分「token 不对」和「服务没起」：token 问题不再缩成一条「没连上」，而是直接在浮动条里展开一个输入框——粘上 token、点「保存并重试」就能接上，不用回 Termux 翻日志，也不用重装脚本。旁边还有「复制启动命令」，服务真没起时一键复制 `doubao-gui serve`。

**底部那个「接管中 / 探针」是什么**

两种工作模式的开关，文字就是当前状态：

- **接管中**（默认）：页面的发送被拦下来，交给本地 CLI 前台跑（`--wait`），跑完跳回会话页。
- **探针**：只包一层 `fetch`/`XHR` 记录 URL、body、响应片段和 SSE 帧，攒够就 `POST /api/web/capture` 落到 `web-capture/*.json`，**不改变任何行为**。

0.1.26 起默认就是接管中。以前的默认值是探针，装完不点那一下，消息其实走的是云端，本地 CLI 一份没跑，看起来却「一切正常」——这是最容易误判的地方。确认当前值：`localStorage['dbg.bridge.mode']`（`probe` / `bridge`）。这个键原本在右上角，紧挨着「—」收起键，容易误触，现在挪到了底部 chip 行。

**点了页面上的停止，本机还在跑？**

官方那个停止按钮只把云端那一轮标记停掉，注入端以前没管它，本地 CLI 会照旧跑完。0.1.24 起命中停止类请求（`stop`/`cancel`/`abort`/`interrupt`，且不是发往本机接口的）时会顺手调一次 `/api/web/stop`，2 秒内去抖，两边一起停。浮动条自己的停止按钮走的是同一条接口：先 `sessions stop --run` 让服务端标记，再收掉本地进程。

**配置到底同步没同步？（0.1.37）**

`config.json` **从来不进 git**，它在仓库外面：

```
$XDG_CONFIG_HOME/doubao-cli-gui/config.json      # 默认 ~/.config/doubao-cli-gui/config.json
```

`git pull` 只会更新代码（`core.py`/`server.py`/`web/bridge.user.js` 等），不会带来任何配置。手机和电脑各自的配置是两份，互不影响——token、profile、模型、权限都是各自一份。

查一台机器上现在是什么配置：

```bash
doubao-gui cfg
```

输出里 token 只打前 4 位和长度（`c084…16 位`），可以直接把两台机器的输出并排比，不会泄漏口令。要判断同步得对不对，看这几行：

| 字段 | 应该怎样 |
| --- | --- |
| config 文件 | 各机器自己的路径，不在仓库里 |
| git 跟踪 | 恒为「否」 |
| profile | Termux 上 `termux`；Windows/桌面留空或 `default` |
| workspace | 各自的目录名，不必一致 |
| bridge_token | 两台通常不同，**不同才是正常的** |

0.1.37 顺手改了默认值：`DEFAULT_CONFIG` 里的 `profile` 以前硬写 `termux`，Windows 上新建的配置也会带着它，导致两边 `--profile` 相同、会话状态容易混。现在只在真·Termux（`$PREFIX` 含 `com.termux`）上默认 `termux`，其它平台默认空。

**能不能检测「两个客户端同时在线」？（0.1.36）**

先说清楚边界：**App 和电脑客户端在不在线，本地 CLI 看不到**。云端不提供设备在线清单给 CLI，接口里也没有这个东西。所以脚本没法「提示你关掉 App」。

能查的是同机多开：

- 服务启动时往 `<config>/server.lock` 写一行 `{pid, port}`，ping 和 state 都实时回 `siblings`（会校验 pid 还活着）。
- 浮条顶部出现红条：`本机还有 1 个桥接服务在跑（pid 9486），两边会互相接管。先关掉多余的那个：doubao-gui stop`。
- 终端启动时也会打一行同样的警告。

同机两份服务都在 `--wait`，谁接住消息谁就发，这才是「两个会话同时在动」的真实来源之一。跨设备（Windows vs Termux）各写各的 lock，互不可见；那里的风险只能靠人工保证「同一时间只留一台在跑」。

**同一段内容被反复请求（0.1.35）**

接管时脚本要伪造一个「发送响应」交给页面。以前给的是**立刻关闭的空流**——官方前端看到流一开就断，判定这一轮没发出去，自己再发一遍；我们每接一次就起一个本地任务，会话里就出现两遍、三遍同样的内容。

0.1.35 起这个流改成**保持连接 + 8 秒心跳**（最长 10 分钟），页面认为这一轮还在进行，不会再自动重发。服务端再加一道：同一句话在任务还没收尾时（`running`/`approval`/`stalled`，120 秒内）再来一次，直接返回 `duplicate` 丢掉。

顺带把关系讲清楚：**两边的 token 一样不会串**。token 只是浏览器 ↔ 本机服务的本地口令，不出机器、不进云端，两个机器用同一个字符串也各自独立。真正会把两处搅在一起的是「同一台机器开了两个服务、指同一个 config 目录」，或者页面上跑着两份脚本。

**注入了却显示「未识别 / 请选择会话」（0.1.34）**

会话号以前只认 `location.pathname` 里的 `/chat/<id>`。0.1.34 起四个来源依次尝试：

1. 路径 `/chat/<id>`
2. hash `#/chat/<id>`
3. query `?conversation_id=` / `?cid=`
4. 页面自己发出的那次请求体里的 `conversation_id`（拦到就记下，不再要求你去下拉里挑）

仍然认不出时，浮条头会写成 `会话 未识别 /chat`（把真实路径显出来），而不是只丢一句“未识别”。同时下拉和发送都不再拿 CLI 当前会话来兜底——那正是以前“显示会话 A、发到会话 B”的来源。

**发成功了，浮条却不见了（0.1.33）**

以前发完会 `location.href` 跳到目标会话，整页重载把书签注入的脚本一起刷掉，看起来就是「注入自己退出了」。0.1.33 起不再自动跳：浮条上出一行「已发到会话 70018」+「打开」按钮，只有你点了才跳，跳之前知道脚本会需要重新注入。

书签方式本身跨不过刷新：只要页面真重载，脚本就得重按一次书签；要省这一步只能用 Tampermonkey 用户脚本（页面一开自动注入）。

**旧脚本会被直接拒发（0.1.32）**

带了 `conversationId` 却不带 `expectCid` 的请求，一律不执行，返回「脚本没带会话核对信息（expectCid），这条没发」。0.1.27 之前是默默切过去发掉——页面在 A、消息落到 B 就是这么来的。现在这类旧脚本唯一的结果是红条 + 让你刷新重注入，不会再有第二次「悄悄发到别的会话」。

**同一条消息在两个会话里都出现了？（0.1.31）**

不是云端会话乱了，是**页面上同时跑了两份桥接脚本**：油猴那份旧的 + 书签新按的那份，各自拦一次 fetch，各自按自己认到的 cid 发了一遍——一份落到当前会话，一份落到它记的老会话或新建的会话来。

0.1.31 两道闸：

1. 注入前检查 `window.__DBG_BRIDGE_VER__`，已经有一份就直接提示「本次注入已跳过」，不再叠加。
2. 服务端 `/api/web/send` 记住上一句：**同一句话、6 秒内、来自不同脚本实例**就丢掉第二次，返回 `{"ok":false,"duplicate":true}`；前端把它当成「已发出」提示，不弹红条、不重发。

同一个实例重试、你手动连发两次同样的字都不受影响（按实例 id 区分，不是按文本压重）。

**存量两份脚本还得手工清一次**：刷新页面（清掉所有已注入的闭包）→ 只保留一种注入方式（要么油猴，要么书签），另一种删掉。

**更新了代码，前端浮条却没变化？**

先分清是哪一层没换：

```bash
curl -s http://127.0.0.1:8989/api/web/ping
# {"version":"0.1.30","script":"0.1.30", ...}
```

- `version` 是 Python 服务端版本，`script` 是它**当前会发出去的** `bridge.user.js` 版本。
- 两个都旧 → 服务端没更新/没重启：`git pull && doubao-gui stop && doubao-gui start`。
- `version` 新、`script` 旧 → 仓库里的 js 没跟上（很少见，检查 `web/bridge.user.js` 的首行 `@version`）。

页面这一侧：

- 浮条右上角有 `js 0.1.30` 小字，注入成功时还会弹一次「桥接脚本 0.1.30 已注入」。
- 控制台可查 `window.__DBG_BRIDGE_VER__`、`window.__DBG_BRIDGE_AT__`。
- **书签方式**：刷新页面后重按一次书签（旧实例不会自己消失，0.1.30 起新实例会先拆掉旧浮条）。
- **Tampermonkey 方式**：必须重新打开 `http://127.0.0.1:8989/api/web/userscript?t=<token>` 覆盖安装一次，装好的脚本不会自己拉新版本。

**失败不再回退官方（0.1.29）**

以前接管失败会 `rawFetch.apply` 把请求原样再发给官方，等于同一条消息在云端又跑一遍：会话、计费、历史都可能是双份，而且用户以为走的是本地。0.1.29 起**一次都不回退**：

- 任何失败（忙、认不出会话、token 不对、连不上、本机拒收）都只做三件事：这条不发、浮动条顶部红条写明原因、旁边给一个「重发」按钮。
- 原因里直接带服务端原文（例如「上一轮 12s 前还有输出」），不用去翻后台日志。
- 唯一例外是**桥接本身没连上**：`net.ok=false` 时不拦请求，因为那时浮动条已经收缩、官方输入框已经放回，页面就是官方的，属于预期行为而不是静默失败。

**认不出会话时怎么办（0.1.28）**

取会话 id 的顺序固定为：**地址栏 `/chat/<id>` → 请求体 → 手动锁定值**。

- 地址栏里有 id：直接用，什么都不用管。
- 地址栏里没有（新会话页/首页），但之前手动选过：用锁定值，浮动条显示 `🔒 会话名`。
- 三样都没有：**不再默认「新会话」，也不往官方丢**。页面发消息会被拦下并提示「先在浮动条「会话」里选一个」；浮动条里的发送按钮不发，直接把「会话」芯片点亮、展开下拉框让你选。
- 选完立即锁定（`localStorage['dbg.bridge.cid']`），浮动条和状态行显示会话标题，不再是「新会话」；页面如果停在别的会话，会自动跳到选中的那个。
- 只有明确点「新会话」芯片才会新建会话。

想解除锁定：控制台执行 `localStorage.removeItem('dbg.bridge.cid')`，或在下拉里重新选一个。

**怎么保证不会把消息发到别的会话（0.1.27）**

会话 id 只认一个来源：**地址栏的 `/chat/<id>`**。请求体里的 `client_meta.conversation_id` 只当兜底，两边不一致时按地址走，并在浮动条提示「页面在 xxx、请求体写的是 yyy，按地址走」。

再往下还有两道闸：

- 浮动条自己发消息也先读地址栏，不再用本地缓存的会话 id 覆盖页面当前会话。
- `/api/web/send` 带 `expectCid`；服务端 `switch` 之后会核对 `session.conversation_id == expectCid`，差一个字符就直接返回错误、这一条不发。注入端拿到回执后再比一次，不一致就不跳转、不当作成功。

**卡在「上一轮还没结束」，点了停止也没用（0.1.26 修）**

最常见的情况是上一轮**卡在审批**：CLI 弹了 `[y/N]`，页面这边的浮动条收起来了没看见，那一轮就一直挂着。服务端 `canSend` 只看状态，于是后面每条消息都被拒，旧版本这时会回退官方——页面上却还是蓝蓝的一行「接管中」，看着像一切正常。

0.1.26 起：

- 网页发新消息时带 `supersede`，服务端判定「卡在审批」或「90 秒没新输出」就直接接管：先 `terminate`，1 秒不死再 `SIGKILL` 整个进程组，然后照常跑新消息。
- 真在输出的任务不抢，返回带 `idleFor` 的拒绝原因，浮动条会显示「上一轮 xx 秒前还有输出」。
- 点停止后 2 秒还没退，也会自动补一刀，状态落到 `stopped`，不会永久锁死。
- 模式键颜色改成跟真实状态走：连不上是灰的，上一条发送失败是黄的（文案「接管中·上次失败」），才是正常绿。
- 有待审批时浮动条会自动展开一次，免得又收起来看不见。

**消息发到了别的会话里（0.1.25 修）**

0.1.24 默认接管之后暴露出来的：注入端以前只从请求体里抠 `client_meta.conversation_id`，抠不到就当成「新会话」→ 本地 CLI 开了新会话，你明明在 A 会话里发的话，结果落在 B。

0.1.25 改成三层兜底：① 请求体里多认几个字段（`client_meta.conversation_id/conversationId`、`option.conversation_id`、`conversation_id/chat_id/session_id` 正则兜底）；② **地址栏 `/chat/<id>` 就是会话 id**，请求体里没有也照样用；③ 只有地址里也没有 id（真·新会话页）才 `fresh: true`。跑完回跳也用同一个 cid，不会再跳到别处。

顺带修了「上一轮还没结束，排队请稍后」：以前只要 `status` 停在 `running/approval` 就一律拦住，哪怕那一轮进程早死了（页面关掉、连接断了），会话就永久锁死只能重启服务。现在先看进程活没活（`Runner.alive()`），死了就自动清成空闲再放行。

**收起来了又自己弹回来**

`paint()` 每 1.2 秒跑一次，以前只看离线/token 状态就重设输入框显示，把「已收起」覆盖掉了。现在收起也算一种 shrink 态，收起后不会再被轮询弹回来。

**出现 `terminated`**
那是 Node undici 在 SSE 断连时抛的，**不等于服务端取消了任务**。点「续等」，不要重发同一条，否则会多跑一轮。

**登录失效**
`doubao headless status --profile termux --json` 看 `loggedIn`，失败就重新 `doubao headless login --profile termux`。

**端口被占**
`DOUBAO_GUI_PORT=8766 doubao-gui start`，或者干脆加 `--idle-exit 300` 让它空闲自退。

**后台被杀**
Termux 要 `termux-wake-lock`，并在系统设置里关掉 Termux 的电池优化。启动时检测到 `termux-wake-lock` 会自动调用。

---

## Android APK

`android/` 是独立 Gradle 工程（Java 17 + compileSdk 35 + WebView 壳 + Chaquopy 内嵌 Python 3.13 + Starlette）。定位是**原生外壳 + 网关**：App 内 Python 起 `127.0.0.1:8790`，把 `/api/*` 反代到 Termux 的 `8989`（SSE 一起转发），Termux 没起时不白屏，而给一个「启动服务」按钮走 `RUN_COMMAND`。

不把 CLI 塞进 APK 的原因：它是 Node 程序，要 node 20+ 和已登录的 profile，登录态绑设备、协议是逆向的，硬塞等于重打包 node + 重做登录。

构建在 GitHub Actions（`.github/workflows/build-apk.yml`），debug 签名可直接侧载，minSdk 24，只带 arm64-v8a。ZeroTermux 需要 `allow-external-apps=true`：

```bash
mkdir -p ~/.termux
grep -q '^allow-external-apps=true' ~/.termux/termux.properties 2>/dev/null || echo 'allow-external-apps=true' >> ~/.termux/termux.properties
termux-reload-settings
```

---

**切会话更快、跑完会自己回空闲（0.1.44）**

两个毛病，两个补法：

- **反应慢**：豆包是 SPA，点会话列表只改 `history`，不刷新页面。以前浮条只能等下一次轮询（1.2 秒）再看节流（5 秒）才去接入。现在挂了 `pushState/replaceState/popstate/hashchange`，地址一变 30ms 后立刻重算会话并 `attach`，节流降到 2 秒。
- **跑完不回空闲**：0.1.41 之后「云端在跑」是接过来的，本地根本没有执行器，所以没有任何进程会回调「结束了」。现在 `_ticker` 每 3 秒问一次 `sessions status <cid> --run <rid>`：completed → `done/已完成` 并把回答写进历史，stopped → `done/已中止`。
- `/api/web/state` 多一个 `cloudOnly` 字段，能区分「本地在跑」和「只是盯着云端」。

修这条要看的是状态而不是截图：`curl -s http://127.0.0.1:8989/api/web/state -H "X-Doubao-Bridge: <token>"`，跑完应该看到 `status=done`、`phase=已完成`、`cloudOnly=false`。

**只认用户点发送：手势 + 一次性令牌（0.1.43）**

要让「后台静默提交」彻底不可能，靠的不是判断来源，而是把发送拆成两步，第二步必须有真人动作：

1. 页面脚本只有在 `pointerdown / keydown / touchstart` 之后 3 秒内才允许发起发送；`sendText()` 与官方输入框的接管路径都会先查这个时间戳，没有手势就直接放弃（放行官方请求，不接管）。
2. 发送前先去 `POST /api/web/intent` 换一个 60 秒有效、一次性的 nonce（令牌绑定页面实例，只发给活着的脚本）。
3. `/api/web/send` 必须带这个 nonce；没有、过期、已用过、或实例对不上，一律 `403 no-intent`「没有用户点发送，已拒发」，并写进审计。

顺带两处：

- 「上一轮还没结束」不再自动 `force` 重发。红条里给出「强制接管」按钮，点它才算新的用户动作。
- 打开会话只是「看一眼」，不再顺带执行 `sessions open`。以前会把这个会话绑成 CLI 的当前会话，云端就可能把这个会话里**别处**（App/桌面端）发起的工作流派给本机 local runtime 执行——看着就像「本地监听到 App 输入并替它跑了」。

排查「App 里打的字又跑到这边」时按顺序看：

```bash
# 1) 桥接到底有没有收到发送请求
curl -s http://127.0.0.1:8989/api/web/audit -H "X-Doubao-Bridge: <token>" | python3 -m json.tool
# 2) 这个会话云端最近一轮是谁发起的
doubao sessions status <cid> --json
```

审计里有 `no-intent / no-source / inst-not-live` → 有人想绕过桥接，已挡住；审计**一条都没有** → 那条消息根本没走桥接，是 CLI 自己在跑云端派下来的 run，得从 `--runtime local` / `sessions open` 那条链路查，不是页面脚本的事。

**会话选择器平时不占地方（0.1.42）**

会话 ID 本来就来自页面（地址栏 `/chat/<id>`），选择器属于多余的第二套 UI。现在：

- 认得出 ID → 整块「会话」chip 收起，顶部状态行仍然显示 `会话 名字 · 尾号`，需要核对时看那里。
- 认不出 ID → chip 才露出来，并自动把下拉打开一次（每次加载只弹一次），红条提示「没认出当前会话 ID，选一个并锁定」。选中后锁定、chip 再次收起。
- 想手动核对/强制定位，任何时候都能用顶部那行 `会话 …`；真想改也行——先清掉锁：控制台 `localStorage.removeItem('dbg.bridge.cid'); location.reload();`

**进会话就能看见它在跑、也能停（0.1.41）**

以前只有手动点「会话」下拉才会把本地切过去。直接打开 `/chat/<id>` 时，本地还停在另一个会话：那一轮明明在云端跑着，浮条却显示「空闲」，连停止都点不出来。

- 打开/切到某个会话，脚本会 POST `/api/web/attach`：先切本地会话，再问一次 `sessions status <cid>`。云端报 running 就把 runId 收下来，状态标成「云端在跑」——这一轮是 App 或别的客户端发起的也照样接得住。
- 只要 `running/approval`，chip 行常驻「■ 停止」，红条里也有「■ 停止」按钮；点了走 `/api/web/stop`，先让服务端标记停止，再收本地执行器。
- 本机正在跑**别的**会话时不会抢，只提示「本机正在跑会话 xxxxxx，要切先停」。
- 停止接口在本地没有执行器、服务端又没确认时会回错误而不是假成功，可以再点一次。

另外：下拉里「新会话」这个词彻底去掉了（改叫「＋ 新建」），新会话按钮也叫「新建」——之前它跟会话名混在一起，看着像「当前会话叫新会话」。

**只有页面输入框能发消息（0.1.40）**

规则：桥接接口**只接受页面脚本输入框发起的发送**，其它任何来源一律拒发——哪怕监听到了聊天，也不替人提交。

- `/api/web/send` 现在必须同时满足：请求头 `X-Doubao-Bridge-Source: userscript`；带页面实例 id；该实例最近 30 秒内轮询过 `/api/web/state`（即页面真的开着、脚本真的活着）。
- 不满足分别回 `403 no-source`、`403 no-inst`、`409 inst-not-live`，并带一句能看懂的理由；页面侧显示红条「这条没有发出去：<原因>」，不重试、不换路、不回退官方。
- 所有发送尝试都进审计：`curl -s http://127.0.0.1:8989/api/web/audit -H "X-Doubao-Bridge: <token>"`，能看到时间、受理/拒绝、原因、实例、会话尾号、文本长度和前 24 字（不存全文）。
- `/api/web/state` 里也带 3 条 `sendAudit`，浮条拉起后直接能看。

下次再出现「App 里打的字跑到别的会话」，先看审计：
- 有 `rejected` 记录 → 是别的东西想通过桥接发，已被挡住；
- 完全没有记录 → 那条消息没经过桥接，是 CLI 自己或云端的行为，与页面脚本无关。

**会话显示「新会话」，其实已经认出来了（0.1.39）**

根因：下拉原来直接显示 CLI 存的名字，而 CLI 给新会话的默认标题就是「新会话」。地址栏明明认出 `/chat/3845…`，界面上还是一行「新会话」，看着像没识别。

现在：

- 当前会话永远排在第一位，显示 `✓ 名字 · 尾号`（尾号 = cid 后 6 位），能一眼核对是不是这个会话；CLI 标题是「新会话/新对话/未命名」这类占位词时，自动改用页面标题。
- 认不出会话时显示 `未识别 · 请选择会话`，同时红条提示「点会话选一个，选中即锁定」，chip 也会变红。
- 「会话」旁边多了个 **定位** 按钮：点一下直接说依据——地址栏认出来的、页面请求学到的、还是你之前锁定的；都没有就提示手动选并把下拉展开。
- 鼠标悬停「会话」能看到完整 cid 和来源。

更新后仍显示旧样子，就是页面里还挂着旧脚本：刷新页面，再注入一次；浮条右上角应显示 `js 0.1.39`。

**测试不要再写真实配置（0.1.38）**

`python3 -m unittest discover -s tests` 会直接写 `~/.config/doubao-cli-gui/config.json`——用例里有 `save_config()`，Windows 上那份配置就是这么被改成 `bin=missing-cli`、`token=test-token-0180` 的。

从现在起用：

```bash
python3 tests/run_tests.py
```

它先把 `XDG_CONFIG_HOME` 指到一个临时目录再 import core，跑完即弃，真实配置一个字节都不动。

## 开发与测试

```bash
python3 tests/test_api.py        # 真起服务 + mock CLI，纯控制台验收
python3 tests/test_v20.py        # 状态机：审批不能卡在「待审批」
python3 tests/test_v22.py        # token：403 说明页 + 浮动条内联填 token
python3 tests/test_v24.py        # 默认接管 / 单端口 8989 / 模式键离缩起键远 / 停止同步
python3 tools/make_icons.py      # 重新生成 PWA 图标
```

`tests/mock_doubao.py` 复刻了 CLI 的审批协议与 `--json` 回执，所以整套测试不需要 npm、不需要网络、不需要真的登录。Windows 上用 `.\.venv\Scripts\python.exe tests\test_api.py` 跑同一套。

---

## 边界

- 只监听 `127.0.0.1`，不做局域网暴露与鉴权；要远程自己套 SSH 转发。
- 豆包写文件的范围就是「工作区」，GUI 不做文件管理，避免误删。
- 协议是社区版逆向出来的，豆包改前端就可能失灵——先升级 `doubao-cli` 再排查。
- 注入端只在 `doubao.com` 域内工作，官方改版后选择器可能要跟着调。

## License

MIT
