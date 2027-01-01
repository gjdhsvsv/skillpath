# V1.0 运行、升级与复验

本页面向本机演示和验收人员。首次安装先读 [README](../prototype/README.md)，运行结果见 [V1.0 验证记录](v1-verification.md)和 [M6 历史记录](m6-verification.md)。演示默认只用本机规则，能从创建目标一直走到学习、补录、统计和改期。使用合成账号和练习文件即可。

## 升级演示 <a id="upgrade"></a>

1. 检查浏览器中是否有未保存的输入、计时中的学习或未处理的分析。需要切换服务时先保存，按实际情况暂停、核对用时或放弃。升级脚本不替学习者决定时长。
2. 确认数据库名称、端口、迁移版本和备份存放位置。演示使用 `.env.demo.v01`、`skillpath_demo_v01`、回环端口 55432。先在仓库外制作加密备份，在空库验证能还原，再在副本上连续迁移两次。核对账号、任务、学习位置、已确认时长、资料状态和计划版本。无需清空数据卷或改动原有账号。
3. 停止旧的本机 Web 和 Worker。在仓库根目录用 PowerShell 运行下方命令。启动器读取锁文件，等待 PostgreSQL 就绪，按顺序执行迁移，应用已复核的样例，再启动界面和 API。不要在已有库上手工覆盖迁移号。
4. 打开 [本机界面](http://127.0.0.1:5173/)，使用演示账号登录，查看工作台、最近记录和资料入口。检查 5173 的 API 代理与 8000 的 `/api/v1/openapi.json`，版本应为 `1.0.0`。在「AI 授权与活动」核对各项服务未启用。若迁移或核对失败，保留现场，先在独立库复现问题，不对已有数据就地回滚。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\ops\start.ps1 -Environment demo
```

本机演示从 `0007_reviews` 升级时，按本人选择放弃了当时唯一在计时的练习。未新增记录、计入额外时长或完成原任务。放弃前后各留一份加密快照。迁移至 `0018_privacy_reviews` 后又留一份，随后升级至 `0020_retry_receipts`。三份快照都在用户目录的 `.skillpath/skillpath-demo-v01/recovery/`，已验证按当前 Windows 用户解密并在独立库还原。它们包含私人数据，只留在原机，格式与后文的周期备份演练不同。

最后一次升级在隔离副本上连续执行两次。切换后用升级前快照核对了原会话、位置、记录、任务、目标关联、作息和计划。演示保留 2 个账号、2 个目标、5 个任务、1 条学习记录、4 份资料和 10 个章节。登录、工作台、退出和接口版本均已验证，外部能力 0/6 启用。

**旧分析编号。** 0019 为审计事件增加可选的计划引用。0020 在未发出的请求换授权或换模型重试时更换编号。它不能还原早期版本已经覆盖的授权来源。升级前可用下列只读查询筛查曾被多次引用的编号。本机结果为 0。命中也可能是同一授权下正常去重，需要核对授权与调用时间。无法确认来源时，放弃旧建议，重新核对授权，保留原用量账目，避免基于旧链接自动重试。

```sql
SELECT count(*) AS repeated_receipts
FROM (
  SELECT user_id, operation, result_ref FROM request_keys
  WHERE operation IN ('POST /api/v1/analyses', 'POST /api/v1/service-jobs')
  GROUP BY user_id, operation, result_ref HAVING count(*) > 1
) AS receipts;
```

## 检查与恢复 <a id="checks"></a>

从仓库根目录使用单独的 PowerShell 窗口，确保 Docker Desktop 已启动，Python、uv、Node、npm 和 Chrome 已按安装说明准备好。开发、验收与演示数据库分开。测试库只使用合成数据，固定到 55434。先运行测试启动器，成功后再运行浏览器。每条命令都应正常退出，遇到失败先核对输出。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\ops\start.ps1 -Environment test
$py = (Resolve-Path -LiteralPath backend\.venv\Scripts\python.exe).Path
$env:SP_ENV_FILE = (Resolve-Path -LiteralPath .env.test).Path
$env:PYTHONPATH = (Resolve-Path -LiteralPath backend).Path
& $py -X utf8 backend\tests\browser_run.py
& $py -X utf8 backend\tests\journal_eval.py
& $py -X utf8 backend\tests\recovery_run.py
```

- 启动器运行 Ruff、Pyright、pytest、Vitest 和前端构建。浏览器测试要求最新构建，使用 5175 与临时账号，结束后清理。受邀多用户流程用 `browser_run.py --m6`。多预设、布尔索引和无目标时恢复计时用 `browser_run.py --v1`，在专用临时空库中模拟新资料通过审核，完成后移除临时库。外部响应使用本机替身，授权失败应阻止发送。
- [离线日志评估](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/journal_eval.py)衡量候选活动、时长和困难分类。命中样本不代表已学会。计时与日志同时出现时，应先关联已有记录，只确认遗漏的部分。
- [恢复演练](https://github.com/gjdhsvsv/skillpath/blob/main/ops/recovery.md)在 55434 所在测试集群创建一次性库，分别演练当前副本和需要重放隐私决定的旧副本。只使用合成数据。恢复后应拒绝旧登录，防止已删除的数据重新出现。生产前仍需验证实际介质和权限。
- 试用首个管理员时按 [README](../prototype/README.md) 在交互终端创建，再从管理中心生成邀请。平常演示使用学习者账号。导出、注销、批量清理等操作请用独立测试账号。

### 隔离的 HTTPS 检查

在同一测试窗口构建两份本地镜像。首次构建需要能获得锁定依赖和基础镜像。核对默认 Docker 引擎指向本机，不设置远程上下文。脚本在随机 Compose 项目内生成临时凭据与证书，只在回环地址开放临时端口。运行中不要替换镜像。运行结束检查临时项目清理结果。

```powershell
docker build -f deploy/backend.Dockerfile -t skillpath-m6-check-api:local .
docker build -f deploy/gateway.Dockerfile -t skillpath-m6-check-gateway:local .
& $py -X utf8 backend\tests\deployment_run.py
```

[候选部署手册](https://github.com/gjdhsvsv/skillpath/blob/main/ops/production.md)另列 Linux 权限、数据库初始化、生产域名和证书、隐私清单、健康检查及升级要求。本机隔离检查不能证明公网可用性、真实故障恢复或月度运行指标。

## AI 与本机维护 <a id="ai"></a>

目标整理可直接由 Web 进程处理。其他五项通过数据库排队，启动 Worker 才会消费。关闭外部服务时可以运行本地维护，清理过期候选和处理停滞作业。演示启动器不会自动打开外部 AI。下方命令在另一个未配置任何外发开关的窗口运行一次，去掉 `-Once` 可常驻，按 Ctrl+C 退出。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\ops\worker.ps1 -Once
```

| 用途 | 进程开关 | 触发与范围 |
| --- | --- | --- |
| 目标整理 | `SP_GOAL_AI` | 本人主动提交目标草稿，含目标描述和学习方向 |
| 知识困难 | `SP_DIFFICULTY_AI` | 只有保存时明确授权且版本一致的知识困难才自动排队，发送描述与固定主题 |
| 日志候选 | `SP_JOURNAL_AI` | 核对并提交选定的日志文字与公共知识点名称 |
| 目录映射 | `SP_MAPPING_AI` | 主动提交可用的目录文字与公共知识点名称 |
| 章节比较 | `SP_RECOMMENDATION_AI` | 说明需求并选择 2～5 个审核通过的候选章节 |
| 单次学习时长 | `SP_PROFILE_AI` | 先预览本人统计，核对有效会话数、中位数和上下四分位数后再发送 |

真实使用前先确认模型、测试范围和可用额度。只有 demo 可读取用户私有目录下的 `tongji_api_key`。部署使用单个 `goal_provider.json`，只按[受保护的部署配置](11-deployment.md)调整地址、模型和预算。开关值为 `1` 才会启用，在 Web 和相关 Worker 的启动窗口保持一致。还需满足管理员策略、本人授权、用途和预算等条件。凭据不要写进环境文件、命令行、日志或报告。

换模型或撤权后重新读取授权页。旧页面不得发起新分析。提交时版本缺失或过期，先重读并核对，不自动重发。时长分析确认的是已展示的统计预览。停止使用时撤回个人授权，清除相应进程开关并重启。已发出的请求无法收回，用量不明时先核对活动账目。默认模型和下一轮试验建议见[同济模型对照](m6-model-comparison.md)。

## 负载复验 <a id="load"></a>

先完成上述测试环境和镜像准备。以下各行独立运行，不要同时启动多个压力测试。服务端使用合成响应，正常延迟为 0.1 秒，慢响应为 3 秒。压力数据不进入公共课库。各轮耗时和限制见[本机性能记录](m6-performance.md)。

```powershell
& $py -X utf8 backend\tests\performance_run.py --gateway --quick
& $py -X utf8 backend\tests\performance_run.py --gateway
& $py -X utf8 backend\tests\performance_run.py --gateway --slow
& $py -X utf8 backend\tests\browser_performance.py --full
& $py -X utf8 backend\tests\browser_performance.py --full --slow
```

- `--quick` 只检验工具。HTTP 去掉 `--gateway` 可在临时库直连本机 Web，便于诊断。完整 HTTPS 测量经过 Nginx，每轮重置快照。分别统计六种操作、写入数和后台终态。
- Chrome 使用已登录的合成用户替代一位客户端，同时保留另外 19 个 HTTP 操作。冷、热缓存各测工作台和图谱 30 次。加 `--output` 可指定新的仓库外 JSONL 路径保存测量值。
- 程序正常结束只说明采样和核对完成。逐轮与[第 8 节](10-test-plan.md#performance)的阈值对照，报告超时、失败、积压与资源占用。同机结果和规定的异机验证分别记录。
