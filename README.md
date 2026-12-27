# SkillPath · 智能个人学习管理系统

SkillPath 帮助自主学习者选择合适的课程、视频和教材，把多个学习目标安排进同一份日历，并根据实际学习进度和遇到的困难调整计划。

**当前进度 · V1.0 本地功能版**　可以从「写出第一个 Python 小程序」开始，也可以直接练习合并月报。系统按目标、已有基础和可用时间推荐下一步，记录停下的位置。完成短复习后，原练习仍可继续。学习日志、作息设置和外部模型均可跳过。真人学习效果、正式运行和性能专项仍待验收。

[V1.0 功能与验收](docs/v1-verification.md) · [新增资料复核](docs/v1-materials.md) · [M6 实现清单](docs/m6-verification.md) · [运行、升级与复验](docs/m6-operations.md) · [同济两款模型对照](docs/m6-model-comparison.md)

[本机启动](#run) · [V0.1 验收步骤与验证结果](docs/m5-verification.md) · [四项实验与试用记录表](docs/v0.1-experiments.md) · [M1 验证记录与素材清单](docs/m1-verification.md)

[V0.1 最小原型实施方案](docs/v0.1-implementation-plan.md) · [产品设计](docs/01-product-design.md) · [学习流程图](docs/diagrams/03-learning-flow.svg) · [开发路线](docs/12-roadmap.md#milestones) · [首版验收](docs/10-test-plan.md#release)

## 从一份月报开始

> 我每个月都要合并十几份 Excel 表格，想学会用 Python 自动完成。平时晚上能学一小时，今天只有手机和 15 分钟。

学习者可以选择预设、用一句话描述打算做的事，或直接填写目标与完成条件。路线会给出第一节课和理由。只有手机时，可以先复习卡住的步骤，把需要电脑的练习留到稍后。下次从最近一次保存的位置继续。

## 产品设计

- **学习目标与档案**　支持课程、技能和项目成果三类目标。每个目标有独立的学习路径，共用个人学习档案和可用时间。
- **知识与资源**　依据公共知识图谱和个人学习记录确定要学的内容。优先推荐一门主课程，按需补充其他资源，用户可以更换或导入自己的材料。
- **计划与执行**　在日历上选择每周作息和临时变动，按空闲时长与设备获取碎片时间推荐。多个目标可共享一次学习活动。调整计划时先看差异，再由本人确认。
- **记录与反馈**　系统整理学习记录，用户可以快捷反馈或补充日志。经用户授权后，AI 可协助识别困难并提出下一步建议。

[学习效果评估设计](assignment3/product-design/learning-assessment.md)说明首版如何使用轻量反馈，以及未来如何升级为多维度综合评估。

## 开发与版本计划

| 版本 | 计划交付 | 当前状态 |
| --- | --- | --- |
| V0.1 核心原型 | M1～M5 各取最小步骤，走通月报案例、一次双目标重排及四项实验的可执行部分 | [目标解析与选材](docs/m2-verification.md#tongji)、[双目标改期](docs/m3-verification.md)、[轻量记录和续学](docs/m4-verification.md)、[可选困难分析](docs/m5-verification.md)。首批 4 份资料、10 个章节已获本机演示推荐许可 |
| V1.0 受邀多用户首版 | 受邀注册、目标与知识管理、课程更换、日志与成果、数据权利、管理和运维 | [本地功能验证](docs/v1-verification.md)沿用 53 项必须需求，保留待人工评判的部分 |
| 后续版本 | 优先改善中断恢复与资源匹配，再评估跨平台进度同步和多维度学习评估 | 按试用结果调整 |

12 份主文档与 V0.1 实施方案作为设计基线，开发中按实际问题做小幅调整。交付分支为 `dev-v2`，`main` 用作备用。各阶段的开发与验收流程见[开发路线](docs/12-roadmap.md#milestones)。

## 安装与运行 <a id="run"></a>

### 本机演示

准备 Windows PowerShell、已启动的 Docker Desktop（Linux 容器与 Compose）、Python 3.12、uv、Node.js 24 和 npm。首次运行需要联网。无需模型密钥。以下命令均在 `skillpath-srs` 仓库根目录执行。

如果本机没有 uv，可先安装一份仓库专用的工具。已有 uv 时可跳过。

```powershell
py -m pip install --target .\.tools\uv uv==0.14.0
```

启动演示。脚本准备本机凭据、安装锁定的依赖、创建独立的 PostgreSQL 17 数据库、执行迁移、显式载入演示账号并生成练习包。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\ops\start.ps1
```

等待 API 启动后，打开 [SkillPath 工作台](http://127.0.0.1:5173/)。使用该回环地址登录。前端将 `/api` 代理到本机 8000 端口。可查看 [API 文档](http://127.0.0.1:8000/api/v1/docs)。

| 用户名 | 登录后可检查的内容 | 在自己的 PowerShell 中查看密码 |
| --- | --- | --- |
| learner | 初始工作台为空，可创建目标、查看路线和练习 | `Get-Content "$HOME\.skillpath\skillpath-demo-v01\learner"` |
| planner | 两个预置目标，读表任务共享，最近记录只显示一次 30 分钟 | `Get-Content "$HOME\.skillpath\skillpath-demo-v01\planner"` |

在不同浏览器配置文件中分别登录，或退出后再换账号。同一浏览器的普通标签页共享登录。密码首次随机生成，重复启动保留原账号和数据。请勿将用户目录下的凭据、环境文件或数据库卷加入仓库。

当前种子含 **8 个 Python 目标预设、35 个知识点和 43 条依赖**，涵盖语法入门、文件处理、数据分析和网页数据整理。默认选中「合并 Excel 月报」。首批 4 份资料、10 章已获本机演示推荐许可。[新增 5 份资料、27 章](docs/v1-materials.md)默认只供预览。缺少合格章节时，先保存目标，或补充合适的私人资料再预览。仅启动或升级服务不会扩大审核范围。已有库先按[升级说明](docs/m6-operations.md#upgrade)保留可恢复副本。

**试一次月报练习**

1. 登录 learner，选择「新建学习目标」。使用预设，或用一句话写「我想用 Python 合并门店的 Excel 月报」。等「草稿已保存」出现后可以离开，回到工作台继续编辑。
2. 选择「预览学习路线」，查看四个阶段、每一步的章节和练习要求。可以跳过已会的基础，或比较备选。若限制为仅中文，系统会列出缺口，可先保存目标再调整语言。
3. 选择「确认目标和路线」，点「开始学习」计时，或直接「打开第一节」查看外部材料。在「练习素材」下载文件，使用自己的 Python 环境练习。系统无法读取外部网站的学习进度。
4. 在工作台填「学习位置」，点「记录位置」后可以关页。重登先核对最后一段实际学习的时间。也可以点「结束学习」，选择完成情况，再点「保存记录」。进入「学习记录」可修正时长和位置。
5. 在「统一表头」练习时点「遇到困难」，选「知识没弄懂」，填写「各门店金额列的名称不一样」，保存困难。原练习选「部分完成」。点「手机 15 分钟」做复习，回到电脑重试后由自己「标记解决」。只缺电脑时选「设备不方便」。

想直接从「统一表头」演示，可在预览前展开「已会内容与选材偏好」，勾选「列出门店文件」「读取 Excel」「字典映射」。前端只监听本机。跨设备体验可在另一浏览器配置文件中登录同一账号，使用窄屏视口模拟手机。

**体验改期**

1. 登录 planner 打开「学习日历」。这是固定在 2026 年 12 月 22 日 18 时的双目标示例，普通账号使用实际日期。
2. 初始样本点周二的「这天没空」，保存时间并预览。应显示 240 分钟可用、建议上限 192 分钟、已排 180 分钟。
3. 先「保留原计划」，刷新查看冲突。重新预览再确认，查看历史版本。重复启动会保留你的选择。若要无损复跑初始样本，请用下方的独立浏览器验收。

**检查 M6 的新增入口**

打开右上角「学习与账号菜单」，也可按 Alt + Shift + M。顶部仍保留工作台、学习日历、学习记录和练习素材。

- 在「全部目标」调整优先级或暂停目标。在「知识图谱」检查依据和前置关系，在「学习资源库」登记自己的书、查看书签和比较替代章节。
- 在「日志与补录」核对一次活动是否已计时，再选择关联已有记录或新增。进入「学习记录」查看统计，在「学习成果」登记作品。
- 「我的账号」管理偏好与群体统计许可。「AI 授权与活动」可按用途撤回许可。「数据与回收站」可导出、恢复或查看删除影响。请用独立合成账号测试清理与注销。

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

原型仅供本机合成数据演示。种子文件仍保留预览状态，demo 初始化时只启用已复核的清单，test 使用同版副本。dev 不导入演示账号或自动发布。浏览器验收使用本机 5175 端口、完成后自动清理临时账号。后续能力见[里程碑](docs/12-roadmap.md#milestones)。

### 可选的同济 AI 辅助

默认只使用本机规则。真实解析仅支持 demo 的单一部署目标，默认是同济大学人工智能服务平台 `https://agi.tongji.edu.cn/v1` 上的 `Qwen4-35B-A3B`。如需调整，按[部署说明](docs/11-deployment.md)在用户目录的 `.skillpath/skillpath-demo-v01/goal_provider.json` 设置 `base_url` 和 `model`，重启后重新核对授权。网页不能指定地址或模型。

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
