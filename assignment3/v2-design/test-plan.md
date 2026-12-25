# SkillPath 2.0 测试计划与测试用例

版本 2.0 · 第 33 组 · 2026-12-25
基线：`validation/`（27 个检查脚本）、`validation/phase3/`（回放与验收记录）、`assignment3/acceptance.md`

---

## 1. 测试目标

1. **不回归**：原有 73 + 55 + 43 项检查全部通过，旧模式与已封账月报不变。
2. **新模块正确**：生成器、沙箱、BKT/FSRS 模型、矫正闭环、即时反馈、新端点。
3. **安全**：沙箱拦截危险代码；认证、隔离、备份恢复不退化。
4. **性能**：20 并发混合负载 P95 ≤ 2 秒；沙箱不拖慢写事务。
5. **学习效果**（待执行）：延迟保持、迁移、错因复发率、读报任务。

---

## 2. 测试层次与工具

| 层次 | 工具 | 位置 | 是否需外部依赖 |
| --- | --- | --- | --- |
| 单元（规则/模型/生成器） | `unittest` | `validation/check_coach.py`、`check_foundation.py`、`check_reference_rules.py` | 否 |
| 沙箱安全 | `unittest` + 子进程 | `validation/check_sandbox.py` | 否 |
| HTTP 端到端 | 临时 SQLite + 真实 HTTP + 测试时钟 | `check_coach_api.py`、`check_phase3_poc.py`、`check_demo_api.py` 等 | 否 |
| 回放对照 | 冻结事件 + 旧版适配器 | `validation/phase3/replay.py`、`legacy_replay.py` | 否（需 `baseline-7adeccd.zip`） |
| 并发/性能 | 多线程 HTTP 客户端 | `check_mixed_workload.py` | 否 |
| 浏览器 | Chrome + Playwright | `check_learning_ui.py`、`check_feedback_ui.py`、`check_answer_ui.py`、`check_screen_path.py` | 是 |
| 代理/TLS | OpenSSL + 回环代理 | `check_public_origin.py` | OpenSSL |
| 恢复 | 临时库 + 账本 | `check_pilot_recovery.py`、`check_recovery_order.py` | 否 |

**测试时钟**：注入 `clock` 可复现跨日/跨月/24 小时边界，无需等待真实时间。

---

## 3. 原有测试（必须保持通过）

| 脚本 | 项数 | 覆盖 |
| --- | ---: | --- |
| `verify-skillpath.cmd`（8 个专项） | 55 | foundation 6、feedback_http 6、rubric 9、report_action 8、trial_readout 5、delete_confirmation 6、recovery_order 11、compact_state 4 |
| `check_learning_flow.py`（5 套） | 73 | 发卷 17、排程 12、报告 12、档案 7、原型兼容 25 |
| `check_reference_rules.py` | 43 | 掌握度、候选校验、费用、阶段达标等参考规则 |
| `check_package.py` / `check_prototype_script.cjs` | 93 / 13 | 静态检查、旧版 `phase1.html` 脚本 |
| `check_public_origin.py` | 4 | TLS 代理、Host/Origin、Cookie 属性 |
| `check_pilot_recovery.py` / `check_recovery_order.py` | 10 / 11 | 备份恢复、删除账本、账户 ID 不复用 |
| `check_mixed_workload.py` | 负载 | 20 并发、P95 ≤ 2 秒、错误/冲突为 0 |
| `phase3/replay.py` | 17 场景 / 21 检查点 | 旧版 vs 拟议规则对照 |
| `check_learning_ui.py` 等 | 浏览器 | 8 页、响应式、键盘、200% 缩放 |

**运行**：`.\verify-skillpath.cmd`、`py -3 -B validation/check_learning_flow.py`、`node validation/check_prototype_script.cjs`。

---

## 4. 新增测试用例

### 4.1 生成器（`check_coach.py`）

| 编号 | 用例 | 输入 | 预期 |
| --- | --- | --- | --- |
| GEN-01 | 同 seed 可复现 | `generate("range_stop_pos", 42, scaffold="L3")` 两次 | 题面/测试/参考解完全一致；指纹一致 |
| GEN-02 | 100 seed 参考解通过 | 每个模板 × 100 seed | 参考解通过全部隐藏测试；无异常 |
| GEN-03 | 指纹不重复 | 同一模板 100 seed | 指纹互不相同 |
| GEN-04 | 隐藏测试参数不同于题面 | 任一模板 | 隐藏测试至少 1 组参数与可见测试不同 |
| GEN-05 | 未见过滤 | 已发指纹集合含 seed 1..10 | `next_unseen` 返回 seed > 10 的题 |
| GEN-06 | 题型与脚手架 | scaffold L0..L4 | `kind` 与级别映射正确；L2 起始代码含空白 |
| GEN-07 | 错因映射 | 提交 `[9,6,3,0]` 到 `range_stop_neg` | `error_tag = range_stop_included` |
| GEN-08 | 公开裁剪 | `public_question(code_item)` | 不含 `hidden_tests`、`solution`、`misconceptions` |
| GEN-09 | K11–K24 无模板 | `skills.json` 中 `template=null` | 不参与出题；显示「仅有材料」 |
| GEN-10 | 确定性跨进程 | 两个子进程同 seed | 输出一致 |

### 4.2 沙箱（`check_sandbox.py`）

| 编号 | 用例 | 输入代码 | 预期 |
| --- | --- | --- | --- |
| SBX-01 | 正常通过 | `def range_list(s,e): return list(range(s,e))` | `status=pass`，全部测试通过 |
| SBX-02 | 错误答案 | 返回 `[9,6,3,0]` | `wrong_answer`，失败断言正确 |
| SBX-03 | 语法错误 | `def f(:` | `syntax_error`，不执行 |
| SBX-04 | 运行时错误 | `1/0` | `runtime_error` |
| SBX-05 | 超时 | `while True: pass` | `timeout`，耗时 ≈ 2 秒 |
| SBX-06 | 危险导入 | `import os` | `blocked`，不执行 |
| SBX-07 | 网络 | `import socket` | `blocked` |
| SBX-08 | 文件 | `open("/etc/passwd")` | `blocked` |
| SBX-09 | 子进程 | `import subprocess` / `__import__("os")` | `blocked` |
| SBX-10 | 反射绕过 | `().__class__.__bases__` | `blocked` |
| SBX-11 | 内存炸弹 | `[0]*10**12` | `runtime_error` 或超时，不崩溃服务 |
| SBX-12 | 输出刷屏 | `print("x"*10**7)` | 输出截断，服务正常 |
| SBX-13 | 硬编码可见答案 | 只通过可见测试 | `wrong_answer`（隐藏测试失败） |
| SBX-14 | 降级 | `SKILLPATH_SANDBOX=off` | `write_function` 改判短答；`/run` 返回 503 |
| SBX-15 | 限流 | 连续两次 `/run` | 第二次 429 `rate_limited` |
| SBX-16 | 沙箱不写证据 | 调用 `/run` 后查状态 | `evidence` 不变、`attempts` 不增 |

### 4.3 模型（`check_coach.py`）

| 编号 | 用例 | 输入 | 预期 |
| --- | --- | --- | --- |
| MDL-01 | BKT 单调 | 连续正确 L3 | `p_learned` 单调上升并趋近 1 |
| MDL-02 | 失败降级 | 正确后独立失败 | `p_learned` 下降；状态 `weakened`（若曾 mastered） |
| MDL-03 | 权重差异 | 同一正确，权重 1.0 vs 0.4 | 前者 `p` 增量更大 |
| MDL-04 | 掌握条件 | `p≥0.85` 但无独立成功 | 仍 `learning` |
| MDL-05 | 掌握成立 | `p≥0.85` + 2 天内 L3 独立成功 + 之后无失败 | `mastered` |
| MDL-06 | 自由重刷不解锁 | 同日多次练习 L0–L2 | 不进入 `mastered` |
| MDL-07 | FSRS 成功 | `S=1`，`elapsed=1`，正确 | `S` 增大；下次到期推后 |
| MDL-08 | FSRS 失败 | 同上，错误 | `S = max(0.5, 0.4S)` |
| MDL-09 | 24 小时下限 | 到期但最近接触 < 24h | `next_review = 最近接触 + 24h` |
| MDL-10 | 预测回忆 | `S=2`，`elapsed=2` | `R = 0.5`（按公式） |
| MDL-11 | 回放无回归 | 旧 `evidence` 回放 | 旧 `mastery()` 结果与 2.0 前一致 |
| MDL-12 | 未校准标注 | 新档案首次 | 状态带 `uncalibrated` 标记 |

### 4.4 矫正闭环（`check_coach.py`）

| 编号 | 用例 | 输入 | 预期 |
| --- | --- | --- | --- |
| REM-01 | 正式失败开单 | 正式卷 1/3，错因 `range_stop_included` | 生成 `remediation` open，轮次 1 |
| REM-02 | 微讲解 + 变式 | `start` | 返回讲解 + 2–3 道 L1/L2 新 seed 题 |
| REM-03 | 复测通过 | 复测 L3 新题全过 | `resolved=true`；`p` 上升；正式分母不变 |
| REM-04 | 复测失败一轮 | 复测失败，round 1 | round=2，再发一组变式 |
| REM-05 | 两轮失败升级 | round 2 仍失败 | `escalated`，报告建议人工介入 |
| REM-06 | 练习不改正式分母 | 矫正全过程 | `formal_performance` 不变；`practice_activity` 增加 |
| REM-07 | 错因复发 | 正式卷再次同错因 | `error_counts` 增加；`difficulty` +0.5 |
| REM-08 | 不重复开单 | 同一 `(skill, error_tag)` 已有 open | 复用原单 |

### 4.5 HTTP 端到端（`check_coach_api.py`）

| 编号 | 用例 | 请求 | 预期 |
| --- | --- | --- | --- |
| API-01 | 发卷 | `POST /quizzes {topic_id:"K10", formal:true, scaffold:"L3"}` | 201；含 `visible_tests`；不含隐藏测试/参考解 |
| API-02 | 幂等发卷 | 同 `request_id` 重发 | 同卷；改参数 409 `request_id_conflict` |
| API-03 | 运行 | `POST /quizzes/{id}/run` | 200 逐测试结果；不写证据 |
| API-04 | 交卷 | `POST /quizzes/{id}/submit` | 200；含 `explanation`、`next_action`、`state` |
| API-05 | 同答重试 | 并发 5 次同答 | 只记一次；返回同结果 |
| API-06 | 改答冲突 | 同卷不同答案 | 409 |
| API-07 | 未交过期 | 31 分钟后查卷 | 410 `quiz_expired` |
| API-08 | 资格不足 | 未学习就领即时卷 | 409 `formal_study_required` |
| API-09 | 24 小时边界 | 23:59 与 24:00 请求复习卷 | 前者 409 `review_interval_too_short`；后者 201 |
| API-10 | 矫正 | 正式失败后 `POST /remediations/{id}/start` | 201 讲解 + 变式卷 |
| API-11 | 子技能查询 | `GET /skills/S10.1` | 含 `p`、`stability`、`next_review_at`、`error_history` |
| API-12 | 计划 | `POST /plans/preview` | `tasks[].why` 存在；容量/不重叠/保护任务正确 |
| API-13 | 导出 | `POST /exports` → 下载 | ZIP 含 `skill_state.csv` 等新段 |
| API-14 | 隔离 | 账户 A 的 quiz 用 B 的会话查 | 404 |
| API-15 | 旧模式 | `demo`/`learner`/`multi-pilot` | 行为与 2.0 前一致 |

### 4.6 性能与并发（`check_mixed_workload.py` 扩展）

| 编号 | 场景 | 门槛 |
| --- | --- | --- |
| PERF-01 | 20 并发、每轮 100 读 100 写（含发卷/交卷/报告/计划） | 读/写 P95 ≤ 2 秒；错误与冲突 0 |
| PERF-02 | 交卷含沙箱（超时上限 2 秒） | P95 ≤ 2 秒 |
| PERF-03 | 延迟交卷响应体 | P95 ≤ 25KB |
| PERF-04 | 写事务持锁 | `BEGIN IMMEDIATE` P95 ≤ 5 毫秒（沙箱在事务外） |
| PERF-05 | 100 份已评分后分页 | 档案 JSON 体积不随答卷数线性增长 |

### 4.7 安全与恢复（沿用 + 新增）

| 编号 | 用例 | 预期 |
| --- | --- | --- |
| SEC-01 | 危险代码（见 SBX-06..10） | 全部 `blocked` |
| SEC-02 | Host/Origin 校验 | 非配置源 403 |
| SEC-03 | Cookie 属性 | `HttpOnly; SameSite=Strict; Path=/api`；HTTPS 加 `Secure` |
| SEC-04 | 跨账户 | 404，无数据泄露 |
| SEC-05 | 备份恢复 | 旧会话失效；删除重放；ID 不复用 |
| SEC-06 | 日志删除令牌 | 缺失 400、变化/过期 409 |
| SEC-07 | 导出失效 | 删日志后相关 ZIP 404 |

---

## 5. 回归与验收门槛

**必须全过才可交付**：
1. 原有：`check_learning_flow.py` 73、`verify-skillpath.cmd` 55、`check_reference_rules.py` 43、`check_prototype_script.cjs` 13。
2. 新增：`check_coach.py`（GEN/MDL/REM 共 30 项）、`check_sandbox.py`（16 项）、`check_coach_api.py`（15 项）。
3. 性能：PERF-01..05。
4. 安全：SEC-01..07。

**可降级但需记录**：`check_public_origin.py`（无 OpenSSL → skipped）；浏览器测试（无 Chrome/Playwright → 未执行）。

---

## 6. 测试数据

- 全部使用**合成档案**与临时 SQLite；不读取真实用户数据。
- 固定时钟：`datetime(2026, 12, 10, 18, 0, tzinfo=SHANGHAI)` 等，覆盖跨日、跨月、24 小时边界。
- 测试结束清理临时目录；不修改已保存档案与封账。

---

## 7. 学习效果评估（待执行，不属于自动测试）

| 项 | 设计 |
| --- | --- |
| 对象 | 3–5 名独立学习者，每人独立空白档案 |
| 流程 | 前测（未见题）→ 学习 → 即时卷 → 48–72 小时回访 → 未见题后测 |
| 对照 | 即时集中练习 vs 间隔检索（或旧规则 vs 新规则） |
| 指标 | 延迟保持率、迁移题得分、错因复发率、读报任务成功率 |
| 读报任务 | 120 秒内定位首答与分母、解释练习影响、打开正确入口；3 人至少 3 人、4 人至少 4 人、5 人至少 4 人 |
| 统计 | 配对登记，按人和知识点；未回访、未交、超窗分别统计；排除规则见 `validation/phase3/trial.md` |
| 材料 | `validation/phase3/field-trial/`（执行方案、空白表、现场材料） |
| 约束 | 真实作答、档案、填过的表格放仓库外；不提交明细与身份映射 |

**现状**：未开始。本文档不得将学习效果写成已通过。

---

## 8. 退出标准与缺陷分级

| 级别 | 定义 | 处理 |
| --- | --- | --- |
| P0 | 数据丢失、跨账户泄露、沙箱逃逸、恢复失败 | 阻断发布，立即修复 |
| P1 | 正式证据错误、幂等失效、旧模式回归 | 阻断发布 |
| P2 | 新端点错误、界面功能缺陷 | 发布前修复或记录 |
| P3 | 文案、样式、非关键体验 | 记录，可后续 |

**退出条件**：P0/P1 为 0；必须通过的测试全过；未执行项在文档中明确列出。
