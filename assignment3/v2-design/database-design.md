# SkillPath 2.0 数据库设计

版本 2.0 · 第 33 组 · 2026-12-25
基线：`design/README_演示服务.md`（事务与版本、账户与数据保留）、`design/pilot_recovery.py`、`design/quiz_storage.py`

---

## 1. 存储选型

| 项 | 选择 | 理由 |
| --- | --- | --- |
| 引擎 | SQLite 3（Python 标准库 `sqlite3`） | 单机单实例、零依赖、事务可靠；已测满足 20 并发 P95 ≤ 2 秒 |
| 日志模式 | 多账户 WAL；单档案默认 | 读快照不阻塞写；写用 `BEGIN IMMEDIATE` |
| 写并发 | 进程内写队列 + 档案单通道 + SQLite 写锁 | 单写者串行，避免争用 |
| 安全 | `PRAGMA foreign_keys=ON`、`secure_delete=ON` | 删除不可恢复、外键约束 |
| 备份 | SQLite 在线备份 + 独立删除账本 + 权益清单 | 恢复时重放删除、清空旧会话 |

**不引入** PostgreSQL / Redis / 对象存储：课程试点单机足够；若托管写入持续超门槛再评估（见架构决策表）。

---

## 2. 表结构

### 2.1 `profile` — 每账户一行档案 JSON

```sql
CREATE TABLE IF NOT EXISTS profile (
    id             INTEGER PRIMARY KEY,   -- 单档案固定 1；多账户 = pilot_accounts.id
    body           TEXT NOT NULL,         -- JSON 档案（见 §3）
    maintenance_at TEXT                   -- 多账户：下次维护时点（导出到期/封账/注销/会话）
);
CREATE INDEX IF NOT EXISTS profile_maintenance ON profile(maintenance_at);
```

- 单档案模式：`id = 1`，无 `maintenance_at`（启动时按需 `ALTER TABLE` 兼容旧库）。
- 多账户模式：`id` 即账户 ID，`maintenance_at` 由 `next_maintenance()` 计算，后台线程按索引扫描到期账户。
- 旧库兼容：首次启动时若缺列则 `ALTER TABLE` 补齐；`archives` 表旧库补 `account_id DEFAULT 1`。

### 2.2 `graded_papers` — 已评分答卷分页

```sql
CREATE TABLE IF NOT EXISTS graded_papers (
    account_id INTEGER NOT NULL REFERENCES pilot_accounts(id) ON DELETE CASCADE,
    page_id    TEXT NOT NULL,              -- uuid4
    body       TEXT NOT NULL,              -- JSON：{quiz_id: 已评分 quiz 对象}
    PRIMARY KEY (account_id, page_id)
);
```

- 每 64 份已评分答卷在同一事务中打成不可变分页；`profile.body.quizzes` 只保留有序引用（`page_id` 字符串）与未交/近期答卷。
- `GradedPapers` 内存 LRU 缓存 16MB（序列化字节），只缓存已提交读，维护任务不写缓存。
- 账户删除时 `ON DELETE CASCADE` 连带删除；`erase_account()` 显式删除 `graded_papers`。

### 2.3 `archives` — 导出 ZIP

```sql
-- 多账户
CREATE TABLE IF NOT EXISTS archives (
    id         TEXT NOT NULL,
    content    BLOB NOT NULL,
    account_id INTEGER NOT NULL REFERENCES pilot_accounts(id) ON DELETE CASCADE,
    PRIMARY KEY (account_id, id)
);
-- 单档案
CREATE TABLE IF NOT EXISTS archives (
    id TEXT PRIMARY KEY, content BLOB NOT NULL, account_id INTEGER NOT NULL DEFAULT 1
);
```

- 导出就绪后写入；24 小时到期由 `maintain_exports()` 删除行与 `profile.body.exports` 条目。
- 删除日志会使包含相关日志的已就绪导出失效（删行 + 删条目）。

### 2.4 认证相关（多账户）

```sql
CREATE TABLE IF NOT EXISTS pilot_accounts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    salt          BLOB NOT NULL,          -- 16 字节随机
    password_hash BLOB NOT NULL           -- PBKDF2-HMAC-SHA256, 600000 轮
);
CREATE TABLE IF NOT EXISTS pilot_sessions (
    token_hash TEXT PRIMARY KEY,          -- SHA-256(token)
    account_id INTEGER NOT NULL REFERENCES pilot_accounts(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL              -- ISO 时间，8 小时
);
CREATE INDEX IF NOT EXISTS pilot_session_owner  ON pilot_sessions(account_id);
CREATE INDEX IF NOT EXISTS pilot_session_expiry ON pilot_sessions(expires_at);

CREATE TABLE IF NOT EXISTS pilot_assignment (   -- 邀请身份稳定标识，防备份回退后 ID 复用
    account_id INTEGER PRIMARY KEY REFERENCES pilot_accounts(id) ON DELETE CASCADE,
    assignment TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS pilot_meta (         -- 单行，数据集身份
    id INTEGER PRIMARY KEY CHECK (id = 1),
    recovery_id TEXT NOT NULL                   -- 32 位 hex
);

CREATE TABLE IF NOT EXISTS rights_checkpoint (  -- 权益事件已应用到的位置
    id INTEGER PRIMARY KEY CHECK (id = 1),
    sequence INTEGER NOT NULL,
    digest   TEXT NOT NULL
);
```

### 2.5 独立文件（不在 SQLite 内）

| 文件 | 格式 | 作用 |
| --- | --- | --- |
| `deletions.jsonl` | 首行 `{version, recovery_id}`，其后每行一条删除记录 | 独立删除账本；先 fsync 落盘再提交 SQLite |
| `rights/<recovery_id>.json` | `{recovery_id, sequence, events[], digest}` | 权益清单；可由 `SKILLPATH_RIGHTS_DIR` 另存 |

删除记录字段（`_validate_record` 校验）：

```jsonc
{
  "kind": "journals" | "account",
  "account_id": 3,
  "at": "2026-12-25T19:00:00+08:00",
  "journal_ids": ["<32hex>", "sample-log-1"],
  "export_ids":  ["<32hex>"]
}
```

权益事件 `kind`：`reserve | consent | request | cancel | erasure | baseline`；`_project_rights()` 按序号回放并校验顺序、`operation_id` 唯一、撤销必须指向当前申请、`erasure` 不能清除未确认的申请。

---

## 3. `profile.body` JSON 结构

### 3.1 原有字段（保留）

```jsonc
{
  "profile_mode": "demo | learner | coach",
  "account": {
    "name": "SkillPath 学习者",
    "ai_consent": false,
    "consents": { "plan": false, "journal": false },
    "status": "active | pending_deletion | deleted",
    "deletion_due_at": null,
    "deletion_request_id": null,
    "prior_cancellation": false
  },
  "goal": { "stage": "...", "final": "...", "due": "2026-12-31", "scope": ["K09","K10"] },
  "profile_version": 1,
  "revision": 1,
  "availability": {
    "weekly": { "1": [["19:00","20:30"]], ... "7": [] },
    "exceptions": { "2026-12-25": [] }
  },
  "evidence": [ /* 见 §3.3 */ ],
  "quizzes": { "<quiz_id>": { /* 题目快照或 page_id 引用 */ } },
  "drafts": { "<draft_id>": { /* 计划候选 */ } },
  "exports": { "<export_id>": { "id","status","requested_at","ready_at","error","journal_ids","captured_at" } },
  "tasks": [ /* 见 §3.4 */ ],
  "history": [ /* 计划版本：{version, base_version, published_at, explanation, tasks, backlog} */ ],
  "logs": [ /* 日志：{id, date, text, minutes, topic_ids, confirmed_topic_ids, confirmed_at} */ ],
  "report_history": { "2026-11": { /* 封账 v2 */ } },
  "quiz_requests": { "<request_id>": { "quiz_id": "...", "arguments": [...] } },
  "admission": { "source": "operator_confirmed | demo", "topics": ["K09","K10"], "prerequisites": [...], "confirmed_at", "expires_at" },
  "formal_plan": true,
  "phase3_topics": ["K09","K10"]
}
```

### 3.2 2.0 新增字段（coach 模式）

```jsonc
{
  "skill_state": {
    "S10.1": {
      "p_learned": 0.62,              // BKT 后验
      "stability": 1.4,               // FSRS-lite：R=0.9 时的间隔天数
      "difficulty": 2.0,              // 个人-技能难度偏置
      "last_attempt_at": "2026-12-25T19:02:00+08:00",
      "evidence_days": ["2026-12-23", "2026-12-25"],
      "independent_success_at": null, // 最近一次未提示、未见、L3+ 独立成功
      "scaffold": "L2",               // 当前脚手架级别
      "last_error_tag": "range_stop_included",
      "error_counts": { "range_stop_included": 2 }
    }
  },
  "issued_fingerprints": {
    "a1b2c3...": { "template_id": "range_stop_pos", "seed": 12345, "skill_id": "S10.1", "at": "..." }
  },
  "remediations": {
    "rem-...": {
      "id": "rem-...", "error_tag": "range_stop_included", "skill_id": "S10.1",
      "status": "open | resolved | escalated", "round": 1,
      "opened_at": "...", "resolved_at": null,
      "practice_quiz_ids": ["q-..."], "retest_quiz_id": "q-...",
      "history": [ { "round": 1, "practice_quiz_id": "...", "retest_quiz_id": "...", "result": "failed" } ]
    }
  },
  "attempts": {
    "<quiz_id>": {
      "question_id": "...", "status": "pass | wrong_answer | ...",
      "duration_ms": 41, "sandbox": true, "answer_digest": "<sha256>"
    }
  }
}
```

- `skill_state` 只含已作答过的子技能；未出现视为保守先验（`p=0`、`stability=1`）。
- `issued_fingerprints` 只增不减；导出时随档案导出。
- `attempts` 只存摘要，不存原始代码（原始答案在 `quizzes[quiz_id].answers`）。

### 3.3 `evidence[]`（证据行）

```jsonc
{
  "id": "<quiz_id>", "date": "2026-12-25", "submitted_at": "2026-12-25T19:02:00+08:00",
  "topic_id": "K10", "skill_ids": ["S10.1"],
  "correct": 2, "total": 3,
  "planned_review": false, "mode": "daily",
  "measurement": "immediate | delayed | practice",
  "measurement_reason": "linked_quiz_after_same_day_study | review_after_minimum_delay | intervening_exposure | ...",
  "measurement_link": "explicit_task | unambiguous_task | due_review | null",
  "anchor_id": "...", "anchor_at": "...", "anchor_kind": "learning | quiz_issued | quiz_feedback",
  "elapsed_hours": 24.5,
  "formal": true, "form_id": "K10-I@v1", "form_version": "v1",
  "issued_at": "...", "seen_before": false, "hinted": false,
  "bank_version": "pilot-fixed-1",
  "task_id": "task-123", "confidence": "medium",
  "items": [ /* 逐题结果：见 §3.5 */ ]
}
```

- 原有 `demo`/`learner` 证据行不变；coach 证据行额外带 `skill_ids`、`attempts` 摘要引用。
- 样例记录：`mode: "sample"` 或 `id` 以 `sample-` 开头；不计入投影与月报。

### 3.4 `tasks[]`（任务）

```jsonc
{
  "id": "...", "topic_id": "K10", "skill_ids": ["S10.1"],
  "type": "study | review | quiz | stage | journal",
  "date": "2026-12-25", "start": "19:00", "end": "19:25",
  "status": "planned | in_progress | completed | skipped | overdue",
  "locked": false, "reason": "...", "conditional": false,
  "depends_on_task_ids": [], "resource_id": "RES-K10",
  "pair_id": "study-task-id", "formal_required": true,
  "completed_at": null, "completed_on_time": null,
  "study_position": { "quiz_count": 3, "evidence_count": 5 },
  "restudy_events": [ { "id": "...", "at": "...", "quiz_count": 3, "evidence_count": 5 } ],
  "why": "复习到期且距上次接触满 24 小时",      // 2.0 新增：排程解释
  "skip_reason": null                           // 2.0 新增：跳过/推迟原因
}
```

### 3.5 题目快照与逐题结果

**快照**（`quizzes[quiz_id]`，服务端完整；公开响应裁剪）：

```jsonc
{
  "id": "quiz-...", "topic_id": "K10", "skill_ids": ["S10.1"],
  "mode": "daily", "created_at": "...", "expires_at": "...",
  "task_id": "...", "review_requested": false,
  "formal": true, "scaffold": "L3", "form_id": "K10-T01@v2", "form_version": "v2",
  "seen_before": false, "hinted": false, "eligibility_reason": "...",
  "evidence_anchor": { "id": "...", "kind": "learning", "at": "...", "activity": "study" },
  "questions": [
    {
      "id": "K10-T01-s7f3a2-1", "template_id": "range_stop_pos", "seed": 12345,
      "kind": "write_function", "version": "v1", "rubric_version": "v2",
      "prompt": "...", "starter": "...",
      "visible_tests": [ { "input": "...", "expected": "..." } ],
      "hidden_tests":  [ { "input": "...", "expected": "..." } ],
      "solution": "def range_list(start, stop):\n    return list(range(start, stop))",
      "hints": ["...", "...", "..."],
      "misconceptions": { "[9,6,3,0]": "range_stop_included", ... },
      "concept": { "id": "range-stop", "label": "停止边界" },
      "answer_kind": "integer_list | integer | code",
      "answer": [9, 6, 3]              // 短答题的标准答案；代码题用隐藏测试
    }
  ],
  "answers": { /* 首次提交原文 */ },
  "result": { "correct": 2, "total": 3, "results": [ /* 逐题 */ ], "measurement": "immediate" }
}
```

**逐题结果**（`items[]`）：

```jsonc
{
  "id": "K10-T01-s7f3a2-1", "version": "v1", "rubric_version": "v2",
  "first_response": "def range_list(s,e): ...",   // 首交原文，不覆盖
  "correct": false, "error_tag": "range_stop_included",
  "needs_review": false,
  "status": "wrong_answer",                       // 代码题沙箱状态
  "tests": [ { "input": "...", "expected": "...", "actual": "...", "passed": false } ],
  "text": "...", "expected": "...",
  "concept": { "id": "...", "label": "..." },
  "signal": { "id": "range_stop_included", "label": "把停止值算入" },
  "explanation": "...",                           // 微讲解（错时）
  "next_action": { "kind": "practice_error", "practice_error": "range_stop_included", "count": 1 }
}
```

---

## 4. 状态字段与迁移

### 4.1 状态机字段

| 对象 | 字段 | 取值 |
| --- | --- | --- |
| 子技能 | `p_learned` | 0–1（BKT 后验） |
| 子技能 | `stability` | ≥0.5 天（FSRS-lite） |
| 子技能 | `scaffold` | L0 / L1 / L2 / L3 / L4 |
| 子技能 | 状态（派生） | `unassessed / learning / mastered / weakened` |
| 任务 | `status` | `planned / in_progress / completed / skipped / overdue` |
| 复习 | `review.state` | `unscheduled / scheduled / due` |
| 矫正 | `status` | `open / resolved / escalated` |
| 账户 | `status` | `active / pending_deletion / deleted` |

派生规则见 [module-design.md](module-design.md) §4。

### 4.2 版本与兼容

| 字段 | 版本 | 说明 |
| --- | --- | --- |
| `report_history[month].version` | 2 | 封账 v2；旧 v1 不改写；缺字段保留未记录 |
| `questions[].version` | v1 | 题组版本 |
| `questions[].rubric_version` | v1 / v2 | 旧卷缺省 v1；新卷冻结 v2 |
| `REPORT_VERSION` | `knowledge-tracking-2` | 报告结构版本 |
| `profile_mode` | demo / learner / coach | coach 启用新字段与新投影 |

### 4.3 迁移步骤（coach 模式）

1. **停写**，对权威活库做完整 SQLite 备份（不是只复制 `profile` 表）。
2. 只读预览：`py -3 -B validation/preview_upgrade.py <备份路径>`，逐档比较状态、分数、下次日期与受影响未来任务。
3. 首次启动 coach 模式：
   - 若档案无 `skill_state`：从 `evidence` 回放，按旧 `mastery()` 结果初始化 `skill_state`（`p=1` 或 `0`，标注 `migrated`）。
   - 若档案无 `issued_fingerprints`：从已发 `quizzes` 的 `template_id/seed` 回填；旧固定题无模板则跳过。
   - 不修改 `report_history`；旧封账保持原值。
4. 旧 `demo`/`learner`/`multi-pilot` 档案不迁移，继续按原规则运行。
5. 迁移后重新做一份新备份；独立账本与权益清单同步保留最新副本。

### 4.4 旧库列补齐（启动时自动）

| 表 | 缺列 | 处理 |
| --- | --- | --- |
| `profile` | `maintenance_at` | `ALTER TABLE profile ADD COLUMN maintenance_at TEXT` + 建索引 |
| `archives` | `account_id` | `ALTER TABLE archives ADD COLUMN account_id INTEGER NOT NULL DEFAULT 1` |

---

## 5. 索引与查询模式

| 查询 | 路径 | 索引 |
| --- | --- | --- |
| 后台维护扫描到期账户 | `SELECT id FROM profile WHERE maintenance_at <= ?` | `profile_maintenance` |
| 过期会话清理 | `SELECT 1 FROM pilot_sessions WHERE expires_at <= ?` | `pilot_session_expiry` |
| 会话归属 | `pilot_sessions JOIN pilot_accounts ON token_hash = ?` | 主键 |
| 账户的会话 | `DELETE FROM pilot_sessions WHERE account_id = ?` | `pilot_session_owner` |
| 已评分分页 | `SELECT body FROM graded_papers WHERE account_id=? AND page_id=?` | 主键 |
| 导出下载 | `SELECT content FROM archives WHERE account_id=? AND id=?` | 主键 |

档案内部（`evidence`/`tasks`/`logs`/`quizzes`）是 JSON 数组/对象，按需在内存中过滤；单档案数据量受分页与导出清理控制。

---

## 6. 事务与一致性

| 操作 | 事务边界 | 说明 |
| --- | --- | --- |
| 交卷（短答/沙箱） | 沙箱在事务外；成绩、证据、任务、模型更新、矫正开单在同一 `BEGIN IMMEDIATE` 事务 | 原子；同答返回原结果、改答 409 |
| 计划发布 | 重验版本 + 写新版本 + 写任务 | 冲突 409，不写 |
| 日志删除 | 写账本（fsync）→ 删日志/失效导出 → 提交 | 账本先于 SQLite；失败则标记需重启核对 |
| 注销到期 | 写账本 → 删档案/分页/会话/导出 → 提交 | 多账户走 `record_right` + `erase_account` |
| 导出生成 | 只读快照压缩（事务外）→ 回写前复核日志/账户 → 写 `archives` | 内容变化则重建；已删账户不物化 |
| 分页归档 | 与交卷同一事务写 `graded_papers` | 64 份一页，不可变 |

**幂等**：`request_id`（发卷）、`(quiz_id, sha256(answers))`（交卷）、`preview_token`（删除）、`deletion_request_id`（撤销注销）、`operation_id`（权益事件唯一）。

---

## 7. 数据保留与删除

| 数据 | 保留 | 删除触发 |
| --- | --- | --- |
| 档案（目标/时段/任务/日志/证据/模型状态） | 账户存续期 | 注销到期清理 |
| 已评分分页 | 账户存续期 | 注销到期；`ON DELETE CASCADE` |
| 导出 ZIP | 申请起 24 小时 | 到期；删日志失效；注销 |
| 日志 | 用户删除或注销 | 删除预览确认；注销 |
| 封账月报 | 长期（数值与版本） | 注销；删日志只加标记 |
| 删除账本/权益清单 | 独立长期保存 | 运维管理；不随账户删除 |
| 会话 | 8 小时或登出 | 到期清理；恢复时清空 |

**导出 ZIP 内容**：`skillpath.json`（全部段落）+ 每段一个 UTF-8 CSV（带 BOM；字符串以 `= + - @` 开头时前置 `'` 防公式注入）；coach 模式新增 `skill_state.csv`、`remediations.csv`、`issued_fingerprints.csv`、`attempts.csv`。

---

## 8. 备份与恢复（数据层）

1. 在线备份：`backup_database(source, destination)` 用 SQLite `backup()` 写一致快照到**不存在的**新路径。
2. 恢复：`restore_database(backup, destination, deletion_log)`：
   - 复制到临时 staged 文件 → `PRAGMA journal_mode=DELETE` → 打开外键/安全删除；
   - `replay_deletions()`：校验账本头 `recovery_id`、逐条校验记录、校验权益清单摘要与序号、`_verify_assignments()` 核对邀请身份、`_reserve_account_ids()` 推进 `sqlite_sequence` 高水位；
   - 清空 `pilot_sessions`；
   - `PRAGMA integrity_check` = `ok`、`foreign_key_check` 无行；
   - `os.link(staged, destination)` 原子发布，目标已存在则失败。
3. 缺失/不一致的账本或权益清单 → 拒绝恢复，不发布数据库。
4. 恢复后所有旧会话失效，需重新登录；已删除账户不复活。

---

## 9. 数据字典（新增字段速查）

| 字段 | 类型 | 含义 | 默认 |
| --- | --- | --- | --- |
| `skill_state[skill].p_learned` | float 0–1 | BKT 后验 | 0 |
| `skill_state[skill].stability` | float ≥0.5 | FSRS 稳定性（天） | 1.0 |
| `skill_state[skill].difficulty` | float | 个人-技能难度偏置 | 模板难度 |
| `skill_state[skill].scaffold` | enum | 当前脚手架 | L1（新技能） |
| `skill_state[skill].independent_success_at` | ISO 时间 | 最近独立成功 | null |
| `skill_state[skill].last_error_tag` | string | 最近错因 | null |
| `issued_fingerprints[fingerprint]` | object | 已见题指纹 | — |
| `remediations[id].status` | enum | open/resolved/escalated | open |
| `remediations[id].round` | int | 当前轮次（≤2） | 1 |
| `attempts[quiz_id].status` | enum | 沙箱结果分类 | — |
| `tasks[].why` | string | 排程解释 | null |
| `tasks[].skip_reason` | string | 跳过/推迟原因 | null |
| `evidence[].skill_ids` | string[] | 涉及子技能 | 旧档案无 |
| `questions[].kind` | enum | 题型 | predict_output |
| `questions[].template_id` | string | 模板 ID | 旧卷无 |
| `questions[].seed` | int | 随机种子 | 旧卷无 |
