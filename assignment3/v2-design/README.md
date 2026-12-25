# SkillPath 2.0 · Assignment 3 设计文档

第 33 组 · 系统分析与设计 · 2026-12-25

本目录在原有 SRS v2.0、Assignment 2 设计报告、`assignment3/README.md` 的 Refined Design 基础上，加入 **A+B 方案**（模型驱动的自适应引擎 + 程序化出题与代码沙箱），形成一套完整的系统设计文档。

> 原有设计文件位置（仓库根目录）：`31小组_SkillPath_SRS.docx`、`31小组_SkillPath_Assignment2_设计报告.docx`、`assignment3/README.md`、`models/`、`models/phase2/`。本目录 `assignment3/v2-design/` 是新增的增量设计，不改写仓库内原文件。

---

## 1. 项目是什么

**SkillPath** 是一个自适应的 Python 入门学习助手：24 个知识点组成有前置依赖的知识树，学习者设定目标与空闲时间，系统生成学习计划，用可追溯的测验证据判断掌握度、安排间隔复习、生成月度报告，并管理账户数据权利。

**2.0 版本的目标**：把原型的「规则排程 + 固定题库」升级为「**概率模型 + 程序化变式题 + 代码判分 + 错因矫正闭环 + 即时反馈**」，让系统同时做到**测得准**和**教得动**。

### 相对原型的核心变化

| 维度 | 原型（1.x） | 2.0（本设计） |
| --- | --- | --- |
| 知识建模 | 24 个知识点，3 道固定题 | 拆成约 40 个子技能（`skills.json`），按子技能建模 |
| 题库 | K09/K10 各 2 套固定卷，发过即耗尽 | 模板 + 随机 seed 程序化生成，同构变式无限，正式卷只用未见指纹 |
| 题型 | 短答（写输出） | 写输出 / 补全代码 / 找错改错 / 写函数（沙箱判分）/ 迁移应用 |
| 掌握度 | 手写阈值：3 天窗口、≥2 天、≥80%、最新 ≥2/3 | BKT 后验概率 `P ≥ 0.85` + 独立成功条件 |
| 复习排程 | 固定 1/3/7/14 天 | FSRS-lite 幂律遗忘模型，按 `R=0.9` 定下次到期 |
| 错因处理 | 一道针对性练习 | 微讲解 → 2–3 道变式 → 新题复测 → 未过再来一轮（最多 2 轮） |
| 反馈时机 | 月度报告 | 交卷即给逐题测试结果、错因、讲解、下一步 |
| 代码执行 | 无 | AST 白名单 + 独立子进程 + 资源限制 + audit hook |

**保持不变**：证据分类（即时/延迟/练习/缺测）、首交幂等与快照冻结、正式/练习分母分离、封账不改写、账户生命周期（分用途授权、导出、删除预览、7 天注销）、备份恢复与独立账本、SQLite 单实例架构、在线模型调用为零。

---

## 2. 文档索引

| 文件 | 内容 |
| --- | --- |
| [SRS.md](SRS.md) | 软件需求规格说明：范围、角色、功能需求（继承 + 新增）、非功能需求、业务规则、验收标准 |
| [architecture.md](architecture.md) | 系统架构设计：分层架构、模块职责、核心时序、部署拓扑、关键决策 |
| [interface-design.md](interface-design.md) | 接口 / API 设计：端点表、请求响应、错误契约、幂等与并发、兼容策略 |
| [database-design.md](database-design.md) | 数据库设计：SQLite 表、档案 JSON 结构、状态机字段、版本与迁移、备份 |
| [module-design.md](module-design.md) | 模块详细设计：子技能、题目生成器、沙箱、BKT/FSRS 模型、矫正闭环、前端模块 |
| [test-plan.md](test-plan.md) | 测试计划与测试用例：分层策略、用例表、性能与安全测试、学习效果评估、退出标准 |
| [deployment.md](deployment.md) | 部署与运行说明：环境要求、启动模式、配置、沙箱前置、HTTPS 代理、备份恢复、排障 |
| [README.md](README.md) | 本文件：项目说明、安装与运行方式、目录结构 |

---

## 3. 安装

**必需**：Python 3.10 或更高版本（仅标准库，无第三方依赖）。

```powershell
py -3 --version        # 确认 >= 3.10
```

**可选**（仅部分测试/工具需要）：

| 依赖 | 用途 |
| --- | --- |
| `jsonschema>=4.18,<5` | 计划候选 JSON Schema 校验（`check_candidate_adapter.py`） |
| Node.js | 旧版 `validation/check_prototype_script.cjs`、PPT 构建脚本 |
| Chrome + Python `playwright` | 浏览器回归（`check_learning_ui.py` 等） |
| OpenSSL（Git for Windows 自带） | 本机 HTTPS 代理演练（`check_public_origin.py`） |
| FFmpeg | 重录演示视频（`assignment3/record_demo.py`） |

沙箱**不需要** Docker 或外部服务，只用 Python 子进程和标准库（见 [deployment.md](deployment.md)）。

---

## 4. 运行方式

以下命令在仓库根目录执行（本设计文档位于 `assignment3/v2-design/`，代码改动落在仓库内）。

### 4.1 原有模式（保持兼容）

| 命令 | 用途 |
| --- | --- |
| `.\start-skillpath.cmd` | 单档案演示（K09/K10 正式题组），数据在 `~/.skillpath-demo/group33-poc.sqlite3` |
| `.\start-skillpath.cmd fresh` | 临时新演示库 |
| `.\start-skillpath.cmd learner` | 空白学习档案，从 K01 起步 |
| `py -3 -B design/demo_server.py --db <path> [--port 8765] [--open-browser]` | 手动启动 |
| `py -3 -B design/demo_server.py --multi-pilot --deletion-log <账本> --db <库> --invite <name>` | 受邀多账户（先邀请再启动） |
| `py -3 -B design/demo_server.py --multi-pilot --deletion-log <账本> --db <库> --public-origin https://host` | 同机 HTTPS 代理目标 |

### 4.2 新增 coach 模式（A+B）

```powershell
# 单档案教练模式：K09/K10 子技能 + 程序化出题 + 沙箱 + BKT/FSRS + 矫正闭环
py -3 -B design/demo_server.py --coach --db "$env:TEMP\skillpath-coach.sqlite3" --open-browser

# 空白学习者从 K01 开始（子技能 + 脚手架 L0→L4）
py -3 -B design/demo_server.py --coach --learner --db "$env:TEMP\skillpath-coach-learner.sqlite3" --open-browser

# 禁用沙箱（自动降级为短答判分，用于无子进程权限的环境）
set SKILLPATH_SANDBOX=off
py -3 -B design/demo_server.py --coach --db "$env:TEMP\skillpath-coach.sqlite3"
```

浏览器打开 `http://127.0.0.1:8765/`。默认只监听 `127.0.0.1`，按 Ctrl+C 停止。

### 4.3 验证

```powershell
.\verify-skillpath.cmd                       # 原有 55 项专项
py -3 -B validation/check_learning_flow.py   # 原有 5 套回归（73 项）
py -3 -B validation/check_coach.py           # 新增：生成器 / 模型 / 矫正闭环
py -3 -B validation/check_sandbox.py         # 新增：沙箱安全与判分
py -3 -B validation/check_coach_api.py       # 新增：coach 模式 HTTP 端到端
node validation/check_prototype_script.cjs   # 旧版原型脚本
```

> `check_coach.py`、`check_sandbox.py`、`check_coach_api.py` 是 2.0 计划新增的测试脚本，详见 [test-plan.md](test-plan.md)。在实现完成前这些命令会报文件不存在。

---

## 5. 建议的目录结构（实现后）

```
skillpath-srs/（仓库根目录）
├── design/
│   ├── demo_server.py          # HTTP 路由 / 会话 / 事务外壳 / 沙箱调度
│   ├── demo_workflows.py       # 发卷 / 交卷 / 计划 / 资格（接入生成器与模型）
│   ├── demo_data.py            # 课程与样例档案（新增 coach seed）
│   ├── demo_lifecycle.py       # 导出 / 封账 / 删除 / 注销
│   ├── knowledge_tracking.py   # 证据投影 / 月报（保留，新增 skill_projection）
│   ├── pilot_questions.py      # v1/v2 短答判分（保留）
│   ├── pilot_auth.py           # 邀请账户与 Cookie 会话（不变）
│   ├── pilot_recovery.py       # 备份 / 恢复 / 删除账本（不变）
│   ├── quiz_storage.py         # 已评分答卷分页（不变）
│   ├── reference_rules.py      # 旧规则参考（保留为兼容/回放基线）
│   ├── skills.json             # 新增：子技能定义
│   ├── item_generators.py      # 新增：题目模板与生成器
│   ├── sandbox.py              # 新增：受限执行与判分
│   ├── mastery_model.py        # 新增：BKT + FSRS-lite
│   ├── remediation.py          # 新增：错因矫正状态机
│   └── curriculum.json / resources.json / ...
├── ui/
│   ├── index.html / app.js / graph.js / learning-report.js / account.js
│   ├── quiz-editor.js          # 新增：代码编辑器与运行结果
│   └── skillpath.css / phase2.css
├── validation/                 # 原有 27 个脚本 + 新增 check_coach*.py / check_sandbox.py
└── assignment3/                # 原有提交材料（PPT、视频、验收记录）+ v2-design/（本设计文档）
```

本目录 `assignment3/v2-design/` 只放 2.0 的设计文档，不复制代码。

---

## 6. 设计文档阅读顺序

1. 先看 [SRS.md](SRS.md) 了解需求与边界。
2. 再看 [architecture.md](architecture.md) 了解整体结构和关键流程。
3. 接口和存储细节看 [interface-design.md](interface-design.md) 与 [database-design.md](database-design.md)。
4. 实现细节看 [module-design.md](module-design.md)。
5. 如何验证看 [test-plan.md](test-plan.md)，如何跑起来看 [deployment.md](deployment.md)。

---

## 7. 边界与声明

- 本设计是**增量方案**，未修改仓库代码；`check_coach*.py`、`sandbox.py` 等是实现阶段的新增文件。
- 所有数据为本地合成数据；没有真人试用结果，没有学习效果实证，没有在线模型调用。
- 沙箱是**课程本机级别**的隔离，不是生产级多租户沙箱；不得暴露到公网。
- 阈值（0.85、0.9、24 小时等）是工程默认值，需在真实作答数据上校准；未校准前在界面标注。
- 原 `demo` / `learner` / `multi-pilot` 模式、已封账月报、v1/v2 判分规则全部保留，不重写历史。
