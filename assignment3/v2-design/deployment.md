# SkillPath 2.0 部署与运行说明

版本 2.0 · 第 33 组 · 2026-12-25
基线：`README.md`、`assignment3/README.md` §3、`validation/phase3/README.md`、`validation/phase3/proxy.md`

---

## 1. 环境要求

| 项 | 要求 | 说明 |
| --- | --- | --- |
| 操作系统 | Windows 10/11（已测）；macOS / Linux 可用 `python3` | 沙箱隔离在 Linux 更强 |
| Python | 3.10 或更高 | 仅标准库；`py -3 --version` 确认 |
| 浏览器 | Chrome / Edge / Firefox 现代版本 | 原生 HTML/CSS/JS，无构建 |
| 磁盘 | 小型试点 < 100MB | SQLite + 导出 ZIP |
| 网络 | 默认仅本机回环；不对外 | 目标部署另见 §6 |

**可选**：`jsonschema`（候选校验）、Node（旧脚本/PPT 构建）、Chrome + Playwright（浏览器测试）、OpenSSL（TLS 演练）、FFmpeg（录屏）。

**不需要**：Docker、数据库服务、AI API 密钥、npm。

---

## 2. 目录与数据位置

| 路径 | 内容 |
| --- | --- |
| `design/` | 服务端代码（`demo_server.py` 入口） |
| `ui/` | 前端静态资源 |
| `validation/` | 测试脚本与冻结结果 |
| 默认单档案库 | `~/.skillpath-demo/skillpath.sqlite3`（`--db` 可改） |
| `start-skillpath.cmd` 默认库 | `~/.skillpath-demo/group33-poc.sqlite3` |
| `start-skillpath.cmd learner` | `~/.skillpath-demo/group33-learner.sqlite3` |
| `start-skillpath.cmd fresh` | `%TEMP%/skillpath-demo-*.sqlite3` |
| 多账户删除账本 | 由 `--deletion-log` 指定，**必须与数据库分开** |
| 权益清单 | 账本同级 `rights/<recovery_id>.json`，可用 `SKILLPATH_RIGHTS_DIR` 另存 |

`.gitignore` 已忽略 `*.sqlite3`、`.env`、`__pycache__` 等；真实作答、档案与填过的表格放仓库外。

---

## 3. 启动模式

### 3.1 Windows 双击 / 脚本

```powershell
.\start-skillpath.cmd          # 单档案演示（K09/K10 正式题组）
.\start-skillpath.cmd fresh    # 临时新演示库
.\start-skillpath.cmd learner  # 空白学习档案，从 K01 起步
```

### 3.2 手动启动（原有）

```powershell
py -3 -B design/demo_server.py --db "$env:TEMP\skillpath.sqlite3" --open-browser
py -3 -B design/demo_server.py --phase3-poc --db "$env:TEMP\poc.sqlite3"
py -3 -B design/demo_server.py --learner --db "$env:TEMP\learner.sqlite3"
py -3 -B design/demo_server.py --learner --admit-pilot --db "$env:TEMP\checked.sqlite3"   # 记录员核对先修后
py -3 -B design/demo_server.py --port 8766    # 端口占用时
```

### 3.3 多账户受邀模式

```powershell
$pilotDir = Join-Path $env:TEMP ("skillpath-pilot-" + [guid]::NewGuid())
$pilotDb  = Join-Path $pilotDir "pilot.sqlite3"
$ledger   = Join-Path $pilotDir "independent/deletions.jsonl"

# 先邀请（口令在终端提示输入并确认），可重复邀请多个合成账户
py -3 -B design/demo_server.py --multi-pilot --phase3-poc --db $pilotDb --deletion-log $ledger --invite pilot-a
py -3 -B design/demo_server.py --multi-pilot --phase3-poc --db $pilotDb --deletion-log $ledger --invite pilot-b

# 再启动服务（不带 --invite）
py -3 -B design/demo_server.py --multi-pilot --db $pilotDb --deletion-log $ledger --open-browser
```

- `--phase3-poc` 给合成演示数据；不加则新账户为空白学习者（从 K01 起步）。
- `--admit-pilot` 仅用于空白档案，授予 K09/K10 学习准入（21 天，不给成绩）。

### 3.4 coach 模式（2.0 新增）

```powershell
# 单档案教练模式：子技能 + 程序化出题 + 沙箱 + BKT/FSRS + 矫正闭环
py -3 -B design/demo_server.py --coach --db "$env:TEMP\skillpath-coach.sqlite3" --open-browser

# 空白学习者（脚手架 L0→L4）
py -3 -B design/demo_server.py --coach --learner --db "$env:TEMP\skillpath-coach-learner.sqlite3" --open-browser

# 关闭沙箱（自动降级为短答判分）
$env:SKILLPATH_SANDBOX = "off"
py -3 -B design/demo_server.py --coach --db "$env:TEMP\skillpath-coach.sqlite3"
```

- `--coach` 与 `--multi-pilot` 组合：`--coach --multi-pilot --deletion-log ...`（实现时校验组合）。
- 默认只监听 `127.0.0.1`，按 Ctrl+C 停止。

---

## 4. 配置项

| 配置 | 方式 | 默认 | 说明 |
| --- | --- | --- | --- |
| 端口 | `--port` | 8765 | 占用时改 8766 |
| 数据库路径 | `--db` | `~/.skillpath-demo/skillpath.sqlite3` | 单档案/多账户分开 |
| 打开浏览器 | `--open-browser` | 关 | 绑定后打开 |
| 模式 | `--phase3-poc` / `--learner` / `--coach` / `--multi-pilot` | 单档案 | 互斥规则见 `main()` |
| 删除账本 | `--deletion-log` | 无 | 多账户必需；与库路径不同 |
| 权益目录 | 环境变量 `SKILLPATH_RIGHTS_DIR` | 账本同级 `rights/` | 独立保管 |
| 公开源 | `--public-origin https://host[:port]` | 无 | 仅多账户 + 代理 |
| 沙箱开关 | 环境变量 `SKILLPATH_SANDBOX=off` | 开 | 关闭后降级 |
| 邀请 | `--invite USERNAME` | 无 | 仅多账户；本地邀请后退出 |
| 准入 | `--admit-pilot` | 关 | 仅空白档案/非演示邀请 |

**启动参数校验**（`main()`）：
- `--multi-pilot` 必须配 `--deletion-log`；`--invite` 仅多账户。
- `--learner` 不能与 `--multi-pilot` 同用。
- `--public-origin` 仅 `--multi-pilot` 且非 `--invite`。
- `--admit-pilot` 需 `--learner` 或非演示邀请，且不能与 `--phase3-poc` 同用。
- 数据库与账本路径不能相同。

---

## 5. 沙箱前置与安全

### 5.1 运行方式
- 子进程：`python -I -S <workdir>/solution.py`，工作目录为临时空目录。
- 资源：超时 2 秒、内存 128MB、输出截断 8KB。
- 防护：AST 白名单 + `sys.addaudithook` 拒绝 `open`/`socket`/`subprocess`/`os.system` 等。

### 5.2 平台差异

| 平台 | 隔离手段 | 备注 |
| --- | --- | --- |
| Linux / macOS | `resource.setrlimit(RLIMIT_AS)` + 子进程 | 较强 |
| Windows | 子进程 + 超时 + 输出截断；内存限制用 Job Object（可用则用） | 较弱；课程本机可接受 |

### 5.3 约束
- **不得暴露到公网**：沙箱是课程本机级别，不是多租户沙箱。
- 只运行受控的合成档案；不处理真实个人数据。
- 需要更强隔离时改用 Docker（无网络、只读、内存/CPU 限制）或 gVisor/Firecracker；见 [architecture.md](architecture.md) §5。

### 5.4 关闭沙箱
```powershell
$env:SKILLPATH_SANDBOX = "off"
```
`write_function` 自动改判 `predict_output` 短答；`/run` 返回 503 `sandbox_unavailable`。

---

## 6. 目标课程部署（HTTPS 代理，待验证）

> 本机已用临时证书和回环代理演练；**目标域名、真实浏览器会话、持久卷、监控、网络压测与恢复演练尚未执行**。

```powershell
# 1) 准备独立试点目录与账本；邀请账户
$PILOT = "$env:TEMP\skillpath-proxy-" + [guid]::NewGuid()
$env:SKILLPATH_RIGHTS_DIR = "$PILOT\rights"
py -3 -B design\demo_server.py --multi-pilot --db "$PILOT\live.sqlite3" --deletion-log "$PILOT\events.jsonl" --invite trial-a

# 2) 以配置源启动（服务仍只监听回环）
py -3 -B design\demo_server.py --multi-pilot --db "$PILOT\live.sqlite3" --deletion-log "$PILOT\events.jsonl" --port 8765 --public-origin https://pilot.example.test
```

**代理要求**
1. 唯一 HTTPS 站点（小写 DNS 或 IPv4；443 省略；非默认端口保留；不带路径/查询/片段）。
2. 仅转发到 `http://127.0.0.1:8765`；拒绝未知站点。
3. 保留原 `Host`、`Origin`、`Cookie`、`Set-Cookie`、方法、路径；不替写请求补 `Origin`。
4. 过滤外来 `Forwarded`/`X-Forwarded-*`。
5. 限制请求大小、超时、登录频率；转发带长度的 JSON；停用页面/API 缓存。
6. 不记录口令、Cookie、正文、导出内容；不把应用端口开放到局域网/公网。

**验证**（`validation/phase3/proxy.md`）：`py -3 -B validation\check_public_origin.py` 预期四项 `ok`；手工 `curl` 依次 403、200、403、403。

---

## 7. 备份与恢复

### 7.1 备份

```powershell
py -3 -B design/pilot_recovery.py backup "$pilotDb" "$backupDir\older.sqlite3"
```

- 使用 SQLite 在线备份写一致快照到**不存在的新路径**；不要只复制 `profile` 表。
- 同时保留最新独立删除账本与权益清单；**不能与数据库从同一旧快照回退**。

### 7.2 恢复

```powershell
# 停掉源实例；使用最新独立账本
py -3 -B design/pilot_recovery.py restore "$backup" "$restoredPath" --deletion-log "$ledger"
# 以新路径启动服务
py -3 -B design/demo_server.py --multi-pilot --db "$restoredPath" --deletion-log "$ledger"
```

恢复会：校验账本头与 `recovery_id`、逐条校验记录、校验权益清单摘要与序号、核对邀请身份、推进账户 ID 高水位、重放删除（账户/日志/导出）、清空旧会话、`integrity_check` 与 `foreign_key_check`。缺失或不一致 → 拒绝恢复。

### 7.3 旧库升级（coach 模式）

1. 停写，完整备份。
2. 只读预览：`py -3 -B validation/preview_upgrade.py "<备份路径>"`。
3. 首次以 `--coach` 启动：回放旧证据初始化 `skill_state`；回填 `issued_fingerprints`；不改写封账。
4. 升级后重新备份。

---

## 8. 运行检查清单

| 检查 | 命令 |
| --- | --- |
| 原有专项 55 项 | `.\verify-skillpath.cmd` |
| 原有 5 套回归 | `py -3 -B validation/check_learning_flow.py` |
| 参考规则 43 项 | `py -3 -B validation/check_reference_rules.py` |
| 旧版原型脚本 | `node validation/check_prototype_script.cjs` |
| 多账户 | `py -3 -B validation/check_phase3_multi.py` |
| 恢复 | `py -3 -B validation/check_pilot_recovery.py`、`check_recovery_order.py` |
| 负载 | `py -3 -B validation/check_mixed_workload.py`（及 `--compact`） |
| 回放 | `py -3 -B validation/phase3/replay.py` |
| TLS 代理 | `py -3 -B validation/check_public_origin.py` |
| 浏览器（需 Chrome） | `py -3 -B validation/check_learning_ui.py` 等 |
| 新增 coach | `py -3 -B validation/check_coach.py`、`check_sandbox.py`、`check_coach_api.py`（已实现，共 42 项） |

---

## 9. 排障

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `Cannot start ... on port 8765` | 端口占用 | `--port 8766` |
| `This file has a different profile mode` | 用错 `--db` 的档案模式 | 换新 `--db` 路径 |
| `Multi-account mode requires an independent deletion log` | 缺 `--deletion-log` | 补参数；账本与库路径不同 |
| `Use a separate SQLite path ...` | 单档案/多账户混用同一库 | 分开库路径 |
| `403 forbidden_origin` | Host/Origin 不匹配 | 用配置的访问地址；检查代理是否保留原始头 |
| `401 sign_in_required` | 未登录/会话过期 | 重新登录（8 小时） |
| `409 delete_preview_stale` | 预览变化/过期/重启 | 重新预览 |
| `503 storage_busy` | SQLite 忙 | 稍后重试；检查是否有长事务 |
| `503 recovery_required` | 账户操作需重启核对 | 重启服务，核对账本与权益清单 |
| `503 sandbox_unavailable` | 沙箱关闭或不可用 | 设 `SKILLPATH_SANDBOX=off` 走降级，或检查 Python 子进程权限 |
| `410 quiz_expired` | 未交卷超过 30 分钟 | 重新领卷（如资格仍允许） |
| 恢复失败 `Missing account rights manifest` | 缺权益清单 | 使用最新独立副本；无法确认则停止恢复 |
| `Deletion ledger belongs to a different pilot database` | 账本与库不匹配 | 使用对应数据集的账本 |

---

## 10. 停止与清理

1. 页面退出账户。
2. 关闭代理入口（如启用）。
3. 应用终端 Ctrl+C。
4. 仅清理本次临时目录（`echo %PILOT%` 核对）；不要删除真实档案、账本、权益清单与导出文件。

---

## 11. 已知限制

- 沙箱为课程本机级别；Windows 隔离弱于 Linux。
- 概率模型参数未校准；界面标注「未校准」。
- K11–K24 无自动判题；仅材料与技能节点。
- 目标 HTTPS 部署、真实浏览器会话、网络压测、宿主恢复演练未执行。
- 真人试用与学习效果评估未开始。
- 在线模型调用为零；`api_adapter_example.py` 仅离线校验。
