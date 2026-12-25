# SkillPath 2.0 模块详细设计

版本 2.0 · 第 33 组 · 2026-12-25
基线：`design/demo_server.py`、`design/demo_workflows.py`、`design/knowledge_tracking.py`、`design/pilot_questions.py`

本文档给出 2.0 新增/修改模块的详细设计。原有模块未列出的部分保持原实现。

---

## 1. 模块清单

| 模块 | 状态 | 职责 |
| --- | --- | --- |
| `skills.json` | 新增 | 子技能定义（约 40 个） |
| `item_generators.py` | 新增 | 题目模板与生成器 |
| `sandbox.py` | 新增 | 受限执行与判分 |
| `mastery_model.py` | 新增 | BKT + FSRS-lite |
| `remediation.py` | 新增 | 错因矫正状态机 |
| `demo_workflows.py` | 修改 | 发卷/交卷/资格/计划接入新模块 |
| `demo_server.py` | 修改 | 新增路由、沙箱调度（事务外） |
| `knowledge_tracking.py` | 修改 | 新增 `skill_projection()`；保留原投影 |
| `pilot_questions.py` | 修改 | 新增代码题判分入口；保留 v1/v2 短答 |
| `ui/quiz-editor.js` | 新增 | 代码编辑器与运行结果 |
| `ui/app.js` / `learning-report.js` / `graph.js` | 修改 | 编辑器、即时反馈、子技能展示、任务解释 |
| `validation/check_coach.py` / `check_sandbox.py` / `check_coach_api.py` | 新增 | 测试 |

---

## 2. `skills.json` — 子技能定义

```jsonc
{
  "version": "1.0",
  "skills": {
    "S10.1": { "topic": "K10", "name": "正步长停止边界", "prereq": [],        "template": "range_stop_pos", "difficulty": 2.0 },
    "S10.2": { "topic": "K10", "name": "负步长停止边界", "prereq": ["S10.1"], "template": "range_stop_neg", "difficulty": 3.0 },
    "S10.3": { "topic": "K10", "name": "起止相等的空范围", "prereq": ["S10.1"], "template": "range_empty",   "difficulty": 2.0 },
    "S10.4": { "topic": "K10", "name": "从配置读参数",   "prereq": ["S10.1","S10.2"], "template": "range_config", "difficulty": 4.0 },

    "S09.1": { "topic": "K09", "name": "循环变量取值",   "prereq": [],        "template": "for_values",   "difficulty": 2.0 },
    "S09.2": { "topic": "K09", "name": "保留重复元素",   "prereq": ["S09.1"], "template": "for_duplicates", "difficulty": 2.5 },
    "S09.3": { "topic": "K09", "name": "指定轮次的值",   "prereq": ["S09.1"], "template": "for_nth",      "difficulty": 2.5 },
    "S09.4": { "topic": "K09", "name": "空序列执行次数", "prereq": ["S09.1"], "template": "for_empty",    "difficulty": 2.0 }
    // K01–K08 各 2–3 个子技能；K11–K24 只建节点，template 为 null
  }
}
```

**约定**
- `template` 为 `null` 表示「仅有材料」，不参与出题与模型更新。
- `prereq` 是子技能 ID；知识点前置仍以 `curriculum.json` 为准。
- 知识点状态聚合：取该知识点下有作答记录的**最弱子技能**状态；无作答 → `unassessed`。
- 新增子技能只追加，不重命名 ID；模板可替换（版本号递增）。

---

## 3. `item_generators.py` — 题目生成器

### 3.1 数据结构

```python
from dataclasses import dataclass, field

@dataclass(frozen=True)
class TestCase:
    input: str            # 表达式或函数调用，如 "range_list(9, 0, -3)"
    expected: str         # 期望输出（规范化字符串），如 "[9, 6, 3]"

@dataclass(frozen=True)
class Item:
    template_id: str
    seed: int
    skill_ids: tuple[str, ...]
    scaffold: str                 # "L0".."L4"
    kind: str                     # predict_output | fill_blank | debug_code | write_function | transfer
    prompt: str
    starter: str
    visible_tests: tuple[TestCase, ...]
    hidden_tests: tuple[TestCase, ...]
    solution: str
    hints: tuple[str, ...]
    misconceptions: dict[str, str]  # 典型错误输出 → error_tag
    concept: dict                   # {"id": "range-stop", "label": "停止边界"}
    answer: object | None = None    # 短答题标准答案；代码题为 None
    answer_kind: str = "code"       # integer | integer_list | code
    difficulty: float = 2.0

    @property
    def fingerprint(self) -> str:  # sha256(f"{template_id}:{seed}")
        ...
```

### 3.2 模板注册与生成

```python
TEMPLATES: dict[str, callable] = {}

def template(template_id):
    def register(fn):
        TEMPLATES[template_id] = fn
        return fn
    return register

def generate(template_id, seed, *, difficulty=2.0, scaffold="L3") -> Item:
    rng = random.Random(seed)             # 只依赖 seed，可复现
    return TEMPLATES[template_id](rng, difficulty=difficulty, scaffold=scaffold)

def next_unseen(template_id, seed_source, issued: set[str], **kw) -> Item:
    # 从 seed_source（如 uuid4().int 或递增计数）派生 seed，跳过已见指纹
    for offset in range(1000):
        seed = (seed_source + offset) & 0xFFFFFFFF
        item = generate(template_id, seed, **kw)
        if item.fingerprint not in issued:
            return item
    raise RuntimeError("no unseen variant")
```

**随机化原则**
- 参数范围按难度：如 `range_stop_pos` 的 `start ∈ [0,9]`、`stop ∈ [start+2, start+12]`、`step ∈ [1,3]`。
- 可见测试与隐藏测试用**不同参数组**：可见 1–2 个示例，隐藏 3–5 个覆盖边界（如负步长、起止相等、大数）。
- 参考解必须在同一模板的 100 个 seed 下全部通过隐藏测试（测试要求）。

### 3.3 示例模板（K10 正步长停止边界）

```python
@template("range_stop_pos")
def range_stop_pos(rng, *, difficulty, scaffold):
    start = rng.randint(0, 9)
    stop = start + rng.randint(2, 12)
    step = rng.randint(1, 3) if difficulty >= 2.5 else 1
    answer = list(range(start, stop, step))
    # 隐藏测试：另一组随机参数 + 边界
    h_start, h_stop = rng.randint(0, 5), rng.randint(6, 15)
    hidden = (
        TestCase(f"range_list({h_start}, {h_stop})", str(list(range(h_start, h_stop)))),
        TestCase(f"range_list({h_start}, {h_start})", "[]"),
        TestCase("range_list(2, 6)", "[2, 3, 4, 5]"),
    )
    visible = (TestCase(f"range_list({start}, {stop})", str(answer)),)
    prompt = "编写函数 range_list(start, stop)，返回 list(range(start, stop))。"
    starter = "def range_list(start, stop):\n    # 在这里写你的代码\n    pass\n"
    solution = "def range_list(start, stop):\n    return list(range(start, stop))\n"
    if scaffold == "L2":
        prompt = "补全下面的函数，使其返回 list(range(start, stop))。"
        starter = "def range_list(start, stop):\n    return list(range(____))\n"
    return Item(
        template_id="range_stop_pos", seed=rng_seed(rng), skill_ids=("S10.1",),
        scaffold=scaffold, kind="write_function", prompt=prompt, starter=starter,
        visible_tests=visible, hidden_tests=hidden, solution=solution,
        hints=("range 的结果不包含 stop", "结果止于 stop 的前一个值", "return list(range(start, stop))"),
        misconceptions={str(answer + [stop]): "range_stop_included",
                        str(list(range(0, stop))): "range_start_ignored"},
        concept={"id": "range-stop", "label": "停止边界"}, difficulty=difficulty,
    )
```

> `rng_seed(rng)` 需由调用方传入 seed 保存到 Item；实现时用闭包或显式参数。

**K09 模板**：`for_values`（给定序列写每次值）、`for_duplicates`（重复元素保留）、`for_nth`（第 n 次打印值）、`for_empty`（空序列执行次数）。K01–K08 模板按同构方式补齐（如 `print` 输出、变量类型、整除取余、字符串切片、布尔表达式、列表索引、`if/elif/else`）。

### 3.4 脚手架级别与题型映射

| 级别 | 题型 | 判分 | 证据权重 |
| --- | --- | --- | --- |
| L0 | 样例学习：读参考解 + 预测一步输出 | 短答 | 0.3（练习） |
| L1 | `fill_blank` 补全代码 | 沙箱或短答 | 0.3（练习） |
| L2 | `debug_code` / 近迁移补全 | 沙箱 | 0.3（练习） |
| L3 | `write_function` 独立写函数 | 沙箱 | 1.0（正式） |
| L4 | `transfer` 新情境/新变量名 | 沙箱 | 1.0（正式） |

晋级：完成 L1/L2 或 `P ≥ 0.5` → 发 L3；L3/L4 独立失败 → 回到 L1/L2；L4 仅在 L3 通过后发。

---

## 4. `mastery_model.py` — BKT + FSRS-lite

### 4.1 参数

```python
P_MASTERY = 0.85            # 掌握阈值
P_INIT = 0.0                # 先验
T_LEARN = 0.15              # 学习迁移率（每次作答后向掌握转移）
G_GUESS = {"L0": 0.3, "L1": 0.3, "L2": 0.2, "L3": 0.05, "L4": 0.05}   # 猜对率
S_SLIP  = {"L0": 0.05, "L1": 0.08, "L2": 0.10, "L3": 0.12, "L4": 0.15} # 失误率
W_EVIDENCE = {"formal_independent": 1.0, "practice": 0.6, "hinted": 0.4, "scaffold": 0.3}
S_INIT = 1.0                # 天
S_MIN = 0.5
S_SUCCESS_FACTOR = 0.5      # S' = S * (1 + 0.5 * (1 - R))
S_FAIL_FACTOR = 0.4         # S' = max(0.5, 0.4 * S)
TARGET_RECALL = 0.9
MIN_REVIEW_DELAY = timedelta(hours=24)
```

### 4.2 更新函数

```python
def bkt_update(p, correct, *, scaffold, weight):
    """返回更新后的 P。"""
    p_pred = p + (1 - p) * T_LEARN
    g = G_GUESS[scaffold]
    s = S_SLIP[scaffold]
    if correct:
        p_obs = p_pred * (1 - s) / (p_pred * (1 - s) + (1 - p_pred) * g)
    else:
        p_obs = p_pred * s / (p_pred * s + (1 - p_pred) * (1 - g))
    return (1 - weight) * p_pred + weight * p_obs

def fsrs_update(stability, correct, elapsed_days):
    r = (1 + elapsed_days / (9 * stability)) ** -1
    if correct:
        return stability * (1 + S_SUCCESS_FACTOR * (1 - r))
    return max(S_MIN, S_FAIL_FACTOR * stability)

def predicted_recall(stability, elapsed_days):
    return (1 + elapsed_days / (9 * stability)) ** -1

def next_review_at(stability, last_at):
    return last_at + timedelta(days=stability)    # R=0.9 时 t = S
```

### 4.3 状态派生

```python
def skill_state(entry, now):
    p = entry["p_learned"]
    if entry.get("attempts", 0) == 0:
        return "unassessed"
    if p >= P_MASTERY and independent_recent(entry, now) and not failed_since(entry, entry["independent_success_at"]):
        return "mastered"
    if entry.get("ever_mastered") and (p < P_MASTERY or failed_since(...)):
        return "weakened"
    return "learning"
```

- `independent_recent`：`independent_success_at` 在最近 2 个证据日内（`evidence_days[-2:]`）。
- `failed_since`：该时间之后有正式独立失败。
- `ever_mastered`：派生时缓存，或由历史证据回放得出。

### 4.4 证据权重决策

| 情形 | 权重 |
| --- | --- |
| 正式卷、未见题、未用提示、L3/L4、独立通过 | 1.0 |
| 练习（含矫正、L0–L2、受干扰） | 0.6 |
| 用过任意一级提示 | 0.4 |
| L0–L1 脚手架 | 0.3 |

`update_skill(state, skill_id, correct, *, scaffold, weight, at, evidence_day)` 统一入口：更新 `p_learned`、`stability`、`last_attempt_at`、`evidence_days`、`independent_success_at`、`error_counts`，返回新状态。

### 4.5 与旧规则的兼容

- 旧 `mastery()` 保留：用于 `demo`/`learner` 档案、回放、旧月报。
- coach 档案的 `topics[].mastery_state` 由 `skill_projection()` 聚合子技能得出；`score` 仍可由旧窗口计算作为展示，但状态以模型为准。
- 已封账月报不改写；coach 档案的封账用 `monthly_measures()` 同一口径（正式/固定/练习分开）。

---

## 5. `sandbox.py` — 受限执行与判分

### 5.1 接口

```python
def run_item(item: Item, code: str, *, timeout=2.0, memory_mb=128, max_output=8_192) -> RunResult:
    """执行学习者代码，依次跑 visible + hidden 测试。"""
```

`RunResult`：

```python
@dataclass
class RunResult:
    status: str                    # pass | wrong_answer | syntax_error | runtime_error | timeout | blocked
    tests: list[dict]              # [{input, expected, actual, passed}]
    stdout: str
    stderr: str
    duration_ms: int
    detail: str | None = None      # blocked 的原因
```

### 5.2 执行流水线

```
code
 │
 ├─ ① 静态检查 ast.parse + 白名单
 │     禁止 import: os, sys, subprocess, socket, shutil, pathlib, importlib, builtins, ctypes, multiprocessing, threading
 │     禁止调用: open, eval, exec, compile, __import__, getattr, setattr, globals, locals, vars, input
 │     禁止双下划线属性: node.attr.startswith("__")
 │     → 不通过：status="blocked", detail=...
 │
 ├─ ② 写临时文件 solution.py = code + HARNESS
 │     HARNESS: import json; 读取 STDIN 的 JSON 测试列表；对每个测试 exec 调用表达式；收集结果打印 JSON
 │     工作目录 = tempfile.TemporaryDirectory()，只读（代码不能写文件）
 │
 ├─ ③ subprocess.run([sys.executable, "-I", "-S", "solution.py"],
 │        input=json.dumps(tests), capture_output=True, text=True,
 │        timeout=timeout, cwd=workdir, env={"PYTHONIOENCODING":"utf-8"})
 │     内存限制：POSIX resource.setrlimit(RLIMIT_AS)；Windows 用 Job Object 或尽力而为（见 deployment.md）
 │
 ├─ ④ 解析 stdout 最后一个 JSON 行 → 逐测试结果
 │     超时 → timeout；非零退出 → runtime_error；语法错误 → syntax_error
 │
 └─ ⑤ 汇总：全部隐藏测试通过 → pass；否则 wrong_answer（附首个失败断言）
```

**audit hook**（在 HARNESS 开头注册，最后一道）：

```python
import sys
def _hook(event, args):
    if event in ("open", "socket.connect", "socket.bind", "subprocess.Popen", "os.system", "os.exec", "os.spawn"):
        raise PermissionError(f"blocked: {event}")
sys.addaudithook(_hook)
```

### 5.3 安全约束表

| 威胁 | 防护 |
| --- | --- |
| 危险导入 | AST 白名单 + audit hook |
| 文件读写 | AST 禁止 `open` + audit hook `open` + 只读工作目录 |
| 网络 | audit hook `socket.*` |
| 子进程 | AST 禁止 `subprocess/os.system` + audit hook |
| 死循环 | `timeout=2.0` 秒 |
| 内存炸弹 | `RLIMIT_AS` 128MB / Job Object |
| 输出刷屏 | `max_output` 截断 |
| 反射绕过 | 禁止双下划线属性与 `getattr/setattr` |
| 硬编码答案 | 隐藏测试参数与题面不同 + 多组随机参数 |

> 课程本机级别；Windows 隔离弱于 Linux，文档明示非生产沙箱，不得暴露公网。

### 5.4 判分与降级

- 代码题：全部隐藏测试通过 → 该题正确；否则 `error_tag` 从 `misconceptions` 映射（匹配实际输出）或 `unclassified`（`needs_review=true`）。
- 短答题（`predict_output` / `fill_blank` 文本）：走 `pilot_questions.grade()` 的 v2 归一化，与现有逻辑一致。
- 沙箱不可用（`SKILLPATH_SANDBOX=off` 或子进程创建失败）：`write_function` 自动改判为 `predict_output` 短答（题面附带输出格式说明）；`/run` 返回 503 `sandbox_unavailable`。

### 5.5 与事务的配合

```python
# demo_workflows.submit_quiz（coach 代码题）
def submit_quiz(data, quiz, answers, now, confidence=None, *, sandbox_runner=run_item):
    answers = validate_answers(quiz, answers)
    digest = sha256_answers(answers)
    # ① 已有结果：同答返回、改答 409（不需要再跑沙箱）
    if "result" in quiz:
        if quiz["answers"] != answers: raise conflict(...)
        return quiz["result"]
    # ② 事务外执行沙箱
    runs = {q["id"]: sandbox_runner(q, answers[q["id"]]) for q in quiz["questions"] if q["kind"] == "write_function"}
    # ③ 回到 _run 事务内：核对 digest、写证据/模型/矫正/任务
```

`DemoApp._run` 的写事务在调用 `submit_quiz` 前已开始；实现时把沙箱执行放在 `_run` 之前的请求处理阶段（`route` 内先算 `runs`，再进入 `_run`），事务内只做核对与写回。结果暂存键 `(quiz_id, digest)`，有效期至提交完成。

---

## 6. `remediation.py` — 错因矫正状态机

### 6.1 状态

```
open ──(练习+复测通过)──► resolved
  │
  ├─(复测失败，round<2)──► open（round+1，再来一组变式）
  └─(复测失败，round=2)──► escalated（建议人工介入）
```

### 6.2 接口

```python
def open_remediation(data, *, error_tag, skill_id, quiz_id, now) -> dict
def start_round(data, remediation_id, *, now) -> dict        # 返回微讲解 + 变式卷
def submit_retest(data, remediation_id, answers, *, now) -> dict
def resolved(data, remediation_id) -> bool
```

**规则**
- 只有正式卷失败（`measurement ∈ {immediate, delayed}` 且 `correct < total`）才开单；同一 `(skill_id, error_tag)` 已有 open 单则复用。
- 每轮：1 段微讲解 + 2–3 道变式（L1/L2，新 seed）+ 1 道复测（L3，新 seed）。
- 变式与复测的作答走 `mastery_model.update_skill(weight=0.4/0.6)`，**不改变正式分母**。
- 复测通过 → `resolved`；失败 → `round+1`，最多 2 轮 → `escalated`。
- 正式复测仍按 `eligibility_for`（复习日 + 24 小时 + 未见 L3/L4）发卷；矫正的复测不等同于正式复测。
- 同一 `error_tag` 再次出现在正式卷 → `error_counts[tag] += 1`，报告标「复发」，`difficulty += 0.5`（上限 5）。

### 6.3 微讲解来源

每个 `error_tag` 在模板/技能定义里附带一段静态讲解（`misconception_notes[tag]`），不调用模型：

```jsonc
{
  "range_stop_included": "range(start, stop) 不包含 stop。range(9, 0, -3) 依次产生 9、6、3，下一步是 0 等于 stop，因此停止。",
  "range_start_ignored": "range(start, stop) 从 start 开始，不是从 0 开始。",
  "for_iterates_indices": "for x in 列表 中 x 是元素本身，不是下标。"
}
```

---

## 7. `demo_workflows.py` 修改点

| 函数 | 修改 |
| --- | --- |
| `create_quiz` | `profile_mode == "coach"` 时：解析 `skill_ids`/`scaffold`/`count`；选模板；`next_unseen()` 生成；冻结快照；记录 `issued_fingerprints`；返回公开题面 |
| `issue_form` | coach：资格判断改用 `skill_eligibility()`（基于 `skill_state` 与脚手架）；`exhausted` 不再因固定题组耗尽而触发 |
| `submit_quiz` | coach：代码题先跑沙箱（事务外）；写证据带 `skill_ids`；调用 `mastery_model.update_skill`；正式失败调用 `remediation.open_remediation`；返回 `explanation`/`next_action` |
| `eligibility_for` | coach：委托 `skill_eligibility()`；旧模式保持原逻辑 |
| `make_preview` | coach：到期判断用 `mastery_model.next_review_at`；`tasks[].why` 写解释；复习默认混合 2–3 个子技能 |
| `state_view` | coach：`topics[].skills`、`tasks[].why`；`report` 增子技能/矫正/预测回忆 |
| `topic_projection` | coach：调用 `skill_projection()` 聚合子技能状态；保留 `evidence_timeline` |
| `history_page` | 支持 `skill_id` 过滤（可选参数） |

**新增**：

```python
def skill_eligibility(data, skill_id, now) -> dict
def skill_projection(data, now) -> dict[str, dict]   # 子技能视图
def skill_report(data, now) -> dict                   # 月报子技能段
```

---

## 8. `demo_server.py` 修改点

| 位置 | 修改 |
| --- | --- |
| `route()` | 新增 `POST ('quizzes', quiz_id, 'run')`、`GET/POST ('remediations', ...)`、`GET ('skills', skill_id)`；coach 模式下 `POST quizzes/{id}/submit` 先算沙箱结果再进入 `_run` |
| `DemoApp.__init__` | 新增 `coach=False` 参数；校验 `--coach` 与 `--learner`/`--multi-pilot` 组合规则 |
| `main()` | 新增 `--coach`；`--coach --learner` 生成 coach 空白档案；`SKILLPATH_SANDBOX=off` 环境变量 |
| `build_archive()` | coach 档案导出增加 `skill_state`/`remediations`/`issued_fingerprints`/`attempts` 段与 CSV |
| `tick()` | 不变（导出/封账/注销）；矫正过期清理可选（不必须） |

**限流**：`/run` 每账户每 5 秒 1 次，内存字典 `{account_id: last_run_at}`；超限 429 `rate_limited`。

---

## 9. `knowledge_tracking.py` 修改点

- 保留 `knowledge_projection`、`knowledge_report`、`formal_recommendation` 等全部原函数。
- 新增 `skill_projection(data, now)`：读 `skill_state`，按子技能返回 `p`、`state`、`stability`、`next_review_at`、`predicted_recall`、`scaffold`。
- `knowledge_report` 的 `topics[]` 增加 `skills` 段；`retention_estimate` 对 coach 档案可选由 FSRS 结果替代（保留旧字段为兼容）。
- `concept_errors` 兼容代码题结果（`items[].error_tag` 无 `concept` 时跳过）。

---

## 10. `pilot_questions.py` 修改点

- 保留 v1/v2 归一化与 `grade()`。
- 新增 `grade_code(item, run_result)`：把 `RunResult` 转成与 `grade()` 同结构的逐题结果（`correct`、`error_tag`、`needs_review`、`tests`、`explanation`、`next_action`）。
- `public_question()` 对代码题返回 `kind`、`starter`、`visible_tests`、`hints`（不返回 `hidden_tests`/`solution`/`misconceptions`）。

---

## 11. 前端模块

### 11.1 `ui/quiz-editor.js`（新增）

```js
// 渲染代码题：等宽 textarea + 行号 + Tab 缩进 + 运行按钮 + 测试结果
function renderCodeQuestion(question, attempt) { ... }
function bindRun(questionId, quizId) {
  // POST /api/quizzes/{quizId}/run {question_id, code}
  // 显示逐测试 pass/fail、stdout/stderr、耗时；不提交
}
function bindSubmit(quizId) {
  // 收集 answers；POST /api/quizzes/{quizId}/submit
  // 渲染即时反馈：逐题对错、失败断言、错因、微讲解、下一步按钮
}
```

- 无 CDN、无构建；纯 DOM。
- 提交前提示格式（不根据正误改写输入）；禁用按钮只用于防误触，幂等由服务端保证。

### 11.2 `ui/app.js` 修改

- 测验页：按 `question.kind` 选择渲染器（短答 / 代码 / 补全 / 找错）。
- 交卷后：直接渲染 `results[].explanation` 与 `next_action` 按钮；「练习停止边界」→ `POST /remediations/{id}/start`。
- 首页任务：显示 `task.why`；跳过/推迟弹窗填 `reason`。
- 学习路径抽屉：子技能列表、`P`、复习状态、最弱子技能高亮。

### 11.3 `ui/learning-report.js` 修改

- 增加「错因矫正进度」卡：open/resolved/escalated、轮次、对应练习。
- 增加「预测回忆概率」：`predicted_recall`、`stability`、下次到期。
- 增加「子技能明细」表；保留原三类分母与封账展示。
- 未校准参数显示「未校准」标注。

### 11.4 `ui/graph.js` 修改

- 节点状态由子技能聚合；展开显示子技能；最弱子技能高亮。

---

## 12. 错误处理与日志

| 场景 | 处理 |
| --- | --- |
| 沙箱超时/崩溃 | 该题 `timeout`/`runtime_error`，不写证据为正确；记录 `attempts` 摘要 |
| 沙箱被拦截 | `blocked`，返回原因；不执行代码 |
| 生成器无未见变式 | 理论上不会；返回 409 `formal_items_seen` 并提示练习 |
| 模型更新异常 | 事务回滚，不写半截状态 |
| 矫正轮次超限 | `escalated`，报告建议人工介入 |
| 旧快照评分版本不可用 | 409 `rubric_unavailable`，保留原卷 |

服务日志不记录口令、Cookie、代码原文与导出内容；`attempts` 只存摘要与状态。
