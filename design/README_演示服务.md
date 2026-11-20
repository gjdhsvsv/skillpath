# SkillPath 第二阶段本地演示服务

在项目根目录运行以下命令，然后打开 [本地演示](http://127.0.0.1:8765/)。

```powershell
py -3 design/demo_server.py
```

其他平台可用 `python3 design/demo_server.py`。需要 Python 3.10 或更新版本。服务监听 `127.0.0.1`，使用 Python 标准库和 SQLite，界面与 API 同源。演示按北京时间计算日期，首次启动创建一份带合成测验证据的学习者档案。数据默认写入用户目录的 `.skillpath-demo/skillpath.sqlite3`。需要一份新的演示档案时，可传入尚未创建的数据库文件，例如 `--db skillpath-review.sqlite3`。使用 `--port 8766` 可另开一个本机端口。

## HTTP 契约

请求发送到 `/api` 下列路径。包含请求体时使用 JSON。状态类写入成功后直接返回最新的 `GET /api/state` 结构，便于更新相关页面。失败返回 `{ "error": { "code": "…", "message": "…" } }`。`400` 表示输入无效，`404` 表示记录不可用，`409` 表示状态冲突，`410` 表示账户已注销。

| 方法与路径 | 请求或响应 |
| --- | --- |
| `GET /state` | 返回 `today`、`topics`、`tasks`、`logs`、`account`、`goal`、`availability`、`report`、`plan`、`quiz_topics` 和可在页面刷新后恢复的 `exports` 状态摘要。 |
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
| `DELETE /journals/{id}` | 删除单条日志及其关联确认。返回状态和 `deleted_count`、`invalidated_exports`。 |
| `DELETE /journals?start=…&end=…` | 删除闭区间内的日志及关联确认。当前月报告随日志更新，并使服务端之前的导出链接失效。返回与单条删除相同的数量信息。 |
| `PATCH /account/consent` | `{enabled: true 或 false}`，保存模型同意偏好。 |
| `POST /exports` | `{}`，返回 `202` 与排队状态及 `id`。 |
| `GET /exports/{id}` | 查询 `pending` 或 `ready`。就绪时返回 `download_url`。 |
| `GET /exports/{id}/download` | 下载 ZIP，包括个人资料、目标、空闲时间、日志、测验与证据、版本、任务和当前月报告，提供 JSON 及 UTF-8 CSV。链接有效期为 24 小时。 |
| `POST /account/deletion` | `{}`，记录七天冷静期。重复申请保持原执行时间。 |
| `DELETE /account/deletion` | 冷静期内撤回申请。到期后服务清理本地档案与导出文件，`GET /state` 保留匿名注销状态供演示。 |

`topics[].mastery_state` 独立于复习时间，取 `unassessed`、`learning`、`mastered`、`weakened`。`review.state` 取 `unscheduled`、`scheduled`、`due`，并随 `review.next_review_at` 解释下次复习时间。`score` 无成绩时返回 `null`，`evidence` 提供近期有效日期与计分题量，`evidence_timeline` 汇集学习、测验、复习与已确认困难。`core_state` 供依赖门禁使用，旧的 `state` 和 `next_review_at` 供已有客户端读取。

任务状态包括 `planned`、`in_progress`、`completed`、`skipped`、`overdue`，另有 `locked` 标志。逾期显示通过 `core_status` 提供原任务状态。排程候选调用第一阶段的 `validate_candidate`。缺少已掌握前置的知识点留在待排队列，条件门禁可通过第一阶段规则算例验证。

## 当前月学习证据

`report.learning` 按北京时间与截至时点汇总。已记录的同主题学习任务完成后，当天关联的有效测验计入 `performance.immediate`。发起复习测验时，距最近一次站内同主题学习、发题或交卷满 24 小时才进入 `performance.delayed`，其余有效测验进入 `performance.practice`。各组提供题数、批次数、正确题数、正确率与证据编号。合成作答仅供路径演示。

`report.learning` 同时提供知识点走势、概念错题、学习者自评对照及保持率估计。保持率采用单参数指数半衰期，按同一知识点、同版本题库的历史延迟复测做有界似然拟合。样本须包含至少三个有效批次、两个不同的整天间隔和合格与不合格结果。风险顺序基于统计时点 72 小时后的复测通过概率，其中间隔从最近的学习完成或交卷起算。估计可说明原型固定题组下的风险，掌握度与排程按各自的证据规则推导。

## 设计范围与验收

本地服务采用单份合成档案、服务内后台线程和即时重算的当前月报告。`/account/consent` 在演示环境中只保存同意偏好，排程使用规则实现。测验覆盖 K01–K10 的单知识点题组。阶段模式展示单节结果，完整阶段验收属于后续验证范围。

课程试点目标是邀请 5 人先行，验证后扩至最多 20 名参与者。学生通过浏览器登录并独立管理 24 个 Python 基础知识点范围内的学习目标、计划、练习和复习。单台主机运行一个 Web 实例，界面和 API 由同源 HTTPS 提供。服务端根据认证会话确定当前学习者，并在查询、修改和导出时核验归属。SQLite 使用持久卷并备份。后台导出和到期清理由服务进程内或同机调度执行。规则排程始终可用，模型建议需同意并受共享预算限制，模型调用失败时回退到规则方案。

扩围前用两名测试学习者核验跨账户读写和导出隔离，用代表性请求核验响应和写入，并演练从备份恢复。根据试点观察的写入竞争、任务恢复和部署需求，再评估数据库与任务调度选型。[设计报告 §2.1](../31小组_SkillPath_Assignment2_设计报告.docx) · [部署架构 G03](../models/phase2/G03_deployment.svg)

```powershell
py -3 validation/check_demo_api.py
py -3 -X utf8 validation/check_reference_rules.py
```

第一条使用临时 SQLite 数据库和固定时钟，经真实 HTTP 验证界面入口、掌握与复习状态、题量与日期、延迟复测的分类、报告聚合及测验重试，并覆盖账户数据操作与计划版本。第二条运行第一阶段的 43 条规则算例，涵盖候选校验边界、费用计算与阶段达标等。
