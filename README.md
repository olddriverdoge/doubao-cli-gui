# doubao-cli-gui

**给「用第三方 CLI 登录豆包」的人一套接近原生的手机体验**：界面还是官方 `doubao.com`，但页面上的「发送 / 停止 / 审批」不再交给云端前端，而是转给 Termux 里已经登录好的 `doubao-cli` 在本机跑。

官方网页负责视觉（字体、输入框、快捷键、历史记录全是你熟悉的那一套），本机 CLI 负责执行（读本地文件、跑命令、接 MCP，不装 App、不上传工作区）。两边用 `sessions status` 对账会话号与运行状态，所以「页面在 A、消息落到 B」这类事从设计上就被堵死。

```
┌──────────────────────────────────┐
│ doubao.com（官方网页，视觉层）      │
│  └─ bridge.user.js（注入，转接头）  │   拦 发送 / 停止 / 审批
└──────────────┬───────────────────┘
               │ HTTP 127.0.0.1:8989（CORS 只开 /api/web/*）
               ▼
        server.py（本机，pty 挂 CLI 前台 --wait）
               │
               ▼
        doubao headless sessions send --wait …
```

---

## 运维铁律（工具级规则，所有开发会话必须遵守）

这些不是某次会话的临时约定，是 doubao-cli-gui 的长期规矩：

1. **会话执行环境跟随发消息的设备**：GUI（Termux）发消息 → 会话落在真机；
   App/客户端发消息 → 会话落在云主机。**需要切到 GUI 以外的主机工作时，
   必须先提示用户切到 App/客户端继续会话**，不要在真机上改代码。
2. **代码开发只在云主机**；真机仅做功能测试。真机的 pull / restart 只由
   用户手动执行，助手只做只读诊断（diag / state / curl / pgrep）。
3. **每次代码更新必须递增版本号**（core.py / bridge.user.js 三处一致），
   不复用旧版本号。
4. **只保留 feat/login-ui 和 main 两个分支**；合并 main 必须经用户明确指令。
5. **只允许页面脚本发送**：捕获到的聊天一律不得自动提交。
6. **验收优先用前后端控制台与自动化测试**，不做截图、避免识图操作。

## 这是什么（3 分钟版）

官方豆包网页只当「画面」，输入框被注入脚本接管：你发的消息由**本机**
第三方 `doubao-cli` 真实执行（多轮、审批、工作区、补充信息全在本机），
历史照旧云端同步。本机常驻一个纯标准库的 Python 服务（127.0.0.1:8989），
网页脚本、自建 GUI、审计日志共用这一个端口。另有 Termux 一键安装器
与 Android APK 外壳。

**它做什么**：接管发送、审批弹窗（允许/本轮全允许/拒绝）、补充信息、
发送审计与动作留痕、模型切换、多轮不被打断、卡住自诊断（diag/state）。

**它不做什么**：不伪造历史、不换皮、不自动替你点审批（不设「始终允许」）、
不逆向官方接口；CLI 不支持的（如原地答问）会诚实降级并说清楚。

## 兼容性声明

- 只验证过第三方 `doubao-cli` **0.23.x**（`Fullstop000/doubao-cli`，
  Termux/linux）。官方 `@bytedance/doubao-cli` 无 Android arm64 构建，
  装不上 Termux，不受支持。
- `sessions answer` 子命令在 0.23.3/0.23.4 不存在：补充信息默认保留问题、
  请去豆包 App 回答；可在浮条「更多」里打开「用新消息续答」，
  把回答当作新一条消息送出（新开一轮，语义不同，慎开）。
- CLI 更新后 argv/回执契约可能漂移；出问题时先跑 `doubao-gui diag`，
  它会把「代码版本 ≠ 线上版本」和 CLI 状态摆出来。

## 三步装上

前置：Termux 里 `doubao` 已登录（`doubao headless login --profile termux`）。

```bash
# 1) 起服务：自建前端页 + 桥接接口共用 8989 一个端口
doubao-gui start
```

启动完会直接把**注入要用的东西**打在屏幕上（token 已内嵌，整行复制即可，不用再手填）：

```
—— 注入（二选一）——
① 手机 Chrome：书签栏新建书签，网址粘下面这一整行（token 已写好，别再手改）：

javascript:(function(){if(window.__DBG_BRIDGE_VER__)return;var t='c084…';var s=document.createElement('script');s.src='http://127.0.0.1:8989/api/web/bridge.js?t='+encodeURIComponent(t)+'&_='+Date.now();s.onerror=function(){alert('没加载上：确认 8989 有服务、token 对')};document.documentElement.appendChild(s)})()

   注意：Chrome for Android 不执行 javascript: 书签，点了不会有任何反应。
   手机请用 ②，或换 Kiwi / Firefox。
② 用户脚本（自带 token，刷新也在，推荐）：
   http://127.0.0.1:8989/api/web/userscript?t=c084…
```

```bash
# 2) 选一种注入
#    ② 用户脚本：浏览器打开上面那条地址 → 装进 Tampermonkey（Kiwi / Edge / Firefox / Quetta 都行）
#    ① 书签：把启动时打印的那一整行粘进书签的网址栏（桌面 Chromium 系可用）

# 3) 打开 https://www.doubao.com
#    左下角出现状态条、右上角有 js 0.1.46 小字，就是接上了
```

想单独再看一次 token / 书签 / 脚本地址：

```bash
doubao-gui bridge
```

### 手机 Chrome 的书签该填什么

就是 `doubao-gui start` / `doubao-gui bridge` 打印的那一行，整行照抄，一个字都别改：

```js
javascript:(function(){if(window.__DBG_BRIDGE_VER__)return;var t='<你的 token>';var s=document.createElement('script');s.src='http://127.0.0.1:8989/api/web/bridge.js?t='+encodeURIComponent(t)+'&_='+Date.now();s.onerror=function(){alert('没加载上：确认 8989 有服务、token 对')};document.documentElement.appendChild(s)})()
```

三条必须知道的：

- **Chrome for Android 不执行 `javascript:` 书签**，粘进去只会被当成普通网址（或直接搜索/下载）。手机上真正能用的是 Tampermonkey 用户脚本（上面 ②），或 Kiwi / Firefox for Android。
- **书签只在当前这次页面加载里有效**。刷新、或跳会话导致整页重载之后要再点一次；用户脚本不受这个限制。
- 以前那版书签要 `prompt()` 填 token，手写时很容易把引号写成 `%27`，拼出来的 URL 是坏的、点了没反应。现在这一行是启动时拼好打印的；`window.__DBG_BRIDGE_VER__` 已存在就直接返回，连点几次不会重复注入。

### 注入端做什么 / 不做什么

做：

- 接管官方输入框的发送（回车 / 发送按钮），把文本、模型、推理档位、附件路径转给本地 `/api/web/send`
- 运行中把发送按钮换成停止，走 `/api/web/stop`
- 出现审批时弹自己的确认条（允许一次 / 本轮都允许 / 拒绝），走 `/api/web/approve`
- 左下角常驻状态条：CLI 版本、往返延迟、profile、当前阶段、run 尾号
- 服务没起时缩成小条：一键复制启动命令、填 token、1.2 秒一次自动重连

不做：

- 不伪造聊天历史，不改官方 DOM 结构，不换皮
- 不接管登录（页面该登就登，CLI 该登就登）
- 不把 cookie 互相灌（`sessionid` 是 HttpOnly，JS 写不进去）

---

## 端口与接口

`start`（页面 + 桥接）和 `serve`（只有桥接）都监听 **127.0.0.1:8989**，同一时间只能有一个实例：

```bash
doubao-gui start                       # 页面 + /api/web/*，8989
doubao-gui serve                       # 只有 /api/web/*，还是 8989
DOUBAO_GUI_PORT=8766 doubao-gui start  # 换端口
python3 server.py --port 9001 --idle-exit 300
```

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/web/ping` | 免 token 探活：`version` / `script` / `siblings` / `tokenRequired` |
| GET | `/api/web/userscript?t=` | 下载内嵌 token 的用户脚本 |
| GET | `/api/web/bridge.js?t=` | 直接下发脚本（书签用） |
| GET/POST | `/api/web/state` | 浮条要的精简状态（需 `X-Doubao-Bridge`） |
| POST | `/api/web/send` / `stop` / `approve` / `resume` / `switch` / `config` / `attach` / `intent` | 发送、停止、审批、续等、切会话、改配置、接入会话、换一次性令牌 |
| GET | `/api/web/audit` | 最近 50 条发送审计 |

CORS 只对 `/api/web/*` 回显 Origin，允许 `Content-Type`、`X-Doubao-Bridge`、`X-Doubao-Bridge-Source`、`X-Doubao-Bridge-Inst`，并带 `Access-Control-Allow-Private-Network: true`。

---

## 失败要说出来，浮条要能挪（0.1.47）

**CLI 自己的失败现在会显示在浮条上。** 以前 `role:"error"` 只写进 `sessions/<cid>.json`，页面上只剩“没发出去”，原因得去翻文件。现在 `_finish` 把错误记进 `session.last_error`，`/api/web/state` 多一个 `lastError: {text, at, cid, runId}`，浮条红条直接写“本机 CLI 这一轮失败：……”，带「重填」（把那句放回输入框，不自动发）和「知道了」。

典型的一条就是模型名：

```
本机 CLI 这一轮失败：unknown model · doubao: unknown model "person-deepseek-v4-1-flash-261017".
Available models: 自动, 豆包 2.1 Lite, …, DeepSeek V4.1 Flash, …
```

根因是官方页面的模型菜单给的是内部 `model_item_key`（`person-…` 这种 slug），CLI 只认显示名。**0.1.48 起这条路径已经堵死**：网页给的 key 不在 CLI 名单里就不再透传，服务端也不收，`--model` 只在名字确实存在时才拼。

**浮条可以拖到任意位置。** 拖标题栏即可，位置存在 `localStorage['dbg.bridge.pos']`；拖过之后不再吸附官方输入框（否则会来回跳），同时把被藏起来的官方输入框还原，避免“框被拖走了、原地也没法打字”。双击标题栏复位，或在控制台 `localStorage.removeItem('dbg.bridge.pos')` 后刷新。

## 模型下拉：只有默认、person-… 怎么办（0.1.48）

下拉里那一列名字来自本机 CLI（`doubao models --json`）。三件事在 0.1.48 一起修了：

- **以前只能选「默认」**：`models` 要连网页会话，经常失败，而 `/api/web/models` 失败时直接回空列表，前端就只剩「默认」。现在失败会把原因带出来，并**回退到上次成功的清单**（`config.models_cache`，成功即写），下拉照样能选，边框变黄、悬停写清原因。
- **选「默认」不再等于什么也没做**：以前空值被当成“没传”，config 里的脏 slug 原地留着，于是继续报 `unknown model`。现在浮条发送会显式带 `model: ""`，服务端据此把 `config.model` 清空，`--model` 从此不出现。
- **脏值不再伪装成模型**：config 里那个 `person-…` 会以红字、**不可选**的 `⚠ … · CLI 不认` 出现在下拉顶部，一眼就知道是谁把上一轮搞挂的；选「默认」或任意真模型即可。

服务端另有两道闸：`person-` 开头的值、以及名单非空但不在名单里的名字，都不会变成 `--model`；被忽略的那次回执带 `modelIgnored`，浮条会提示“已忽略”。

## agent 多轮不被打断（0.1.51）

审计只管「页面 → 本机提交聊天」这一条路，agent 自己的多轮（CLI 里 `--wait` 跑的那些）根本不经过它。真正会掐断多轮的是四个防重/防误触机制，0.1.51 全部收窄：

- **不再按「90 秒没输出」顶掉正在跑的一轮**。agent 一次工具调用、一段长思考安静几分钟很正常；以前任何一次页面发送都可能把它 terminate 掉。现在只有**卡在审批**（等你点允许）或用户显式点**强制接管**才会替换。
- **`inst-not-live` 窗口 30 秒 → 120 秒**，并在 `visibilitychange` 回到前台时立刻 ping。手机锁屏后 Chrome 把定时器节流到分钟级，回来点发送不会再莫名其妙被拒。
- **同文拒发 120 秒 → 15 秒**，且带 `force` 放行。这条本来只为挡「页面没拿到流后自动重发」，不该长到吃掉「继续」「再试一次」这类短指令。
- **停止只认当前会话**。以前 URL 里带 `stop/cancel/abort/interrupt` 就顺手停本地，页面取消别的任务会把这一轮砍断；现在要请求里带当前 `cid`（或完全不带会话号）才认。
- **保活流按 `timeout` 走**。以前写死 10 分钟，`timeout=1800` 的长任务会被我们自己的假流先掐断，页面以为失败又去刷新状态。现在 `timeout + 60s`，上限 1 小时。

**云端通讯不动**：不满足接管条件（无手势 / 探针模式 / 桥接离线）时，`fetch` 原样 `rawFetch.apply(...)` 放行给官方；我们只旁观、不改写响应，也不消费原始流（`res.clone()` 读副本）。

## 「更多」里每项都能点 ? 看用途（0.1.63）

之前抽屉里只有「工作区 / 超时 / 项目 / MCP / 附件 / JSON / 技能 / 企业知识 / profile」几行字，留空是什么、填了会发生什么，全靠猜。

现在每项标签后面有个 `?`，点一下就在抽屉里展开一段说明（再点收起），换一项说明跟着换；桌面端也可以直接 hover 看 `title`。

- 工作区：CLI 执行命令的当前目录，agent 相对路径的根；留空 = 启动目录。
- 超时：每一轮 `--wait` 最多等多久；超时标成“卡住”，可续等，不自动重发。
- 项目：`--project`，让 agent 在指定项目的规则里干活。
- MCP：逗号分隔的 MCP 服务，开启后能调外部工具。
- 附件：本机绝对路径（不支持页面上传）。
- JSON：填 schema 就要求结构化回复（`--expect-json`）。
- 技能 / 企业知识：对应 CLI 的 `--skills` / `--enterprise` 开关。
- profile：多账号/多环境配置名。

## 脚本怎么更新（0.1.62）

以前用户脚本没有 `@updateURL`，Tampermonkey「检查更新」永远说没有新版本——于是页面跑的还是旧脚本，看起来像代码没生效（0.1.61 那个输入框消失的问题，如果脚本没更新就永远好不了）。

现在 `/api/web/userscript` 下载下来的脚本头部会带上：

```
// @updateURL    http://127.0.0.1:8989/api/web/userscript?t=<token>
// @downloadURL  http://127.0.0.1:8989/api/web/userscript?t=<token>
```

Tampermonkey → 该脚本 →「检查更新」即可升到当前服务版本，不用重装。

另外，状态里 `version`（服务端）和脚本自报的 `SCRIPT_VERSION` 不一致时，浮条会提示一次：

```
脚本 0.1.60 ≠ 服务 0.1.62：请更新用户脚本
```

看到这句就说明：页面行为对应的不是这份代码。

## 写文件走 ```write 块：原子落盘 + sha1，长任务读写编辑闭环（0.1.86）

0.1.85 把「读」做通了（文件走原生附件一次读完）。但「写」还停在模型手写 heredoc 的老路：
引号、`$`、反引号全靠猜，写完成不成功只能看 `exit=0`，内容对不对没有校验——这是长上下文
「读写编辑」闭环里最后一块短板。

0.1.86：

- 协议多一种代码块，第一行目标路径、之后是完整内容：

  ````text
  ```write
  src/app.py
  import os
  print(os.getcwd())
  ```
  ````

- `extract_write_blocks()`：相对路径按 workspace 解析，允许绝对路径；跳过空路径 / 空正文；
  同一路径只写一次（保守丢弃重复，避免两个块互相覆盖产生歧义）；一次最多 8 个。
- `write_files()`：先写 `.tmp` 再 `os.replace` 原子落盘，自动建父目录，返回
  `sha1 + lines + bytes`——写完能校验，不再有「exit=0 但内容错了」的盲区。
- 回灌固定按 **写 → 执行 → 读** 顺序：先落盘，命令才能验证刚写的文件，最后把产物
  用附件读回。顺序写在协议里，模型按这个心智组织。
- 回灌结果头加 `本机回灌 #N · HH:MM:SS`，`#N` 是会话级只增序号；旧结果重放时
  N 和秒数对不上，一眼能认出来（0.1.86 前重放过一次旧的 fib 输出，这次顺手堵上）。

边界：`write` 块正文里不能出现 ` ``` `（会提前终止块）；要写含代码围栏的文件，走下面
0.1.88 的 `fetch` 块。`write` 是整文件覆盖，不支持行内补丁；增量修改先 `read` 全文、
改完整体 `write` 回去。

## 改文件走 ```apply 块：只传差异，失败不动文件（0.1.90）

真机量出来的：`core.py` 2795 行 / 126 KB，一次 `read` 附件读完没问题，但**整份写回去不行**——
文件里有 21 处三连续反引号，会把 `write` 块提前终止。带代码围栏的源码，`write` 这条路根本走不通。

0.1.90 补的是差异通道：

````text
```apply
--- a/app.py
+++ b/app.py
@@ -1,2 +1,2 @@
-value = 1
+value = 2
 print(value)
```
````

- `extract_apply_blocks()`：认 `apply` / `patch` / `diff` 三种标记，按顺序取，含 NUL 的块直接丢。
- `apply_blocks()`：**先预检后落盘**，预检失败原样回报，文件一个字节都不动。
- 顺序变成 **写 → 取 → 改 → 执行 → 读**：diff 要打在取回的文件上、赶在跑测试和读产物之前。
- 协议补一句：块里不要出现三连续反引号，要整份写含围栏的文件改用 `fetch`。

传输量从此只跟改动大小有关，跟文件多大无关。

## apply 的判定归位：不看有没有 `.git`，只报实测（0.1.91）

0.1.90 用 `workspace/.git` 是否存在决定走 `git apply` 还是 `patch`。这是借来的稳：
同一个工作区，删掉一个跟代码无关的 `.git`，同一个补丁的手感就变了。实测两种判法结论相反：

```text
git apply --check  →  error: patch does not apply         (拒绝)
patch --dry-run    →  Hunk #1 succeeded at 1 with fuzz 1  (通过，打到别处)
patch -F0          →  Hunk #1 FAILED                      (拒绝)
```

`patch` 默认允许 2 级模糊，上下文对不上也能硬挪。所以 0.1.91 收敛成一条路：

- **只看有没有 `git` 这个程序，不看是不是仓库**。`git apply` 不要求 cwd 是仓库，cwd 就是根；
  在非仓库目录实测 `--check` 与真打都正常。
- 没有 git 时才退回 `patch -p1 --batch --forward -F0`：零模糊度，和 git apply 一样严格，
  只是多文件时不保证原子；真失败会实测出哪些文件已被改动。
- **基址由 diff 自己决定**：`apply_bases()` 给出「工作区 → 代码目录 → 家目录」，
  `pick_apply_root()` 按 target 存在性打分选（文件存在 2 分、父目录存在 1 分，同分取靠前的）。
  于是 `--- a/core.py` 能直接改项目本身，`--- a/relay-handoff/x.txt` 仍落在工作区。
- **回灌只报实测**：落盘后重算每个 target 的 sha1，写「旧 → 新（字节, 行数）」，
  删除写「已删除」、新增写「新建」。不再复述补丁里写了什么。
- 删除也能报准：`+++ /dev/null` 时从 `--- a/path` 取文件名。


## 状态卡住自愈 + SSE 空流按状态关闭（0.1.90）

两个真机上反复出现的症状，根因都在「状态没人收尾」：

1. **界面卡在「接管中」，不刷新不恢复**。快照里 `status` 还是 running/approval，
   但 CLI 进程早没了。现在快照多一个 `runnerAlive`，前端 `reconcileTurn()` 连着两轮
   看到 `runnerAlive === false` 就调 `POST /api/web/recover`（内部只做 `clear_stale()`，
   **不杀任何进程**），收尾后自动重绘。
2. **官方页面一直显示在生成，最后那条回复不落地**。接管后返回的 SSE 空流以前要等
   `timeout + 60s`（默认 11 分钟）才关，官方前端就一直以为这轮没结束。现在 `emptyStream()`
   盯本地状态：先见到 running/approval，再落到 idle/done/error 就**立刻关流**；
   从没见到 running 也给 6 秒缓冲后关。`cap` 定时器只作兜底。
3. **接管请求本身挂死**。`setTakeover()` 加了 20 秒看门狗：没回音就放开输入并提示可以重发，
   不会永远停在「接管中」。

## 同轮产物的 read 不再静默丢失（0.1.89）

0.1.88 在真机上跑四段验收（`write` + `fetch` + `run` + `read`）时暴露了一个洞：
`read` 指向本轮 `run` 刚生成的文件，回灌里**既没有附件、也没有任何提示**。

原因在 `extract_read_paths()`：它在**解析阶段**就用 `os.path.isfile()` 过滤，
那一刻本轮产物还不存在，候选直接被扔掉，附件逻辑整段跳过。所谓「写 → 取 → 执行 → 读」
只体现在执行顺序上，解析仍然提前。

0.1.89 把读路径拆成两步：

- `extract_read_paths(..., require_exists=False)`：解析只收候选，不做存在性判断；
  回灌是否触发、标签里算几个文件，都按候选算。
- `filter_readable()`：等写 / 取 / 执行都跑完，再确认候选还在不在、是不是普通文件、
  有没有超过 100 MiB。确认通过的才挂 `--attach`。
- 确认不上的不再静默，回灌里明写 `没附上（本轮执行后仍不存在 / 超过 100 MiB）：xxx`。

这个顺序是有意的：`read` 的语义就是「这一轮做完之后，把产物带回去」，而不是
「发消息那一刻已经把文件准备好」。

## 大文件走对象存储短链：```fetch 块（0.1.88）

`write` 能搬文本，但搬不动三样东西：含代码围栏的正文、二进制、几 MB 的包。硬塞进消息
要么截断块，要么把回灌撑爆。

0.1.88 补的是通道，不是容量——云端把文件放进平台对象存储，消息里只留短链：

````text
```fetch
https://aka.doubaocdn.com/s/xxxx  docs/a.zip  sha1=...
```
````

- 短链 `aka.doubaocdn.com/s/<token>` **匿名可下**，302 跳到 `p26-flow-sign.byteimg.com`
  的签名地址，实测 `x-expires` 约 7 天。云主机拿 2093 字节随机二进制（含 `$`、反引号、
  中文、`%`、`{}`）走了一遍，下载后 sha1 与源文件逐字节一致。
- 反过来不行：imagex 的 `uri`（`tos-cn-i-xxx/...`）直接拼域名请求是 403，签名要服务端
  密钥；CLI 全库也搜不到 `doubaocdn` / `share` / `download` 任何下载入口
  （`automation.mjs:217 publicAttachments()` 只留 `{name,size,type}`）。所以本机→云端
  仍走 `--attach`（它本身就是 imagex 分片上传），云端→本机才用短链。
- `extract_fetch_items()`：一行一个 `URL [目标路径] [sha1=...]`，按 shell 词法切分
  （路径带空格就加引号）；目标路径可省，省了取 URL 的文件名；只认 http/https；同 URL 去重；
  一次最多 8 个。
- `fetch_files()`：`urllib` 边下边算 sha1，先写 `<目标>.relaytmp` 再 `os.replace`。
  网络失败、超限（100 MiB）、sha1 不符，都**不动目标文件**并当场删临时文件——半截文件
  比没下更糟。
- 顺序变成 **写 → 取 → 执行 → 读**：下载来的脚本/数据必须赶在这一轮执行之前到位。

同一版收口的三处毛刺：

1. `write` 默认给正文补一个收尾换行，`lines` 改成真正的换行个数，跟 `wc -l` 对齐
   （之前 `lines=31` vs `wc -l=30`，git 还提示 `No newline at end of file`）。
   要逐字节还原结尾无换行的文件，把 `write_trailing_newline` 关掉。
2. 协议里 NONCE 示例从 `$RANDOM` 换成 `$$`（Termux 的 `sh` 里 `$RANDOM` 是空的，
   真机跑出过 `NONCE=-1796556084`）。
3. 中间文件统一 `.relaytmp` 后缀，会话首轮回灌时清掉 6 小时前的残渣（只认自己的后缀、
   最多往下两层），不再跟用户的 `*.tmp` 混在一起。

## 读文件走原生附件：一次读完，不再 4000 字一段（0.1.85）

0.1.83 的 `exec_relay` 把耗时从 13 分半压到 25 秒，但**读**这件事一直没解：
回灌输出写死 `EXEC_RELAY_OUTPUT = 4000` 字符，模型要读一个一千行的 `core.py`，
得自己算 `sed -n '1,120p'` 的范围，来回十几次，还经常读丢。

根因不是截断值太小，是**通道选错了**——把文件当文本搬，永远受消息长度限制。

CLI 其实有原生附件通道。查了 `doubao-cli@0.23.4` 源码：

```js
// headless.mjs:427 —— 在 runtime 分支之外，cloud 也走这里
const attachmentBlocks = options.attachments?.length
  ? await uploadHeadlessAttachments(client, await resolveAttachmentFiles(options.attachments), remaining()) : [];
const body = completionBody({ conversationId, message, mode, goalId, model, reasoning,
                              taskContext, localTaskParam, attachmentBlocks });
```

`uploadHeadlessAttachments` 是 `applyImageUpload → uploadTos(5 MiB 分片) → commitImageUpload`，
**纯 HTTP，不需要浏览器**；`resolveAttachmentFiles` 没有扩展名白名单（未知类型回落
`application/octet-stream`），单文件 100 MiB、单次 50 个。所以 Termux 上没 Chrome 也能传。

0.1.85：

- 协议多一种代码块，模型给路径就行：

  ````text
  ```read
  core.py
  src/app.mjs
  ```
  ````

- `extract_read_paths()` 宽松解析：一行一个，允许引号/反引号，相对路径按 workspace 解析；
  不存在、是目录、超过 100 MiB 的直接丢掉（宁可少传，也不要让一个写错的路径把整轮打死），
  去重后最多 8 个；
- `_relay_worker()` 先把命令跑完，再把路径塞进 `config["attach"]`，下一次回灌自然带上
  `--attach`（`build_send` 已有这条拼装），附件正文原样进上下文；
- 附件只作用于这一条回灌消息：发送后清空，**发送失败也清空**，避免下一轮带着旧附件偷跑；
- `read` 和 `run` 可以同时出现，结果与附件合并成一条回灌。

边界：附件是**整个文件**，不支持行范围；要截取片段仍然用 `run` 块 + `sed`。
附件内容进的是模型上下文，不进 workspace，所以不会污染工作区。

## 一句话也卡到超时：整轮压根没启动（0.1.82）

真机现象：发一句「运行 date」，页面显示已发送、浮条一直是「执行中」，
等到 `--timeout` 到点，回执写 `status: unknown / error: timeout`。
看着像推理慢，实际上**一条命令都没派发**。

证据不在回执里，在 CLI 的 runtime journal（`cli-*.json`）：

```
error_code: PERMISSION_DENIED
error_message: Permission approval is required for workspace changes.
error_code: PARTIAL_FAILURE
error_message: 4 of 14 operations failed
```

CLI 每轮开头会为自己的运行脚手架（`.sessions/<cid>/agents/<aid>/` 下的
trajectory / MEMORY.md / board.md / findings.jsonl / scratch / tool-results …）
逐个问审批，首次一轮 14 条。没有及时获批的操作直接被拒，
`workspace_ready = false`，这一轮连任务都没建，只剩 `--timeout` 在数。

三处叠加：

1. `is_internal_apply` 只拿 `(…)` 里的整串名字去比对集合。CLI 有时给的是
   带路径的目标（`.sessions/…/MEMORY.md`），永远命中不了，于是脚手架写入被
   当成「你的文件」弹出来问人；
2. 页面只有一个审批槽，`[y/N]` 又只在缓冲区**末尾**匹配。一批提示连着刷出来时
   只有最后一条能被看到，前面的没人答；
3. `cli_timeout()` 对 FullAccess 直接返回配置值。但 FullAccess 起手也要人点一次
   `Enable FullAccess for this turn`，配置成 150 秒时这口钟全被审批吃掉。

0.1.82：

- `is_internal_apply` 认路径：取 basename、认脚手架目录前缀、认 `.sessions/`；
- 审批按「终端里出现过几条 `[y/N]`」记账，不再只认末尾一条；一次点击把当前
  所有未答的提示按顺序答完（上限 16 条，防止终端重绘重复计入）；
- `auto_approve_internal` 默认开：脚手架不再问人，真正的文件/命令照旧问；
- `cli_timeout()` 对所有权限模式都套 `APPROVAL_TIMEOUT_FLOOR`（900 秒）保底；
- 收轮时如果尾巴里有 `operations failed` / `approval is required for workspace
  changes`，直接说明「这一轮没有启动 · 工作区审批没跟上（N of M operations
  failed）」，不再统一显示成「CLI 超时」。

排查口径：再遇到「发出去了但一直不动」，先看最新 journal 有没有
`PERMISSION_DENIED` / `PARTIAL_FAILURE`——有就是审批没跟上，没有才去查网络和模型。

## 补充信息可选「新消息续答」+ 安装器默认分支修正（0.1.79）

- `sessions answer` 在 0.23.3/0.23.4 确实不存在（云主机复核）。0.1.79 起
  浮条「更多」新增「补充」选项：默认「保守」保留问题回 App 回答；
  选「用新消息续答」后，答问失败会自动把你的回答作为新一条消息发给
  agent（新开一轮，不回原地续等）。默认关闭，属显式选择。
- install.sh 默认分支从 main（停在 0.1.48）临时改到 **feat/login-ui**，
  一键安装不再拿到 19 个版本前的旧代码；用户确认合并主线后改回 main。
- README 新增「这是什么（3 分钟版）」与「兼容性声明」，配套 docs/REVIEW.md。

## CORS 白名单 + CI 全量 + 审查报告（0.1.78）

- CORS 从「回显任意 Origin」收紧为白名单：只给 `*.doubao.com` 与本机
  管理页发跨域头，别的网站即使能摸到 127.0.0.1 也读不到响应
  （0.1.78 起，冒烟已验证 doubao.com 放行、evil.com 拒绝）。
- CI 的 test.yml 补跑 `tests/run_tests.py`（全量单测）与 `tests/dom_check.py`
  （无 chromium 自动跳过），不再只跑零散脚本。
- 新增 `docs/REVIEW.md` 全项目审查报告：功能矩阵、闭环链、安全项、
  对外开源前的缺口清单（首条：安装器默认 main 分支落后 19 个版本）。
- README 顶部新增「运维铁律」：工具级规则，随仓库发布、不依赖任何会话记忆。

## 页面脚本自报版本 + 浮条审计弹窗（0.1.77）

### 为什么前端一直不弹审计
0.1.74 起服务端就有 `/api/web/audit` 和 sendAudit，但前端没接任何按钮——
页面上看到的「审计」入口不是桥接脚本画的，所以点了永远没反应。0.1.77
把入口补齐：浮条新增「审计」按钮，点开是底部弹窗，直接列出最近
12 条发送审计（accepted / rejected busy / …）和动作留痕
（send / allow / stop / resume / force），带刷新。

### 页面在跑哪一版，命令行就能查
脚本每次请求带 `X-Doubao-Bridge-Ver`（CORS 已放行），服务端记录：
- `doubao-gui diag` 的「页面」行会标 `js 0.1.7x`；落后于服务时
  另起一行 `⚠ 脚本` 提示刷新页面 / 更新用户脚本；
- `doubao-gui state` 新增 `pageScript 0.1.7x · Ns 前轮询` 一行；
- 不带版本头的请求（curl / diag 自己的探测）不再冒充「页面还活着」，
  `diag` 的「页面 0s 前」观察者效应修复。

## 界面一直显示旧版：「接管中·上次失败」挂住（0.1.76）

真机 0.1.75 一轮后用户报告：重启服务后页面还是「接管中·上次失败」、
发送提示「这条没发出去」。审计其实已经写得很清楚——两条都是正常行为：

```
10:37:24 accepted userscript '开始真机测试'
10:37:36 rejected busy     '开始真机测试'   ← 上一轮没结束，拦下（守卫按设计工作）
10:41:44 accepted userscript '现在JS前端状态…'  ← 这条其实发出去了
10:41:52 rejected busy     '现在JS前端状态…'
```

「接管中·上次失败」是 0.1.72 的行为：失败标记挂满 5 分钟；0.1.73 起
发送成功就清除。**页面还显示旧行为 = 注入的脚本还是旧版**——重启服务
不会热更新已经注入的脚本（`window.__DBG_BRIDGE_VER__` 会挡住二次注入）。

0.1.76：

- 每次轮询都比对「注入脚本版本 vs 服务版本」，不一致时浮条常驻红条
  「请更新用户脚本……刷新页面并重新注入」，状态栏也标 `脚本旧 0.1.7x→0.1.7y`；
- 新增 `doubao-gui state`：真机一条命令看全量状态
  （status/phase/runId/审批/actions/sendAudit/logs tail），不用再手拼 curl；
- 用法提示补上 `state` 一行。

## bridge_state 漏字段：页面根本看不到诊断信息（0.1.75）

复查发现 0.1.73/0.1.74 把 `idleFor` / `logTs` / `approvalCount` / `actions`
只放进了 `snapshot()`，而**页面轮询走的接口用的是 `bridge_state()`**——
真机上浮条拿不到这些字段，「静默 Ns」「第 N 次审批」「动作留痕」全是摆设。

0.1.75：

- `bridge_state()` 补齐：`approvalCount`、`actions`、`logTs`、`lastOutput`、
  `idleFor`、`timeoutEffective`、`autoApproveInternal`；
- 回执 `status=cancelled` 的优先级提到 `error` 字段之前——回执同时带
  `error=timeout` 时不再掉进「超时自动续等」，续等一次又拿一次 cancelled 的空转；
- `_schedule_auto_resume` 的续等拿到 cancelled 时直接收口成「已取消」，不停在
  「断线需接管」装还在跑；
- 被 busy 拒发的第二条消息也进 `sendAudit`（带 run 尾号），`state` 里的审计
  从 3 条扩到 12 条，方便还原「这一轮到底被谁取消」；
- `switch` / 新会话同步清 `log_ts`，日志时间戳不会再串会话。

## 一轮连问 12 次审批，然后整轮被取消（0.1.74）

真机 0.1.72 那一轮：`state.logs` 里连着 12 条
`Approve local.workspace.apply: ensure_dir/write_file (...)`，`y` 全回上了，
最后回执却是：

```
"accepted": true, "status": "cancelled", "tasks": {"total": 0, ...}
```

`tasks.total = 0` 说明它连任务都没开始——这 12 个 `board.md` / `findings.jsonl` /
`briefing.md` / `assignment.md` / `scratch` / `tool-results` / `socket` /
`scripts` / `states` / `poll-monitors` 全是 CLI 自己的运行脚手架，不是你要的文件。
`timeout` 有 900 秒保底、从 models 到取消只隔 30 秒，所以**不是超时**，
是被显式取消（最可能是期间又发了一次、走了「强制接管」，把上一轮杀了）。

0.1.74：

- `INTERNAL_APPLY_NAMES` 补齐到真机观测到的全部名字；
- 审批弹窗对记账类多一个按钮「记账以后都放行」，点了写 `auto_approve_internal`，
  以后只有真正的文件/命令操作才问你（默认关，`diag` 能看到开关）；
- `state.actions` 记录最近 20 个动作（`send:send`、`force-takeover`、`stop`、
  `resume`、`allow:once|turn|internal`），下一个「到底谁把它掐了」不用再猜；
- `canResume` 在 `cancelled_run` 上直接为 false，不给死轮次留「续等」按钮。

## 「接管中·上次失败」到底卡没卡（0.1.73）

真机点完「本轮都允许」后，浮条写着「接管中·上次失败」，人不知道是这轮卡住了、
还是上一轮留下的标记。之前只有一句状态相位，没有任何「它还在动」的证据。

0.1.73：

- `state` 新增 `idleFor`（running/approval 时距上一次有输出的秒数）、
  `lastOutput`（最后一行输出原文）、`logTs`（与 `logs` 对齐的秒级时间戳）。
- 浮条状态栏在执行中额外显示 `静默 Ns`，超过 60 秒标 `⚠`；审批态不显示，
  因为「等你点」本来就该静默。
- 抽屉里的输出面板改成带 `HH:MM:SS` 的最近 10 行，点一下展开到 40 行；
  第一行写清「等你点审批 · 第 N 次 · 静默 Xs（正常）」或「最近输出 N 行」。
- 发送成功后清掉「上次失败」标记（以前挂满 5 分钟），不会再误报当前轮失败。

## 审批都点了，整轮却「卡住」（0.1.72）

真机第二次重测：四个审批弹窗都成功弹出来、都点了允许，然后整轮没了。
`diag` 只留一句 `命令退出码 1（没有输出）`，`pgrep` 里已经没有 `doubao headless`。

原始日志把真相写得很清楚：

```
Approve local.workspace.apply: write_file (trajectory.jsonl) ... ? [y/N] y
Approve local.workspace.apply: ensure_dir (memory) ... ? [y/N] y
Approve local.workspace.apply: ensure_file (MEMORY.md) ... ? [y/N] y
Approve local.workspace.apply: ensure_dir (attachments) ... ? [y/N] {
  "status": "unknown", "error": "timeout",
  "message": "The operation was aborted due to timeout"
```

三个问题叠在一起：

1. **CLI 的 `--timeout` 是从拉起就开始数的硬中止，人看审批的时间也算在里面。**
   配置里当时是 150 秒，四个审批还没点完，第四次刚弹出、CLI 自己就超时把整轮中止了。
2. 中止之后桥接照常去 `sessions wait`，CLI 回 `{"status": "cancelled"}`、退出码 1。
   旧逻辑看到「退出码非 0 且没有 error 字段」，就编了一句
   `命令退出码 1（没有输出）`，把「整轮被取消」这个真正的原因盖掉了。
3. 每轮开头 CLI 要给自己的记账文件（`trajectory.jsonl` / `memory` / `MEMORY.md` /
   `attachments`）各问一次审批。这些不是用户的文件操作，却要连点四次，
   白耗上面那口超时的钟。

0.1.72：

- 非 `FullAccess` 模式下 `--timeout` 有保底 `APPROVAL_TIMEOUT_FLOOR = 900` 秒，
  配置写 150 也按 900 跑（配置更大则按配置）。`diag` 会把两个值都打出来：
  `timeout  150  →  实际 900（审批模式保底，等审批也算时间）`；`state.config`
  多一个 `timeoutEffective`。`FullAccess` 没人参与等待，仍按配置原值。
- 只要读到了 JSON 回执，就不再因为退出码非 0 编「没有输出」；
  `status=cancelled` 单独一条：状态 `error` / 阶段 `已取消`，并说明是 CLI 超时
  中止、直接重发即可。
- 被取消过的 runId 记进 `cancelled_run`，对它点「续等」会被明确拒绝
  （续等只会再拿一次 cancelled），而不是让人对着死轮次反复等。
- 审批对象新增 `internal`（是不是 CLI 自己的记账文件）和 `ordinal`（本轮第几次）；
  弹窗据此显示「本轮第 N 次审批」和一句说明，建议点「本轮都允许」一次放行完。

## lastError 只剩一个 `y`（0.1.71）

真机 `diag` 出现过：

```
status    error
lastError {'text': 'y', 'at': ..., 'runId': ...}
```

`y` 不是错误，是桥接自己往 PTY 里写的审批回执被终端回显了。进程非零退出后，
旧逻辑取 `raw_err` 的最后一行当错误，正好拿到 `y`，真正的报错被挤掉。

0.1.71：

- `meaningful_tail()` 先丢掉纯回显行（`y`/`n`/`yes`/`no`/`是`/`否`），
  再优先挑带 `doubao:` / `error` / `失败` / `unknown model` 的行；
- 非零退出时错误写成 `退出码 3 · doubao: ...`，没有可读行就写
  `命令退出码 3（没有输出）`；
- `lastError` 增加 `exit` 和 `tail`（最后 6 行），以后不用再猜。

## 「本轮都允许」被写进配置，审批从此静默（0.1.70）

真机实测抓到的：配置里出现了

```
"auto_approve": ["*"]
```

于是 CLI 每次 `Approve ...? [y/N]` 都被桥接自动回了 `y`，页面弹窗一次都没出现。
日志里能直接看到：

```
Approve Bash: command: ... echo ok > approval-test.txt ... [y/N] y
```

根因是 `approve(scope="turn")` 把 `["*"]` 写进了 `self.config`，而这一轮里任何一次
`save_config`（发消息、学模型、记会话）都会把整个 dict 落盘。那一轮若没正常收尾，
`_finish` 里的回滚就跑不到，`["*"]` 永久留在配置里——下一轮、重启之后继续静默放行。

0.1.70 改法：

- 「本轮都允许」只记内存 `Session.turn_allow_all`，`_finish` 和下一次 `send` 清掉；
- `approve()` 不再碰 `config["auto_approve"]`，也不再有 `save_config`；
- `load_config()` 见到 `"*"` 直接剔除（清历史毒值）；
- `snapshot()` 暴露 `autoAllowTurn`，页面能显示「本轮已全部允许」；
- 顺带把「上一轮还没结束」的提示写清楚：带 `run` 尾号，并指明三个动作
  （等 / 停止 / 重发强制接管）。

## `diag` 里加一行「页面」（0.1.69）

真机实测时最常问的是「页面到底连没连上」。服务端只记录最后一次请求的 UA 和时间，
所以 `diag` 现在直接打：

```
页面          2s 前还有请求 · Mozilla/5.0 (Linux; Android 14; ...
```

`还没有页面连上来` 就说明脚本没注入、被 Tampermonkey 停用、或者标签页被彻底冻结。
另外清掉了 `_list_models` 末尾一段永远执行不到的兜底代码（在 `return` 之后）。

## 真机实测：`doubao-gui probe`（0.1.68）

不用截图、不用开 DevTools，一条命令把 8989 的只读链路走一遍：

```
doubao-gui probe                # ping / state / models?force=1
doubao-gui probe --watch 120    # 之后两分钟里你在页面点发送，它记录每次状态迁移
```

输出是逐行 JSON，可以直接贴回来定位卡在哪一步。`--watch` 只观测，**不会伪造 intent**：
发送仍然只认页面点出来的那一次（`X-Doubao-Bridge-Source: userscript` + 一次性 intent），
探测器拿不到也不需要这个权限。

## Termux 扫不到「谁占端口」（0.1.67）

真机 `doubao-gui diag` 出现过这种组合：`端口 8989 在听`、`进程 27022 (共 1 个)`，
但 `占端口 无`。原因是 0.1.65 的 `listener_pids()` 依赖读 `/proc/net/tcp` 再反查
`/proc/<pid>/fd`，Android 上这两步都可能被 SELinux 拦掉（或只对同 uid 的部分进程可见），
结果不是「没人占」，而是「查不到」。

现在 `diag` 在扫不到 socket 归属时会退化成按 cmdline 推定，并明确标注
`（扫不到 socket 归属，按进程推定）<pid>`；`status` 也沿用这条兜底。

同时修了两个由「端口被别人占着」引出的误导：

- `start` 发现端口在听但扫不到本项目的 `server.py`，直接说「端口已被别的进程占用」
  并提示 `doubao-gui stop|restart`，不再假装「已在运行」。
- `server.py` 改成**绑定成功后才把自己写进 `server.lock`**。以前先登记后 bind，
  端口冲突时这个没起来的进程也留在 lock 里，于是下次启动的日志会写
  「还有桥接服务在跑 pid=<自己>」，看着像两份服务互抢，实际只有一份。
  绑定失败时会直接点名：「占着这个端口的是已有实例 pid=…」。

## 路线确认：为什么必须有个「本机常驻进程」（0.1.66）

结论先说：`doubao-cli@0.23.x`（第三方，Fullstop000）是 **headless 客户端**，
`doubao headless capabilities --json` 里没有 service / daemon / register 任何一项，
每条命令都是一次性进程，跑完就退。它不能被豆包 App 当成「执行环境」选中——
App 的本地环境选择只认官方 CLI 那套 `--service-start` 注册。

官方 `@bytedance/doubao-cli@2.39.x` 确实有 `--service-start/--service-status/--service-stop`
（README 里叫「远程任务承接」），但它的产物只有 `linux-x64 / darwin-arm64 / win32-x64`，
**没有 Android arm64**，Termux 里装不上。所以「让 App 直接选手机环境」这条路，
卡在平台支持上，不是本项目能补的。

由此可选的形态只有三种：

| 形态 | 谁负责收消息 | 官方页面角色 | 代价 |
| --- | --- | --- | --- |
| A. 注入官方网页（当前） | 8989 桥 + 页面脚本 | 视觉 + 发送入口 | 一切都要挤过 DOM，模型清单/刷新/审批都脆 |
| B. 自建前端（8989 页面/PWA） | 8989 桥 | 只读展示，可不开 | 不像官方界面，但零 DOM 依赖 |
| C. 外部触发（分享面板/快捷方式/机器人） | 8989 桥 | 只读展示 | 发送不依赖页面状态，最稳 |

`doubao-gui diag` 从 0.1.66 起会直接告诉你 CLI 属于哪一类：

```
== CLI ==
路径      /data/data/com.termux/files/usr/bin/doubao
版本      doubao 0.23.4
原生服务  无（只有单次命令，需要本机常驻进程代收）
更新检查  {"current":"0.23.4","latest":"0.23.4"}
```

`原生服务 有` 才意味着 App 有可能直接选中这台机器；`无` 就必须保留 8989 常驻桥。

## `doubao-gui status` 显示两个 PID（0.1.65）

`setsid python3 server.py --port 8989` 起服务时，父进程会 fork 一次才 exec，
在那一瞬间父子两个 PID 的 cmdline 一模一样。0.1.64 及以前按 cmdline 扫 `/proc`，
就把两个都记进了 `gui.pid`，`status` 于是打印两行 PID（真机实测 20454 与 20515），
`stop` 也会照着幽灵 PID 补刀。

0.1.65 改成「谁占着端口问内核」：

- `listener_pids()` 从 `/proc/net/tcp{,6}` 找该端口的 LISTEN inode，再反查
  `/proc/*/fd` 的 `socket:[inode]`，得到的才是真正在听的那个进程；
- `server_pids()` 收窄为「argv 里真的有 `server.py` 这个参数」且不是僵尸（`Z`），
  `sh -c "python3 server.py ..."` 这种外壳不再算服务；
- `start` 等端口真正被占据后再写 `gui.pid`，只写一个；`status` 以实测为准，
  pid 文件与实测不一致时打一行提示；`diag` 多打一行「占端口」。

真机上如果已经留了双 PID，`doubao-gui stop && doubao-gui start` 一次即可刷新。

顺带修了 `doubao-gui cfg`：`workspace` 是相对路径时直接标注
「相对路径，CLI 按自身 cwd 解析，建议改绝对路径」——以前只打印 basename，
看着像配置对了，其实 CLI 可能落在别的目录里。

## 版本号不再散落在每个用例里（0.1.65）

以前 `tests/test_v13...v64` 里几乎每个文件都硬写
`assertEqual(core.VERSION, "0.1.xx")`，一共近百条，每次 bump 都要全局替换，
替换又会把历史用例的语义改掉。现在只保留 `tests/test_version.py`：

- `core.VERSION` 必须符合 `x.y.z`，且不低于已发布的 `0.1.64`；
- `web/bridge.user.js` 的 `@version` 与 `SCRIPT_VERSION` 必须等于 `core.VERSION`；
- `server._script_version()` 必须等于 `core.VERSION`；
- 其它 `test_v*.py` 里再出现 `assert...0.1.x` 就报错，防止回潮。

## 浮条输入框不见了：class 撞名（0.1.61）

0.1.54 加「补充信息」提示条时，我给它写了 `class="dbg-input"`——这个 class 本来是**发送输入框**（`textarea.dbg-input`）的。于是 `paint()` 里 `dock.querySelector('.dbg-input')` 抓到的是提示条，`style.display = hasAsk ? 'block' : 'none'` 每 1.2 秒把发送框设成 `display:none`，表现就是「浮条突然没有输入框」。

修法：

- 提示条改名 `dbg-pending`（class、CSS、查询三处一起改）。
- `paint()` 一开始就把 `textarea.dbg-input` 的 `display` 复位，任何状态都不许再动它。
- `dom_check.py` 增加断言：`#dbg-dock textarea.dbg-input` 必须可见、`.dbg-pending` 必须是 `div`——以后同类撞名会直接测试失败。

顺手修的两个小问题：

- 审批弹窗和补充信息弹窗互相 `hide` 时都会恢复 `document.title`，两个都在时会来回抖；现在只有「另一个弹窗没开着」才恢复。
- 桥接离线 / 缺 token 时，桌面上的旧弹窗会一直挂着；现在离线态直接收起两个弹窗。

## `doubao-gui stop` 说停了其实还在（0.1.60）

Termux 上实测过一次：`stop` 打印「已停止」，`pgrep` 和 `curl` 都还在。两个原因叠在一起：

1. `service.sh` 启动时没写 pid 文件；`setsid` 会 fork，`$!` 拿到的未必是真正的 `server.py`，stop 按 pid 杀了个空。
2. 只靠 `/proc` 扫命令行，扫不到时仍然走到最后一行 `echo "已停止"`——把「找不到」当成了「已停止」。

0.1.60 改成三步、并且说实话：

- **先 `/api/shutdown`**：带 token 请服务自己收本地执行器再退出（`shutdown_runner()`，不止关 HTTP）。
- **再按 pid 补刀**：`/proc` 扫到的 + pid 文件里的，去重；SIGTERM → 最多 3 秒 → SIGKILL。
- **最后如实汇报**：端口还通就打印真实 PID 和 `kill -9 <pid>`，返回非 0，不再假报「已停止」。

另外 `start` 成功后会把**真实** PID 写进 `gui.pid`（从 `/proc` 反查），`service.sh` 也会在 `exec` 前写 `$$`——两条路都能定位到进程。

已经卡住的那一刻，先手动收掉再更新：

```bash
kill 29418          # 换成 pgrep 出来的那个 pid；不行就 kill -9
cd ~/doubao-cli-gui && git pull --ff-only
doubao-gui restart
doubao-gui version  # 应该是 0.1.60
```

## 怎么停、怎么重启（0.1.59）

按你当初怎么起的，用对应那条：

| 起法 | 停 | 重启 | 看状态 |
| --- | --- | --- | --- |
| `service.sh` / `doubao-gui start` | `doubao-gui stop` | `doubao-gui restart` | `doubao-gui status` |
| termux-services（`sv`） | `SVDIR=$PREFIX/var/service sv down doubao-gui` | `sv restart doubao-gui` | `sv status doubao-gui` |
| systemd | `systemctl --user stop doubao-gui` | `systemctl --user restart doubao-gui` | `systemctl --user status doubao-gui` |

- **sv 管的服务别用 `doubao-gui stop`**：runsvdir 看进程没了会立刻拉起来，看起来像“停不掉”。要先 `sv down`（它会写 `down` 文件，阻止自动拉起），再 `sv up` 恢复。
- 0.1.59 起 `doubao-gui stop` 是**优雅停**：先 SIGTERM，服务收到后收掉本地 CLI 执行器再退出；最多等 3 秒，还活着才 SIGKILL。不会再把 `doubao` 子进程留成孤儿占着网关。
- **停止会打断正在跑的那一轮**（本地执行器是你亲手停的）。重启后 `restore_last_run()` 只在云端还标着 running 时用 `sessions wait` 接回；本地没上报完的工具输出补不回来。
- 停没停干净，看两个：`pgrep -af 'server.py --port 8989'` 为空、`curl -s http://127.0.0.1:8989/api/web/ping` 连不上。

## service.sh 会不会“每次开 Termux 自动起”（0.1.58）

不会——它只是一条启动命令。三种“自动”要分开看：

| 场景 | 行为 |
| --- | --- |
| 关掉当前终端 / 切到别的 App | **继续跑**（setsid，脱离终端） |
| 新开一个 Termux 会话 | **不会自动起**，要加一行 `~/.bashrc` 或依赖 termux-services |
| 手机重启 | 只有装了 **Termux:Boot** 并在系统里打开过一次，`~/.termux/boot/doubao-gui.sh` 才会执行 |

要“每次开 Termux 自动起”，往 `~/.bashrc` 加：

```bash
pgrep -f 'server.py --port 8989' >/dev/null || nohup bash ~/.config/doubao-cli-gui/service.sh >/dev/null 2>&1 &
```

0.1.58 起 `service.sh` 自己也是幂等的：先探 8989，已经有人监听就直接 `exit 0`，不会起第二份、也不会在日志里刷端口占用。

## `supervise/ok: file does not exist` 是什么意思（0.1.57）

`sv` 只是「给 runsv 发命令」的客户端，`runsvdir` 才是真正的监管进程。目录里没有 `runsvdir` 管着的时候，`runsvdir` 不会创建 `supervise/`，`sv up` 就只能报 `unable to open supervise/ok: file does not exist`——不是 run 脚本没写对，是**没人在监管**。

两种解法：

1. **让 termux-services 起 runsvdir**：新开一个 Termux 会话（`$PREFIX/etc/profile.d/start-services.sh` 会在登录时启动），或手动
   ```bash
   SVDIR=$PREFIX/var/service
   pgrep -f "runsvdir $SVDIR" || nohup runsvdir "$SVDIR" >/dev/null 2>&1 &
   SVDIR=$PREFIX/var/service sv up doubao-gui
   ```
2. **完全不用 sv**：`bash ~/.config/doubao-cli-gui/service.sh`（setsid 兜底，终端关掉不退，开机自启交给 Termux:Boot 里的同一份逻辑）。

0.1.57 起：Termux 开机脚本会先检查并拉起 `runsvdir` 再 `sv up`；`service-status` 会额外告诉你 `runsvdir` 在不在、端口通不通，不再只给一个 unknown。

## Termux 服务目录修对了（0.1.56）

0.1.55 把 `run` 脚本写到了 `~/var/service/doubao-gui/run`，但 `sv` 只认 `$PREFIX/var/service`，于是 `sv up` 报「unable to change to service directory: file does not exist」。

现在：

- `run` 写到 `$PREFIX/var/service/doubao-gui/run`（`PREFIX` 取环境变量，取不到就从 `sys.executable` 推）。
- 提示改成可复制的 `sv-enable doubao-gui`，或显式 `SVDIR=$PREFIX/var/service sv up doubao-gui`。
- `service-status` 调 `sv` 时也带上 `SVDIR`，不然永远显示 unknown。
- `uninstall-service` 会顺手清掉 0.1.55 误建的 `~/var/service/doubao-gui`。

已经装错的，执行：`rm -rf ~/var/service/doubao-gui && doubao-gui install-service`，再 `sv-enable doubao-gui`。

## 像官方 CLI 一样常驻后台（0.1.55）

官方 CLI 是「注册过的服务」：终端关了它还活着，重启回来还能接着干。之前这套工具靠 `nohup` 起进程，手机重启、Termux 被系统杀掉就没了，上一轮跑到哪也接不回来。

这版补上服务化：

- **`doubao-gui install-service`**：自动判断环境，写对应的服务定义，然后把要执行的命令列出来（不擅自 enable/start，`--apply` 才会执行）。
  - **systemd**：`~/.config/systemd/user/doubao-gui.service`，`Restart=always` + `RestartSec=3`，配 `loginctl enable-linger` 不登录也跑。
  - **Termux**：`$PREFIX/var/service/doubao-gui/run`（termux-services）+ `~/.termux/boot/doubao-gui.sh`（Termux:Boot 开机自启）+ 一份 setsid 兜底脚本。
  - **generic**：`~/.config/doubao-cli-gui/service.sh`（setsid + nohup），并提示 `crontab` 的 `@reboot` 写法。
- **重启接回上一轮**：`config` 里记 `last_conversation` / `last_run`，服务起来 2 秒后 `restore_last_run()` 问一次云端状态；还在 `running / waiting_input` 就用 `sessions wait --run` 接着盯，**不重发消息、不新开一轮**。已完成的一轮不动它。
- **可以关**：`--no-restore` 启动，或 `doubao-gui uninstall-service` 卸掉定义。
- **查询**：`doubao-gui service-status` 看有没有装、systemd/`sv` 说没说 active。

这解决的是「后台持续调用本地环境」这一层：服务是常驻的，agent 的工具调用、PTY、审批都在服务进程里，和浏览器开不开、终端关不关无关。

## 补充信息也能在页面里回（0.1.54）

agent 有时候不是要审批，是要你补一句：部署到哪个环境、用哪个分支、这批文件按什么规则命名。这类问题 CLI 会以 `pending` + `waiting_input` 结束那一轮 `--wait`，状态变成「等你回答」。以前 GUI 只把它当提示文字，人只能去豆包 App 回答。

现在页面弹「agent 需要你补充信息」：

- **问题原文照搬**，多问题按顺序编号，CLI 给了选项就渲染成可点的按钮（单选），没给就一个输入框。
- **可以选也可以自己写**：选项和输入框同时存在，输入框有内容就优先用输入框（想改口径时不用先取消选项）。
- **提交走 `POST /api/web/answer`**：服务端拼 `sessions answer <cid> --clarify <id> --answer <文本> [--run <id>] --json`，成功后自动在**原 run** 上 `sessions wait` 继续盯，不重发消息、不新开一轮。
- **答不上就明说**：本机 CLI 没有 `sessions answer` 子命令（老版本）或拒收时，返回 `needsApp`，问题和「等你回答」状态原样保留，界面提示去豆包 App 回答，绝不假装答过。
- **收起 ≠ 提交**：点 × / 稍后只是不自动弹，浮条「补充信息」能再打开。

已知缺口：附件仍只认本机绝对路径；`sessions answer` 的参数形态是按 CLI 现有子命令风格推的，云主机没有 `doubao` 可执行文件，这一条只能在真机上验证——如果真机 CLI 的子命令名/参数不同，`answer()` 会走 `needsApp` 分支而不是静默失败，改 `core.answer()` 里的 argv 即可。

## 本机 CLI 的审批，页面弹窗里问你（0.1.53）

官方页面上的「允许 / 拒绝」只作用于云端那一轮。CLI 在本地跑出来的审批，官方看不见——以前只缩在浮条里一行小字，锁屏或收起浮条就漏了，agent 一直卡在那里。

现在只要 `/api/web/state` 里出现 `approval`，页面就弹一张底部卡片：

- **弹什么**：工具（Bash / Write / MCP…）、权限档位、风险级别、会话尾号，以及审批原文（具体命令或操作）。`approval.detail` 由 CLI 输出里那一行 `Approve …? [y/N]` 抽取，长命令可滚动查看。
- **给几个选择**：`拒绝` / `允许一次` / `本轮都允许`。`本轮都允许`只在本轮有效，下一轮照样弹——故意不给「始终允许」，一次点击永久静音和「每个审批都要人决定」是冲突的。
- **收起 ≠ 拒绝**：点 × 只是不再自动弹同一条，浮条审批行里的「展开审批」能再打开；agent 继续等。
- **官方前端不动**：我们只拦聊天发送与流，审批请求原样放行给云端，作为兜底。
- **有新审批时**：标题加 `⚠ 待审批 ·` 前缀，手机上震一下（`navigator.vibrate`），浮条也会自动展开。

已知缺口：CLI 的 clarify / input 类提问（不是审批，是要你补信息）仍只有浮条展示，没有回填接口；审批只覆盖 `approval` 这一种。

## 官方页面只做展示，多轮交给 CLI（0.1.52）

这一版把职责彻底切开：**页面负责长什么样，CLI 负责干活**。除用户自己点停止，前端任何机制都不许影响正在进行的一轮。

- **删掉同文去重 / 同文拒发**。以前同一句话在窗口内再来一次会被丢掉，用户重发「继续」都可能被吞；现在点一次执行一次，要不要重发由人决定。
- **心跳不再当发送门槛**。脚本离线只记一条 `inst-stale` 审计，不再返回 409 拒绝。手机切后台、锁屏、换标签页都不会把一条正常发送挡回去。
- **停止只认显式当前会话号**。请求里没有 `cid` 一律不算停止；有 `cid` 且只出现在别的会话里也不算。
- **只有显式「强制接管」才顶掉在跑的一轮**。审批态、长时间无输出都不再自动替换。
- **agent 跑动期间不再额外探 CLI**：模型清单和会话清单直接回缓存（`cache-deferred`），没缓存就明确回「任务进行中，暂不查询 CLI」；接管云端运行状态的探测 3s → 10s，同一会话 8s 内只查一次；网页切会话只做展示，不再改 CLI 当前会话。
- **页面切 work/chat 不再写进 config**，只对那一条发送生效，避免影响 agent 下一轮。
- **`attach` 节流 2s → 6s**，减少页面滚动/切标签时反复问状态。

审计仍然保留，但只做记录：谁发的、带没带手势、脚本版本、被忽略的模型名。它不再替 agent 做决定。

**还没解决的（已知，不藏）**：附件仍只认本机绝对路径；`sessions`/`models` 依赖 CLI 联网登录态，网络差时只能给缓存；GUI 设置页还没显示心跳时间；`AUTO_RESUME_LIMIT=3` 的自动续等仍存在，是否也算「替人做决定」待定。

## 「更多」点不开、模型名被截断（0.1.50）

两个都是前端 bug：

- **「更多」点了没反应**：`paint()` 里有 `if (drawerBox && shrink) drawerBox.style.display = 'none';`。只要遇上过一次离线/缺 token/收起，行内样式就被写成 `none`，之后恢复在线也没人清回来——类名 `.open` 加上了，但被行内样式压着，工作区、项目路径那些配置自然就"消失"了。现在 `shrink` 解除时会把行内 `display` 复位成 `''`，并同步 `open` 类。
- **模型名截断**：以前是 `String(m.name).slice(0, 12)`，原生 `<select>` 又没法滚动。现在改成自定义下拉：收起态按实际 `scrollWidth` 判断溢出，超了加 `.marquee` 用 `--roll` 走马灯；展开后整行换行显示全名。首帧宽度为 0 量不出来，所以 `dockGeometry()` 之后会再量一次。

怎么自己验（不需要截图）：

```bash
python3 tests/dom_check.py     # 真 Chromium 里点「更多」、看抽屉/项目框可见、模型名 marquee
python3 tests/run_tests.py     # 290 tests
```

## 模型清单为什么「时有时无」（0.1.49）

先给结论：**主要是前端自己的两个 bug，不是接口坏**。

1. `loadModels()` 只挂在「更多」抽屉展开里（`if (S.drawer) loadModels();`）。模型这一格一直在主行露着，所以页面刚打开时它必然是空的——直到你点一下「更多」。
2. 轮询里有一行 `if (slowTick % 40 === 0) S.models = [];`：每约 48 秒**主动清空**自己刚拿到的清单，而补拉又只靠抽屉。于是「加载成功后过一会儿又变回获取不到」。

0.1.49 的改动：

- `boot()` 里直接 `loadModels()`；抽屉不再负责触发；空清单时每 ~10 秒自愈一次。
- 删掉周期性清空，改成 `loadModels('soft')` 软刷新：失败**不会**用空列表覆盖已有清单。
- 服务端补三层兜底：60 秒 TTL 缓存（同一份清单不重复起进程）、失败重试一次（超时放宽到 45 秒）、仍然失败就回退「上次成功清单」→「本地会话文件里 `unknown model` 报错附带的 Available models」。
- 真拿不到时浮条写清原因并给「重试」（`/api/web/models?force=1` 可强制刷新），不再只留一句「没拿到」。

模型名也不再按 12 字截断：收起时超宽走马灯滚动，展开后整行换行显示全名；脏值（`person-…`）仍是红字不可选项。

## 续等是什么，什么时候该点（0.1.48）

一句话：**用同一个 runId 重新 `sessions wait`，把“云端在跑、本机断了没收尾”的那一轮接回来**，不重发、不会跑两遍。

- 典型触发是 `terminated`（SSE 断连）或本地进程超时退出，但云端那一轮还在继续。这时页面会一直转圈，重发就等于让同一件事跑第二次。
- 0.1.48 起只要手里还有 `conversationId + runId`，chip 行就常驻一颗「续等 12ab34」（跑动中隐藏），不用等它“卡住”才出现；红条里那颗还在，功能一样。
- **App / 官方页面自己发起的 run 不需要它**：那条流是官方前端自己收的，本机只是看客。只有“本机接管发出去、然后本机断了”的那一轮才需要续等。

## 会话：不许发错、不许偷偷发

这几条是真踩过坑之后定下来的，改代码前先读一遍。

**会话号只有一个真源：地址栏 `/chat/<id>`。** 兜底顺序是 路径 → hash → query → 页面自己那次请求体里学到的 cid；再不行才用你手动锁定的值。三样都没有就**不发**，浮条提示「请选择会话」，选完锁定并显示会话名（`✓ 名字 · 尾号`），不会再默认成「新会话」。

- `/api/web/send` 带 `expectCid`，服务端 `switch` 后核对 `session.conversation_id == expectCid`，差一个字符直接拒发；回执回来注入端再比一次，不一致不跳转、不算成功。
- 认得出 ID 时「会话」chip 整块收起（顶部状态行仍显示名字和尾号）；认不出才露出来，并自动展开一次下拉。
- 打开会话只是「看一眼」，**不再顺带 `sessions open`**。以前会把该会话绑成 CLI 当前会话，云端就可能把这个会话里别处发起的工作流派给本机执行——看着就像「本地替 App 跑了一轮」。

**发送必须有真人动作，且分两步：**

1. 页面脚本只在 `pointerdown / mousedown / keydown / touchstart` 之后 3–5 秒内才允许发；没有手势直接放行（不接管）。
2. 发送前先 `POST /api/web/intent` 换一个 60 秒有效、一次性、绑定页面实例的 nonce。
3. `/api/web/send` 必须带这个 nonce，还要带 `X-Doubao-Bridge-Source: userscript` 和实例 id，且该实例 30 秒内轮询过 `/api/web/state`。

不满足就是 `403 no-intent` / `403 no-source` / `403 no-inst` / `409 inst-not-live`，一律不执行。**桥接永远不接受「监听来的聊天」自动提交**，哪怕它看见了文本。

失败也不许回退官方（0.1.29）：任何错误只做三件事——这条不发、红条写原因、旁边给「重发」按钮。唯一例外是桥接本身没连上（`net.ok=false`），那时浮条已收缩、官方输入框已放回，属于预期状态。

排查「App 里打的字又跑到这边」：

```bash
curl -s http://127.0.0.1:8989/api/web/audit -H "X-Doubao-Bridge: <token>" | python3 -m json.tool
doubao sessions status <cid> --json
```

审计里有 `no-intent / no-source / inst-not-live` → 有人想绕过桥接，已被挡住；审计**一条都没有** → 那条消息没走桥接，是 CLI 自己在跑云端派下来的 run，去查 `--runtime local` / `sessions open` 那条链路。

---

## 状态：进会话就能看见、能停、跑完回空闲

- 打开或切到某个会话（含 SPA 内部跳转），脚本 30ms 内重算会话并 `POST /api/web/attach`，再问一次 `sessions status <cid>`。云端报 `running` 就把 runId 收下来，状态标「云端在跑」——这一轮是 App 或别的客户端发起的也照样接得住。
- `running / approval` 时 chip 行常驻「■ 停止」，红条里也有停止按钮；停不下来会再补一刀，绝不假成功。
- 本地没有执行器、只是盯着云端时，`_ticker` 每 3 秒对账：`completed` → `done/已完成` 并写回回答，`stopped` → `done/已中止`。`/api/web/state` 的 `cloudOnly` 就是用来区分「本地在跑」和「只是盯着」。
- 官方那个停止按钮也接管：命中 `stop/cancel/abort/interrupt` 且不是发往本机的请求时，顺手调 `/api/web/stop`，两边一起停。
- 「上一轮没结束」不再自动 `force` 重发，红条给「强制接管」按钮，点了才算新的用户动作。

自查：

```bash
curl -s http://127.0.0.1:8989/api/web/state -H "X-Doubao-Bridge: <token>"
# 跑完应为 status=done / phase=已完成 / cloudOnly=false
```

---

## 自建前端（另一套入口，仍在维护）

`http://127.0.0.1:8989` 是项目自带页面，能力等价：流式消息、逐条审批、中止、续等、切历史会话、改工作区与权限、扫码/粘贴 Cookie 登录、体检、检查 Release。和注入版的区别只有一个——视觉是自己写的。想完全不依赖官方页面、或在 WebView/APK 里跑，用这套。

```bash
doubao-gui run      # 起服务并打开
doubao-gui status
doubao-gui logs
doubao-gui stop
```

---

## 安装（Termux）

```bash
curl -fsSL https://raw.githubusercontent.com/olddriverdoge/doubao-cli-gui/feat/login-ui/install.sh | bash
doubao headless login --profile termux
```

`install.sh`：缺 python/node 就 `pkg install`、缺 CLI 就 `npm i -g`、代码铺到 `~/doubao-cli-gui`、`$PREFIX/bin` 放 `doubao-gui`、`~/.shortcuts/` 生成「豆包CLI.sh」、最后自检起停一次。`DOUBAO_GUI_HOME`、`DOUBAO_GUI_BRANCH`、`DOUBAO_GUI_CLI_VERSION` 可覆盖默认值。

升级：

```bash
cd ~/doubao-cli-gui && git pull
doubao-gui stop && nohup doubao-gui start > ~/dbg.log 2>&1 &
curl -s http://127.0.0.1:8989/api/web/ping   # version / script 应都是新版本
```

**aarch64 注意**：官方 CLI 的 `artifacts.json` 只有 `win32-x64` / `darwin-arm64` / `linux-x64`，没有 linux-arm64，`install.cjs` 里是硬编码的。Termux（aarch64）能跑靠的是本项目的兼容层，别手动去跑官方 `install.cjs` 升级运行时。

---

## 权限模式

| 界面 | CLI 参数 | 行为 |
|---|---|---|
| 风险操作时确认 | `--permission AskOnRisk` | 只有写文件、跑命令这类才弹 |
| 始终确认 | `--permission AlwaysAsk` | 每个工具调用都弹 |
| 允许所有操作 | `--permission FullAccess` | 不弹，全放行 |

默认「风险操作时确认」，不做静默放行。`auto_approve` 可按 `tool:操作` 配白名单，命中就自动批并立即从「待审批」退回「执行中」。

`chat` 模式走云端、不碰本机文件，所以不带本地运行时参数（`--mode chat` 与 `--workspace` / `--permission` / `--runtime` 互斥），本项目按模式自动切换。

---

## 配置

`config.json` **从不进 git**，在仓库外面：

```
$XDG_CONFIG_HOME/doubao-cli-gui/config.json      # 默认 ~/.config/doubao-cli-gui/config.json
$XDG_CONFIG_HOME/doubao-cli-gui/{server.lock,gui.pid,server.log}
```

`git pull` 只更新代码，不带任何配置；每台机器的 token、profile、模型、权限各自一份，**token 不同才是正常的**（它只是浏览器 ↔ 本机服务的口令，不出机器，相同也不会串会话）。

```bash
doubao-gui cfg     # token 只打前 4 位和长度，可两台并排比
```

桌面平台不属于本项目目标环境：那里直接用官方 CLI 自带的 `--service-start` 起桥接即可，本项目只负责注入侧与 8989 上的 `/api/web/*` 契约。

---

## 开发与测试

```bash
python3 tests/run_tests.py     # 唯一推荐跑法（临时 XDG 沙箱，不碰真实配置）
```

不要用 `python3 -m unittest discover -s tests`——用例里有 `save_config()`，会直接改真实 `~/.config/doubao-cli-gui/config.json`。`tests/mock_doubao.py` 复刻了 CLI 的审批协议与 `--json` 回执，整套测试不需要 npm、不需要网络、不需要真登录。

改版本必须递增，且三处一起改：`core.py: VERSION`、`web/bridge.user.js` 的 `@version` 与 `SCRIPT_VERSION`。前端靠浮条上的 `js x.y.z` 自证版本。

---

## 0.1.84：回灌护栏与收尾残留

真机第一次跑通 exec_relay 时看到两处毛刺，都不是链路问题：

- 回灌那一条如果没有会话号，CLI 会顺手**新开一个会话**，执行结果落到别处，前端只能显示「新会话待回填」。现在拿不到 cid 就不回灌，只留一句提示。
- 服务重启那一瞬，前端会挂着一张**点不动的审批卡**、页脚永远停在「执行中」、按钮永远染成「上次失败」。现在这一轮收尾时会清掉 `approval`；前端在 `status` 落到 `idle/done/error` 时也把 `takeoverPending` 和「上次失败」染色一起撤。

回灌的三条消息（执行块、执行说明、执行结果）暂时还是分开的三条——浮条本来就不渲染会话正文，把它们折叠起来没有可折的地方；要折得等前端有消息列表再说。

## 0.1.83：本地 runtime 每步约 57 秒 —— 云端思考 · 本机执行

真机实测（同一台手机、同一个账号、同一句话的形状「一次工具调用 + 汇报」）：

| 方式 | 耗时 |
|---|---|
| `--mode chat`（云端，无工具） | 6 秒 |
| `--mode work --runtime cloud` | **12 秒** |
| `--mode work --runtime local` | **510 秒** |

把那一轮 510 秒按本地 journal 拆开，9 条记录里只有 3 条在真干活：

- `init_agent_workspace` / `write_workspace_board` 2 条；
- `append_workspace_trajectory_memory` 3 条（每轮追加一次）；
- 真实工具调用 3 条。

**前 5 次往返用了 270 秒、后 4 次用了 240 秒——速率一样，约 57 秒/往返**，不是「首次绑定慢」。CLI 源码里 `tool_local/chunk_stream` 下行 + `upload_tool_call_result` 上行是纯推送，没有任何可调节拍，300 秒只是 SSE 重连周期。所以这个代价在服务端，桥接层改不了；长任务按 `3N × 57 秒` 线性放大，20 步就接近一小时。

于是 0.1.83 加了一条可选的旁路：**「思考」走云端、「执行」交给本机**。

- 发送时自动带 `--runtime cloud`（12 秒/轮）；
- 给用户消息追加一段执行协议，要求模型只在 ` ```run ` 代码块里给命令；
- 回来之后桥接在 workspace 里真的执行，把退出码和输出作为下一条消息回灌同一条会话；
- 单条消息最多回灌 12 轮（`EXEC_RELAY_LIMIT`），单条命令 120 秒超时，输出截断 4000 字符。

开启方式（默认关闭）：

```bash
curl -s -X POST http://127.0.0.1:8989/api/config \
  -H "Authorization: Bearer <bridge_token>" -H 'Content-Type: application/json' \
  -d '{"exec_relay": true}'
```

注意三点：端上执行的是**模型给的命令**，等于把工作区交给了模型，只在信任的场景开；云端 agent 看不到你的文件，必须靠回灌，所以「先看一眼再改」这类交互会多一轮；回灌用的是 `user` 角色，会话历史里能看到每一次执行结果。

## 常见问题

**审批一直不弹 / 一发送就失败**
社区 CLI 用 `Boolean(process.stdin.isTTY && process.stderr.isTTY)` 判断走不走交互审批，非 TTY 会**静默拒绝**所有审批。本项目把 stdin/stderr 接到伪终端，改代码时别把这两个接到管道。

**卡在「上一轮还没结束」，点停止也没用**
最常见是上一轮卡在审批（CLI 弹了 `[y/N]` 没人应）。0.1.26 起网页发新消息带 `supersede`：判定「卡在审批」或「90 秒没新输出」就直接接管（先 terminate，1 秒不死再 SIGKILL 进程组）；真在输出的任务不抢，回带 `idleFor` 的拒绝原因；停止 2 秒没退也自动补一刀。以前 `status=approval` 会永久锁死，现在先看进程活没活。

**同一段内容被反复请求**
接管时脚本要伪造一个「发送响应」交给页面。以前给的是**秒断的空流**，官方前端判定没发出去就自己重发，会话里出现两遍三遍。0.1.35 起改成**保持连接 + 8 秒心跳**（最长 10 分钟）；服务端再加一道：任务没收尾时同文 120 秒内再来直接丢 `duplicate`。

**同一条消息在两个会话里都出现了**
不是云端乱，是**页面上跑了两份桥接脚本**（油猴旧的 + 书签新按的），各拦一次 fetch 各发一遍。0.1.31 两道闸：注入前查 `window.__DBG_BRIDGE_VER__` 已存在就跳过；服务端 6 秒内不同实例同文丢第二次。存量两份刷新页面清掉，只保留一种注入方式。

**注入了却显示「未识别 / 请选择会话」**
地址栏和请求体都没给出 cid。浮条会写 `会话 未识别 /chat`（显示真实路径）、红条提示手动选、下拉自动展开；选中即锁定并显示名字。想解除锁定：控制台 `localStorage.removeItem('dbg.bridge.cid')`。

**发成功了，浮条却不见了**
以前发完会 `location.href` 跳转，整页重载把书签注入的脚本一起刷掉。0.1.33 起不自动跳，改成「已发到会话 xxx」+「打开」按钮，只有点了才跳。书签方式本身跨不过刷新，要省这一步就用用户脚本。

**更新了代码，前端浮条没变化**
先分清哪一层没换：

```bash
curl -s http://127.0.0.1:8989/api/web/ping
# {"version":"0.1.51","script":"0.1.51", ...}
```

`version` 是服务端，`script` 是它当前会下发的 `bridge.user.js`。两个都旧 → 没重启；`version` 新 `script` 旧 → 仓库里 js 没跟上。页面侧看浮条右上角 `js x.y.z`，或控制台 `window.__DBG_BRIDGE_VER__`。Tampermonkey 装的脚本不会自己更新，必须重新打开 `/api/web/userscript?t=<token>` 覆盖安装。

**`forbidden: bad bridge token`**
① 地址丢了 `?t=`；② 下的是 GitHub 上的裸 `bridge.user.js`（没内联 token）；③ 服务重启后 token 变了。0.1.22 起这类地址在浏览器里会回一页说明而不是裸文本，浮条里也能直接粘 token 重试。

**`terminated`**
Node undici 在 SSE 断连时抛的，不等于服务端取消了任务。点「续等」，别重发同一条。

**必须手工清一次旧实例**
单实例护栏挡不住**已经在运行的旧闭包**（旧 `fetch` 拦截卸不掉）。刷新页面清掉所有已注入闭包，然后只保留一种注入方式。

**登录失效**
`doubao headless status --profile termux --json` 看 `loggedIn`，失败就重新 `doubao headless login --profile termux`。

**端口被占 / 后台被杀**
`DOUBAO_GUI_PORT=8766 doubao-gui start`，或加 `--idle-exit 300` 空闲自退。Termux 要 `termux-wake-lock`（启动时自动调），并在系统设置里关掉 Termux 的电池优化。

**同机两个服务在互相接管**
启动时往 `<config>/server.lock` 写 `{pid, port}`，`ping` / `state` 都回 `siblings`。浮条红条会写「本机还有 1 个桥接服务在跑（pid …），先关掉多余的那个：doubao-gui stop」。跨设备各写各的 lock，互不可见，只能人工保证同一时间只留一台在跑。

> 边界提醒：**App 与桌面客户端的在线状态，本地 CLI 看不到**，云端不提供设备清单，所以脚本没法「提示你关掉 App」。

---

## 边界

- 只监听 `127.0.0.1`，不做局域网暴露与鉴权；远程自己套 SSH 转发。
- 豆包写文件范围就是「工作区」，GUI 不做文件管理。
- 协议是社区版逆向出来的，豆包改前端就可能失灵——先升级 `doubao-cli` 再排查。
- 注入端只在 `doubao.com` 域内工作，官方改版后选择器可能要跟着调。

## License

MIT
