[Assignment 3](../README.md) · [English PDF](../SkillPath-R5.pdf) · [中文 PDF](../SkillPath-R5-ZH.pdf)

---

# 2 Refined design and key decisions

## 2.1 Logical architecture and responsibilities

SkillPath organises study around the learner’s decisions. A learner can explore a task or set a goal directly. Each goal has its own route, while the same learner profile and time budget serve all goals. Difficulties identified during review can prompt a suggestion. The learner decides whether to change materials or revise the calendar.

![G01 The learning cycle and shared services](logical.svg)

*G01 The learning cycle and shared services*

### 2.1.1 What can goals share?

| Responsibility | Information the system maintains | Decision reserved for the learner |
| --- | --- | --- |
| Discovery and goals | A private exploration record stores the request, bookmarks and draft. Goals carry separate completion criteria. | Keep a bookmark, defer planning or confirm a route. A pending goal can be marked achieved or archived. |
| Knowledge and materials | A shared map describes prerequisites. Personal records show prior activity. Chapters are separate from topics. | Choose a starting point, keep an exercise or change materials. A quick lookup leaves the return point intact. |
| Planning and study | One calendar holds shared tasks once. An activity and the marks for each goal are separate records. | Study without scheduling, confirm a change and mark progress independently. |
| Review and feedback | Search links an account’s activities, notes, difficulties and saved work across pages. | Add feedback, flag a topic to revisit or adopt a proposed change. |

Reading a spreadsheet can serve both data analysis and reporting. Counting the session once keeps the personal total accurate, while independent task marks let the learner finish just one goal.

## 2.2 Deployment architecture and operating boundaries

Figure G03 in Part II distinguishes the single-profile prototype from a proposed course pilot. A browser called a Python standard-library server backed by SQLite. The proposed pilot would use HTTPS on one host, beginning with five learners and allowing up to twenty accounts after checks. The sign-in and session controls in G07 belonged to that proposal.

![G02 Local demonstration and test environment above, Docker Compose deployment configuration below](deployment.svg)

*G02 Local demonstration and test environment above, Docker Compose deployment configuration below*

### 2.2.1 Access, isolation and background work

| Boundary | R5 design | Reason and trade-off |
| --- | --- | --- |
| Local demo | The client uses port 5173. The server checks each account’s pilot access and record ownership. | Account differences are reproducible on one machine. Network conditions on separate hosts remain untested. |
| Gateway | Nginx serves the client and exercises and proxies API calls. Only the web app joins both networks. | The gateway limits exposed services. The host port binds to loopback, so it offers local access only. |
| Application and jobs | A setup process runs migrations. A separate worker handles maintenance using the same database. | One transaction can protect related writes. Processes still compete for shared resources under load. |

The [deployment configuration](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/compose.prod.yaml) keeps learning and planning inside one application. Splitting them into services would require coordination when a save touched both. For now a single transaction can store the change and its retry receipt. Further separation should depend on measured bottlenecks.

### 2.2.2 Limits of the deployment

The demo uses synthetic accounts and a local database. The production configuration runs in rules mode. Wider access depends on tests of isolation, performance and recovery. The configuration alone cannot establish readiness.

## 2.3 Technology architecture and trade-offs

The browser handles interaction. Application services decide whether a route, material or schedule is feasible. A background process handles maintenance. An optional model proposes candidates. The database holds confirmed decisions and request receipts.

![G03 Client, application services, optional AI adapter and storage](technology.svg)

*G03 Client, application services, optional AI adapter and storage*

### 2.3.1 Architecture decisions

| Decision | Alternative considered | Reason and trade-off |
| --- | --- | --- |
| Vue 3 and TypeScript | Maintain each page with separate scripts. | Home, routes and the calendar reuse common state. Shared components reduce duplication but add a build and type checks. |
| PostgreSQL 17 | Retain a single SQLite profile. | Separate tables represent ownership, goals, activities and marks. This adds connection, migration and recovery work. |
| Rules and suggestions | Let the model revise plans directly. | Local checks enforce prerequisites, budgets and locks. The application can run without a model, at the cost of maintaining these rules. |
| Concurrent changes | Accept the latest write unconditionally. | A [receipt](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/app/writes.py) lets a retry recover the original result. A new edit must pass a version check. Stale edits require a fresh review. |

### 2.3.2 Access and persistence

The [server](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/app/s1.py) checks identity, ownership, pilot access and write mode. A [draft](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/app/practice_drafts.py) belongs to an account, goal, step and group. The [return point](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/app/practice_position.py) follows explicit choices, independently of browsing history.

## 2.4 Design changes since the second submission

The comparison uses the submitted Part II design report dated 20 November 2026. The middle column distinguishes the working prototype from the proposed course pilot. The last column identifies changes that can be inspected or reproduced in R5.

| Area | Basis in the Part II report | Final implementation and evidence |
| --- | --- | --- |
| Starting point | Section 5.1 starts with a goal, available time and a first plan. | Learners can try a task and bookmark it before planning. The [bookmark test](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_s3_discovery.py#L92-L126) restores choices at sign-in with no goals, tasks or calendar entries. |
| Goal types | Sections 1 and 3.1 focus on 24 Python topics. | Course, skill and project goals can each have a route. All share one learner profile and time budget. |
| Knowledge | Sections 3.2–3.3 separate quiz-based mastery from review timing. | The pilot keeps historical evidence. Learners select known topics. Flagging one to revisit leaves the plan intact. See [map tests](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_s1_mastery.py#L160-L197). |
| Materials | Sections 2.1 and 2.7 refer to approved resources by ID. | Public chapters require review. Private materials require owner selection. A preview distinguishes examples from gaps. See [material tests](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_s4_materials.py). |
| Scheduling | Sections 2.8 and 3.5 reserve time and protect locked work. | A weekly budget covers all goals. The [preview](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_plans.py#L163-L229) lists moves, unplaced work and conflicts before the user confirms. |
| Review | Sections 3.6 and 5 link quizzes, journals and reports. | A learner may save only a draft or time. A [shared activity](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_s6_shared.py) counts once. Task marks stay separate and history is searchable across pages. |
| Data rights | Sections 3.7–3.8 propose expiring links and a seven-day closure window. | [Authenticated exports](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/app/privacy.py#L98-L121) download immediately. The seven-day cancellation period remains. See Section 4.6. |
| AI scope | Sections 2.7–2.8 consider model-generated plans. | Local rules determine feasible routes and schedules. Optional assistance interprets goals and difficulties with consent. |
| Deployment | Sections 2.2 and 2.3 describe one SQLite profile and a planned pilot gateway. | Vue, FastAPI and PostgreSQL support account-specific access. Maintenance runs separately. See G02 and G03. |

## 2.5 Dates and browsing history

A timer belongs to its local settlement date. Ten minutes on 31 December and another five after midnight count as fifteen minutes in January when settled on 1 January. Backdated records use the selected date. A quick entry retried after midnight keeps its first accepted date. See the [activity tests](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_s1_activity.py).

Browsing history is on by default, with a notice before the first entry. Learners can change retention from 14 to 30 days, pause collection or clear history. The chosen practice position is stored separately.

---

# 2 细化设计与关键决策

## 2.1 逻辑架构与职责边界

SkillPath 按学习者的决策组织功能。学习者可以先试用途，也可以直接设定目标。每个目标有自己的路线，知识记录和可用时间则由同一个人跨目标使用。回顾时发现的困难可以成为调整建议，是否更换材料或改动日历由学习者决定。

![G01 从学习目标到回顾调整的业务流程与共用服务](logical-zh.svg)

*G01 从学习目标到回顾调整的业务流程与共用服务*

### 2.1.1 哪些信息可以跨目标共用

| 职责 | 系统读取和维护什么 | 哪些决定留给学习者 |
| --- | --- | --- |
| 探索与目标 | 探索状态保存原始想法、示例收藏与草稿。目标另存学习方向与完成条件。 | 只收藏、设为待规划或确认路线。待规划目标也能直接达成或归档。 |
| 知识与材料 | 公共图谱描述前置关系。个人记录说明学过什么。章节与知识点分别保存。 | 选择起点、保留练习或换一份材料。临时查阅不会改变续学位置。 |
| 计划与执行 | 多条路线共用一份可用时间。相同任务排一次，活动与各目标的勾选分别保存。 | 可以不排程直接开始。本人确认调整，分别判断各目标是否完成。 |
| 回顾与反馈 | 按账号关联活动、笔记、困难和已保存的练习，提供跨页检索。 | 决定是否补充反馈、回看知识点或采纳调整建议。 |

例如，“读表”可以同时服务于数据分析与报表自动化。共用一段学习时间能避免重复统计，分别保存目标状态则允许学习者只把其中一项标为完成。

## 2.2 部署架构与运行边界

第二次报告的 G03 区分了本地原型和拟议的课程试点。本地版由浏览器访问 Python 标准库服务，SQLite 保存单个样例档案。计划中的试点采用单机 HTTPS 入口，先安排 5 人，满足条件后再扩大到最多 20 个账号。G07 中的登录与会话校验当时属于目标设计。

![G02 本地演示与实验环境（上）和 Docker Compose 部署配置（下）](deployment-zh.svg)

*G02 本地演示与实验环境（上）和 Docker Compose 部署配置（下）*

### 2.2.1 接入、隔离与后台任务

| 边界 | R5 的处理方式 | 选择依据与代价 |
| --- | --- | --- |
| 本地演示 | 前端使用 5173 端口。服务端按账号核对试点权限，数据库保存独立记录。 | 同一机器可以复现多个账号的差异。公共网络和跨主机延迟另需验证。 |
| 入口与网络 | Nginx 提供编译后的界面和练习包，转发 API 请求。只有 Web 应用同时接入代理网和数据网。 | 统一入口减少暴露面。宿主端口绑定本机回环地址，不能当作公网试用地址。 |
| 应用与后台 | 初始化进程单独执行迁移。后台进程处理维护任务，读取同一数据库。 | 保留单一事务边界，避免跨服务协调。进程共享资源，负载高时仍须测量等待时间。 |

[部署配置](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/compose.prod.yaml)保留了单一应用的业务边界。若把学习和计划拆成两个网络服务，一次保存就可能需要跨服务确认。现阶段先在同一事务内维护记录和重试回执，后续依据实测瓶颈决定是否拆分。

### 2.2.2 试点与上线的边界

演示使用合成账号和本机数据库。生产配置采用规则模式，外部模型可关闭。是否扩大访问范围，取决于隔离、性能和恢复验证，部署文件本身无法证明系统已达到上线条件。

## 2.3 技术架构与关键取舍

浏览器负责交互，应用服务负责判断路线、选材和计划是否可行。后台进程处理维护任务。可选模型只能提交候选建议，数据库保留已确认的决定和请求回执。

![G03 浏览器、应用服务、可选模型适配器与数据存储](technology-zh.svg)

*G03 浏览器、应用服务、可选模型适配器与数据存储*

### 2.3.1 架构决策记录

| 决策 | 比较过的方案 | 选择理由与代价 |
| --- | --- | --- |
| Vue 3 与 TypeScript | 各页面用原生脚本分别维护状态。 | 首页、路线与日历复用目标和材料状态。共享组件减少重复判断，需要额外维护构建与类型检查。 |
| PostgreSQL 17 | 继续用 SQLite 保存单档案。 | 分表保存账号、目标、活动与勾选，按账号校验归属。代价是需要维护连接、迁移和恢复流程。 |
| 规则与候选建议 | 让模型直接改计划。 | 本地规则校验先修、预算和锁定项。模型不可用时仍能学习，代价是需要单独维护规则和提示。 |
| 写入与并发 | 后提交的修改覆盖已有记录。 | [请求回执](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/app/writes.py)让同一操作重试时取回原结果。新修改须通过版本检查，旧页面出现冲突时需重新核对。 |

### 2.3.2 权限和保存范围

[服务端](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/app/s1.py)依次核对身份、记录归属、试点权限与读写模式。[草稿](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/app/practice_drafts.py)按账号、目标、步骤和练习组保存。[续学位置](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/app/practice_position.py)只随明确选择改变，浏览历史另行记录。

## 2.4 自第二次提交以来的设计变更

对照基准为《SkillPath 第二阶段系统设计》（2026 年 11 月 20 日）。表中区分当时可运行的功能与拟议的课程试点，右栏记录最终 R5 中可以查看或复验的变化。

| 变更主题 | 第二次报告中的设计依据 | R5 的实现与可复核结果 |
| --- | --- | --- |
| 学习起点 | 第 5.1 节以目标、可用时间和首份计划组织首次使用。 | 学前可以先试用途、修改描述、收藏示例。重新登录后保留选择，目标、任务和日历可以仍为空。见[收藏测试](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_s3_discovery.py#L92-L126)。 |
| 目标类型 | 第 1、3.1 节以 Python 课程的 24 个知识点为范围。 | 可选课程、技能或项目成果。不同目标有各自的路线，共用个人档案和可用时间。 |
| 知识与复习 | 第 3.2、3.3 节按测验解释掌握度，另算复习日期。 | 试点保留历史依据。本人选择已会内容才改变起点，标记“想再看”不自动排课。见[图谱测试](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_s1_mastery.py#L160-L197)。 |
| 课程与材料 | 第 2.1、2.7 节通过预审资源编号取材。 | 公共资料须经审核，个人材料由本人主动选用。换课前显示影响，缺章时区分示例和空缺。见[材料测试](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_s4_materials.py)。 |
| 排程与确认 | 第 2.8、3.5 节规定预留时间、保护锁定项并确认计划。 | 按周核对多个目标的共同预算。先预览移动、待排与冲突，确认前保留旧计划。见[排程测试](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_plans.py#L163-L229)。 |
| 活动与回顾 | 第 3.6、5 节通过测验、日志和月报解释进展。 | 允许只保存练习或时长。共享活动只计一次，各目标分别勾选，历史记录可跨页检索。见[共享测试](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_s6_shared.py)。 |
| 账号与数据 | 第 3.7、3.8 节设计限时下载链接和 7 天注销冷静期。 | [验证本人身份后即时导出](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/app/privacy.py#L98-L121)，不保留下载链接。注销仍有 7 天撤销期。见第 4.6 节。 |
| 模型的职责 | 第 2.7、2.8 节考虑由模型提出计划候选。 | 本地规则生成可行路线与排程。模型按用途授权，辅助解释目标与困难，结果由本人选择。 |
| 技术与部署 | 第 2.2、2.3 节使用单档案 SQLite，邀测入口属于规划。 | 采用 Vue、FastAPI 和 PostgreSQL，服务端按账号控制功能，另设后台进程。见 G02、G03。 |

## 2.5 时间归属与浏览记录

跨月计时按本地结算日归属。例如，12 月 31 日计时 10 分钟，暂停后在 1 月 1 日继续 5 分钟并结算，15 分钟全部归入 1 月。补录使用指定日期。无计时的快捷记录即使跨午夜重试，也沿用首次受理的本地日期。见[活动记录测试](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_s1_activity.py)。

浏览记录默认开启，首次记录前提示学习者。默认保留 14 天，可改为 30 天，也能暂停或清空。浏览历史与主动保留的练习位置分别存储。
