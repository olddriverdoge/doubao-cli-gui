# doubao-cli 升级卡在运行锁（2.38.2 → 2.39.2）· 待办

> 记录时间：2026-12-03
> 机器：PW06L4HE（Windows 10，`C:\Users\towngas`）
> 状态：**未完成**。升级包已下载并校验，native 运行时仍是 2.38.2。

## 一、现在的真实状态

| 项目 | 值 |
| --- | --- |
| npm 包（启动器） | `@bytedance/doubao-cli` **2.39.2** ✅ |
| native 运行时 `app\current` | **2.38.2** ❌ |
| 待装包 | `%LOCALAPPDATA%\doubao_cli\app\downloads\b613f264...`（224MB，已校验） |
| 暂存目录 | `%LOCALAPPDATA%\doubao_cli\app\.staging-srQvyf`（223MB，上次失败残留） |
| 锁文件 | `%LOCALAPPDATA%\doubao_cli\app\runtime.lock`（存在） |
| 探锁结果 | `update.exe --app-root=<app> --check-runtime-lock` → **busy** |

结论：**不是加密问题，也不是 npm 装不上，是运行时被服务进程占着，装不进去。**

## 二、两次失败的真实原因（别再重复走）

1. 第一次报 `'node' 不是内部或外部命令`
   → npm 的 postinstall 里 `node scripts/install.cjs` 起不来，因为 `D:\PYPJ\tools\node` 不在 PATH。
   用 `$env:PATH = "D:\PYPJ\tools\node;" + $env:PATH` 之后这一层已解决。

2. 补了 PATH 之后才暴露真卡点：`无法获取运行锁。请退出其他实例，或等待当前更新完成后重试`
   → 锁被这三个进程握着（路径都在 `app\current\doubao.exe`）：

   ```
   PID 35924  --type=service
   PID  3604  --type=service-daemon
   PID 25744  --type=crashpad-handler
   ```

   `install.cjs` 里有 `--wait-for-runtime` 分支（等运行时退出再装），但**服务是常驻的，不会自己退**，所以等不到。实测 `DOUBAO_CLI_WAIT_FOR_RUNTIME=1` 同样报锁。

## 三、官方其实是给了路的（下次照这个来）

`install.cjs` / `update.cjs` 内部用的就是这两条命令，`run.cjs` 对它们跳过了更新检查：

```powershell
$app = "$env:LOCALAPPDATA\doubao_cli\app"

# 1) 探锁：busy / free
& "$app\current\update.exe" "--app-root=$app" --check-runtime-lock

# 2) 优雅退出所有 CLI 实例（保留登录信息，别 taskkill）
& "$app\current\doubao.exe" exit --yes
#    备选：& "$app\current\doubao.exe" --service-stop

# 3) 用 node 直接跑安装器（会复用已校验的缓存包，不重新下载）
$env:PATH = "D:\PYPJ\tools\node;" + $env:PATH
$env:DOUBAO_CLI_INSTALL_OPERATION = "update"
& "D:\PYPJ\tools\node\node.exe" "D:\PYPJ\tools\node\node_modules\@bytedance\doubao-cli\scripts\install.cjs"

# 4) 回读
(Get-Content "$app\current\manifest.json" -Raw | ConvertFrom-Json).version   # 期望 2.39.2
```

注意：**不要直接 `npm i -g` 同版本**。npm 看到 2.39.2 已在位可能直接跳过 postinstall，运行时永远不动。

现成脚本（已写好、dry-run 通过）：

```
C:\Users\towngas\AppData\Local\doubao_cli\agent_mode\3519998754030027\workspace\_tmp\upgrade_doubao_cli.txt
```

```powershell
python -X utf8 ...\upgrade_doubao_cli.txt --dry-run
python -X utf8 ...\upgrade_doubao_cli.txt --clean-stale --restart
```

脚本做四件事：探锁 → `exit --yes` → 轮询到 `free` → `node scripts/install.cjs` → 回读版本；带 3 次重试（客户端可能把服务自动拉起来）。

## 四、风险

- **会断一次会话**：`exit --yes` 停的就是承载"本地电脑"的 CLI 运行时，本会话会掉。所以脚本要在**独立 PowerShell 窗口**跑，不要在这个会话里跑。
- **不会丢登录态**：`doubao --help` 原文是「exit [--yes] 退出正在运行的豆包 CLI 实例，保留登录信息」。
- **不会丢会话**：会话在云端，重开客户端、重进本地电脑模式即可。
- **最坏情况**：装到一半被杀，`current` 在 rename 之前不改（仍是 2.38.2 可用），只多一个 `.staging-*` 和未释放的锁，重跑脚本即可。
- **不该做的**：整包重装。`app\current` 和配置都正常，只是被占用；重装等于多删一遍再下一次 213MB。

## 五、当前错配的副作用

npm 包 2.39.2 + 运行时 2.38.2 = **启动器新、运行时旧**。`run.cjs` 每次启动都比对版本，发现不一致就弹「是否现在更新」，按 Y 又撞锁。表现就是"每次用都在问升级、每次都失败"。

暂存目录 `.staging-*` 与 `current` 并存是正常暂存态，swap 是一次 rename，不算双版本并行。

## 六、aarch64 / Termux（另一个问题，结论独立）

**官方仍未支持 linux-arm64**，2.39.2 与 2.38.2 完全一致：

- `artifacts.json` 平台清单：`win32-x64`、`darwin-arm64`、`linux-x64`
- `scripts/install.cjs` 第 10 行硬编码 `['win32-x64','darwin-arm64','linux-x64']`，第 138 行不在清单直接抛「不支持的平台」

所以 Termux ARM64 上的兼容变通**必须保留**，升级到 2.39.2 不会让它变好。

## 七、待办

- [ ] 停服务 + 跑 install.cjs，把运行时升到 2.39.2，回读 manifest 确认
- [ ] 升级成功后清 `.staging-srQvyf`（223MB）
- [ ] 确认 `doubao --version` 不再弹升级提示
- [ ] `feat/login-ui` 合进 `main`，打 `v0.1.19` Release
- [ ] Termux 侧 ARM64 兼容层继续保留（官方无 linux-arm64）
