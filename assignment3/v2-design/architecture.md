# SkillPath 2.0 系统架构设计

版本 2.0 · 第 33 组 · 2026-12-25
基线：`assignment3/README.md` §2 Refined Design、`models/phase2/G02_logical.svg`、`G03_deployment.svg`

---

## 1. 架构原则

1. **单机、单实例、单写者**：Python 标准库 HTTP 服务 + SQLite WAL；写请求经进程内队列串行；读用只读快照。沿用原有决策，不引入 PostgreSQL。
2. **事务外壳 + 纯函数规则**：所有状态变更在 `DemoApp._run()` 的 SQLite 事务内执行；规则函数（生成器、模型、判分）是纯函数，便于测试与回放。
3. **慢操作在事务外**：沙箱执行、导出压缩、报告投影都不持有写锁；结果绑定快照后再在事务内核对。
4. **证据纪律**：正式/练习分离、快照冻结、首交幂等、封账不改写——2.0 全部保留。
5. **可降级**：沙箱不可用降级为短答；模型未校准用保守先验并标注；新功能不破坏旧模式。
6. **确定性**：所有随机性由 seed 驱动并可复现；在线模型调用为零。

---

## 2. 分层架构

```
┌──────────────────────────────── UI（浏览器，原生 HTML/CSS/JS）───────────────────────────────┐
│ 首页·今日   学习路径   学习计划   学习日志   测验中心   月度报告   目标与时间   账户与数据      │
│            (graph.js)             (quiz-editor.js 新增)  (learning-report.js)   (account.js)  │
└──────────────────────────────────────────┬──────────────────────────────────────────────────┘
                                           │ 同源 HTTP  /api/*   JSON
┌──────────────────────────────────────────▼──────────────────────────────────────────────────┐
│ 接入层  demo_server.py                                                                        │
│   DemoHandler.dispatch   Host/Origin 校验 · 请求体 ≤128KB · JSON 类型 · 错误映射               │
│   DemoApp.route          match 路由分发 · session 认证 · 只读/写快照                           │
│   DemoApp._run           事务外壳：BEGIN IMMEDIATE → 维护(导出/封账/注销) → 操作 → 提交        │
│   write_turn / _profile_slot   进程内写队列 · 档案单通道                                      │
│   tick() 后台线程(0.4s)   导出任务 · 封账 · 到期注销 · 过期会话清理                            │
└──────────────────────────────────────────┬──────────────────────────────────────────────────┘
                                           │
┌──────────────────────────────────────────▼──────────────────────────────────────────────────┐
│ 业务层  demo_workflows.py                                                                     │
│   发卷 create_quiz / issue_form / issue_foundation · 交卷 submit_quiz · 任务 update_task      │
│   计划 make_preview / publish / revert_plan · 资格 eligibility_for / quiz_eligibility          │
│   投影 state_view(home|screen|full) · history_page                                            │
│                                                                                               │
│   ├─ item_generators.py   模板 → 题目快照（隐藏测试/参考解只存服务端）   [新增]               │
│   ├─ sandbox.py           受限执行 + 测试判分（事务外）                  [新增]               │
│   ├─ mastery_model.py     BKT 后验 + FSRS-lite 稳定性                   [新增]               │
│   ├─ remediation.py       错因 → 讲解 → 变式 → 复测 状态机              [新增]               │
│   └─ knowledge_tracking.py  证据投影 / 月报 / 错因统计（保留）                                │
└──────────────────────────────────────────┬──────────────────────────────────────────────────┘
                                           │
┌──────────────────────────────────────────▼──────────────────────────────────────────────────┐
│ 数据层                                                                                        │
│   profile 表        每账户一行 JSON（目标/时段/任务/日志/证据/计划版本/导出/模型状态）        │
│   graded_papers 表  每 64 份已评分答卷一个不可变分页（quiz_storage.GradedPapers）            │
│   archives 表       导出 ZIP（按账户隔离）                                                    │
│   pilot_accounts / pilot_sessions / pilot_assignment / pilot_meta / rights_checkpoint        │
│   SQLite WAL · BEGIN IMMEDIATE · secure_delete · foreign_keys                                 │
│   deletions.jsonl（独立删除账本） + rights/<recovery_id>.json（权益清单）                     │
└───────────────────────────────────────────────────────────────────────────────────────────────┘
```

### 2.1 模块职责

| 模块 | 职责 | 2.0 变化 |
| --- | --- | --- |
| `demo_server.py` | HTTP、路由、会话、事务外壳、后台维护、静态资源 | 新增 `/run`、`/remediations` 路由；沙箱调度在写事务外 |
| `demo_workflows.py` | 发卷、交卷、任务、计划、资格、投影 | `create_quiz` 走生成器；`submit_quiz` 走沙箱/短答 + 模型更新 + 矫正触发 |
| `demo_data.py` | 课程、题库、样例档案 | 新增 `coach` seed 与 `profile_mode` |
| `demo_lifecycle.py` | 导出、封账、日志删除、注销 | 不变（新增 coach 档案的封账口径沿用） |
| `knowledge_tracking.py` | 证据分类、投影、月报、错因统计 | 保留；新增 `skill_projection()` 读模型状态 |
| `pilot_questions.py` | v1/v2 短答判分 | 保留；新增代码题判分入口 |
| `pilot_auth.py` | 邀请账户、Cookie 会话 | 不变 |
| `pilot_recovery.py` | 备份、恢复、删除账本、权益清单 | 不变 |
| `quiz_storage.py` | 已评分答卷分页 | 不变 |
| `reference_rules.py` | 旧规则参考 | 保留为兼容/回放基线 |
| `item_generators.py` | 题目模板与生成器 | 新增 |
| `sandbox.py` | 受限执行与判分 | 新增 |
| `mastery_model.py` | BKT + FSRS-lite | 新增 |
| `remediation.py` | 矫正状态机 | 新增 |

---

## 3. 核心流程

### 3.1 发卷（coach 正式卷）

```
学习者请求 POST /api/quizzes {skill_ids, formal:true, request_id}
  → DemoApp._run（BEGIN IMMEDIATE）
      → eligibility：到期？24 小时？P 阈值？脚手架级别？
      → item_generators.generate(template, seed, difficulty, scaffold)
          选 seed → 计算指纹 → 若在 issued_fingerprints 则换 seed
      → 冻结题目快照（题面/起始代码/可见测试/隐藏测试/参考解/提示/错因）
      → 记录指纹、task_id、evidence_anchor、revision++
      → 返回公开题面（不含隐藏测试/参考解/错因键）
```

### 3.2 交卷（沙箱 + 模型 + 矫正）

```
POST /api/quizzes/{id}/submit {answers: {qid: code_or_text}}
  → ① 事务外：validate_answers（长度/类型）
  → ② 事务外：sandbox.run(code, visible+hidden tests)   [写函数题]
       或 pilot_questions.grade（短答题）
  → ③ 结果绑定 (quiz_id, sha256(answers)) 暂存
  → ④ DemoApp._run（BEGIN IMMEDIATE）
       → 若已有该快照结果：同答返回原结果；改答 409
       → 写 evidence（measurement 分类）
       → mastery_model.update(skill, correct, weight)
       → 若正式失败：remediation.open(error_tag)
       → 任务完成（仅当 measurement ∈ {immediate, delayed}）
       → 返回：逐题结果、错因、微讲解、下一步、state
```

**为什么沙箱在事务外**：跑代码可能花 1–2 秒，不能长时间持有写锁；结果先绑定答案摘要，事务内再核对，既保持幂等（同答返回原结果、改答 409），又不拖慢并发。

### 3.3 复习排程

```
每次作答 → mastery_model.update(skill, ...) → 更新 P、stability、last_attempt_at
make_preview：
  → 对每个子技能：next_review = max(FSRS 到期, 最近接触 + 24h)
  → 到期 / weakened / 错因未解决 → 优先级高
  → 学习 25 分钟 + 即时测验 10 分钟同日成组
  → validate_candidate（容量 80%、不重叠、先修、保护任务）
  → 预览 → 确认发布
```

### 3.4 错因矫正

```
正式卷失败 → error_tag → remediation.open
  → 微讲解 + 2–3 道变式（L1/L2，新 seed）
  → 1 道复测（L3，新 seed）
      ├─ 通过 → remediation_resolved=true（练习证据，权重 0.4–0.6）
      └─ 失败 → 再来一组，最多 2 轮 → 标记「建议人工介入」
  → 正式复测仍在复习日 + 24h 后，用另一套未见 L3/L4
```

### 3.5 并发与幂等

| 机制 | 位置 | 说明 |
| --- | --- | --- |
| `write_turn()` 写队列 | `demo_server.py` | 进程内串行写 |
| `_profile_slot` 档案单通道 | `demo_server.py` | 读写等待纳入端到端耗时 |
| `BEGIN IMMEDIATE` | `_run()` | SQLite 写锁 |
| `request_id` | `create_quiz` | 同请求重试返回同卷；改参数 409 |
| `answers` 摘要 | `submit_quiz` | 同答返回原结果；改答 409 |
| `preview_token` | 日志删除 | 多账户 HMAC 绑定账户/会话/范围/10 分钟 |
| 版本号 | 计划发布 | `base_plan_version` / `profile_version` / `revision` |

---

## 4. 部署拓扑

```
本机已测部署                                目标课程部署（待验证）
┌──────────────────────────┐               ┌──────────────────────────┐
│ 浏览器 127.0.0.1         │               │ 受邀学习者 ── HTTPS ──►   │
│   │ 同源 HTTP            │               │ 同源单主机 + 单实例       │
│   ▼                      │               │   │                      │
│ 一个 Python 服务 + 后台线程 │              │   ▼                      │
│   │                      │               │ 持久卷（SQLite）          │
│   ▼                      │               │ 独立账本 + 权益清单       │
│ SQLite WAL 试点库         │               └──────────────────────────┘
│   │ 在线备份              │
│   ▼                      │              沙箱：同进程子进程（本机）
│ 旧快照 + 账本 → 离线恢复   │              → 无网络、低权限、限时
└──────────────────────────┘
```

- 服务**只绑定 127.0.0.1**；HTTPS 由同机受控代理终止 TLS，应用通过 `--public-origin` 只接受该源。
- 沙箱与主服务同机，子进程 `python -I -S`，不开放端口，不访问网络。
- 备份：SQLite 在线备份 + 独立删除账本 + 权益清单（`SKILLPATH_RIGHTS_DIR` 可另存）。

详见 [deployment.md](deployment.md)。

---

## 5. 关键决策与备选

| 决策 | 备选 | 理由 | 何时重新考虑 |
| --- | --- | --- | --- |
| BKT + FSRS-lite 替代手写阈值 | 保持规则；或完整 FSRS/BKT 库 | 可解释、参数少、可回放；无第三方依赖 | 有真实作答数据后校准，或需要更细的难度估计 |
| 程序化模板出题 | 人工题库；相似度匹配 | 无限变式、可复现、防记忆；成本低 | 需要开放式/多解题时改用人工+LLM 辅助审题 |
| 沙箱子进程 + AST + audit hook | Docker；gVisor；云判题 | 零依赖、本机够用；课程环境不对外 | 多用户/公网部署时改用容器或微虚拟机 |
| 沙箱在写事务外执行 | 事务内执行 | 不长时间持写锁；幂等由答案摘要保证 | 若结果冲突率高，再评估预占位方案 |
| 子技能粒度建模 | 保持 24 个知识点 | 能区分「停止边界」与「负步长」等 | 若子技能过多导致界面复杂，可合并展示 |
| 保留旧 `mastery()` 为兼容投影 | 直接替换 | 不改写已封账月报与旧档案 | 所有档案迁移到 coach 模式后 |
| 交错复习卷 | 单技能复习 | 提升辨别与迁移 | 若单技能失败率过高，先单点再混合 |

---

## 6. 与原架构的兼容

| 旧模式 | 2.0 行为 |
| --- | --- |
| `demo`（`--phase3-poc`） | 不变：固定题组、原规则、原月报 |
| `learner`（`--learner`） | 不变：K01–K08 固定基础规则 |
| `multi-pilot` | 不变：受邀账户、会话、隔离、账本、恢复 |
| 已封账月报 v1/v2 | 不改写；coach 新档案的封账沿用 v2 字段 |
| 旧快照（无 `rubric_version`） | 按 v1 回读；新卷冻结 v2 |
| 旧 `performance` 字段 | 保留为兼容字段 |

---

## 7. 风险与缓解（架构层）

| 风险 | 影响 | 缓解 |
| --- | --- | --- |
| 沙箱在 Windows 隔离弱 | 安全 | AST 白名单 + audit hook + 超时/内存限制；只跑本机；文档明示非生产沙箱 |
| 概率模型参数无校准 | 结果「看起来科学」 | 保守先验 + 标注未校准；旧规则回退；回放检查 |
| 沙箱耗时拖慢写 | 性能超 2 秒 | 事务外执行；超时上限 2 秒；限流 `/run` |
| 生成器题目质量 | 测量失真 | 隐藏测试参数随机化；参考解 100% 通过；人工抽审 |
| 复杂度上升 | 初学者看不懂 | 概念收敛；高级信息折叠；首页只显示「今天做什么 + 为什么」 |
| 旧模式回归 | 兼容破坏 | 原有 73+55+43 项测试必须全过 |
