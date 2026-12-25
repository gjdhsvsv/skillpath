# SkillPath 2.0 接口设计 / API 设计

版本 2.0 · 第 33 组 · 2026-12-25
基线：`design/README_演示服务.md`（HTTP 契约）、`design/README_API与规则说明.md`

---

## 1. 约定

- 所有路径以 `/api` 为前缀，同源 JSON。
- 请求体：`Content-Type: application/json`，≤ 128KB；非对象/非法 JSON → 400。
- 成功：直接返回最新状态（或 `{..., "state": ...}`），`GET /state` 结构见 §3。
- 失败：`{ "error": { "code": "...", "message": "..." } }`。
- 状态码：`400` 输入无效、`401` 未登录、`403` 来源不允许、`404` 不可用/外部账户、`409` 状态冲突、`410` 已过期或已注销、`413` 过大、`415` 非 JSON、`503 storage_busy` / `recovery_required`。
- 时间一律北京时间（`+08:00`）；日期 `YYYY-MM-DD`，时间 `HH:MM`。
- 认证：多账户模式用 `skillpath_session` Cookie（`HttpOnly; SameSite=Strict; Path=/api`，HTTPS 加 `Secure`，8 小时）；单档案模式免登录。

---

## 2. 端点总览

### 2.1 原有端点（保持兼容）

| 方法与路径 | 说明 |
| --- | --- |
| `POST /api/session` | 登录（`{username,password}`），返回会话与 Cookie |
| `GET /api/session` | 查询当前会话 |
| `DELETE /api/session` | 退出登录 |
| `GET /api/state?view=home\|screen` | 精简状态；无 `view` 为完整状态 |
| `GET /api/topics/{id}/history?limit&offset&snapshot` | 证据时间线分页，快照校验 |
| `PUT /api/goals` | `{stage, final, due, scope}` |
| `PUT /api/availability` | `{weekly, exceptions}` |
| `POST /api/plans/preview` | `{horizon, start?, topic_ids?}` → 201 |
| `POST /api/plans/{id}/publish` | `{}` |
| `POST /api/plans/revert` | `{}` |
| `PATCH /api/tasks/{id}` | `{action}`：`start/complete/skip/lock/unlock/restudy` |
| `POST /api/quizzes` | 发卷（见 §4） |
| `GET /api/quizzes/{id}` | 查卷（未交只给公开题面；过期 410） |
| `POST /api/quizzes/{id}/submit` | 交卷（见 §4.3） |
| `POST /api/journals` | `{text, minutes?, topic_ids?}` |
| `PATCH /api/journals/{id}` | 修改日志 |
| `PATCH /api/journals/{id}/tags` | 确认困难集合 |
| `POST /api/journals/{id}/delete-preview` | 单条删除预览 |
| `POST /api/journals/delete-preview` | 区间删除预览 |
| `DELETE /api/journals/{id}` / `DELETE /api/journals?start&end` | 删除（需 `preview_token`） |
| `PATCH /api/account/consent` | `{scope?: plan\|journal, enabled}` |
| `POST /api/exports` | 申请导出 → 202 |
| `GET /api/exports/{id}` | 查询导出状态 |
| `GET /api/exports/{id}/download` | 下载 ZIP |
| `POST /api/account/deletion` | 申请注销（7 天冷静期） |
| `DELETE /api/account/deletion` | 撤销注销（`{request_id}`） |

### 2.2 新增端点（coach 模式）

| 方法与路径 | 说明 | 权限 |
| --- | --- | --- |
| `POST /api/quizzes/{id}/run` | 用可见测试运行代码，不记分、不落库；限流 5 秒 1 次 | 本人 |
| `POST /api/remediations/{id}/start` | 开始/继续错因矫正：返回微讲解 + 变式卷 | 本人 |
| `GET /api/remediations/{id}` | 查询矫正状态与进度 | 本人 |
| `GET /api/skills/{id}` | 子技能状态、`P`、`stability`、下次复习、证据时间线、错因史 | 本人 |
| `POST /api/remediations/{id}/retest` | 提交复测检查（或复用 `POST /quizzes/{id}/submit` 并带 `remediation_id`） | 本人 |

> 新增端点只在 `profile_mode: "coach"` 档案可用；其他模式返回 404。

---

## 3. 状态结构（`GET /api/state`）

`GET /api/state?view=home|screen|full` 三种粒度（沿用原有语义）：

```jsonc
{
  "view": "home",
  "revision": 12,
  "server_now": "2026-12-25T19:00:00+08:00",
  "profile_mode": "coach",
  "admission": { "active": true, "topics": ["K09","K10"], "expires_at": "..." },
  "today": "2026-12-25",
  "topics": [
    {
      "id": "K10", "name": "range边界", "prerequisites": ["K09","K03"],
      "mastery_state": "learning",          // unassessed|learning|mastered|weakened
      "score": null,
      "review": { "state": "scheduled", "next_review_at": "2026-12-27" },
      "skills": [                            // coach 模式新增
        { "id": "S10.1", "name": "正步长停止边界", "p": 0.62, "stability": 1.4,
          "state": "learning", "scaffold": "L2", "next_review_at": "2026-12-26",
          "predicted_recall": 0.91 }
      ],
      "evidence": [ /* home 视图省略；screen/full 保留轨迹 */ ]
    }
  ],
  "tasks": [ { "id": "...", "type": "study", "status": "planned", "why": "复习到期且距上次接触满 24 小时" } ],
  "quiz_eligibility": {
    "K10": { "action": "immediate", "reason": "已完成关联学习，可领正式即时卷", "earliest_at": null, "remaining": 3 }
  },
  "plan": { "version": 3, "explanation": "...", "backlog": [], "history": [] },
  "account": { "name": "...", "status": "active", "consents": {"plan": false, "journal": false} },
  "report": { /* screen/full 才有：三类分母、子技能明细、矫正进度、预测回忆概率 */ }
}
```

- `home`：省略 `report`、`logs`、答卷与长时间线（首页与图谱用）。
- `screen`：保留报告计数与子技能，省略长时间线（日志/报告/账户页用）。
- `full`：全部。
- `quiz_eligibility` 的 `action`：`study | immediate | wait | review | resume | exhausted | blocked`。

---

## 4. 发卷、运行与交卷

### 4.1 发卷 `POST /api/quizzes`

**请求**（原有字段全部兼容；`formal`/`review`/`task_id`/`request_id` 保留）：

```jsonc
{
  "topic_id": "K10",            // 原有：知识点
  "skill_ids": ["S10.1"],       // 新增：子技能（可省略，默认该知识点最弱子技能）
  "mode": "daily",              // self | daily | stage
  "formal": true,               // 正式卷
  "review": false,              // 到期复习卷
  "task_id": "task-123",        // 关联计划任务
  "scaffold": "L3",             // 新增：L0..L4，缺省按模型自动选择
  "count": 3,                   // 新增：题数（默认 3）
  "practice_error": "range_stop_included",  // 原有：针对练习
  "request_id": "req-abc"       // 幂等键
}
```

**响应 201**：

```jsonc
{
  "id": "quiz-...",
  "topic_id": "K10",
  "skill_ids": ["S10.1"],
  "formal": true,
  "scaffold": "L3",
  "expires_at": "2026-12-25T19:30:00+08:00",
  "questions": [
    {
      "id": "K10-T01-s7f3a2-1",
      "template_id": "range_stop_pos",
      "kind": "write_function",       // predict_output | fill_blank | debug_code | write_function | transfer
      "prompt": "编写函数 range_list(start, stop)，返回 list(range(start, stop))。",
      "starter": "def range_list(start, stop):\n    # 在这里写你的代码\n    pass\n",
      "visible_tests": [
        { "input": "range_list(2, 6)", "expected": "[2, 3, 4, 5]" }
      ],
      "hints": ["想想 range 是否包含 stop", "结果应止于 stop 的前一个值", "return list(range(start, stop))"]
      // 不返回 hidden_tests / solution / misconceptions
    }
  ]
}
```

- `request_id` 重复：同参数返回同卷；改参数 409 `request_id_conflict`。
- 资格不满足：409，`code` 如 `formal_immediate_required`、`formal_study_required`、`review_interval_too_short`、`formal_items_seen`。
- 未见指纹耗尽（理论上不会，因为可无限生成）：仍返回 409 `formal_items_seen` 并提示可做练习。

### 4.2 运行代码 `POST /api/quizzes/{id}/run`（新增）

**请求**：`{ "question_id": "K10-T01-...-1", "code": "def range_list(start, stop):\n    return list(range(start, stop))" }`

**响应 200**：

```jsonc
{
  "question_id": "K10-T01-...-1",
  "status": "pass",                 // pass | wrong_answer | syntax_error | runtime_error | timeout | blocked
  "tests": [
    { "input": "range_list(2, 6)", "expected": "[2, 3, 4, 5]", "actual": "[2, 3, 4, 5]", "passed": true }
  ],
  "stdout": "",
  "stderr": "",
  "duration_ms": 41
}
```

- 只跑可见测试；不写证据、不落库；每 5 秒限 1 次（超限 429）。
- 沙箱不可用：503 `sandbox_unavailable`（不影响交卷的降级路径）。

### 4.3 交卷 `POST /api/quizzes/{id}/submit`

**请求**：

```jsonc
{
  "answers": {
    "K10-T01-...-1": "def range_list(start, stop):\n    return list(range(start, stop))",
    "K10-T01-...-2": "[8, 6, 4]"
  },
  "confidence": "medium",           // 可选：low | medium | high
  "remediation_id": "rem-..."       // 可选：矫正复测时带上
}
```

**响应 200**（`{...result, state}`）：

```jsonc
{
  "correct": 2,
  "total": 3,
  "measurement": "immediate",       // immediate | delayed | practice
  "measurement_reason": "linked_quiz_after_same_day_study",
  "results": [
    {
      "id": "K10-T01-...-1",
      "correct": true,
      "error_tag": null,
      "status": "pass",
      "tests": [ { "input": "...", "passed": true } ],
      "explanation": null,           // 错时给微讲解
      "next_action": null            // 错时给 { "kind": "practice_error", "practice_error": "range_stop_included", "count": 1 }
    },
    {
      "id": "K10-T01-...-2",
      "correct": false,
      "error_tag": "range_stop_included",
      "status": "wrong_answer",
      "tests": [ { "input": "range_list(9, 0, -3)", "passed": false, "expected": "[9,6,3]", "actual": "[9,6,3,0]" } ],
      "explanation": "stop 值不包含在结果中。range(9,0,-3) 从 9 开始，每次减 3，到 3 之后下一步是 0，等于 stop，因此停止。",
      "next_action": { "kind": "practice_error", "practice_error": "range_stop_included", "count": 1 }
    }
  ],
  "state": { /* 最新状态，同 GET /state */ }
}
```

- 同答重试：返回首次结果（不重复入账）；改答 409 `conflict`。
- 未交过期：410 `quiz_expired`；已交过期可回读。
- 沙箱降级：`write_function` 题自动改判 `predict_output` 短答（答案格式见 v2 规则）。
- 幂等键：`(quiz_id, sha256(answers))`；并发 5 次只记一次。

### 4.4 矫正接口（新增）

| 方法 | 路径 | 请求 | 响应 |
| --- | --- | --- | --- |
| `GET` | `/api/remediations/{id}` | — | `{id, error_tag, skill_id, round, status: open\|resolved\|escalated, explanation, practice_quiz_id, retest_quiz_id, history}` |
| `POST` | `/api/remediations/{id}/start` | `{}` | 201 `{id, explanation, practice_quiz: {...同发卷响应...}}` |
| `POST` | `/api/remediations/{id}/retest` | `{answers}` | 同交卷响应 + `remediation_resolved: true/false` |

### 4.5 子技能查询 `GET /api/skills/{id}`

```jsonc
{
  "id": "S10.1", "topic_id": "K10", "name": "正步长停止边界",
  "p": 0.62, "stability": 1.4, "difficulty": 2.0,
  "state": "learning", "scaffold": "L2",
  "next_review_at": "2026-12-26", "predicted_recall": 0.91,
  "evidence_days": ["2026-12-23", "2026-12-25"],
  "independent_success_at": null,
  "error_history": [ { "error_tag": "range_stop_included", "at": "...", "recurred": false } ],
  "timeline": [ /* 与 /topics/{id}/history 同结构，按子技能过滤 */ ]
}
```

---

## 5. 计划、任务与资格

### 5.1 计划预览 `POST /api/plans/preview`

请求/响应沿用原有字段，新增可选 `skill_ids`：

```jsonc
{
  "horizon": "week", "start": "2026-12-25",
  "topic_ids": ["K09","K10"], "skill_ids": ["S10.1"]
}
```

响应 201：`{id, start, end, tasks, replaced_task_ids, backlog, explanation, protected_quizzes}`。

- `tasks[].why`（新增）：排程原因（到期/错因/先修/目标/脚手架晋级）。
- 受保护任务：已完成、进行中、已锁定、已开始、已发卷、过去任务。

### 5.2 发布 / 撤销

- `POST /api/plans/{id}/publish` `{}`：重验 `base_plan_version`、`profile_version`、`revision`、受保护任务；冲突 409。
- `POST /api/plans/revert` `{}`：还原上一版本，保留受保护任务；冲突 409。

### 5.3 任务 `PATCH /api/tasks/{id}`

`{action}`：`start | complete | skip | lock | unlock | restudy`。
新增可选 `reason`（教练化：跳过/推迟原因，记录到日志/时间线）。
coach 模式下 `restudy` 还要求当前资格为 `study`。

---

## 6. 账户、日志、导出、注销

沿用原有契约（见 `design/README_演示服务.md`），要点：

| 接口 | 要点 |
| --- | --- |
| `PATCH /api/account/consent` | `{scope?: "plan"\|"journal", enabled}`；默认关闭；无法确认按关闭 |
| `POST /api/exports` | 202；后台线程生成 ZIP（`skillpath.json` + 每类 CSV）；24 小时有效 |
| `GET /api/exports/{id}` | `pending/ready/failed`；就绪给 `download_url` |
| `GET /api/exports/{id}/download` | 下载；过期/失效 404 |
| `POST /api/journals/delete-preview` | 返回 `matched_count`、`journal_ids`、`difficulty_tag_count`、`affected_topic_ids`、`affected_exports`、`sealed_months`、`preview_token` |
| `DELETE /api/journals...` | 必须带 `preview_token`；缺失 400、变化/过期/重启 409 `delete_preview_stale` |
| `POST /api/account/deletion` | 7 天冷静期；重复申请不重设 |
| `DELETE /api/account/deletion` | 需 `request_id`；撤销后再次申请，旧撤销/缺编号 409 `deletion_request_changed` |
| 到期注销 | `GET /state` 仅呈现匿名注销界面，其余 410 |

**coach 档案导出**：在原有 `skillpath.json` 基础上新增 `skill_state`、`issued_fingerprints`、`remediations`、`attempts` 段；CSV 对应增加同名文件。

---

## 7. 错误码表（新增部分）

| HTTP | code | 场景 |
| --- | --- | --- |
| 409 | `request_id_conflict` | `request_id` 用于不同参数 |
| 409 | `formal_immediate_required` | 未完成正式即时卷就请求复习/延迟卷 |
| 409 | `formal_study_required` | 未完成当天关联学习就领即时卷 |
| 409 | `review_interval_too_short` | 距最近同主题接触不足 24 小时或未到复习日 |
| 409 | `formal_items_seen` | 无未见题可发 |
| 409 | `study_required` | 关联学习未完成 |
| 409 | `rubric_unavailable` | 快照评分规则版本不可用 |
| 410 | `quiz_expired` | 未交卷已过期 |
| 429 | `rate_limited` | `/run` 超过 5 秒 1 次 |
| 503 | `sandbox_unavailable` | 沙箱不可用（`/run`）；交卷自动降级 |
| 503 | `storage_busy` | SQLite busy/locked |
| 503 | `recovery_required` | 账户操作需重启核对 |

---

## 8. 兼容性与版本

- 原有字段全部保留；新增字段均为可选或附加。
- `profile_mode`：`demo` / `learner` / `coach`；`coach` 启用新端点与新投影。
- 旧快照缺 `rubric_version` 按 v1；新卷冻结 v2。
- 旧 `mastery()` 结果保留为兼容投影；coach 档案以 `skill_state` 为准。
- API 版本：路径不加版本号，通过 `profile_mode` 与字段存在性区分；破坏性变更只在新模式内发生。

---

## 9. 接口示例：一次完整的 coach 正式卷流程

```text
1. GET  /api/state?view=home
   → quiz_eligibility.K10 = {action:"immediate", reason:"已完成关联学习，可领正式即时卷"}

2. POST /api/quizzes {"topic_id":"K10","skill_ids":["S10.1"],"formal":true,"scaffold":"L3","request_id":"r-001"}
   → 201 {id:"q-1", questions:[{kind:"write_function", prompt, starter, visible_tests, hints}]}

3. POST /api/quizzes/q-1/run {"question_id":"...","code":"def range_list(s,e): return list(range(s,e))"}
   → 200 {status:"pass", tests:[{passed:true}], duration_ms:38}

4. POST /api/quizzes/q-1/submit {"answers":{"...":"def range_list(s,e): return list(range(s,e))"}}
   → 200 {correct:3, total:3, measurement:"immediate", results:[...], state:{...}}

5. 若错 1 题：
   → results[i].error_tag = "range_stop_included"
   → results[i].next_action = {kind:"practice_error", practice_error:"range_stop_included", count:1}
   → 页面显示「练习停止边界」按钮

6. POST /api/remediations/rem-1/start {}
   → 201 {explanation:"...", practice_quiz:{...2–3 道 L1/L2 变式...}}

7. POST /api/remediations/rem-1/retest {"answers":{...}}
   → 200 {..., remediation_resolved:true}
   → skill_state.S10.1.p 上升；正式分母不变
```
