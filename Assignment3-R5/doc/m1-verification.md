# M1 本机演示与验证记录

2026 年 12 月 27 日 · V0.1 · [启动步骤](../prototype/README.md) · [M1 验收范围](12-roadmap.md#milestones) · [样本约定](v0.1-implementation-plan.md#fixtures)

## 已实现

本机学习者可直接登录、恢复本人会话、查看工作台和退出。learner 没有档案、目标和学习记录。planner 有两个预置目标、五个任务和四条前置关系。两条目标共用的读表任务只对应一条学习记录。练习素材页提供四个可下载的 ZIP 包。

| 入口 | M1 行为 |
| --- | --- |
| POST /api/v1/auth/session | 检查来源、网页请求头和账号密码。成功返回当前账号和会话绑定的 CSRF 令牌 |
| GET /api/v1/auth/session | 复查有效期、撤销状态、账号状态和会话代数，刷新页面可恢复本人状态 |
| DELETE /api/v1/auth/session | 校验来源与 CSRF 令牌，撤销当前会话并清除浏览器 Cookie |
| GET /api/v1/workspace | 从登录会话取账号，返回本人目标和最近一条记录。可传 day 限定最近记录的截止日 |

原型使用单进程登录限频，每分钟最多 20 次尝试。登录 Cookie 仅供回环 HTTP 使用，固定有效期 7 天，设置 HttpOnly 和 SameSite=Lax。数据库只存令牌摘要。前端在内存中保存 CSRF 令牌。退出或换号时清空工作台，并通知同一浏览器的其他标签页重新读取当前会话。正式部署的 HTTPS、管理和审计不在本轮范围内。

## 复现环境

| 组件 | 本次实测 |
| --- | --- |
| 主机 | Windows PowerShell，Docker Engine 29.6.2，Compose 5.3.1 |
| 前端 | Node.js 24.16.0，npm 11.13.0，Vue 3.5.48，TypeScript 5.9.3，Vite 7.3.8。见 [package-lock.json](https://github.com/gjdhsvsv/skillpath/blob/main/frontend/package-lock.json) |
| 后端 | Python 3.12.7，uv 0.14.0，FastAPI 0.168.5，SQLAlchemy 2.0.59，psycopg 3.3.11，Alembic 1.20.1。见 [uv.lock](https://github.com/gjdhsvsv/skillpath/blob/main/backend/uv.lock) |
| 数据库 | PostgreSQL 17.12，镜像摘要固定在 [compose.yaml](https://github.com/gjdhsvsv/skillpath/blob/main/compose.yaml)。迁移版本为 [0001_workspace](https://github.com/gjdhsvsv/skillpath/blob/main/backend/migrations/versions/0001_workspace.py) |

首次使用三个空卷，各运行两次初始化。每个环境分别创建账号凭据目录、数据库、Docker 项目和数据卷。两次计数一致。

| 数据库 | 账号 | 目标 | 任务 | 学习记录 | 知识点 | 资源 | 章节 | 模板 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| skillpath_demo_v01 | 2 | 2 | 5 | 1 | 8 | 4 | 10 | 1 |
| skillpath_dev | 0 | 0 | 0 | 0 | 8 | 4 | 10 | 1 |
| skillpath_test | 0 | 0 | 0 | 0 | 8 | 4 | 10 | 1 |

[初始化程序](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/manage.py)在同一数据库事务内取得部署锁、迁移并检查数据包版本和摘要。重复导入相同内容会跳过，同名包发生变化时停止并要求复核。运行账号只有读取和写入会话所需的权限。仅 demo 可以使用 `--sample prototype`。独立测试创建随机用户，结束时只清理自己创建的记录。

## 验证证据

按 [README](../prototype/README.md) 执行测试。浏览器回归使用本机演示服务，数据库集成测试使用独立测试库。

| 检查 | 结果 |
| --- | --- |
| [后端认证与隔离](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_auth.py) | 10 项通过。包括匿名与无效凭据、来源和 CSRF 校验、过期与撤销、越权参数、跨账号关联拒绝、重复初始化与环境隔离 |
| [素材与本地候选](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_materials.py) | 5 项通过。包括图引用、环路、候选可编辑、错误输入、同版本篡改和 Excel 明细复算 |
| [前端状态](https://github.com/gjdhsvsv/skillpath/blob/main/frontend/src/store.test.ts) | 4 项通过。旧请求迟到、账号不匹配、退出断网和匿名首次进入 |
| [Chrome 回归](https://github.com/gjdhsvsv/skillpath/blob/main/frontend/e2e/workspace.spec.ts) | 3 项通过。键盘登录、刷新、下载 4 个 ZIP、退出后后退、两个独立浏览器上下文和同浏览器换号。390 × 844 为窄屏模拟 |
| 静态检查 | Ruff、Pyright、vue-tsc 与 Vite 构建通过。npm audit 本次返回 0 项 |
| 重启 | 保留两个会话，重启演示数据库、API 和网页，再调用会话与工作台接口。两个账号的标识和数据均与重启前一致，退出再登录生成新令牌 |
| 干净目录 | 在临时目录仅复制源码、配置模板与锁文件，复用独立测试库。重新创建虚拟环境并执行 npm ci 后，静态检查、15 项后端测试、4 项前端测试、构建和练习包生成全部通过 |

### 月报材料清单

[知识点](https://github.com/gjdhsvsv/skillpath/blob/main/data/seed/python/topics.json) · [前置关系](https://github.com/gjdhsvsv/skillpath/blob/main/data/seed/python/dependencies.json) · [资源](https://github.com/gjdhsvsv/skillpath/blob/main/data/seed/python/resources.json) · [章节及估时](https://github.com/gjdhsvsv/skillpath/blob/main/data/seed/python/resource-items.json) · [覆盖与练习](https://github.com/gjdhsvsv/skillpath/blob/main/data/seed/python/mappings.json) · [四阶段模板](https://github.com/gjdhsvsv/skillpath/blob/main/data/seed/python/goals.json)

2026 年 12 月 27 日核对官方页面与章节。以下资料作为本机预览载入，状态为 preview。**仍需人工复核教学适配性与估时，正式发布尚未完成。** 可在 backend 目录执行 `uv run --locked python -m app.manage check-seed` 查看章节地址。M1 不向学习者自动推荐这些资料。

| 阶段 | 可复核的来源 | 配套练习 |
| --- | --- | --- |
| 读取工作表 | [Python 目录匹配](https://docs.python.org/zh-cn/3.12/library/pathlib.html#pathlib.Path.glob)、[pandas 读写教程](https://pandas.pydata.org/docs/getting_started/intro_tutorials/02_read_write.html)、[读取 Excel 参数](https://pandas.pydata.org/docs/reference/api/pandas.read_excel.html)、[openpyxl 加载工作簿](https://openpyxl.readthedocs.io/en/stable/tutorial.html#loading-from-a-file) | 找到输入文件，说明每家门店的表头和行数 |
| 统一字段 | [Python 字典](https://docs.python.org/zh-cn/3.12/tutorial/datastructures.html#dictionaries)、[修改列名](https://pandas.pydata.org/docs/reference/api/pandas.DataFrame.rename.html)、[选择指定列](https://pandas.pydata.org/docs/getting_started/intro_tutorials/03_subset_data.html) | 同义字段映射后按列名取数 |
| 合并与核对 | [拼接明细](https://pandas.pydata.org/docs/reference/api/pandas.concat.html)、[分组与聚合](https://pandas.pydata.org/docs/getting_started/intro_tutorials/06_calculate_statistics.html) | 合并全部工作簿，核对行数、门店归属与总额 |
| 写出与复用 | [pandas 读写教程](https://pandas.pydata.org/docs/getting_started/intro_tutorials/02_read_write.html)、[写出 Excel 参数](https://pandas.pydata.org/docs/reference/api/pandas.DataFrame.to_excel.html) | 写入输入目录外，新增门店后用同一脚本重跑 |

[输入文件生成器](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/exercises.py)只生成工作簿。验收侧核验跟练 3 行共 250，打乱列顺序和改名两组分别为 4 行共 200，追加丙店 35 后合计 5 行共 235。此结果验证输入数据，学习者能否独立迁移仍需 P4 试验。

## 未覆盖与后续

- M2 复用[合成目标输入](https://github.com/gjdhsvsv/skillpath/blob/main/data/test/goal.json)和[可编辑候选](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/goal_candidate.py)，补目标草稿、模板预览、材料选择与本人确认。M1 没有外部模型调用、模型密钥或后台 Worker。
- [D04 样本](https://github.com/gjdhsvsv/skillpath/blob/main/data/demo/prototype.json)保存固定周、周三锁定与依赖，M1 只展示目标、任务进度和学习记录。日历、锁定与改期行为在 M3 验证。
- M4 处理计时中单独保存位置、异常返回先核时再切换、跨日记录按开始时的本地日期归属，以及暂停整项时过滤范围不一致的短步骤。真机访问与完整兼容性另验。
