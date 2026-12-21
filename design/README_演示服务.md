# SkillPath 本地演示服务

## 12 月 15 日修订

[完整复核](../assignment3/acceptance.md) ｜ [共享部署与代理演练](../validation/phase3/proxy.md) ｜ [账户与双备份测试](../validation/check_recovery_order.py)

* 学习档案 K01–K08 只用关联即时及有资格的同题复习作基础判定。K09 和 K10 只采纳正式卷。月报告知正式、固定与练习分母，封账 v2 对应 formal_performance、fixed_performance、practice_activity，历史 v1 不改写。原先的 performance 字段仅供兼容。
* 题面版本与评分版本分开。旧卷缺省 v1，新卷 v2。未交不返回标准答案或错因键。已交保留 first_response、rubric_version 和 needs_review。漏答仍在交卷分母内，概念统计的 attempts 只计实答，omitted 单列。重试不得追加第二条首答。
* 多账户日志删除必须携带当前会话预览的 preview_token，10 分钟失效。缺失返回 400，内容变化或到期返回 409。注销撤销应传当前 deletion_request_id 作为 request_id，首次撤销兼容旧客户端。发生过撤销后必须带本次编号。个人单档案沿用原契约。
* SQLite 备份、最新删除账本和独立权益清单缺一不可。默认清单在账本同级 rights 目录，可用 SKILLPATH_RIGHTS_DIR 将其独立保管。旧库先核实当前权威版本，再在停写窗口首次启动升级并重新备份。预览只读 `py -3 -B validation/preview_upgrade.py 备份路径`。恢复前验证邀请身份与账本顺序，旧会话全部失效。

## 第三阶段增量

以下路径均以 `/api` 为前缀。原版页面和固定选择题仍可用。K09/K10 的试点档案从建档开始只将正式题组纳入掌握、趋势和封账。原有封账不重算。[运行模式及测试](../validation/phase3/learning-flow.md)

| 入口 | 约定 |
| --- | --- |
| `GET /state?view=home` | 首页和图谱的精简状态。返回服务器时间、修订号、档案模式、准入、任务和分知识点资格。答卷、日志和完整报告按需读取。 |
| `GET /state?view=screen` | 保留详细页面数据，略去长时间线。report.observed_topics_count 为本月实际作答知识点数，含练习。任务写入和交卷也支持 view=home 或 view=screen。 |
| `GET /state` | 完整状态。三种状态都使用 `quiz_eligibility`。可用动作包括 study、immediate、wait、review、resume、exhausted、blocked。原因和时刻由服务器判定。 |
| `GET /topics/{id}/history?limit=20` | 本账户该点的轨迹按时间倒序，每页最多 50 条。续页带 `offset=上一页 next_offset` 和 `snapshot=上一页 snapshot`。跨日、修订号或内容变化时返回 409，从第一页重读。 |
| `POST /quizzes` | 可选 `request_id` 在同一档案重试。相同请求返回同卷，改参数返回 409。正式卷传 `formal=true` 及关联任务或 `review=true`。正式领卷当时即记录已见，同知识点同阶段的有效原卷优先续答。未到期、间隔不足和题组耗尽时直接拒绝。自愿练习需另发请求。 |
| `GET /quizzes/{id}` | 仅本人可查，未交只给公开题面和原期限，已交可查询首次结果。未交过期 410，外部账户 404，未登录的多账户请求 401。 |
| `POST /quizzes/{id}/submit` | 正式填空按题号提交原文或整数、整数序列。以领卷时刻核对间隔，交卷时复核介入，按交卷日归月。重复提交相同作答不重复入账。 |
| `PATCH /tasks/{id}` | 正式学习后又有接触且尚未领卷时，可以在实际重新学习后发送 `{"action":"restudy"}`，保留原首次完成时间。 |
| `POST /plans/preview` | 返回 `protected_quizzes`、待排原因和受影响任务。正式发题会使旧预览失效。发布与撤销重验，不得移除未交卷的任务。 |

多账户服务对档案业务请求采用单通道，读写等待均纳入端到端耗时。每 64 份已评分答卷在同一 SQLite 事务内归入本人历史页，未交卷和近期记录仍在主档案中。已有库首次写回时按需归档。请用完整 SQLite 备份，勿用仅复制 profile 表的方法迁移。后台导出在只读快照上生成 ZIP，回写前复核账户、日志和导出任务。其余的固定题规则和单档案入口如下。

## 第二阶段兼容模式

在项目根目录运行以下命令，然后打开 [本地演示](http://127.0.0.1:8765/)。

```powershell
py -3 design/demo_server.py
```

其他平台可用 `python3 design/demo_server.py`。需要 Python 3.10 或更新版本。服务监听 `127.0.0.1`，使用 Python 标准库和 SQLite，界面与 API 同源。演示按北京时间计算日期，首次启动创建一份带合成测验证据的学习者档案。数据默认写入用户目录的 `.skillpath-demo/skillpath.sqlite3`。需要一份新的演示档案时，可传入尚未创建的数据库文件，例如 `--db skillpath-review.sqlite3`。使用 `--port 8766` 可另开一个本机端口。

## HTTP 契约

请求发送到 `/api` 下列路径。包含请求体时使用 JSON。状态类写入成功后直接返回最新的 `GET /api/state` 结构，便于更新相关页面。失败返回 `{ "error": { "code": "…", "message": "…" } }`。`400` 表示输入无效，`404` 表示记录不可用，`409` 表示状态冲突，`410` 表示账户已注销。

| 方法与路径 | 请求或响应 |
| --- | --- |
| `GET /state` | 返回 `today`、`topics`、`tasks`、`logs`、`account`、`goal`、`availability`、`report`、`report_history`、`plan`、`quiz_topics` 和可在页面刷新后恢复的 `exports` 状态摘要。 |
| `PUT /goals` | `{stage, final, due, scope}`，`scope` 为知识点 ID 数组。设置阶段目标时须同时设置截止日与知识点。 |
| `PUT /availability` | `{weekly, exceptions}`。周一至周日键为 `"1"` 至 `"7"`，值是 `[["19:00","20:00"]]` 一类区间列表。例外以日期为键并覆盖周规则，空列表表示当日无空闲。 |
| `POST /plans/preview` | `{horizon, start?, topic_ids?}`。返回 `201` 与 `{id,start,end,tasks,replaced_task_ids,backlog,explanation}`。`tasks` 为本次候选新增项，当前时间窗之外、已开始、过去及锁定任务由服务端保留。 |
| `POST /plans/{id}/publish` | `{}`。再次核对候选基准及当前约束，新增版本并返回状态。 |
| `POST /plans/revert` | `{}`。参考前一版本恢复符合当前约束的未来任务，并新增版本。 |
| `PATCH /tasks/{id}` | `{action}` 支持 `start`、`complete`、`skip`、`lock`、`unlock`。测验任务由测验提交完成。普通活动完成与测验证据分别记录。 |
| `POST /quizzes` | `{topic_id,mode?,task_id?,review?}`。返回 `201` 与 `{id,topic_id,questions,expires_at}`，每题含 `id`、`text`、`options`。`mode` 为 `self`、`daily` 或 `stage`，题目快照有效期 30 分钟。显式指定 `task_id` 可关联当天的测验或复习任务。到期节点可使用 `mode:"daily", review:true` 发起复习。 |
| `POST /quizzes/{id}/submit` | `{answers: {"题目ID": 选项下标}, confidence?}`，下标从 0 开始。可在评分前提交 `low`、`medium` 或 `high` 信心档。返回 `{correct,total,results,state}`，同一批次重复提交由幂等校验处理。 |
| `POST /journals` | `{text,minutes?,topic_ids?}`。记录原文、自报分钟及相关知识点。 |
| `PATCH /journals/{id}` | 修改 `text`、`minutes` 或 `topic_ids`。原文改动后需重新确认困难。 |
| `PATCH /journals/{id}/tags` | `{topic_ids}`，保存用户确认的困难集合。 |
| `POST /journals/{id}/delete-preview` | `{}`，预览单条日志删除及关联影响。 |
| `POST /journals/delete-preview` | `{start,end}`，预览闭区间内日志删除及关联影响。 |
| `DELETE /journals/{id}` | 删除单条日志及关联困难。响应含最新状态及 `deleted_count`、`invalidated_exports`、`affected_topic_ids`、`sealed_months`。 |
| `DELETE /journals?start=…&end=…` | 删除闭区间日志及关联困难。界面的两种删除方式均提交 `{preview_token}`，影响变化时返回 `409 delete_preview_stale`。 |
| `PATCH /account/consent` | `{scope:"plan" 或 "journal",enabled}`，两种用途可分别设置。`{enabled}` 同时设置两项。 |
| `POST /exports` | `{}`，返回 `202` 与导出 ID、排队状态及时间。 |
| `GET /exports/{id}` | 查询排队、就绪或失败状态。就绪时返回 `download_url`。过期或取消可用性后返回 `404`。 |
| `GET /exports/{id}/download` | 下载就绪的 ZIP，包含 JSON 和 UTF-8 CSV。24 小时从申请时间计算，服务端收到下载请求时复核有效期。 |
| `POST /account/deletion` | `{}`，记录首次申请后的第七天同一时刻为截止点。重复申请返回同一截止点。 |
| `DELETE /account/deletion` | 截止点前取消注销。到期清除档案与导出文件，`GET /state` 仅用于呈现匿名注销界面，其余 API 返回 `410`。 |

`topics[].mastery_state` 独立于复习时间，取 `unassessed`、`learning`、`mastered`、`weakened`。`review.state` 取 `unscheduled`、`scheduled`、`due`，并随 `review.next_review_at` 解释下次复习时间。`score` 无成绩时返回 `null`，`evidence` 提供近期有效日期与计分题量，`evidence_timeline` 汇集学习、测验、复习与已确认困难。`core_state` 供依赖门禁使用，旧的 `state` 和 `next_review_at` 供已有客户端读取。

任务状态包括 `planned`、`in_progress`、`completed`、`skipped`、`overdue`，另有 `locked` 标志。逾期显示通过 `core_status` 提供原任务状态。排程候选调用第一阶段的 `validate_candidate`。缺少已掌握前置的知识点留在待排队列，条件门禁可通过第一阶段规则算例验证。

## 事务与版本

本机服务使用 SQLite `BEGIN IMMEDIATE` 串行化单档案的校验与写回。每份题目快照接受一次计分，相同作答重试读取首个结果。首次保存同时更新证据和关联任务。已计分批次即使超过 30 分钟仍可以回读，修改原作答返回冲突。

计划预览在服务端保存计划基版本、资料版本、排程修订和待替换任务集合。发布时重新读取现行计划和限制。如果其他操作改动了候选依据，或者时间推进让任务进入保护范围，返回 `409` 并保留现行计划。确认成功才追加版本。当前演示档案保留最近一次预览，旧版临时预览需重新生成。

## 当前月学习证据

`report.learning` 按北京时间与截至时点汇总。已记录的同主题学习任务完成后，当天关联的有效测验计入 `performance.immediate`。发起复习测验时，距最近一次站内同主题学习、发题或交卷满 24 小时才进入 `performance.delayed`，其余有效测验进入 `performance.practice`。各组提供题数、批次数、正确题数、正确率与证据编号。合成作答仅供路径演示。

`report.learning` 同时提供知识点走势、概念错题、学习者自评对照及保持率估计。保持率采用单参数指数半衰期，按同一知识点、同版本题库的历史延迟复测做有界似然拟合。样本须包含至少三个有效批次、两个不同的整天间隔和合格与不合格结果。风险顺序基于统计时点 72 小时后的复测通过概率，其中间隔从最近的学习完成或交卷起算。估计可说明原型固定题组下的风险，掌握度与排程按各自的证据规则推导。

## 账户与数据保留

日志删除预览返回匹配数量、困难标签数量、相关知识点、受影响的导出和月报及确认令牌。确认动作再次检查影响。就绪导出若包含删除的日志，服务端会使它失效。仍在排队的导出在处理时读取最新数据。已下载的 ZIP 由学习者保管。

北京时间每月 1 日 00:05 起，服务按仍保留的上月记录封存数值汇总，重启后补处理。`observed` 提供排除演示样例的日志数量和分组作答统计。日志删除重算当前月，并给受影响的封账月报添加 `journal_data_changed` 标记。封账汇总仅保留数值和版本信息。账户到期清除测验证据、日志、封账报告和导出内容。

账户返回 `consents.plan` 与 `consents.journal`。旧 `ai_consent` 表示两项均开启。本机服务持久化选择，使用本地规则排程。邀测服务接入模型时按用途核验有效同意。

## 设计范围与验收

本地服务采用单份合成档案，提交操作及后台作业使用同一份 SQLite 持久化状态。测验覆盖 K01–K10 的单知识点题组。阶段模式展示单节结果，完整阶段验收属于后续验证范围。

课程试点目标是邀请 5 人先行，验证后扩至最多 20 名参与者。学生通过浏览器登录并独立管理 24 个 Python 基础知识点范围内的学习目标、计划、练习和复习。单台主机运行一个 Web 实例，界面和 API 由同源 HTTPS 提供。服务端根据认证会话确定当前学习者，并在查询、修改和导出时核验归属。SQLite 使用持久卷并备份。后台导出和到期清理由服务进程内或同机调度执行。规则排程始终可用，模型建议需同意并受共享预算限制，模型调用失败时回退到规则方案。

扩围前用两名测试学习者核验跨账户读写和导出隔离，用代表性请求核验响应和写入，并从旧备份演练恢复。试点设计采用每日备份并滚动保留 7 天，恢复服务前应用期间的账号与日志删除记录。[设计报告](../31小组_SkillPath_Assignment2_设计报告.docx) · [部署架构 G03](../models/phase2/G03_deployment.svg)

```powershell
py -3 validation/check_demo_api.py
py -3 -X utf8 validation/check_reference_rules.py
```

第一条使用临时 SQLite 数据库和固定时钟，经真实 HTTP 验证考核与计划流程，也覆盖删除影响变化、导出重启与精确过期、封账标记、用途授权和七天到期清理。第二条运行第一阶段的 43 条规则算例，涵盖候选校验边界、费用计算与阶段达标等。
