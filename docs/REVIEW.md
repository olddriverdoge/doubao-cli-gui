# doubao-cli-gui 项目审查报告

> 审查版本：0.1.78（feat/login-ui）
> 审查日期：2026-12-06
> 审查范围：core.py / server.py / service.py / term_io.py / login_qr.py /
> scripts/ / web/ / android/ / install.sh / docs/ / tests/ / .github/

## 一、项目定位

官方 doubao 网页只做视觉层，发送、多轮、审批、补充信息全部由本机
第三方 `doubao-cli`（headless）承担：本机常驻 Python 服务（127.0.0.1:8989），
网页注入脚本接管输入框并把消息转给本机 CLI；桥接、自建 GUI、日志、审计共用
同一端口。终端侧有 Termux 安装器（install.sh + doubao-gui 命令），另有
Chaquopy 打包的 Android 外壳（android/，独立版本号）。

## 二、功能齐全度矩阵

| 功能 | 状态 | 验证方式 |
| --- | --- | --- |
| 页面发送 → CLI 真实执行 | ✅ 闭环 | 真机实测（进程 argv / 会话号 / workspace 全对） |
| 发送守卫（只认页面脚本 + 活实例 + 一次性 intent） | ✅ | 单测 + 真机审计 `accepted/rejected busy` |
| 多轮不被打断（busy 拒发 + 显式 force 接管） | ✅ | 真机 actions 留痕 |
| 审批弹窗（允许/本轮全允许/拒绝） | ✅ | 真机 36 次审批自动过 + 单测 |
| 记账审批「以后都放行」 | ✅ | 0.1.74，config 落盘，diag 可见 |
| 超时保底（审批模式 ≥900s） | ✅ | 0.1.72，真机 timeoutEff=900 |
| cancelled 收口（不再误报/空转） | ✅ | 0.1.72/0.1.75，单测 |
| 补充信息弹窗 | ⚠️ 半闭环 | 见「缺口 G3」 |
| 页面脚本版本自报 + 落后提示 | ✅ | 0.1.77，HTTP 冒烟 stale=True/False |
| 审计弹窗（发送审计 + 动作留痕） | ✅ | 0.1.77，单测 + 冒烟 |
| 诊断（diag/state/logs/probe） | ✅ | 0.1.76 起 state 一条命令 |
| 模型清单/切换（--profile 修复） | ✅ | 0.1.48 起 + cache-deferred 设计 |
| 会话识别（地址栏 + expectCid 双核对） | ✅ | 单测 + 真机 |
| 多实例/兄弟进程告警 | ✅ | 0.1.36/0.1.65，diag 可见 |
| 停止/续等/云端接力（cloudOnly） | ✅ | 0.1.47/0.1.55，单测 |
| 登录辅助（终端 QR → PNG） | ✅ | login_qr.py，标准库 |
| Termux 常驻服务（install-service） | ✅ | service.py + doubao-gui 命令 |
| 自建 GUI 页（app.js） | ✅ | 同一端口，BRIDGE_ONLY 可关 |
| Android APK（Chaquopy 壳） | ⚠️ 独立线 | CI build-apk.yml，版本 0.1.6 |

## 三、逻辑闭环链检查

1. **发送 → 执行 → 收口**：`send`（守卫+intent）→ Runner.start（PTY + --wait）
   → 审批流 → 回执 JSON 解析 → 成功/cancelled/error 三种收口，错误原文进
   lastError 与浮条红条。✅
2. **失败可见性**：busy 拒发进 sendAudit；CLI 失败进 lastError+浮条；脚本版本
   落后浮条常驻提示。✅
3. **人机边界**：不按 idle 抢占、不自动「始终允许」、无 cid 不偷发、捕获到的
   聊天一律不自动提交。✅（均为用户明确要求）
4. **环境真相**：`state.actions` 记录 send/force/stop/resume/allow；
   页面活跃度只认页面脚本（0.1.77 修掉 diag 观察者效应）。✅
5. **升级闭环**：git pull + restart + 刷新页面重注入，diag 用「代码 x · 线上 y」
   暴露「pull 了没重启」，0.1.76 起前端常驻脚本版本提示。✅

## 四、安全审查

| 项 | 结论 |
| --- | --- |
| 监听地址 | 默认 127.0.0.1，仅本机可访问 ✅ |
| token 模型 | 16 位 token 随 userscript 内置、API 需 `X-Doubao-Bridge`；userscript 分发要求 `?t=<token>` ✅ |
| CORS | 0.1.78 起白名单：仅 *.doubao.com 与本机管理页；此前回显任意 Origin（已修，冒烟验证） ✅ |
| 密钥扫描 | 仓库与历史无 PAT / 真机 token / sk- 密钥 ✅ |
| 敏感文件 | config.json 在 ~/.config 不进仓库；.tmp/、日志均已 gitignore ✅ |
| 发送伪造面 | 除 token 外还需页面实例头 + 30s 内轮询过的一次性 intent，普通本机进程发不进来 ✅ |
| 已知残留风险 | ① token 明文写在用户脚本里，豆包页面上任何脚本都能读到（固有权衡）；② 有 token 的本机进程可调 /api/*（本机信任模型）；③ 第三方 CLI 非官方，账号使用风险由用户自担 |

## 五、工程质量

- 单测 460 条（run_tests.py，版本号三处一致性集中校验）；dom_check 用真实
  Chromium 点开页面（无 chromium 自动 SKIP）；test_api.py 端到端。
- CI：test.yml（语法/安装/UI/参数契约/端到端/**全量单测 0.1.78 起**/网关反代/
  DOM 检查）+ build-apk.yml（push 触发 APK）。
- 版本纪律：三处版本号一致，逐版递增，tag+release 对应。
- 文档：README 873 行，按事故时间线记录每次真机问题的根因与修复；本报告
  作为总体审查随版本发布。

## 六、缺口与待办（对外提供前必须决策/处理）

- **G1（高）install.sh 默认装 main 分支，而 main 停在 0.1.48**：任何新用户
  一条命令装到的是 19 个版本前的旧代码，桥接/审批/审计全部缺失。
  方案：合并 feat/login-ui → main（需用户明确授权），或把安装器默认分支
  指到 feat/login-ui（临时）。
- **G2（中）补充信息半闭环**：`sessions answer` 子命令在 doubao-cli
  0.23.3/0.23.4 不存在，答问永远走 needsApp 兜底（回 App 回答）。
  代码已诚实降级、绝不假成功；若要闭环需改用 `sessions send` 语义
  （等于新开一轮），是否接受需拍板。
- **G3（中）第三方 CLI 版本漂移风险**：argv/回执格式按 0.23.4 契约编写，
  `answer()` 等新子命令对旧版 CLI 走降级；对外需在 README 声明
  「仅在 doubao-cli 0.23.x 验证」。
- **G4（低）真机专项**：Android APK 壳与 Termux 路径两条安装线，APK 线
  未做端到端回归；服务端 logs 语义（server.log 常空、真 stdout 在 dbg.log）
  对外易困惑，文档需写清。
- **G5（低）文档结构**：README 偏「事故编年」，对外缺一份
  「它是什么 / 能干什么 / 不能干什么」的 3 分钟简介；本报告第二节可作底稿。

## 七、结论

功能链路（发送/审批/多轮/审计/诊断/升级）**已闭环**，安全基线达标，
测试与文档质量足以支撑公开使用；**对外开源前必须解决 G1（安装器分支）**，
G2/G3 以声明形式写进 README 即可。
