# M6 实现与验证追踪

2026 年 12 月 27 日，`dev-v2`。本页保留 M6 候选阶段的原始结果和当时的缺口。M6 从 V0.1 提交 `1dbd482` 开始开发。换肤提交 `fe9bc20` 仅含前端 12 个文件。[开发路线](12-roadmap.md#coverage)中的 53 项必须需求全部保留。[V0.1 盘点](v0.1-coverage.md)只描述原型。后续功能、内容扩展和新增回归见 [V1.0 本地功能验证](v1-verification.md)。

[阶段证据](#evidence) · [候选复验](#candidate) · [独立库场景](#journeys) · [授权与预算](#authorization) · [权限与重试](#retry-receipts) · [规则选材](#recommendations) · [日志与困难](#journal) · [隔离恢复与升级](#recovery) · [本机负载](#load) · [同济接入](#tongji) · [模型配对](#model-comparison) · [设计取舍](#decisions) · [复审修复](#review) · [功能](#functional) · [业务规则](#rules) · [贯穿场景](#acceptance) · [非功能](#quality)

## 1. 阶段证据 <a id="evidence"></a>

| 范围 | 已观察到的结果 | 证据边界 |
| --- | --- | --- |
| 换肤阶段 | Vitest 20 项、Chrome 测试库 37 项、演示库 3 项通过。Chrome 检查 8 种状态 × 25 种宽度（320～1440px），无横向溢出或导航标签断行 | M6 开发前的本机记录。窄屏为浏览器模拟 |
| M6 首轮后端 | 本机合成测试，pytest 723 项通过，127.86 秒 | 本机 `.tools/m6all1.txt` 仅有整批结果。后续实现、迁移和用例已变更 |
| M6 首轮 Chrome | 目标基础 3/3、日历和目标编辑 12/13、学习 11/11、困难分析 10/10 | `.tools/m6chrome1.txt`。清空时长、仅中文预览有缺口，保存后放宽语言并确认路线，5 秒内未找到「打开第一节」链接 |
| 修复后复验 | 日历和目标编辑组 13/13 通过，28.5 秒，含上述原失败路径 | `.tools/m6reg5.txt`。仅该次分组复验，不跨轮相加 |
| M6 后端第二批 | pytest 953 通过、2 跳过，230.64 秒。Windows 跳过 Linux 挂载及只读权限两项，另有 POSIX 专项 2 项通过 | `.tools/m6all2.txt`、`m6posixrun1.txt`。整批记录早于本轮异步授权变更 |
| [异步目标](06-api-design.md#m6) | [目标解析](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_analyses.py)与[异步专项](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_async_goal.py)共 37 项通过，16.42 秒。异步 POST 缺授权 ETag 返回 428，旧值 412，均无预留或发送 | `m6async1.txt`。该批次早于同步与异步统一校验。先前 `m6reg7.txt` 目标编辑与日历 14/14，含仅提交一次、等待时本机预览及采纳保留原话 |
| 前端复验 | Vitest 30/30。[M6 浏览器组](https://github.com/gjdhsvsv/skillpath/blob/main/frontend/acceptance/m6.spec.ts)原场景 10/10，30.8 秒，覆盖邀请与禁用、双目标、碎片、预算、书签、日志、导出、成果、回收和撤权 | `m6unit8.txt`、`m6reg8.txt`。`m6build7.txt` 记录 TS2315，后续 `m6reg8build.txt` 类型检查与构建通过 |
| 关闭 AI 全流程 | 将注册用例延伸到开课、统计与下周改期。前两轮均为 9/10。保存记录后，第一轮选择器多取 5 项统计，第二轮等待「用时与进度统计」超时 | `m6journey1.txt`、`m6journey2.txt`。两次都未完成改期，单独记录扩展场景 |
| [扩展场景第三轮](https://github.com/gjdhsvsv/skillpath/blob/main/frontend/acceptance/m6.spec.ts) | 10/11，39.2 秒。关闭 AI 的受邀学习者完成注册、学习、统计和下周改期。授权过期的本机模拟通过，重读后须重新确认内容和时长预览 | `m6journey3.txt`。日志场景刷新后漏点「查看全文」，等候「同意本机提取并预览」8 秒超时。第四轮补点后通过 |
| Chrome 扩展第四轮 | **11/11，27.5 秒**。关闭 AI 的受邀学习与改期、本机模拟授权过期和日志日期校验均通过。受邀账号在窄屏按 Alt+Shift+M 聚焦并展开菜单，Esc 关闭后焦点回到菜单按钮 | `m6journey4.txt`。清理前核对 AI 调用与作业均为 0，11 个账号、1 个邀请及关联数据无残留 |
| 界面复验 | Chrome、Edge 的知识图谱固定窄屏 16/16，缩窗 4/4，日历翻周 20/20，抽查控件中心命中 99/99。暗色提示对比度 8.02:1 | `screens/m6-visual-213231/report.json`。从 375 或 1280px 缩至 320px，选中节点仍可见、可点。各指标分开统计，仅浏览器模拟 |
| 本机部署 | 临时 HTTPS 环境通过登录、权限、退出及日志检查。复跑中两个维护进程共用受保护的清单，未登录、请求校验失败及正常退出分别返回 401、403、204 | `m6tls2.txt`、`m6tls3.txt`、`m6tls4.txt`、[部署脚本](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/deployment_run.py)。已移除临时项目及卷 |
| M6 后端第三批 | pytest **1060 项通过、2 项系统跳过**，265.74 秒。Windows 跳过 Linux 维护挂载及只读文件权限检查 | `m6all3.txt`。早于数据库权限收窄、0020 和部分新增场景，仅作阶段记录 |
| Linux 补测 | [POSIX 挂载与只读文件权限](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_production.py)专项 2 项通过，1.59 秒 | `m6posixrun2.txt`。另 42 项未选中，与第三批分开计数 |
| 0019 测试库 | 计划、账户及升级专项 72 项通过，55.70 秒 | `m6trace1.txt`。[计划审计迁移](https://github.com/gjdhsvsv/skillpath/blob/main/backend/migrations/versions/0019_plan_trace.py)及[隔离恢复](#recovery)均使用合成库，后续 5173 演示已从 0018 升至 0020。见[运行与升级说明](m6-operations.md#upgrade) |
| 独立库复验 | 困难来源新增 9 例修复前失败、修复后通过，相关 16 个文件共 281 项通过。位置继承新增 10 例，相关 25/25 通过 | [复审修复](#review)列出反例与代码。各专项可能重叠，不相加 |
| 授权与服务限额 | 开发 Agent 报告新增 5 项通过，含授权校验及 [AI-08、AI-09](#authorization) | 本机模拟响应，与后端整批结果分开记录 |
| [独立 PostgreSQL 场景](#journeys) | 开发 Agent 报告学习流程前两例 2/2，公共发布正序、逆序各 3/3，并发恢复 1/1 | 发布用例只计 3 个不同场景。仅限所列接口与合成数据 |
| 独立库补测 | 开发 Agent 报告[学习流程后两例](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_learning_journey.py) 2/2，[服务故障及适配器切换](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_fallback_journey.py) 6/6 | 模拟时钟、设备条件和外部服务，未进行真机或真实平台测试 |
| [权限与重试](#retry-receipts) | 权限收窄后升级回归 2 项通过。旧地址误读新结果复现 2 例，0020 重试及并发专项 **20/20**，15.72 秒 | `m6replayRed.txt`、`m6replayGreen.txt`。包括 Worker 及账号锁场景 |
| [0020 隔离恢复](#recovery) | 初始结构对照 6 类一致，首次还原被拒。改写两条触发器条件后，最近副本与旧副本均恢复通过 | `m6schema5.txt`、`m6recovery0020.txt`、`m6recovery0020b.txt` |
| M6 后端第四批 | pytest 1072 项通过、1 项失败、2 项系统跳过，305.62 秒。[启动 Web 应用](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/main.py)时向连接工厂传入 `web=True`，HTTPS 测试替身未接收该参数 | `m6all4.txt`。修正[测试替身](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_production.py)并核对参数与[连接池](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/config.py)大小 15，`m6httpsFix.txt` 4 项通过，5.19 秒 |
| M6 后端第五批 | pytest **1074 项通过、2 项系统跳过**，327.99 秒。Linux 另补 POSIX 维护挂载和只读文件权限 2 项通过，2.20 秒 | `m6all5.txt`、`m6posixrun3.txt`。[J16 入账](#journal)、[隐私来源](#review)和[触发器定义重建](#recovery)计入第五批，未另加次数 |
| 静态与结构复核 | 类型检查 0 错误、0 警告。Ruff 检查及格式核对通过，覆盖 146 个文件。0020 的列、约束、索引、函数、触发器和授权 6 类一致 | `m6typeFin3.txt`、主 Agent 报告的 Ruff 结果、`m6schema6.txt` |
| M6 后端第六批 | Windows 下 pytest **1,089 项通过、2 项跳过**，256.36 秒 | `m6all6.txt`。跳过 Linux 维护挂载的 POSIX 属主与权限、只读文件权限两项。第五批的 Linux 补测结果不计入本轮 |
| [学习专项](#learning-check)后整批回归 | 5175 测试库 Chrome 五组 **51/51**，含 F10 三入口与 F31 五类草稿 | `m6bridgeFull.txt`。[分组结果](#candidate)与此前 49 项整批及各专项分开统计 |

以下按[测试计划](10-test-plan.md#release)追踪 **53 项功能、11 条规则、18 个场景和 39 项非功能指标，共 121 项**。通过限于表中可复查的本机分支。局部表示已实现或分项已测，列出的剩余步骤未验证。真人待验表示自动化不能回答该项体验问题。失败保留原轮结果，不以后续单项成功覆盖。文件短名均相对本机 `.tools/`。各批次独立记录，不累计跨轮通过数，不作整版验收、完整月可用性或正式上线结论。

### M6 候选工作区复验 <a id="candidate"></a>

**离线重建。** `m6clean.txt` 记录检查时的白名单包含 333 个源文件。原有 197 个删除项、配置、旧产物及课程稿均排除。在临时空目录仅用本机缓存执行 `uv sync --locked --offline` 和 `npm ci --offline`。通过种子检查并生成 4 份练习，Vite 构建、Vitest 30/30 和 Ruff 检查均通过。升级、服务降级、学习和公共发布 4 个后端测试文件共 16/16 通过（27.06 秒）。测试连接沿用原工作区 `.env.test`，仅指向测试库。临时目录已移除。复验范围限源码和依赖重建，未在新机器上重装整套环境。

**学习组首轮 9/11。** `m6browserFinal.txt` 中两处旧断言只预期 `recommendation_id`。[启动会话](https://github.com/gjdhsvsv/skillpath/blob/main/frontend/src/study.ts)时如有材料还会提交 `item_id`。[修正用例](https://github.com/gjdhsvsv/skillpath/blob/main/frontend/acceptance/study.spec.ts)后核对请求及响应的实际章节。开始补学一例为 `rename`，继续复习另一例为 `subset`。本次只改断言，学习组复跑 11/11。

**Chrome 两次整批回归。** 5175 测试环境前批 49/49（`m6browserFinal2.txt`），本轮 51/51（`m6bridgeFull.txt`）。此前 Vitest 30/30（`m6unitFin3.txt`）及 vue-tsc、Vite 构建（`m6browserFinal2build.txt`）通过。各轮与临时目录复现、M1 和 M5 的历史数据分开计数。

| 组别 | 前批通过 | 前批耗时 | 本轮通过 | 本轮耗时 |
| --- | --- | --- | --- | --- |
| 目标基础 | 3/3 | 40.8 秒 | 3/3 | 8.1 秒 |
| 日历与目标编辑 | 14/14 | 54.9 秒 | 14/14 | 35.9 秒 |
| 学习 | 11/11 | 44.2 秒 | 11/11 | 36.4 秒 |
| 困难分析 | 10/10 | 20.9 秒 | 10/10 | 18.8 秒 |
| M6 扩展 | 11/11 | 30.4 秒 | 13/13 | 38.5 秒 |

[390 × 844 触屏模拟](https://github.com/gjdhsvsv/skillpath/blob/main/frontend/acceptance/calendar.spec.ts)中，触摸选中周二 19:00～19:30，方向键移动焦点且不越界，空格与 Enter 切换选择，Tab 离开网格后聚焦「按起止时间选择」。保存后下周仍显示周二 19:00～20:00，页面无横向溢出。手机实机、真人使用和生产环境不在这批验证范围内。

**接口目录核对。** <a id="api-catalog"></a>主 Agent 将[第 06 章 §4.1～4.6](06-api-design.md#catalog)与 5173 演示环境的 `/api/v1/openapi.json` 对照，共 **99 条路径、134 个操作**。规范化路径参数名后，按 HTTP 方法和路径逐项比对，目录无缺漏、无额外项，OpenAPI 中的 `operationId` 无重名。§4.7～4.8 的设计说明不计入。本次未逐项验证所有字段含义和错误处理。

**部署范围。** [第 11 章](11-deployment.md#environments)已按现有脚本区分 Windows 开发、演示、隔离测试与 Linux 单机候选。[启动脚本](https://github.com/gjdhsvsv/skillpath/blob/main/ops/start.ps1)在测试模式下运行静态检查、pytest、Vitest 和前端构建，[Chrome 检查](m6-operations.md#checks)单独运行。[Linux 候选](11-deployment.md#production)使用独立 Compose，仅在回环地址演练 HTTPS。正式入口、异机备份和持续监控仍未验证。

### 本机交互与独立库场景 <a id="journeys"></a>

**Chrome 第四轮。** [受邀流程](https://github.com/gjdhsvsv/skillpath/blob/main/frontend/acceptance/m6.spec.ts)在下周一至周五 19:00～20:00 连续拖选、反选取消、重新选择，半小时格数依次为 10、0、10。临时取消该周的周二时段后，可用时间由 300 降至 240 分钟，上限由 240 降至 192 分钟。预览保留原计划，确认并刷新后显示新版本，统计仍为 1 笔。日志场景展开全文后得到日期待定的 20 分钟候选，日期为空时禁止新增，补日期后可选。最终选择忽略，记录数与用时未变。

**开发 Agent 报告的独立库复验。** 以下按接口断言列出，浏览器操作另计。

- [学习与起点](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_learning_journey.py)覆盖三类目标。课程完成 2/2、作品在 1/2 时提交，均由本人决定达成。技能仍有独立练习待做，不能借用作品，补做后保留两次读表依据。另一例中，即使图谱将 C 和 Python 文件遍历标为相关，已有的 C 经验也不缩短 Python 路线。本人更正 Python 自评后，只要求理解的课程跳过已知步骤，要求独立实践的目标保留这一步。调序后往返图谱，路线及另一目标不变。
- [公共发布](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_publication_journey.py)覆盖 D08、IT-09 的并发分支和 F47。Java 第 11 行重复被拒，修正后发布 10 个节点。合并成环、停用导致前置缺失分别被拒。修正依赖后剩 8 个有效节点，两笔 420 秒旧记录仍指向原任务及章节。两名管理员并发发布反向依赖时只有一方成功，另一方返回 409，重做预览因成环返回 422。
- **目录审核。** F47 使用合成响应。接受两章目录候选后关闭服务，第 2 章含未知项，审核返回 422。在原批次手动改为 `py.check` 并确认发布后，另一账号才可见。公共知识点集合未改变。真实平台的[三章样例](#tongji)另计。
- [并发恢复](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_privacy_sources.py)中，恢复第 2 步的请求等待新会话启动。新会话继承第 1 步，恢复重交返回原结果。彻底清理第 1 步后，会话位置清空、版本加 1，已恢复的第 2 步仍保留原位置。此例先单独复验，后与[另三项导出、清理用例](#review)一并通过第五批回归。
- **E2E-07。** 日历已有 45 分钟电脑题和 12 分钟补学。指定手机和可用 15 分钟，推荐命中已排补学。实学 660 秒后仅补学标为完成，不再重复推荐，原题仍可续。统计增加 1 笔、660 秒。
- **暂停跨日。** 23:55 暂停目标和会话，次日 08:00 工作台只推荐另一目标，完成后统计 1 笔 420 秒。恢复原目标后回到同一会话的「路径筛选第 3 步」，当天已完成项不变。
- **F43 / REC-02。** 模拟解析关闭、未授权、超时、服务错误和预算耗尽，五种情况均保留草稿，不自动建目标。手填后可由库内推荐换课、确认 120 分钟可用时间的周计划、完成两项任务，统计各为 2 笔 600 秒。仅超时和服务错误各进入模拟适配器 1 次。
- **F38 / EXT-02。** 同一目标描述和方向分别交给两个模拟适配器。更换后先返回 403，重新授权才可提交。两边各执行 1 次，候选相同、解析编号不同，均未创建正式目标。尚未在同一组输入上对照真实与模拟服务。

<a id="learning-check"></a>**学习专项（截至 2026-12-27 北京时间 23:38）。** 以下三组单独计数，不并入此前全量回归。5173 演示进程尚未重启以载入最新后端修改。

| 组别与本机日志 | 结果和范围 |
| --- | --- |
| Python `m6bridgePy1.txt` | 49/49，含 48 项日志纯函数测试及 1 项[跨日暂停](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_learning_journey.py)。F34 中，目标暂停期间过了原截止日（12 月 22 日），次日工作台和排程预览只列另一目标，无暂停目标的期限提示。另一目标可完成，恢复后预览重新标出原期限。未开放通知渠道 |
| [M6 组](https://github.com/gjdhsvsv/skillpath/blob/main/frontend/acceptance/m6.spec.ts) `m6bridgeChrome1.txt`、`m6bridgeChrome2.txt` | 首轮 12/13，断网后作息草稿仍显示上次保存成功。修正后 13/13。F10 用现有「读取 Excel」核对三个入口。F31 目标、日志、笔记、成果、作息断网时均保留输入并提示未保存。换号清除旧页面，读取原稿 5 次均为 404，原账号重登恢复最后保存成功的版本 |
| [学习组](https://github.com/gjdhsvsv/skillpath/blob/main/frontend/acceptance/study.spec.ts) `m6bridgeStudy1.txt`、`m6bridgeStudy2.txt` | 首轮 9/11，两处新增断言把 `aside` 当成 `region`。改按实际的 `complementary` 角色定位后 11/11。F26 换推荐不写计划。F27 在新页查看本机拦截模拟的资料，关页后原会话仍计时，可暂停、继续且只结算一笔 |

### 授权与预算 <a id="authorization"></a>

**授权以提交时看到的内容为准。** [统一契约](06-api-design.md#m6)要求同步及异步目标解析、手动困难分析、三项[普通作业](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_services.py)和[时长统计预览](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_services_profile.py)用 If-Match 回传授权页 ETag。提交时长分析改用统计预览 ETag。服务可用时未授权返回 403，已授权但缺版本返回 428，版本不符返回 412，均无新增预留或发送。[困难保存](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_review_jobs.py)省略 review_auth_rev、传 0 或版本不符仍可保存，仅给本机建议。版本匹配且本人明确授权才可能入队，同键重试不新增分析。

[并发与月度账本](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_service_limits.py)使用模拟响应。AI-09 将默认月限 2000 万 Token 调低至 1000，[费用](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/service_usage.py)按每百万输入 1 元、输出 2 元的测试单价估算。两轮结束预留均为 0，不能据此推断平台实付或余额。

| 用例 | 设置 | 结果 |
| --- | --- | --- |
| AI-08 | Web 目标解析 2 个，Worker 日志提取 3 个 | 第 6 个排队，账目不变。释放 1 个名额后才执行。最终 6 次、在途 0、共 912 Token |
| AI-09 等于上限 | 月限 1000，已用 700、在途 200，再申请 100 | 放行。输入 700、输出 300，估算 0.00130 元，拦截 0 次 |
| AI-09 超出上限 | 独立账本同起点，再申请 101 | 拦截 1 次，作业错误码 AI_BUDGET_EXHAUSTED。输入 620、输出 280，估算 0.00118 元 |

### 旧库权限与重试隔离 <a id="retry-receipts"></a>

**旧库权限已复验。** `m6schema3.txt` 对比旧测试库与全新安装，10 张表多出 32 项列级 INSERT 权限。`m6grantsRed.txt` 复现 1 例。原因是新增列授权无法抵消已有整表授权。[初始化逻辑](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/manage.py)先收回这 10 张表的整表 INSERT，再按允许列授权。[升级用例](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_upgrade.py)核对日志标题可写、来源和材料审核状态不可直接写入。`m6grantsGreen.txt` 2 项通过（3.98 秒），`m6schema4.txt` 的列、约束、索引、函数、触发器和授权 6 类均一致。

**0020 旧编号隔离复验通过。** `m6replayRed.txt` 中，[目标解析](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_async_goal.py)和[日志提取作业](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_services.py)在确认未发出、重新授权并主动重试后，旧轮询地址均误返 200 和新结果。两例当时均未执行到旧键断言。[0020 迁移](https://github.com/gjdhsvsv/skillpath/blob/main/backend/migrations/versions/0020_retry_receipts.py)保留去重记录，授权、模型或相关上下文变更时更换编号。复验时两个旧地址均返回 404，原键重放目标解析返回 409 SOURCE_CHANGED，重放服务作业返回 404 NOT_FOUND，符合[重试契约](06-api-design.md#retry-receipts)。授权、服务和输入不变时主动重试保留原号，已发送或发送结果未明时不重发。

**账号锁与 Worker。** `m6replayGreen.txt` 的 20 项包含[两项并发检查](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_m6_authority.py)。等待账号锁时登录过期，创建目标返回 401，未写入目标。困难分析 Worker 等待账号锁期间，持锁方仍能立即锁定服务设置。释放账号锁后作业成功。

### 规则选材回放（R01～R20） <a id="recommendations"></a>

**R01～R20 在受控 PostgreSQL 环境中通过 20/20。** 按[测试计划 §7](10-test-plan.md#ai)的 B 组，用[10 对合成样例](https://github.com/gjdhsvsv/skillpath/blob/main/data/test/recommendation-matrix.json)回放[本地规则接口](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_recommendation_matrix.py)，每对只改变一个条件。覆盖语言与基础、阶段实践、时长和设备、偏好与排除、免费限制、困难补充和换课。R14 免费材料失效须报告缺口，R20 主课下架须提示替代起点与缺口。通过数包含正确报缺的场景，不能换算为合格首选率。本组仅验证规则，尚缺 B/C 同输入对照和真人选材计时。下方模型配对中的 R1～R4 为另一组题。

### 离线日志与困难回放（J01～J30、H01～H15） <a id="journal"></a>

按[测试计划 §7.3～7.4](10-test-plan.md#ai)，[本机评估脚本](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/journal_eval.py)回放[日志 D06-J-1](https://github.com/gjdhsvsv/skillpath/blob/main/data/test/journals.json)和[困难 D06-H-1](https://github.com/gjdhsvsv/skillpath/blob/main/data/test/difficulties.json)。首评 `m6journalEval.txt` 记录两份样本与 8 项[公开词表](https://github.com/gjdhsvsv/skillpath/blob/main/data/seed/python/topics.json)通过冻结校验。仅测本机规则，无历史模板对照，外部请求和数据库读写均为 0。J 按日期、动作、对象一对一匹配活动，H 按自由文本预测困难类别。下文模型配对使用另一组题。

| 首评分组 | J 日志 / 提取次数 | 活动匹配 / 多提 / 漏提 | 活动精确率 | 活动召回率 | H 文本分类 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 开发 | 18 / 17 | 17 / 0 / 0 | 17/17（100%） | 17/17（100%） | 8/8（100%） |
| 留出 | 12 / 12 | 12 / 2 / 1 | 12/14（85.7%） | 12/13（92.3%） | 6/7（85.7%） |
| 合计 | 30 / 29 | 29 / 2 / 1 | **29/31（93.5%）** | **29/30（96.7%）** | **14/15（93.3%）** |

**首评留出差异。** J13 把「前些天」当作日志当天，日期不符导致一次多提、一次漏提。J30 把同桌的练习算给本人，另多提一次。J22 两次练习匹配，但漏掉「自己选对了」的能力线索。H13「能看懂示例，但不会独立写两个条件」应归实践，规则归为知识。日期、活动归属与已有能力都需要本人核对。

**首评指标边界。** 匹配的 29 项活动中，时长、知识、位置、困难类别及归属各 29/29，含确定秒数 23/23、未知时长保留 6/6。有明确位置、有困难的样本各仅 3 项。能力线索按日志计为 29/30，真正含线索的两条仅命中 1 条。六条可提取但无活动的日志有 5 条未误提。H 中 2 条无命中按 other 计。本人指定类别后，建议分流、解决后隐藏、拒绝后隐藏各 15/15，未评建议内容质量。

J18 旧版本返回 409 SOURCE_CHANGED，J20 系统摘要返回 409 INVALID_REFERENCE，后者不进入提取。空正文拒绝 1/1，另有活动 18 例、分类 3 例、共享时长解析 4 例回归通过，均不计入 J/H。离线评分不验证正式入账、误关联、漏关联、重复记录或困难复发。

**修复后回放已知样本。** `m6journalEval2.txt` 和 `m6journalEval3.txt` 沿用同一批 J/H 样本和词表，两轮结果一致，外部请求与数据库读写均为 0。30 条日志中 29 条进入提取，30 项标注活动全部匹配（TP=30、FP=0、FN=0）。时长按活动计 30/30，含确定秒数 24/24、未知时长 6/6。能力线索按日志计 30/30，其中确有线索 2/2。H 文本分类、本人指定类别后的建议分流、解决后隐藏和拒绝后隐藏各 15/15。原留出组已用于修复，这些结果只验证已知问题的修复。

**独立短句首评。** 测试 Agent 预先写定 `held-journal-check.py` 的 12 条短句和预期。首轮完整语义匹配 **5/12**，只看候选数、日期、时长为 **6/12**。开发 Agent 报告修复后三字段达 **11/12**，当轮仍漏掉 P1 画图及 A1 失败、A3 成功、C2 实操困难等信息。

**独立复核。** 测试 Agent 回放 20 句，核对活动归属、实际用时、事实保留、困难性质和能力线索。边界表示核心判断正确但信息不全。新增 8 句在查看提取器和运行前写定（`m6kg-eval-journal.py`）。

| 组别 | 匹配 | 边界 | 不匹配 | 主要差异 |
| --- | ---: | ---: | ---: | --- |
| 原 12 句 | 11 | 1 | 0 | P1、A1、A3 已补回。C2 识别出缩进错误，遗漏已理解退出条件及程序未运行成功。D1～D3 日期留空，纯函数未验证页面提示 |
| 新 8 句 | 2 | 2 | 4 | N2、N3、N5 漏掉本人活动。N6 只保留跟练与时长，漏掉测试通过和仍不能独立完成。N7、N8 分类正确但部分细节缺失 |

[数据库用例](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_journals.py)对 J06 另验入账。未确认返回 403，预览只给出两项活动，困难跟随合并表格，列表推导式只作能力线索。已有 1800 秒只关联，另增 2400 秒，重交后仍为 2 笔 4200 秒。[困难接口](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_journals_progress.py)另验八类建议不同、拒绝隐藏与解决。真人修正次数、确认用时、建议五维评分、采用意愿和独立迁移未测。

**IT-08 / F30 已通过。** [J16 数据库用例](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_journals_progress.py)在第五批用真实 PostgreSQL 验证。先新增再关联无效记录时，整批回滚，仍为 1 笔 3600 秒。关联已有 3600 秒、仅新增 1800 秒后，换键重交仍为 2 笔 5400 秒。将日志原文从 30 分钟改为 20 分钟后，旧候选返回 409 SOURCE_CHANGED，已入账时长不变。单独更正新记录为 1200 秒后，总计才变为 4800 秒，旧记录不变。此项不计入 J/H 离线评分。

### 隔离恢复与演示升级 <a id="recovery"></a>

- **REC-04、SEC-06。** Windows 本机 PostgreSQL 17.12 的[前四轮时间线](https://github.com/gjdhsvsv/skillpath/blob/main/ops/recovery.md#实测记录)分开测试最近副本和旧副本。每轮均核对 55 张表、8 个序列。移除合成源库后从独立加密备份恢复至新空库，连续找回 1～3 号提交，备份后的第 4 条未恢复。最近副本前四轮 RPO 为 1.157849～2.055488 秒，RTO 为 1.501479～6.552035 秒。第 4 轮迁移至 0018，分别为 1.928038 秒和 2.512626 秒。只证明[同机小库演练](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/recovery_run.py)达到时间目标。
- **旧副本。** 第 4 轮重放 8 项隐私决定，旧凭据、已注销账号、撤回的授权和已清理内容未复活。第 3 轮另核对旧会话 401、重登、计划和记录可读、重交只新增一笔，在途不明调用保留待核对。非空目标、损坏归档、行数不符和旧回执均被拒绝。旧副本计时不并入最近恢复点。
- **0019 隔离恢复。** `m6recoveryFinal.txt` 记录两种合成库演练，各 55 张表、8 个序列。最近副本 RPO 1.595943 秒、RTO 2.377341 秒。旧副本重放 8 项隐私决定，RPO 1.670581 秒、RTO 2.696362 秒。两者均找回连续提交 1～3，备份后的第 4 条未恢复。拒绝非空目标、损坏归档、行数不全及旧清单回执。临时库与文件已清理。
- **0020 首次还原被拒。** `m6schema5.txt` 显示初始 0020 的列、约束、索引、函数、触发器及授权均一致。`m6recovery0020.txt` 在还原时未通过[完整性检查](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/backup.py)。经定位，pg_restore 前后，两条触发器的元组比较经 pg_get_triggerdef 反解析后存在括号分组差异，定义文本与备份清单不一致。[迁移脚本](https://github.com/gjdhsvsv/skillpath/blob/main/backend/migrations/versions/0020_retry_receipts.py)改用逐字段 `IS DISTINCT FROM` 比较并以 `OR` 连接，保留原完整性校验。
- **0020 修复后恢复通过。** `m6recovery0020b.txt` 中两种合成库均核对 55 张表、8 个序列，找回连续提交 1～3，未找回备份后的第 4 条。最近副本 RPO **1.451046 秒**、RTO **1.873235 秒**。旧副本重放 8 项隐私决定，RPO 2.189464 秒、RTO 2.250714 秒，单独计时。非空目标、损坏归档、行数不全和旧清单回执均被拒，临时库及文件已清理。第五批[升级回归](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_upgrade.py)另验两条触发器按反解析定义重建后文本一致。
- **5173 首次升级。** M5 从 0007 升至 0018，升级前按用户要求放弃计时，状态为 `abandoned`。仓库外前两份 DPAPI 密文都在本次升级前生成，分别对应放弃前、后，仅限当前 Windows 用户还原。完成两次隔离回放。升级后登录、工作台与退出实测通过，记录、原有时长、位置、任务完成数和既有调用数未变，开放会话 0，外部能力启用 0/6。依据 `m6demorehearse1.txt`、`m6demoprotect.txt`、`m6endtimer.txt`、`m6democlosedbackup.txt`、`m6demoupgraded.txt`、`m6demosmoke.txt`。
- **5173 已切换至 0020。** 从 0018 升级前在仓库外保留第三份本机 DPAPI 加密备份。`m6finalbackup.txt`、`m6finalcheck.txt` 记录加解密核对、隔离恢复和升级复查。`m6finaldemo.txt`、`m6finalsmoke.txt` 验证版本、5173 页面与 API 代理、8000 轮询入口，以及登录、工作台、授权和退出。`m6comparedemo2.txt` 对照 0018 快照，计时、位置、记录、账号、目标、任务及关联、资源、AI 调用总数、作息和周计划均未变。保留 1 笔学习记录和 1 次既有调用，计时中会话为 0，六项外部能力均关闭。

### 本机负载观察 <a id="load"></a>

前期 HTTP 和浏览器观测与后续 HTTPS 网关分开判定。环境、计量及改动依据见[M6 本机性能验证](m6-performance.md)。

[D07 合成快照](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/d07_fixture.py)按 200 个账号、50 名当日有活动、30 名在线、1,000 个知识点和 5,000 份公共资源准备。[HTTP 记录](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/performance_run.py)见 `d07normal2.txt`。预热 2 分钟后，每轮 10 分钟、50 批各 20 次，模拟延迟 100 毫秒。三轮各 1,000 次均返回成功，各保存 200 笔。下表为各轮 P95，单位毫秒。首轮工作台与保存记录超过 500 毫秒，不能合并三轮均值判定通过。

| 轮次 | 工作台 | 保存记录 | 日历 | 路线预览 | 周计划预览 | 服务作业受理 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | **583.53** | **582.73** | 592.81 | 561.96 | 679.15 | 626.83 |
| 2 | 463.56 | 435.10 | 406.35 | 441.85 | 508.65 | 487.58 |
| 3 | 333.59 | 333.30 | 353.60 | 344.54 | 383.92 | 369.81 |

[桌面 Chrome](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/browser_performance.py)使用 159.0.8154.113、1440 × 900 视口及 PostgreSQL 17.12（0018），另跑 120 批，每批 1 个浏览器和 19 个 HTTP 客户端，无积压。`d07desktop1.txt` 中工作台冷、热缓存各 30 次，可操作时间 P95 为 789.4、826.8 毫秒。个人图谱同样各 30 次，为 1092.3、1049.6 毫秒。仅代表旧版本本机回环环境。

**[0020 网关末轮结果](m6-performance.md#gateway)。** 本机 HTTPS 三轮各 600 秒，峰值并发 20，每轮 1,000 项操作成功、完成 100 项模拟作业。首轮工作台、保存记录、周日历及入队 P95 均超标，后两轮均在限值内。按用户决定，性能要求后置，NFR-01.2、NFR-01.4 不计通过。本阶段不再启动性能优化、慢响应对照、新版浏览器负载或异机压测。

### 同济平台前两轮接入实测 <a id="tongji"></a>

2026-12-27，北京时间。首轮 20:22:28～20:22:38 获准按五种用途各调用一次，扩展授权后于 20:47:19 再测两项。两轮均用合成数据，临时库用后移除。首轮经 HTTP 登录、授权并写入数据库，后台作业由实际 Worker 处理。下表分列本机 `.tools/m6tongjionce.txt` 和 `.tools/m6livetwo.txt` 中的调用记录（`attempt`）与脱敏摘要（`seconds`），单位均为秒，不相加。

| 轮次与用途 | 模板 | 输入 Token | 输出 Token | 调用耗时 | 摘要耗时 | 校验结果 |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| 首轮 · 目标解析 | `goal-2` | 133 | 92 | 0.936 | 0.890 | 通过 |
| 首轮 · 困难分析 | `difficulty-1` | 164 | 800 | 6.039 | 6.006 | **失败**，`AI_INVALID_OUTPUT` |
| 首轮 · 日志提取 | `journal-1` | 325 | 95 | 0.847 | 0.832 | 通过，1 项活动、3 个问题 |
| 首轮 · 资源推荐 | `recommendation-1` | 304 | 151 | 1.353 | 1.332 | 通过，2 个选项、2 个未覆盖知识点 |
| 首轮 · 目录映射 | `mapping-1` | 293 | 85 | 0.944 | 0.915 | 通过，3 个章节、4 个缺口 |
| 扩展 · 困难分析 | `difficulty-3` | 135 | 67 | 0.764 | 0.690 | 通过，列名不一致 |
| 扩展 · 时长偏好 | `profile-1` | 178 | 12 | 0.255 | 0.216 | 通过，建议 10 分钟，本人确认后生效 |

**首轮 4/5，扩展轮 2/2，两轮共 6/7。** 含失败项共用 2834 Token（输入 1532、输出 1302），不含 M2。六项成功记录的返回模型均为 `Qwen4-35B-A3B`，`reasoning_tokens=0`。首轮困难分析输出达到 800 Token 上限，未留正文，无法归因，返回模型与思考用量缺失。首轮未自动重发，扩展轮改用 `difficulty-3` 重新验证。单例通过不能证明模板变更解决了所有同类问题。

**F49 偏好确认。** `profile-1` 根据 3 次合成会话的有效用时汇总，选择下四分位数 10 分钟。用合成账号执行本人确认操作后，该偏好生效。[接口约定](06-api-design.md#m6)区分本机统计建议与授权后的模型建议。

### 同济平台模型配对实验 <a id="model-comparison"></a>

2026-12-27，先固定[16 道合成题和判据](https://github.com/gjdhsvsv/skillpath/blob/main/data/test/model-comparison.json)。两款模型各用独立临时库和逐用途授权，每题各请求一次，输入、提示和候选顺序一致，后台作业走实际 Worker。逐题随机左右位置并隐藏模型名，独立审查 Agent 盲评，主 Agent 复核。只有满足该题全部预设业务条件才计达标。详见[完整报告与逐题数据](m6-model-comparison.md)。

| 指标 | Qwen4-35B-A3B | DeepSeek-V4.1-Flash |
| --- | ---: | ---: |
| 严格 JSON 解析成功 | 16/16 | 14/16 |
| 通过应用校验的候选 | 13/16 | 13/16 |
| 全部业务条件达标 | 9/16 | 13/16 |
| 其中多约束题达标 | 3/8 | 6/8 |
| 双方均可计量的 15 对，平台往返中位数 | 872.9 ms | 1,976.7 ms |
| 同 15 对的输入和输出 Token 合计 | 4,991 | 8,068（含思考 3,233） |

**关键样例。** D3 中 Qwen 建议检查遍历范围，漏掉新增第三家门店后的五行、合计 235。DeepSeek 给出这两项核对值，在 R2 指出合并前先统一表头，在 J1 只记录实际读表 20 分钟，排除计划的 60 分钟。两款模型在 G1、G3 均未交付完整约束。DeepSeek 的 G1 结果未明，未重发，G3 明确在 800 Token 处截断，J2 未留下可用候选。Qwen 在 J2 正确保留零项活动。

**用量与授权。** 32 次业务请求加 DeepSeek 的 C1、C2 两次独立参数检查，共 34/36 次。参数检查不计入评分。33 次可计量请求共 14,621 Token，另为 DeepSeek G1 保留 1,819，合计占用 16,440 ≤ 30,000 Token。G1 两侧只从耗时和用量配对中排除。思考用量已计入输出，不重复结算。此前 M2 及 M6 接入实测另计。不能据此推算实付金额或平台剩余额度。本轮授权已结束，未使用的次数不留作后续调用。

**决策。** DeepSeek 在这组多约束题上达标更多，Qwen 响应更快且用量较少。建议下一轮单一部署优先试用 DeepSeek，路线仍由规则生成，不做双路调度。本次仅评估，默认模型仍为 Qwen，外部开关保持关闭，后续调用须重新取得本人授权。DeepSeek 首题沿用 Qwen 参数时未取得可核对响应，原因未明。C2 尝试关闭思考后仍上报 647 个思考 Token，不能认定已关闭。[当前适配](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/goal_provider.py)只对 Qwen 发送扩展参数，DeepSeek 使用通用 JSON。单次合成回放不证明真人学习效果。

## 2. 设计取舍 <a id="decisions"></a>

- **个人偏好（F04、F49）。** [档案](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/profile.py)按本人已完成会话的实学秒数取中位数，排除估算、零时长和超过一天的记录，偶数取较短的中间值。本人接受或更正后才用于选材，手填优先，可拒绝、删除或关闭。另可授权模型从至少 3 次有效会话的下四分位数、中位数、上四分位数中选择建议时长，服务端复核取值及依据。[新目标](https://github.com/gjdhsvsv/skillpath/blob/main/frontend/src/GoalView.vue)从领域接口读取有效语言、载体、免费限制、单次时长及基础，可修改，不覆盖旧草稿。
- **群体门槛（F53、AC-12）。** 群体贡献独立授权，默认关闭。[管理员](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/knowledge_admin.py)未设置最低人数时禁用汇总，设置范围为 5～100,000 人。按已发布公共资源汇总，只计启用且同意的学习者、有效章节及未删除记录。「基本理解」「很顺利」记 1，「有些困难」记 0，其他反馈不参与。先算每个人的正向比例，再按人等权平均。汇总函数只返回资源标识与比例，不细分人群。撤回后下次查询即排除，个人推荐仍可用。
- **排序调整（F16、ALG-04/05）。** [路线选材](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/route_planner.py)沿用[覆盖、难度、质量、偏好、时长、连续性](08-algorithm-design.md#rank)六项权重 30/25/15/15/10/5。先筛权限、费用、指定语言与排除的载体，优先保证必练覆盖。难度按已覆盖知识点计算，语言偏好和载体用于评分，硬性语言不重复加分。单次时长还影响同一材料内的章节选择。同分按可开始、覆盖数、标识排序。[换课比较](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/library_switch.py)依次比较必练、尚未掌握内容、覆盖、偏好、时长及主课连续性，仍相同时才参考合格群体反馈，最后按标识排序。
- **群体反馈只作软因素。** 路线选材的基础质量 Q 在覆盖至少一项必练时为 1，否则为 0.875。同阶段有合格汇总时，Q 调整为 `0.9 × 基础质量 + 0.1 × 群体正向比例`，缺少汇总的备选取中性值 0.5。群体部分最多占路线总分 1.5 分，不改变硬限制或替换本人已选的合格材料。
- **验证边界。** [门槛用例](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_group_feedback.py)设 5 人，断言 4 人 5 笔不生效、5 人时比例 0.8、撤回一人后低于门槛，另查删除及私人材料。[评分用例](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_route_planner.py)用固定分量复算 85 与 87.50。[同分排序用例](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_recommendation_matrix.py)另查路线和换课在达标、撤回前后的顺序，未并入 R01～R20 计数。门槛和权重均为初值，尚无选材收益或匿名性评估结论。

### 复审发现与修复 <a id="review"></a>

- **重排审计。** 0019 在账号事件中增加 plan_id。[预览与决定](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_calendar_m6.py)各保留本次请求的追踪号，通过同一计划关联发起人、时间、基准、修订、触发原因、冲突和最终状态。拒绝、确认两条路径均验证重交不增加审计事件，原因正文只存于计划。
- **隐私决定。** 若先发布签名清单再提交事务，中断可能使清单领先于数据库。[维护流程](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/privacy_maintenance.py)先提交决定，再用独立事务发布清单，失败可据已提交事件重建。[到期处理](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_audit_retention.py)将 180 天前的账号与服务事件分批清理。本人 AI 活动只展示近 90 天，计量和未决对账保留。
- **困难来源。** 来源记录进入回收站后，[同一可见性规则](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/difficulty_sources.py)用于计划、补学和外发。排队或连接中阻止发送，已发送则保留用量、弃用迟到结果。即使立即恢复，旧候选也不会重新生效。[独立用例](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_review_sources.py)另查旧计划预览确认时返回 409 PLAN_STALE。
- **位置继承。** [同步位置](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/records.py)先找会话开始时本人同一任务、同一补学范围内可见的最近会话记录，再核对章节。更正来源时仅更新仍在运行或暂停、且未被本人改写的位置。[回归用例](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_position_scope.py)覆盖同名位置、手填与日志补录、换章、恢复时点和清除来源。
- **导出与彻底清理。** 第五批通过[三项来源用例](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_privacy_sources.py)。仅关联会话的反馈随结算记录回收而从[导出](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/privacy_export.py)隐藏，恢复后 record_id 仍为空，其他会话不受影响。更正来源时已放弃会话保留位置快照，[彻底清理](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/privacy_purge.py)时仅清除确从该来源继承的位置。本人重填的同名位置和继承自新记录的位置均保留。

## 3. 必须功能 <a id="functional"></a>

编号对应[测试计划 §4](10-test-plan.md#functional)。模块见[后端](https://github.com/gjdhsvsv/skillpath/tree/main/backend/app)与[页面](https://github.com/gjdhsvsv/skillpath/tree/main/frontend/src)。短名对应 [backend/tests](https://github.com/gjdhsvsv/skillpath/tree/main/backend/tests) 下的 `test_短名.py`，分组对应[浏览器脚本](https://github.com/gjdhsvsv/skillpath/tree/main/frontend/acceptance)。用例断言与[阶段批次](#evidence)交叉定位，新增脚本不追记进旧批次。

### 3.1 账号、目标与知识

| 用例 | 需求 | 实现与已有证据 | 用例入口 | 本机结论与边界 |
| --- | --- | --- | --- | --- |
| F01 | FR-ACC-01 | accounts 只建学习者，过期、撤销、耗尽均拒绝。最后一席并发仅成功一次 | accounts | 通过 |
| F02 | FR-ACC-02 | auth 校验登录，退出、换密或禁用使旧会话失效，等待账号锁的写入也被拒 | auth、accounts、m6_authority | 通过 |
| F03 | FR-ACC-03 | 管理员核验重置留审计，旧登录和旧密码失效，仅新密码可用 | accounts | 通过。线下身份核验由人执行 |
| F04 | FR-ACC-04 | profile 可空，手填值优先，领域返回有效默认值，原草稿不随偏好改变 | accounts、learning_boundaries | 通过。新目标预填另见[设计取舍](#decisions) |
| F05 | FR-ACC-05 | 后端拒绝跨账号草稿、记录、私人材料与导出。管理员不能代看，学习者不能发布 | auth、accounts、library、privacy、goal_lifecycle | 通过（所列角色与对象） |
| F06 | FR-GOAL-01 | goals 月报预览及放弃不建目标，确认重试只建一份。编辑后能重新打开路线 | goals、materials、目标组 | 局部。模糊意图追问是否必要待真人判断 |
| F07 | FR-GOAL-02 | 课程、技能、成果目标各经暂停、编辑、恢复、达成、归档和删除。归档后恢复返回 409，删除后知识依据和 3 笔记录保留 | goal_lifecycle、learning_journey、M6 组 | 通过（接口） |
| F08 | FR-GOAL-03 | 无档案时自述学过 C 不改变 Python 起点。将 Python 文件遍历从学习中更正为已理解，前后依据均可查 | goal_lifecycle、learning_journey | 通过（接口） |
| F09 | FR-KG-01 | knowledge_admin 发布四类关系，闭环预览 422 并指出冲突节点，旧版本重交 409 | goal_lifecycle、domain_extension | 通过 |
| F10 | FR-KG-02 | 全局、目标、困难均聚焦「读取 Excel」。已验前置、后续、本人证据与材料、任务范围，跨账号隔离，浏览不改路线 | goal_lifecycle、domain_extension、[M6 组](#learning-check) | 分项通过。现有图谱缺「布尔索引」，原指定节点未验 |
| F11 | FR-KG-03 | 知识自评与实践相反时保留等级并提示复核，手动修正后保留 3 项依据，计时不推断掌握 | goal_lifecycle、journals_progress | 通过 |
| F12 | FR-KG-04 | C 语言的相关知识只作提示。本人确认 Python 已理解后，课程可跳过该步，技能路线仍需独立练习 | route_planner、learning_journey | 通过（接口） |

### 3.2 资源与计划

| 用例 | 需求 | 实现与已有证据 | 用例入口 | 本机结论与边界 |
| --- | --- | --- | --- | --- |
| F13 | FR-RES-01 | library 录入课程、视频、文档、项目及无网址纸书。未确认映射单列 | library、domain_extension | 通过（接口） |
| F14 | FR-RES-02 | 多章映射、视频分秒、教材页码、章节及步骤可保存，修订保留历史位置 | library、library_switch、M6 组 | 通过（接口） |
| F15 | FR-RES-03 | 本人材料可无阶段关联多个目标再解除。删除前书签或引用变化使旧预览失效，外人不可见 | library、library_switch | 通过 |
| F16 | FR-RES-04 | 必练与硬限制优先，给出备选、补充或缺口。本人补录书籍改变选材，其他账号仍报缺 | route_planner、recommendation_matrix | 通过（[规则回放](#recommendations)）。真人选材计时另验 |
| F17 | FR-RES-05 | library_switch 按能力建议新章，允许改起点、填写或省略原因，保留共享进度及缺口 | library_switch、recommendation_matrix | 通过（接口） |
| F18 | FR-RES-06 | 能找间接前置补充，下架后可替换且保留旧记录。链接变更退回待核实状态 | library、library_switch | 通过（库内）。不探测外站是否在线 |
| F19 | FR-PLAN-01 | 无周计划可开课。增删、跳过及调序受前置约束。调序后查询图谱和详情，再读路线时顺序不变，另一目标未改 | goals、goal_lifecycle、learning_journey、目标组 | 通过（分项），图谱往返按接口核对 |
| F20 | FR-PLAN-02 | 半小时格可点选、触摸及键盘选择。连续拖选五晚、取消再重选，选中格数 10→0→10。复制不扩容，单独预算生成无起始时刻的清单 | calendar_m6、日历组、[拖选](#journeys)、[触屏模拟](#candidate) | 通过（分项） |
| F21 | FR-PLAN-03 | 单次叠加后当周 330、下周 300 分钟。限期取消跨周后下周 270、第三周恢复 300 | calendar_m6、plans | 通过 |
| F22 | FR-PLAN-04 | scheduler 按去重可用量取 80%。日、周预算 60 分钟最多排 48，零预算保留未排原因，跨周不重复 | calendar_m6、scheduler、schedule_invariants | 通过 |
| F23 | FR-PLAN-05 | 日历取消周二可拒绝再确认。锁定冲突阻止确认，优先级重排和补学先预览，原题保留 | plans、calendar_m6、scheduler、日历组 | 通过 |
| F24 | FR-PLAN-06 | 恢复旧版重算现有锁定与 45 分钟完成事实，确认后版本递增，旧版仍可查 | calendar_m6、plans | 通过（接口） |
| F25 | FR-PLAN-07 | 碎片筛选覆盖 5、15、30、自定 9 及 1～1440 分钟边界。非法值 422，[已排补学](#journeys)完成后不重复推荐，原练习可续。补学与续学核对实际章节 | goal_lifecycle、study_options、study、learning_journey、[学习组](#candidate)、M6 组 | 通过 |

### 3.3 学习、困难与成果

| 用例 | 需求 | 实现与已有证据 | 用例入口 | 本机结论与边界 |
| --- | --- | --- | --- | --- |
| F26 | FR-LEARN-01 | 工作台有空态、理由、计时和碎片入口。「换一项」只换推荐，无写请求，今日任务、进度和已确认计划不变。跨日恢复可找回会话 | study、learning_journey、目标组、[学习组](#learning-check) | 通过（分项） |
| F27 | FR-LEARN-02 | 工作台和日历并发开始复用同一会话。关资料页后计时和位置保留，暂停、继续后只结算一笔 | study、[学习组](#learning-check) | 通过（本机模拟资料）。未访问真实外站 |
| F28 | FR-LEARN-03 | 暂停 5 分钟不计，12＋8 分钟结算 1200 秒。更正实际时长后，仅同步同章同范围且未经手改的位置 | study、record_updates、position_scope | 通过 |
| F29 | FR-LEARN-04 | 三种结束结果均可省略感受和日志，部分完成可续。并发及丢响应重交只落一笔，知识等级不随完成自动提升 | study、goal_lifecycle、学习组 | 通过 |
| F30 | FR-LEARN-05 | J06 关联、新增、忽略及改文已验。J16 换键重交仍为 2 笔 5400 秒。页面日期为空时不能新增 | journals、journals_progress、[Chrome](#journeys)、[IT-08](#journal) | 通过（J06、J16 入账及日期校验）。P1 已补回，[新短句](#journal)仍漏提本人活动。模型候选入账未单验 |
| F31 | FR-LEARN-06 | 跨夜核对 600 秒再学 300 秒，次日仅一笔 900 秒。五类草稿断网无误报，换号隔离，原账号重登只恢复已保存版本 | study、goals、journals、calendar_m6、[M6 组](#learning-check) | 通过（分项）。未上传的编辑不随重登恢复 |
| F32 | FR-HELP-01 | 多类困难保留原文、知识点、措施和结果。仅同会话可补关联，IT-14 不重复排队 | difficulties、journals_progress、review_jobs | 通过 |
| F33 | FR-HELP-02 | 本人指定原因后分流及拒绝隐藏各 15/15，文本分类首评 14/15，已知样本复测 15/15。真实困难分析[首败后复验](#tongji) | journals_progress、review_jobs、[离线评估](#journal) | 局部。C2 实操困难已识别，事实保留不全。新增 8 句中 4 句不匹配、2 句有边界。建议质量与隔日续题待真人评定 |
| F34 | FR-HELP-03 | 暂停跨过原截止日，工作台与计划预览无该目标的任务或期限提示。另一目标可完成。恢复后找回原会话与位置，预览再次标出原期限 | goal_lifecycle、calendar_m6、learning_boundaries、[learning_journey](#learning-check) | 通过（本机排程与工作台提示）。未开放通知渠道 |
| F35 | FR-OUT-01 | 课程 2/2 仍待本人确认，归档可查困难。成果目标凭作品在 1/2 时提前达成，技能仍需独立读表 | learning_journey、journals_progress、M6 组 | 通过（接口与页面分项） |
| F36 | FR-OUT-02 | journal_outcomes 区分自述与可核验来源，检查链接、归档重查和目标归属 | journals_progress | 通过（接口） |
| F37 | FR-OUT-03 | 按记录去重，共享样例全局 4 笔 1800 秒，未知 1 笔，两目标各 1200 秒。独立等时记录均计，计划内短复习仅增 1 笔 660 秒 | journals_progress、study、record_updates、learning_journey | 通过 |

### 3.4 AI、管理与个人数据

| 用例 | 需求 | 实现与已有证据 | 用例入口 | 本机结论与边界 |
| --- | --- | --- | --- | --- |
| F38 | FR-AI-01 | [目标同步或异步](06-api-design.md#m6)、困难与其余四种作业分开查询。新提交按[用途核对授权](#authorization)，轮询不重复提交 | analyses、async_goal、services、fallback_journey、目标编辑组 | 局部。同输入切换两个模拟适配器通过，缺真实与模拟同题对照 |
| F39 | FR-AI-02 | 按总开关、用途、数据类、部署和授权页版本复查，撤权或来源进回收站后拦截发送、丢弃在途结果 | analyses、review_jobs、review_sources、services、services_profile | 通过（本机模拟）。[授权过期](#evidence)及[旧编号隔离](#retry-receipts)均已复验 |
| F40 | FR-AI-03 | 拒绝伪造、过期、越权及冲突结果，接受前再验来源。两模型各 13/16 入选，入选不直接发布 | services_provider、review_jobs、m6_authority | 通过（候选校验） |
| F41 | FR-AI-04 | [Web 2＋Worker 3](#authorization)占满后排队不计费。月限 1000 时总量 1000 放行、1001 拦截，跨月按原月和原计价快照结算一次 | service_limits、services、review_jobs | 通过（合成账本） |
| F42 | FR-AI-05 | 模板在领取时固定，可切换及回退。同一日志离线对照，个人活动不回显原文 | services、services_provider | 通过（离线） |
| F43 | FR-AI-06 | 关闭、无授权、超时、服务错误、预算耗尽五种模拟故障下，均能手填、选材及换课、排程、保存并查看统计 | fallback_journey、analyses、services、review_jobs | 通过（[目标解析降级](#journeys)） |
| F44 | FR-ADM-01 | 发单次及多次码、撤销、建号、禁用、启用与核验重置，管理员不能借此查私人资料 | accounts、privacy、M6 组 | 通过 |
| F45 | FR-ADM-02 | D08 合并、停用前校验依赖，修正后图谱保留 8 个节点。难度和估时更新，旧记录保留，不自动改绑私人章节 | domain_extension、publication_journey | 通过（合成领域） |
| F46 | FR-ADM-03 | 材料可批量修订和审核。未发布不可选，旧版决定拒绝，下架后保留书签和历史 | library、library_switch | 通过（接口） |
| F47 | FR-ADM-04 | 接受目录候选后关闭服务，在同一批次修正未知映射并审核发布。[同济目录](#tongji)另验 3 章与 4 个缺口 | services、library、publication_journey | 通过（合成响应与审核接口）。真实返回未用于发布 |
| F48 | FR-ADM-05 | 管理端可限额、定价、停用、审计并登记轮换。地址、模型与凭据由部署端维护 | services、provider_config | 局部。已模拟交接，未执行正式部署轮换 |
| F49 | FR-DATA-01 | 本人可更正、拒绝、删除或关闭推断。手填优先，样本变更和撤权阻止采用。[10 分钟建议](#tongji)确认后生效 | accounts、services_profile | 通过 |
| F50 | FR-DATA-02 | 导出前复核本人及密码，日期前闭后开。解包核对清单、JSON、CSV、Markdown、引用及敏感字段排除 | privacy、privacy_sources | 通过（已开放类别）。[会话反馈](#review)随来源过滤，独立对话未开放 |
| F51 | FR-DATA-03 | 回收前查看影响，恢复保留共享历史且旧周计划不复活，清除后所依赖判断待复核，满 30 天不能恢复。回收中的困难来源不参与计划 | privacy、privacy_cleanup、review_sources、privacy_sources | 通过（含[并发恢复](#journeys)与[已放弃会话的位置清理](#review)） |
| F52 | FR-DATA-04 | 第 6 天可撤销，满 168 小时拒绝撤销并清理。[旧副本重放](#recovery)后注销账号不可登录 | accounts、privacy_cleanup | 通过（合成时钟与隔离副本） |
| F53 | FR-DATA-05 | 默认不贡献，未设门槛禁用。4 人 5 笔无效，5 人时为 0.8，撤回后退出排序。私人资料不计 | accounts、group_feedback、recommendation_matrix | 通过（[门槛与软排序](#decisions)） |

## 4. 业务规则 <a id="rules"></a>

按 [SRS §5](02-SRS.md#rules)交叉引用功能证据，浏览器与后端各自保留执行范围。

| 编号 | 规则 | 本机结论 | 证据与边界 |
| --- | --- | --- | --- |
| BR-01 | 掌握状态与反馈依据 | 通过 | F11、F29、F33。仅计时不升级，冲突保留原等级和双方依据，更正后独立保留复习标记 |
| BR-02 | 共享复用与分别验收 | 通过 | F12、F37。共享记录只计一次，两笔独立 600 秒均保留，理解不抵扣练习 |
| BR-03 | 预算和时段去重 | 通过 | F20～F22。重复复制不扩容，300 分钟最多排 240，预算为零时保留未排项，超额锁定报冲突 |
| BR-04 | 保护锁定及完成事实 | 通过 | F23、F24。取消周三锁定位置后禁止确认，恢复历史也保留现有锁定和完成事实 |
| BR-05 | 确认、拒绝与过期版本 | 通过 | F23、F24。拒绝不换版，双窗旧确认 409。[0019](#review) 预览与决定可关联，重交不重复记审计 |
| BR-06 | 暂停、中断及共享关联 | 通过 | F27、F31、F34。中断须核时，暂停一个目标不妨碍其他目标。跨日后能恢复同一会话与原位置 |
| BR-07 | 本人确认目标与归档 | 通过（接口） | F07、F35、F36。完成课程不自动达成技能。项目可凭作品提前确认，技能借用该作品返回 422，独立实践后仍须本人决定 |
| BR-08 | 恢复关联、清理与注销 | 通过（分项） | F51、F52。回收不复活旧排程，注销清理优先。[旧副本](#recovery)重放后仍拒绝已注销账号。[并发恢复](#journeys)后按实际来源清理位置，[已放弃会话](#review)也已验证 |
| BR-09 | 私人资源与公共审核 | 局部 | F15、F46。私人材料与公共审核隔离，下架保留引用。由本人分享再分别撤回与删除的增强路径未开放 |
| BR-10 | 分析授权与正式变更 | 通过（本机分项） | F39、F40、F49。授权与采用分开，撤权后拒绝旧候选，正式变更复查权限。[0020](#retry-receipts) 换号后旧地址不可读 |
| BR-11 | 唯一结算、去重和有限重试 | 通过（分项） | F01、F29、F30、F41、F46。名额、发布、计时与结算可去重，结果未明不重发。J06、[IT-08 的 J16](#journal) 与[换号后旧键重放](#retry-receipts)均已验 |

## 5. 贯穿场景 <a id="acceptance"></a>

按[场景与用例对应关系](10-test-plan.md#trace)核对。下表同时标出[八条端到端流程](10-test-plan.md#e2e)，不同账号、不同轮次的步骤不能拼成一次成功回放。

| 编号 | 场景 | 本机结论 | 证据与边界 |
| --- | --- | --- | --- |
| AC-01 | 受邀与授权 | 局部 | F01、F05、F44。M6 组串联发码、注册、越权、禁用和恢复，最后一席并发由 F01 另测。SEC-01 缺全对象权限矩阵 |
| AC-02 | 从零开始 | 局部 | F06、F16、F19。第三、四轮覆盖 E2E-01 放弃预览、重新确认、无周计划开课和结算，E2E-08 继续查看统计并确认改期。U01 真人待验 |
| AC-03 | 换课续学 | 真人待验 | F12、F17。可改起点并保留历史。E2E-06 缺指定第 3 节缺口与取消后再换，U05 未观察 |
| AC-04 | 多目标重排 | 真人待验 | F22～F24。E2E-05 拒绝、双窗冲突和历史重做分别有证据。ALG-14 一次换位有成功及两种无解用例，U04 未观察 |
| AC-05 | 碎片学习 | 真人待验 | F25、F37。窄屏 5 分钟无匹配、9 分钟短步已测。[E2E-07](#journeys) 手机条件下完成日历已有补学，只计一次。U03 真人未观察 |
| AC-06 | 会话中断 | 通过（分项） | F29、F31。E2E-03 [关页重登](https://github.com/gjdhsvsv/skillpath/blob/main/frontend/acceptance/study.spec.ts)、[跨夜核时及同键重交](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_study.py)分别验证。实际 600＋300 秒只记 1 笔 900 秒。REC-01 草稿断网覆盖另见 NFR-02.3 |
| AC-07 | 困难与确认 | 真人待验 | F32、F33、F40。IT-14 补关联不重复，设备与知识分流。E2E-04 指定组合筛选练习及 U06 隔日续题未完整回放 |
| AC-08 | 暂停和达成 | 通过（接口） | F07、F34～F36。[联合场景](#journeys)中暂停项目不妨碍另外两个目标的共享练习。归档后技能仍待实践，跨日恢复保留位置。[F34](#learning-check) 已核对暂停和恢复时的期限提示 |
| AC-09 | 公共数据维护 | 通过（分项） | F09、F45～F47。[D08 与 IT-09](#journeys)验证合并成环、并发发布及候选修正。跨账号引用与审核重交另见 [journals](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_journals.py)、[library](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_library.py) |
| AC-10 | 授权与服务中断 | 局部 | F39、F41、F43。授权过期、撤权、[预算边界](#authorization)及 [REC-02 五种解析故障](#journeys)分项验证。[旧编号隔离](#retry-receipts)已复验，降级负载对照已后置 |
| AC-11 | 导出与清理 | 通过（分项） | F50～F52。合成导出、到期清理和 [REC-04](#recovery) 分项验证。旧副本不能复活已清理记录、授权和旧登录。[并发恢复](#journeys)与[三项导出和位置清理](#review)均通过 |
| AC-12 | 群体反馈 | 局部 | F49、F53。未设置、4 人、5 人和撤回后的结果可复查。SEC-07 仅汇总至公共资源，未评估细分重识别风险 |
| AC-13 | 账号恢复 | 通过 | F02、F03、F44。换密及管理员重置撤销旧登录，新旧凭据分别实测，审计可追溯。线下核验为模拟 |
| AC-14 | 修正起点 | 通过（接口） | F04、F08、F11、F49。自述 C 经验后更正 Python 判断，新增英语偏好。另一目标单独选中文，档案仍为英语 |
| AC-15 | 资源失效 | 局部 | F13～F15、F18。IT-15 无阶段关联与解除、旧课下架替换有证据。REC-02 无真实外站断连回放 |
| AC-16 | 日历例外 | 局部 | F20～F23。跨周例外和重复复制已测。E2E-02 拖选五晚可用 300 分钟、上限 240，取消周二后分别为 240、192 分钟。周表和清单逐项一致性待核对，E2E-05 另见 AC-04 |
| AC-17 | 外部学习与补录 | 局部 | F26～F30。[模拟资料切页](#learning-check)、计时续学、唯一结算及 [IT-08](#journal) 60＋30 分钟入账分别通过。未实测真实外站视频 |
| AC-18 | 模型切换与审计 | 局部 | F38、F42、F48。[AI-08 混合并发](#authorization)、模板模拟回退和[两模型配对](#model-comparison)分别有证据，EXT-02 仅切换模拟适配器，缺真实与模拟同题切换及审计回放 |

## 6. 非功能指标 <a id="quality"></a>

逐项沿用 [SRS §6](02-SRS.md#quality) 的目标。阈值均为验收标准。记录整组耗时不能推算单个操作的 P95。

### 6.1 性能与可靠性

| 编号 | 核对目标 | 本机结论 | 证据与边界 |
| --- | --- | --- | --- |
| NFR-01.1 | 200 注册、50 日活、30 在线、20 并发，1000 知识点、5000 公共资源 | 通过（合成规模） | [D07](#load) 校验 200 个注册账号、50 名当日有活动、30 名在线，120 批浏览器混合负载均达 20 人 |
| NFR-01.2 | 查询和记录各 ≤500 毫秒、日历 ≤1 秒、路线 ≤2 秒、周计划 ≤3 秒 | 未通过（后置） | [HTTP](#load) 首轮工作台、保存 P95 为 583.53、582.73 毫秒。[HTTPS 网关](m6-performance.md#gateway)首轮工作台、保存、周日历分别为 950.12、921.82、1005.55 毫秒。各自后两轮达标 |
| NFR-01.3 | 普通页面与图谱各 ≤2 秒 | 通过（本机） | [桌面 Chrome](#load) 两页冷、热各 30 次，四组 P95 最大 1092.3 毫秒。非双机基准 |
| NFR-01.4 | 入队 ≤1 秒、并发 ≤5、对话首段目标 ≤5 秒 | 未通过（后置） | HTTP 入队 P95 最高 626.83 毫秒。[HTTPS 网关](m6-performance.md#gateway)三轮入队 P95 为 1011.89、450.41、445.10 毫秒，首轮超标。[AI-08](#authorization) 并发上限 5 已单独验证，对话流未开放 |
| NFR-01.5 | 非必要分析不拖慢业务 | 局部 | [目标编辑组](#evidence) 等待解析时仍可预览。模拟延迟下提交能完成，慢响应下各操作的时限对照已后置 |
| NFR-02.1 | 月可用性 ≥99.5% | 未执行 | REC-05 缺完整月登录、查计划、记学习的连续探测和告警。一次部署就绪不能折算月可用性 |
| NFR-02.2 | RTO ≤2 小时、RPO ≤1 小时 | 通过（演练） | [REC-04](#recovery) 前四轮及 0019、0020 成功演练只比较最近副本，最大 RPO 2.055488 秒、最大 RTO 6.552035 秒。同机小库，未模拟物理主机损失 |
| NFR-02.3 | 编辑和会话可恢复 | 通过（分项） | REC-01 已验跨夜核时、丢响应重交及[五类草稿](#learning-check)断网提示、换号隔离与重登恢复。找回的是最后保存成功的版本 |
| NFR-02.4 | 作业重启可恢复 | 通过（模拟故障） | review_jobs、services、services_maintenance 验证发送前释放、可能已发转核对及旧执行者不能回写，恢复副本取消悬挂作业 |
| NFR-02.5 | 服务故障可降级 | 局部 | F43 模型故障时连续完成换课、排程、学习和统计。F18 已测库内替换，外部搜索和单一课程来源断连未完整回放 |

### 6.2 安全与隐私

| 编号 | 核对目标 | 本机结论 | 证据与边界 |
| --- | --- | --- | --- |
| NFR-03.1 | 逐次验证身份和角色 | 通过（分项） | F05、F44、F50 交叉读写、管理与导出均受限，等待账号锁时禁用或[登录过期](#retry-receipts)均阻止写入 |
| NFR-03.2 | 凭据保护和 HTTPS | 局部 | auth 使用 Argon2。[本机 TLS 复跑](#evidence)与导出检查未发现受检敏感值，正式证书与线上日志未验 |
| NFR-03.3 | 输入、限频、敏感操作与重试 | 局部 | auth、accounts、privacy 有来源、限频、重验和幂等负例。[旧键隔离](#retry-receipts)复验通过，IT-12 已测登录 429 和 Retry-After，缺各类别限频窗口对照 |
| NFR-03.4 | 模型仅给候选 | 通过（合成样例） | F40、F47 拦截未知引用、非法结构与过期输入。发布与采用仍需相应权限及确认 |
| NFR-03.5 | 分类审计可追踪 | 通过（重排） | [0019 测试库](#review)按请求追踪号定位事件，经 plan_id 串联预览、拒绝或确认，能查基准版本、校验和结果 |
| NFR-03.6 | 最少日志与到期清理 | 局部 | [隐私复审](#review)区分审计分批清理（180 天）与本人活动可见期（90 天）。运行日志 30 天未实测 |
| NFR-04.1 | 最少采集及来源区分 | 通过 | F04、F49 分开手填、统计和模型推断，确认前不应用，更正、删除、关闭后旧建议失效 |
| NFR-04.2 | 按用途和数据授权 | 通过（控制分支） | F39 验证用途与数据绑定、撤权和在途丢弃，services_provider 核对只发送时长摘要。新授权下[旧查询地址](#retry-receipts)隔离复验通过 |
| NFR-04.3 | 本人可携带数据 | 通过（已有数据） | F50 ZIP 解包、日期与分类过滤、仅本人和第三方引用检查。[会话反馈随来源隐藏及恢复](#review)通过，独立对话数据为空 |
| NFR-04.4 | 回收、清除和恢复 | 局部 | F51 和[旧副本重放](#recovery)覆盖恢复、彻底清理和旧授权失效，长期归档到期淘汰未观察 |
| NFR-04.5 | 7 天注销 | 局部 | F52 按 168 小时清理，过期账号不能从旧备份恢复。未串联自创公开材料撤回与第三方链接解除关联 |
| NFR-04.6 | 默认不贡献，合格样本才参与 | 通过（当前汇总） | F53 独立授权，按人数计门槛。只按公共资源汇总，无细分人群接口，私人资料不参加 |
| NFR-04.7 | 撤回后排除本人 | 通过（当前汇总） | group_feedback、recommendation_matrix 撤回后重算比例及候选次序，旧比例不回填，不返回个人明细 |

### 6.3 扩展、维护、体验与成本

| 编号 | 核对目标 | 本机结论 | 证据与边界 |
| --- | --- | --- | --- |
| NFR-05.1 | 用数据扩展领域 | 通过 | domain_extension 的 Java 10 节点生成路线与 100 分钟周计划，教材记录第 42 页后工作台进入下一项 |
| NFR-05.2 | 替换服务 | 局部 | [两模型配对](#model-comparison)和[同输入更换模拟适配器](#journeys)分开测，后者验证更换后须重新授权。缺真实与模拟同题切换 |
| NFR-05.3 | 统一载体模型 | 通过 | F13、F14 五类共用资源项。视频第 3 集 02:15、纸书页码、文档第 2 节及项目步骤 4 均有位置用例 |
| NFR-05.4 | 功能边界独立 | 局部 | EXT-02 已在模拟解析故障下贯穿目标、计划和会话。切换适配器只核对目标解析，未替换推荐策略重跑 |
| NFR-05.5 | 单机及后续扩容路径 | 局部 | 已有[单机样本](#load)和[扩容路线](12-roadmap.md#evolution)。1,000 与 5,000 以上用户为演进规模，未压测 |
| NFR-06.1 | 接口、业务与数据职责 | 通过（代码核对） | goals 处理目标，route_planner、scheduler 执行规则，service_templates 管模板。F42 切换与回退无需改学习流程 |
| NFR-06.2 | 环境隔离、迁移和回退 | 局部 | 已验 0019 升级、有损降级拦截、[权限收窄](#retry-receipts)及 [0020 隔离恢复](#recovery)。5173 已从 0018 升至 0020 并对照原快照。EXT-03 缺 IT-04～IT-11 联跑 |
| NFR-06.3 | 接口、错误与模板可追踪 | 局部 | EXT-04 [方法和路径对照](#api-catalog)通过，134 个操作的 `operationId` 无重名。F42 可追踪模板和错误。字段含义与错误处理尚未全部逐项验证 |
| NFR-06.4 | 可复现的协作与交付 | 局部 | EXT-04 [候选源码离线重建](#candidate)及 16 项后端关键流程通过。[第 11 章](11-deployment.md#environments)已反映实际脚本与部署边界。复验沿用本机缓存和测试库，尚未验证整机安装，候选工作区未提交 |
| NFR-07.1 | 桌面、平板及手机核心流程 | 局部 | [Chrome 与 Edge](#evidence) 有桌面和模拟窄屏记录，[Chrome 整批](#candidate)含 390 像素触屏模拟，Firefox、Safari、平板及手机实机无完整回放 |
| NFR-07.2 | 开始 1 次、结束 ≤3 次、碎片 ≤2 次、常用入口 ≤3 次 | 真人待验 | 学习组 D04 有 3 次点击结束回放。U02、U03 未由真人逐一记录开始、结束、碎片与导航步数 |
| NFR-07.3 | 空档案 5 分钟内看到路线 | 真人待验 | 自动化可从空档案打开月报路线，U01 无真人首用计时和首项理解记录 |
| NFR-07.4 | 中文、主题、键盘及状态反馈 | 局部 | Alt+Shift+M 打开菜单，Esc 关闭并返回焦点。[日历](#candidate)已验触摸、方向键、空格、Enter 和 Tab。缩窗后节点可见可点，暗色提示对比度 8.02:1。页面缩放与其他弹层未完整核对 |
| NFR-08.1 | 单机关闭付费服务仍可使用 | 通过（受邀流程） | [E2E-08 第三、四轮](#journeys)完成学习、统计和改期，刷新后仍为 1 笔。第四轮清理前核对测试账号 AI 调用和作业均为 0 |
| NFR-08.2 | 统一预算及费用 | 通过（模拟账本） | F41 与 [AI-09](#authorization) 按已用和在途额度判断放行或拦截，按测试单价复算输入、输出费用。实际平台价格未核验 |
| NFR-08.3 | 减少重复调用 | 局部 | F38、F41 复用结果，未明不重发。[0020 换号](#retry-receipts)复验通过。[配对](#model-comparison)计量加预留 16,440 Token，缺费用及降级次数汇总 |
