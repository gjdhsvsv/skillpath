# SkillPath · 智能个人学习管理系统

SkillPath 帮助自主学习者选择合适的课程、视频和教材，把多个学习目标安排进同一份日历，并根据实际学习进度和遇到的困难调整计划。

## Assignment 3 / SkillPath R5

[Word 报告](Assignment3-R5/SkillPath-R5.docx) · [PDF 报告](Assignment3-R5/SkillPath-R5.pdf) · [课堂展示](Assignment3-R5/presentation/SkillPath-R5.pptx) · [90 秒演示](Assignment3-R5/presentation/SkillPath-R5-demo.mp4) · [完整材料目录](Assignment3-R5/README.md)

A learner finds a missing ¥50 in two spreadsheets, chooses where to start and returns to a saved solution after signing in again. SkillPath lets learners try a task before they choose a course.

Read the [illustrated study](Assignment3-R5/SkillPath-R5.pdf), [reproduction guide](Assignment3-R5/03-Prototype-原型/README.md) and [independent evidence](Assignment3-R5/evidence/README.md). For the offline reader, download this branch, extract it and open `Assignment3-R5/index.html` in a browser.

本分支以交接的 V1.0 原型为起点，包含 S0–S7 和五轮优化后的 R5 版本。根目录可直接用作项目目录。`Assignment3-R5` 中的精简源码包提供同一套 472 个应用文件，供单独复现。请使用合成账号和本地演示数据。

下载并解压本分支，进入包含 `compose.yaml` 的项目根目录后，按下文启动。

运行前请阅读[环境要求与演示账号](#run)。**新建演示库后，按[试点开通步骤](Assignment3-R5/03-Prototype-原型/README.md)分别为两个合成账号开通 R5 界面。** `learner` 用于从想法出发探索案例，`planner` 用于查看已有目标和共享计划。个人电脑中的账号、数据库和本地工具不随仓库分发。

### 设计与开发记录

[V1.0 功能与验收](docs/v1-verification.md#layout) · [新增资料复核](docs/v1-materials.md) · [M6 实现清单](docs/m6-verification.md) · [运行、升级与复验](docs/m6-operations.md) · [同济两款模型对照](docs/m6-model-comparison.md)

[本机启动](#run) · [V0.1 验收步骤与验证结果](docs/m5-verification.md) · [四项实验与试用记录表](docs/v0.1-experiments.md) · [M1 验证记录与素材清单](docs/m1-verification.md)

[V0.1 最小原型实施方案](docs/v0.1-implementation-plan.md) · [产品设计](docs/01-product-design.md) · [学习流程图](docs/diagrams/03-learning-flow.svg) · [开发路线](docs/12-roadmap.md#milestones) · [首版验收](docs/10-test-plan.md#release)

## 从一份月报开始

> 我每个月都要合并十几份 Excel 表格，想学会用 Python 自动完成。平时晚上能学一小时，今天只剩 15 分钟。

学习者可以选择预设、用一句话描述打算做的事，或直接填写目标与完成条件。路线会给出第一节课和理由。时间紧时，在学习首页点「15 分钟」查看适合在电脑上做的短练习或复习，下次从保存的位置继续。

## 产品设计

- **学习目标与档案**　支持课程、技能和项目成果三类目标。每个目标有独立的学习路径，共用个人学习档案和可用时间。
- **知识与资源**　依据公共知识图谱和个人学习记录确定要学的内容。优先推荐一门主课程，按需补充其他资源，用户可以更换或导入自己的材料。
- **计划与执行**　在日历上选择每周作息和临时变动，在首页只选时长即可获取适合电脑的碎片学习推荐。多个目标可共享一次学习活动。调整计划时先看差异，再由本人确认。
- **记录与反馈**　系统整理学习记录，用户可以快捷反馈或补充日志。经用户授权后，AI 可协助识别困难并提出下一步建议。

[学习效果评估设计](docs/learning-assessment.md)说明首版如何使用轻量反馈，以及未来如何升级为多维度综合评估。

## 开发与版本计划

| 版本 | 计划交付 | 当前状态 |
| --- | --- | --- |
| V0.1 核心原型 | M1～M5 各取最小步骤，走通月报案例、一次双目标重排及四项实验的可执行部分 | [目标解析与选材](docs/m2-verification.md#tongji)、[双目标改期](docs/m3-verification.md)、[轻量记录和续学](docs/m4-verification.md)、[可选困难分析](docs/m5-verification.md)。首批 4 份资料、10 个章节已获本机演示推荐许可 |
| V1.0 本地功能版 | 受邀注册、目标与知识管理、课程更换、日志与成果、数据权利、管理和运维 | [本地功能验证](docs/v1-verification.md)沿用 53 项必须需求，保留待人工评判的部分 |
| R5 本地候选 | 续学、草稿保护、任务日程、离线练习、受控试点与发布准备 | [本地使用与验收范围](docs/R5-local.md)，暂不正式开放 |
| 后续版本 | 优先改善中断恢复与资源匹配，再评估跨平台进度同步和多维度学习评估 | 按试用结果调整 |

12 份主文档与 V0.1 实施方案作为设计基线，开发中按实际问题做小幅调整。V1.0 交接基线为 `dev-v2 / b2690d6`，R5 交付分支为 `assignment3-r5`。各阶段的开发与验收流程见[开发路线](docs/12-roadmap.md#milestones)。

## 安装与运行 <a id="run"></a>

### 本机演示

下面的标准 Docker 流程适用于全新安装。已预装独立 PostgreSQL 的演示机另有[本机使用指南](docs/R5-local.md)。

准备 Windows PowerShell、已启动的 Docker Desktop（Linux 容器与 Compose）、Python 3.12、uv、Node.js 24 和 npm。首次运行需要联网。无需模型密钥。以下命令均在 `skillpath-srs` 仓库根目录执行。

如果本机没有 uv，可先安装一份仓库专用的工具。已有 uv 时可跳过。

```powershell
py -m pip install --target .\.tools\uv uv==0.14.0
```

启动演示前，已有库请先[备份并验证恢复](docs/m6-operations.md#upgrade)。启动脚本准备本机凭据、安装锁定的依赖、创建独立的 PostgreSQL 17 数据库、执行迁移、显式载入演示账号并生成练习包。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\ops\start.ps1
```

等待 API 启动后，打开 [SkillPath 学习首页](http://127.0.0.1:5173/)。使用该回环地址登录。前端将 `/api` 代理到本机 8000 端口。可查看 [API 文档](http://127.0.0.1:8000/api/v1/docs)。

| 用户名 | 登录后可检查的内容 | 在自己的 PowerShell 中查看密码 |
| --- | --- | --- |
| learner | 初始学习首页为空，可创建目标、查看路线和练习 | `Get-Content "$HOME\.skillpath\skillpath-demo-v01\learner"` |
| planner | 两个预置目标，读表任务共享，最近记录只显示一次 30 分钟 | `Get-Content "$HOME\.skillpath\skillpath-demo-v01\planner"` |

在不同浏览器配置文件中分别登录，或退出后再换账号。同一浏览器的普通标签页共享登录。密码首次随机生成，重复启动保留原账号和数据。请勿将用户目录下的凭据、环境文件或数据库卷加入仓库。

当前含 8 条 Python 预设。新版试点账号可在「发现与探索」预览路线，章节和站内示例分别统计。默认首包复算覆盖 70 个步骤位置，其中 16 个有配套章节、54 个仅有站内示例。实际数量取决于起点、选材偏好和该库的审核状态。历史[新增资料复核](docs/v1-materials.md)记录不代表新库已启用全部章节。已有库先按[升级说明](docs/m6-operations.md#upgrade)保留可恢复副本。

以下为原版演示示例，适用于对应资料已上架的兼容流程。新版试点请按 [R5 指南](docs/R5-local.md)核对账号状态和入口。

**从 Python 基础语法开始**

1. 首次登录空白账号，首页会在首章已上架时提供 Python 官方教程。本机演示另有[经复核的可选分集](docs/v1-materials.md#syntax-videos)。打开链接只会另开网页，计时由「开始学习」控制。
2. 点「新建学习目标」，保留默认预设，预览并确认路线。零基础路线分成 3 个阶段，共 6 项练习，预计 67 分钟。可以不排日历直接开始。
3. 回到「学习首页」，打开第一节材料。把 `print("第一笔")` 存为 `first.py`，运行、修改引号里的内容，再运行一次。下一项是变量。后续分集与当前章节对应。
4. 点「结束学习」先停表，再填写完成情况并「保存记录」。填反馈不计时。「返回计时」后仍暂停，点「继续计时」才重新计时。意外中断后可核对本段、直接修正总时长，或按有效估时记录。

**也可以试一次月报练习**

1. 登录 learner，选择「新建学习目标」。把预设切换为「合并 Excel 月报」，或用一句话写「我想用 Python 合并门店的 Excel 月报」。等「草稿已保存」出现后可以离开，回到学习首页继续编辑。
2. 选择「预览学习路线」，查看四个阶段、每一步的章节和练习要求。可以跳过已会的基础，或比较备选。若限制为仅中文，系统会列出缺口，可先保存目标再调整语言。
3. 选择「确认目标和路线」，点「开始学习」计时，或直接「打开第一节」查看外部材料。点「查看练习素材」下载文件，使用自己的 Python 环境练习。系统无法读取外部网站的学习进度。
4. 展开学习面板，填入「学习位置」，点「记录位置」后可以关页。重登后若想续学，请先核对最后一段实际学习的时间。也可以点「结束学习」，选择完成情况，再点「保存记录」。进入「学习记录」可修正时长和位置。
5. 在「统一表头」练习时点「遇到困难」，选「知识没弄懂」，填写「各门店金额列的名称不一样」并保存困难。结束学习时选「部分完成」并保存记录。在首页点「15 分钟」，若有合适的复习，选「开始复习」。复习后回到原练习重试，确认弄懂后再「标记解决」。

想直接从「统一表头」演示，可在预览前展开「已会内容与选材偏好」，勾选「列出门店文件」「读取 Excel」「字典映射」。

**体验改期**

1. 登录 planner 打开「学习日历」。这是固定在 2026 年 12 月 22 日 18 时的双目标示例，普通账号使用实际日期。
2. 在初始样本中选择周二的「这天没空」，再点「保存时间并预览」。应显示 240 分钟可用、建议上限 192 分钟、已排 180 分钟。
3. 先「保留原计划」，刷新查看冲突。依次点「重新预览」「确认周计划」「查看历史版本」。重复启动会保留你的选择。若要无损复跑初始样本，请用下方的独立浏览器验收。

**电脑网页常用入口**

左侧切换学习页面。缩窄浏览器时，侧栏先收为图标，再通过左上角「打开导航」展开。右上角头像或 Alt + Shift + M 可打开「学习与账号菜单」。

- 在「学习目标」调整优先级或暂停目标，在「知识图谱」检查依据和前置关系，在「资源库」登记自己的书、查看书签或比较替代章节。
- 从「学习档案」进入学习记录、日志与补录、学习成果和练习素材。在「学习分析」按周和目标查看学习概览、知识进展与困难。
- 顶栏搜索在按 Enter 或点「搜索」后才查询目标、知识点和资源。「学习提醒」汇总待确认路线、今日未完成任务和待处理困难。「AI 助手」仅提供目标解析、日志提取和 AI 授权的快捷入口，打开菜单不会调用模型。
- 「个人设置」可切换主题、管理账号和 AI 授权，或前往「数据与回收站」。请用独立合成账号测试清理与注销。

演示用户没有管理权限。需要试用受邀注册时，可在另一交互式 PowerShell 中创建**首个管理员**，程序会显示当前环境并提示输入用户名和隐藏密码。已有管理员时不会再次创建。

```powershell
$previousConfig = $env:SP_ENV_FILE
$env:SP_ENV_FILE = (Resolve-Path -LiteralPath .env.demo.v01).Path
Push-Location -LiteralPath backend
try { .\.venv\Scripts\python.exe -m app.create_admin }
finally {
    Pop-Location
    $env:SP_ENV_FILE = $previousConfig
}
```

用管理员登录，从「管理中心 → 账号与邀请」创建一次性邀请。另开独立浏览器配置文件，在登录页选择「受邀注册」。切勿把邀请码或密码放入截图、日志和仓库。

按 Ctrl+C 停止前后端。数据库保留数据卷，可另行停止。下次仍执行同一启动命令。

```powershell
docker compose --env-file .env.demo.v01 -f compose.yaml -f compose.dev.yaml stop db
```

### 开发与测试

```powershell
# 准备普通开发库。不会创建演示账号
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\ops\start.ps1 -Environment dev -PrepareOnly

# 使用独立测试库运行后端与前端测试，并进行类型检查和构建
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\ops\start.ps1 -Environment test

# 先用上面的命令构建前端。以下浏览器验收使用独立 test 库和临时账号
.\backend\.venv\Scripts\python.exe .\backend\tests\browser_run.py

# 只复跑 M4 的续学、困难、记录和改期
.\backend\.venv\Scripts\python.exe .\backend\tests\browser_run.py --study

# 只复跑 M5 的困难建议和授权。独立测试库，真实后台逻辑，本机合成模型响应
.\backend\.venv\Scripts\python.exe .\backend\tests\browser_run.py --reviews

# 只复跑 M6 的受邀注册、多目标、资源、学习数据和授权场景
.\backend\.venv\Scripts\python.exe .\backend\tests\browser_run.py --m6

# 在临时空库复验预设、知识图谱和计时恢复。模拟审核不会影响常用数据库
.\backend\.venv\Scripts\python.exe .\backend\tests\browser_run.py --v1

# 保持 demo 运行，在另一个终端用本机 Chrome 验证登录、隔离和下载
npm.cmd --prefix frontend run test:e2e
```

三套数据库都仅绑定 127.0.0.1，演示、开发、测试分别使用 55432、55433、55434。前后端共用 5173 和 8000，同一时间启动一套。若启动器报告端口占用，先检查已有进程。不要删除数据卷或覆盖凭据来解决连接问题。

本地功能版仅供本机合成数据演示。种子文件保留预览状态，导入资料与审核发布分开。dev 不导入演示账号或自动发布。浏览器验收使用本机 5175 端口、完成后自动清理临时账号。后续能力见[里程碑](docs/12-roadmap.md#milestones)。

### 可选的同济 AI 辅助

默认只使用本机规则。真实解析仅支持 demo 的单一部署目标，默认是同济大学人工智能服务平台 `https://agi.tongji.edu.cn/v1` 上的 `Qwen4-35B-A3B`。如需调整，按[部署说明](docs/11-deployment.md#tongji)在用户目录的 `.skillpath/skillpath-demo-v01/goal_provider.json` 设置 `base_url` 和 `model`，重启后重新核对授权。网页不能指定地址或模型。

开发期每次输入与输出合计预算 100 万 Token，月上限仍为 2,000 万。本机 demo 已授权配置 `max_output_tokens=999453`，未配置时默认 800。系统先为输入留出额度。用量未明时一笔可能占用近 100 万 Token，月度余额不足[本次预留](docs/07-ai-design.md#budget)时暂停新增付费调用。

根据[同题实测](docs/m6-model-comparison.md)，需要分辨计划与实际活动、保留多项学习条件时，优先试用同济的 `DeepSeek-V4.1-Flash`。同一部署只配置一个模型。切换后需重新核对授权、超时及预算，未授权时继续走本机规则。

确认数据范围和校内额度后，将同济凭据单独放在该私有目录的 `tongji_api_key` 文件，仅给需要的 demo 进程设置 `SP_GOAL_AI=1`。凭据不得进入仓库、命令行、日志、聊天或报告。

在「一句话描述」展开「AI 整理目标与授权」，核对平台和模型，分别确认开关和用途并保存。点击「请 AI 整理」才会发送目标描述与 Python 方向。等待期间可看本机预览。采用后原话仍可见，请核对数值和完成条件再确认。平台或授权变化时需重读授权。失败时保留草稿，可选本机预览或手填。

**知识困难单独授权。** 默认不启动 Worker。没有模型也能保存反馈、按规则复习和解决困难。启用后，只有本人允许的合格知识困难才会排队。日志提取、章节推荐、公开目录映射、学习时长分析分别确认。[六项用途与后台运行](docs/m6-operations.md#ai)列出开关、输入和停用方式。常规回归使用本机合成响应。实测已结束，再次外发前须确认范围及额度。

## 设计文档

先读[原型开发与验收清单](docs/v0.1-implementation-plan.md#acceptance)了解课堂展示范围。以下 12 份主文档覆盖完整首版和后续方向。

| 阶段 | 文档 | 主要内容 |
| --- | --- | --- |
| 01 | [产品设计说明](docs/01-product-design.md) | 用户问题、学习过程与产品定位 |
| 02 | [软件需求规格说明书](docs/02-SRS.md) | 版本边界、角色、功能和验收场景 |
| 03 | [系统架构设计](docs/03-architecture.md) | Vue 3、FastAPI、PostgreSQL 与后台任务 |
| 04 | [模块详细设计](docs/04-module-design.md) | 业务职责、协作与调用顺序 |
| 05 | [数据库设计](docs/05-database-design.md) | 数据关系、事务、历史与保留规则 |
| 06 | [API 接口设计](docs/06-api-design.md) | 会话、请求、响应与错误处理 |
| 07 | [AI 服务设计](docs/07-ai-design.md) | 授权、上下文、候选校验、费用与降级 |
| 08 | [核心算法与业务规则](docs/08-algorithm-design.md) | 路线、资源、日历、知识与困难判断 |
| 09 | [UI 与交互设计](docs/09-ui-design.md) | 页面、关键操作及异常状态 |
| 10 | [测试与验收计划](docs/10-test-plan.md) | 测试用例、用户试用与验证证据 |
| 11 | [部署与运行说明](docs/11-deployment.md) | 初始化、运行、升级、备份与故障恢复 |
| 12 | [开发计划与未来升级方向](docs/12-roadmap.md) | 里程碑、需求分工、课程交付与后续版本 |

[系统设计图目录](docs/diagrams/)收录各阶段图示。可先查看[系统边界](docs/diagrams/01-system-context.svg)、[逻辑架构](docs/diagrams/05-logical-architecture.svg)和[部署架构](docs/diagrams/07-deployment.svg)。
