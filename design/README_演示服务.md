# SkillPath 第二阶段本地演示服务

在项目根目录运行以下命令，然后打开 [本地演示](http://127.0.0.1:8765/)。

```powershell
py -3 design/demo_server.py
```

其他平台可用 `python3 design/demo_server.py`。需要 Python 3.10 或更新版本。服务使用 Python 标准库和 SQLite，界面与 API 同源。演示按北京时间计算日期，首次启动创建带样例证据的学习者。数据默认写入用户目录的 `.skillpath-demo/skillpath.sqlite3`。需要新会话时，可传入尚未创建的数据库文件，例如 `--db skillpath-review.sqlite3`。使用 `--port 8766` 可另开一个本机端口。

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
| `POST /quizzes` | `{topic_id,mode?}`。返回 `201` 与 `{id,topic_id,questions,expires_at}`，每题含 `id`、`text`、`options`。`mode` 为 `self`、`daily` 或 `stage`，题目快照有效期 30 分钟。 |
| `POST /quizzes/{id}/submit` | `{answers: {"题目ID": 选项下标}}`，下标从 0 开始。返回 `{correct,total,results,state}`，同一批次的相同答案重复提交使用已有结果。 |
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

五种 `topics[].state` 为 `unassessed`、`learning`、`mastered`、`weakened`、`due`。`core_state` 用于依赖门禁。`score` 在无有效证据时为 `null`，`evidence` 展示最近三个有效日期，`next_review_at` 为建议复习日。任务状态包括 `planned`、`in_progress`、`completed`、`skipped`、`overdue`，另有 `locked` 标志。逾期显示使用 `overdue`，并通过 `core_status` 提供原任务状态。排程候选调用了第一阶段的 `validate_candidate` 业务校验。演示排程将缺少已掌握前置的知识点保留在待排队列，第一阶段的条件门禁校验仍可通过独立算例演示。

## 学习证据试点接口

试点覆盖 `K09.for-items` 循环变量取元素、`K10.range-stop` range 停止边界、`K10.range-index` 用 range 驱动列表索引。三项各有诊断、确认、对照、延时复测、应用迁移五个题族，每个题族提供两个经规则核对的固定选择题变体。`learning_catalog.py` 保存题目、答案、区分依据和版本，发题时冻结题目快照。

| 方法与路径 | 请求或响应 |
| --- | --- |
| `GET /learning/report?month=YYYY-MM` | 月份默认当前月。返回 `period_start`、`as_of`、精确的 `evidence_cutoff_at`、题库及观察规则版本、当月 `coverage` 和按子技能分组的累计观察。每个子技能包含 `prior_count`、`new_count`、证据 ID、分维度判定、当前下一题和前后配对结果。 |
| `POST /learning/probes` | `{skill_id}`。返回探测 `id`、题族、变体、题库版本、推荐理由、题干、选项和有效期。续做现有题目时沿用同一 `id`，显示此前已请求的提示。未到延时复测时间返回 `409 probe_not_due`。 |
| `POST /learning/probes/{id}/help` | `{}`。返回提示并持久记录提示使用。 |
| `POST /learning/probes/{id}/submit` | `{option_id}`。返回单次 `observation` 和更新后的当前月 `report`。记录首见、提示、用时、实际选项、正确选项和解释。相同答案重试沿用原观察。首次超过 30 分钟返回 `409 probe_expired`。 |

有效作答的 `signal` 为 `independent`、`assisted` 或 `repeated`。首见按子技能和稳定变体 ID 跟踪，换题库发布号不会让同一题变回首见。用时只作描述。独立表现以各初始题族最新的独立作答判定，至少两个题族表现一致且通过方有初步支持。相反表现保留为不一致。可观察的相同错误选项只形成试点信号，跨至少两个初始题族才标为得到更多支持。

延时探测以试点题目发放、显式提示、提交与同知识点普通测验的发放和提交时间计算，至少间隔 24 小时。中途有相关可观察接触或使用提示时，本次作答仍会保存，延时维度显示其限制。报告复看和站外学习缺少可核对事件。普通测验只用于计算可观察接触，试点记录也不会写入普通测验证据、改变掌握度或自动修改计划。

月度覆盖按月内已提交观察统计。各维度和观察列表累计至所选月截止，依据 ID 可对应到单次结果。前后配对要求同题族、同题库版本和判定口径、不同首见变体、均独立作答且间隔至少 24 小时，后一次属于所选月。配对仅比较两次所测表现。无合格配对时显示原因。下载归档增加 `learning_observations` 和 `learning_probe_exposures` 的 JSON 与 CSV 数据，待答题只导出曝光元数据。

## 设计范围与验收

本地服务便于演示 UI、证据驱动的状态、规则排程与数据权利。它采用单机示例档案、服务内后台线程和即时重算的当前月报告。测验提供 K01–K10 的单知识点题组，以阶段模式打开时仍按单节展示，不能据此标记整个阶段通过。模型调用、生产认证及多租户隔离、完整题库、全阶段验收、历史月报封账、异步生产部署和容量验证是目标设计及第三阶段验证范围。

```powershell
py -3 validation/check_demo_api.py
py -3 -X utf8 validation/check_reference_rules.py
```

第一条使用临时 SQLite 数据库和固定时钟，经真实 HTTP 验证界面入口、五状态、首测和同日证据、测验过期与相同批次重试、日志删除、后台导出、冷静期与到期清除、候选失效、锁定任务和追加撤销版本。第二条运行第一阶段的 43 条规则算例，涵盖候选校验边界、费用计算与阶段达标等。
