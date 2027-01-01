# From Part II to R5 · 从第二次设计报告到 R5

[Refined design / 细化设计](../02-Design-设计/README.md) · [Report index / 报告目录](../README.md)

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

## 对照说明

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
