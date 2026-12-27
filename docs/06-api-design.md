# SkillPath API 接口设计

| 文档属性 | 内容 |
| --- | --- |
| 设计基线 | V1.0 · 2026 年 12 月 27 日 · 第六阶段 |
| 上游依据 | [产品设计](01-product-design.md) · [需求与验收](02-SRS.md) · [系统架构](03-architecture.md) · [模块详细设计](04-module-design.md) · [数据库设计](05-database-design.md) |
| 使用对象 | Vue 前端、FastAPI 后端、测试人员和课程评审 |
| 状态 | 原型接口见 [M2](#m2)、[M3](#m3)、[M4](#m4) 和 [M5 本机回归](#m5)。[M4 本地验证](m4-verification.md#证据位置)保留该阶段结果。[原型覆盖盘点](v0.1-coverage.md)列出 V1.0 完整接口与当前实现的差距。 |

**阅读索引**　[调用约定](#contract) · [会话与权限](#access) · [幂等与并发](#writes) · [接口目录](#catalog) · [关键交互](#examples) · [后台与流式响应](#async) · [断网与错误](#recovery) · [验收](#verification)

## 1. 调用约定 <a id="contract"></a>

学习者结束一次读表练习时，界面只需提交一次反馈。Web 在一个事务中保存学习记录、更新任务并按授权登记分析作业，提交成功就返回记录。模型分析完成后再提供建议。**“本次学习已保存”和“分析建议可查看”是两个独立结果。**

| 用户操作 | 调用方式 | 何时算成功 |
| --- | --- | --- |
| 打开首页、继续学习、查询计划 | 普通 HTTP 请求 | 返回本人有权查看的当前数据 |
| 结束活动、手工补录、保存日志 | 普通 HTTP 写入，带幂等键 | 服务端已提交业务事务，返回正式对象标识 |
| 提交长分析、生成报告 | HTTP 提交后短期轮询 | 202 只表示已受理。状态为 succeeded 后才读取结果 |
| 主动与 AI 交谈 | 增强功能启用后用 SSE 接收增量内容 | 收到完成事件。任何正式变更仍要单独提交 |
| 重新打开页面 | 重新查询会话、草稿和作业 | 以服务端最后一次成功保存的内容为准 |

### 1.1 地址、格式和版本

- 浏览器通过同源前缀 `/api/v1` 访问。开发期由 Vite 代理，演示和正式环境由 Nginx 转发。目录中的路径均省略此前缀。Worker 与业务模块沿用[内部接口](04-module-design.md#modules)，没有给浏览器调用的数据库、队列领取或直接模型代理端点。
- JSON 使用 UTF-8 和 snake_case。请求体发送 `Content-Type: application/json`。例外为无正文响应、流式事件和导出文件。新增可选字段仍属 v1。删除字段、改变单位或改变既有业务含义需要新主版本及迁移说明。
- 对外 ID 统一使用不透明字符串。示例中的前缀只为便于阅读，客户端原样回传。后端根据资源类型解析标识并校验归属，禁止直接返回数据库行、密码哈希、会话摘要、内部租约或模型密钥。
- 业务时刻用含时区的 ISO 8601 字符串，日期用 YYYY-MM-DD。周起点为用户所在地的周一。查询日期范围使用含起点、不含终点的 start_day 和 end_day，[M3 周日历](#m3)的 end_day 包含当周周日。作息规则的生效日期 start_date、end_date 均包含当日，区间时刻前闭后开。
- 实际用时用 duration_sec，计划估时与预算字段以 _min 结尾。未知时长返回 null，统计同时给出 unknown_count。金额用十进制字符串并注明币种。PATCH 未传字段保持原值，显式 null 只允许清空可选字段。拒绝未知写入字段。
- FastAPI 使用独立的请求模型与响应模型。实现阶段从路由和 Pydantic 模型生成 OpenAPI，目标地址为 `/api/v1/openapi.json`，交互文档为 `/api/v1/docs`。开发与测试环境开放，正式环境默认关闭或仅允许管理访问。路径和开放策略属于项目配置，参考 [FastAPI 的 OpenAPI 说明](https://fastapi.tiangolo.com/tutorial/first-steps/#openapi)。

### 1.2 响应和分页

每次 HTTP 尝试都有独立的 X-Request-ID，服务端生成并回传，和 JSON 中的 trace_id 一致。JSON 成功响应带 data 和 trace_id，可选 meta。普通列表的 data 为数组，[M3 周计划列表](#m3)将数组放在 data.plans，以便一并返回输入修订号。新建返回 201。存在可单独读取的新资源时附 Location，异步受理返回 202、作业地址与建议轮询间隔。204 不带 JSON 正文，追踪号仍在响应头。私有响应使用 Cache-Control: no-store。

普通列表采用 page 和 page_size，页码从 1 开始，默认每页 20 条，上限 100 条。连续记录、活动与审计采用 cursor 和 limit，默认 20、上限 100，按时间与标识稳定排序。游标绑定用户、排序和筛选条件，只能沿用同一查询。next_cursor 为 null 表示结束。以上数量为首版建议默认值，后续通过负载验证。

以下是 `GET /api/v1/records?limit=1` 的响应示例。

```json
{
  "data": [
    {"id": "rec_A", "local_day": "2026-12-21", "duration_sec": 1800, "goal_ids": ["g_sales", "g_monthly"]}
  ],
  "meta": {"next_cursor": null, "has_more": false},
  "trace_id": "tr_list"
}
```

### 1.3 通用输入校验

标识必须属于路径指定的对象类型。标题建议限制在 1～200 个字符，单篇日志或笔记正文上限暂定 20,000 个字符，批量导入预览每次最多 100 项，超出时提示分批。时长为非负整数，任务估时为正整数，预算与可用时段分别校验。拒绝无效日期、时区、枚举、越权字段和不存在的引用。错误结构见[第 7 节](#recovery)。

## 2. 会话、身份和权限 <a id="access"></a>

### 2.1 登录和请求保护

1. 注册、登录和注销撤销入口使用同源 JSON 请求，要求自定义头 X-SkillPath-Client: web。服务端按可信站点配置检查 Origin，缺失时核验 Referer 的来源。无法核验或来源不符时拒绝。禁止任意来源携凭据跨域访问。GET 不改变业务状态。
2. 登录成功创建新的服务端 Session，正式环境使用 `__Host-skillpath` Cookie，设置 Secure、HttpOnly、SameSite=Lax、Path=/，不设置 Domain。前端不保存会话凭据到浏览器持久存储。服务端只保存会话令牌摘要并检查过期、撤销、账号状态与会话代数。参考 [OWASP 会话管理指南](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)。
3. 登录成功和查询本人登录状态时返回绑定当前会话的 csrf_token，前端仅在内存中保存。所有携登录会话的 POST、PUT、PATCH、DELETE 请求额外发送 X-CSRF-Token，服务端验证来源与令牌。令牌不进入 URL、审计或错误正文。参考 [OWASP 的 CSRF 防护指南](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)。
4. 换密、管理员重置、账号禁用或确认注销使旧登录会话失效。退出登录只结束登录会话，学习会话由本人决定如何结算。重新登录后重新获取 CSRF 令牌，不能把上一账号的待提交内容发送给新账号。
5. 正式部署使用 HTTPS。仅本机开发或离线演示允许通过回环地址使用独立的开发 Cookie 名称和对应配置。开发配置不能带入在线环境。

<a id="m3-session"></a>**M3 网页读取本人数据。** 已登录网页在请求本人数据的 GET 中也携带内存中现有的 X-CSRF-Token。若该令牌与当前 Cookie 对应的会话不匹配，服务端返回 403 CSRF_INVALID，网页通过 GET /auth/session 核验当前登录。该会话查询无需 X-CSRF-Token。这样可以识别另一标签页换号后仍在使用旧令牌的页面。原有写请求、来源和对象权限检查保持不变。

### 2.2 授权顺序

| 请求范围 | 检查内容 | 拒绝时的行为 |
| --- | --- | --- |
| 匿名入口 | 可信来源、参数与分类频率限制。注册只接受学习者身份 | 凭据错误使用统一提示，邀请码失效或额度用尽不建号 |
| 本人数据 | 由会话确定账号，按对象归属和操作权限检查所有关联 ID | 对不可见的私人对象统一返回 404，不透露其存在 |
| 公共资料 | 普通查询只查已发布且可见的内容，私人资源仅对本人开放 | 下架内容退出新推荐，原历史只返回允许保留的快照 |
| 管理操作 | 管理员角色和指定操作，敏感操作重新验证身份 | 普通账号调用管理接口返回 403。管理员也不能翻阅他人的私人记录 |
| AI 与群体统计 | 系统开关、具体用途和数据类别分别检查。群体统计独立授权且默认关闭 | 未授权不出站、不纳入新汇总。关闭 AI 仍可使用手工和规则功能 |

需要重新验证的请求携带当前操作者自己的 current_password，仅在请求体中传输并立即校验。管理员重置他人密码前还需完成人工身份核验。服务端过滤日志中的请求正文、Cookie、密钥、令牌和私人原文，错误只回传安全信息与追踪号。

## 3. 重复请求与版本冲突 <a id="writes"></a>

### 3.1 请求标识解决重复提交

第 4 节标记 **K** 的请求必须提交 `Idempotency-Key`，值为客户端为一次业务操作生成的 UUID。同一操作的重试保持原键、路径、业务内容和版本条件不变。[困难反馈重试](#m5)可以将入队条件收紧为仅本机保存。修改业务内容或刷新候选后重新提交使用新键。X-Request-ID 只用于追踪每次尝试。

1. 先核验当前身份、CSRF、对象访问范围和敏感操作条件，再按主体、操作和幂等键查找[请求去重记录](05-database-design.md#g7)。未登录注册使用独立注册上下文。输入指纹包含业务参数和版本条件，排除明文凭据及每次变化的追踪号。[M5 提交困难](#m5)的 review_auth_rev 仅用于判断是否自动入队，不计入业务幂等指纹。
2. 同一键和相同输入已经成功时，重新检查结果的可见性，返回原业务对象或既有作业引用，响应头增加 Idempotency-Replayed: true。重放先于对新写入的版本比较，防止上次成功写入本身造成冲突。结果已删除或无权查看时不恢复对象、不重发外部调用。
3. 同键不同输入返回 409 IDEMPOTENCY_MISMATCH。原请求仍在处理时返回 409 REQUEST_IN_PROGRESS，附 Retry-After。业务事实、去重结果及必要作业同一事务提交。明确回滚后允许按原键重试。
4. 建议保留请求键至少 24 小时，超出后应先核对当前结果。单会话唯一结算、补录 origin_key、日志提取条目、计划候选、邀请码和发布状态继续受业务约束保护。涉及计费且结果未知的请求先查状态，不自动重发。

### 3.2 版本条件解决多人或多窗口修改

- **V** 表示编辑同一资源。读取单个可编辑资源时返回强 ETag。PATCH、覆盖式 PUT 或 DELETE 以 If-Match 原样回传。首次创建指定地址的草稿、档案或配置使用 `If-None-Match: *`。未提供必需条件返回 428，已有版本不符返回 412 VERSION_MISMATCH。客户端保留本地编辑，展示服务端新版本供比较。版本条件遵循 [RFC 9110 的 If-Match 语义](https://www.rfc-editor.org/rfc/rfc9110.html#section-13.1.1)。
- **B** 表示跨对象业务命令。请求携带表中列明的基准版本或已绑定版本的候选标识。创建目标时仅从草稿提交需要此校验。服务端在同一事务内复核当前状态和约束，过期时返回 409 及重新查询方式。不能把旧决定套在新候选上。
- 同一写请求可同时要求 K 与 V 或 K 与 B。对已受理作业的重放只返回原作业，不能触发第二次分析。对撤权、注销、销毁、修改凭据等敏感动作，前端不得在结果未知时静默重放。

## 4. 接口目录 <a id="catalog"></a>

[账号与档案](#api1) · [目标与知识](#api2) · [推荐与计划](#api3) · [学习执行](#api4) · [分析与数据权利](#api5) · [系统管理](#api6) · [增强能力](#api7)

读表时，K 表示必传幂等键，V 表示 HTTP 版本条件，B 表示业务基准校验，横线表示没有这三类附加条件。通用登录、授权、来源校验与 CSRF 规则始终适用。问号表示可选字段。GET 的筛选条件放在查询串，其余字段默认放在 JSON 正文，路径参数在花括号中。所有写入都只接受所属操作允许的字段。

<a id="m2"></a>**V0.1 M2 从草稿到已确认路线。** 下表说明[月报原型](v0.1-implementation-plan.md#scope)当前接口。第 4.1～4.9 节列出完整首版设计，按 [SRS 的 M 项](02-SRS.md#functional)验收。

| 操作 | 当前请求与结果 |
| --- | --- |
| 找回[目标草稿](../backend/app/drafts.py) | GET /drafts?kind=goal 仅列本人摘要，limit 默认 20，范围 1～100。meta.has_more 为真时将 next_cursor 原样作为 cursor 传回，末页为 null，格式错误返回 422。按保存时间和 UUID 倒序，游标保留末条的两项值，删除该行后仍可续查。读写与放弃用 /drafts/goal/{key}，见[草稿提交](#recovery)。 |
| [预览目标](../backend/app/goals.py) | GET /domains 提供 Python 月报预设和可跳过的基础。POST /goal-previews 传 template_id=excel-monthly、description 或 title，本地试算。匹配后返回 goal（kind=project）、四阶段 plan 和 input_revision。未匹配时返回追问 missing，计划和修订号均为 null。 |
| [规则选材](../backend/app/route_planner.py) | 预览返回 goal.options，提交时把各选项放到请求顶层。known_topic_ids 表示已有基础，language、free_only 限定范围，preferred_language、session_min 影响排序。selected_resources 按阶段序号指定主选，如 `{"4":"pandas-api"}`。先保证必练覆盖，必要时列补充章节。 |
| 保存目标 | POST /goals（KB）带标题、目标字段和选项。从草稿创建时成对传 source_ref、source_version。无效知识点或阶段主选返回 422 INVALID_REFERENCE，保留草稿。仅缺材料仍可创建 pending 目标。 |
| 查看阶段推荐 | POST /recommendations（K）传 scene=stage 和 goal_id。按目标已有选项返回 items（主选、备选、理由等）和 gaps。另见 [M4 碎片推荐](#m4)。 |
| [预览与确认路线](../backend/app/routes.py) | POST /goals/{id}/route-previews 带 goal_version 和选项。POST /goals/{id}/routes（KB）回传相同选项与 input_revision。服务端按目标内容、版本和计划（含任务依赖）复算修订号。与初次预览一致时可直接确认。修订不符返回 409 PLAN_STALE，仍有缺口返回 409 MATERIAL_GAP。成功返回 201，目标转为 active。 |
| 重开路线 | GET /goals/{id}/route 返回 goal_id 和已保存的 stages。各阶段的 steps 含 task_id、state、reason 和 material（章节标识、标题、链接等）。读取时复核章节，失效时 material 为 null，保留任务，不重新排名。未确认或不可见返回 404。 |

选材仅限 [M1 清单](m1-verification.md)中已复核的 4 份资料、10 个章节，供本机演示推荐。除 published 状态外，还要核对资料、章节及知识映射。可选的[同步目标解析](#m2-parse)与本地预览分开。

<a id="m3"></a>**V0.1 M3 日历与周计划。** 20 项 PostgreSQL 计划接口测试通过，已计入 pytest 全量。见 [P3 回放](m3-verification.md#p3-回放)和[第二轮 Chrome 验证](09-ui-design.md#m3)。[跨周复验](m3-verification.md#缺陷与复验)中，多级前置失效后，后周新预览不再排入受阻任务。后周已有确认计划时，保留原安排，日历提示冲突。重放已失效的时间保存请求也会返回冲突。

沿用 /api/v1 和 Result 响应格式。下表列出成功响应的 data。仅可操作本人数据，过去周只读。已登录网页按[会话校验规则](#m3-session)在下列 GET 和 POST 请求中携带 X-CSRF-Token，POST 另带 Idempotency-Key。周一起算，普通账号使用服务端真实时间。D04 合成账号固定在北京时间 2026-12-22 周二 18:00，默认周起点为 2026-12-21。

| 方法与路径 | 输入 | 成功响应和影响 |
| --- | --- | --- |
| GET /calendar | start_day? 为周一，end_day? 为同周周日（含）。省略时取服务端当前周 | 200 Calendar |
| POST /calendar/rules | week_start、input_revision、scope、slots（Slot 数组） | 201 更新后的 Calendar。future 替换从该周起的每周作息，once 替换该周取消清单。传空数组撤销对应设置 |
| POST /plans/previews | week_start、base_plan_id、input_revision | 201 候选 Plan，当前计划不变 |
| POST /plans/{id}/decisions | decision 取 reject 或 confirm，另传 base_plan_id、input_revision | 200 Plan。拒绝保留日历例外和原计划。确认后再查 GET /calendar 取得最新修订号 |
| GET /plans/{id} | 计划 UUID | 200 单个 Plan，跨账号查询返回 404 |
| GET /plans | week_start、view 取 current 或 history | 200 对象，含 input_revision 和 plans（Plan 数组） |

| 数据对象 | 字段与含义 |
| --- | --- |
| Slot | weekday 为 1～7，start_min 为 0～1439，end_min 为 1～1440。同日、左闭右开、结束晚于开始，起止按 30 分钟对齐 |
| Calendar | week_start、today、now_min（周内分钟）、sample_clock（布尔）、timezone、input_revision（整数）、rules（每周作息）、cancelled（本周取消）、slots（合并重叠与相邻时段后扣除取消）。三组时段均为 Slot 数组。另含 available_min、cap_min、current（Plan 或 null）、conflicts（字符串数组） |
| Plan | id（UUID）、week_start、version_no、base_plan_id（UUID，首次可为 null）、input_revision（创建时的整数修订号）、status（candidate、current、history、rejected）、strategy、available_min、cap_min、scheduled_min、conflicts（字符串数组）、items（Entry 数组） |
| Entry | task_id（UUID）、title、goal_titles（字符串数组）、day、start_min（当日分钟，未排时日期和开始分钟均为 null）、minutes、old_day、old_start_min、completed 和 locked（布尔）、change（added、retained、moved、unplaced）、reason、deadline_impact（可为 null） |

保存时间后，用返回的 Calendar.input_revision 和 current.id（无计划时为 null）预览。决定时回传候选的 base_plan_id 和 input_revision。过期返回 409 PLAN_STALE，需刷新后重新预览。确认有硬冲突的候选返回 409 PLAN_CONFLICT。第 4.3 节和第 5.4 节是 V1.0 设计，M3 用 items 中的 change 表达差异。

<a id="m4"></a>**V0.1 M4 学习与续学。** [后端专项](m4-verification.md#证据位置)51 项已计入 pytest 全量。工作台和日历同时开始共享活动，两个请求分别返回 201 和 200，指向同一会话。结算响应丢失后同键重试找回原记录，换键重复结算返回 409。

沿用 /api/v1 和[本人数据读取校验](#m3-session)。成功响应包在 data 内，会话、记录和困难列表用 data.items。所有 POST、PATCH 需 X-CSRF-Token 和 Idempotency-Key。会话 version 冲突返回 409。PATCH 用 If-Match 回传 ETag，不符返回 412。

| 方法与路径 | 请求与结果 |
| --- | --- |
| GET /workspace | 保留原字段。study 含 week_start、duration_sec、record_count、tasks（可学活动）、sessions（运行中或暂停）、difficulties（未解决）。本周统计按唯一记录汇总 |
| GET /study-sessions、GET /study-sessions/{id} | 运行中和暂停的会话列表，或单条 Session |
| POST /study-sessions | task_id、recommendation_id（补学的困难 UUID）二选一。原任务可传 stop_at，新建时可传 item_id 核对材料。整项和短步骤复用原范围，补学按困难去重。新建返回 201，复用运行中或暂停的会话返回 200，另一项正在计时返回 409 SESSION_RUNNING |
| POST /study-sessions/{id}/transitions | version、action（pause、resume、abandon、position）、position?、segment_sec?。position 动作须传位置。保存位置和放弃均不传本段秒数。正常暂停后 resume 不传秒数，仍在计时的会话用 resume 时须核对本段 |
| POST /study-sessions/{id}/finish | version、result（completed、partial、unfinished）、duration_mode?（corrected、estimated、measured）、duration_sec?、remaining_min?（正整数）、position?、feeling?、note?。短步骤仅允许 partial 或 unfinished。201 返回 Record。同键重试复用记录，换键重复结算返回 409 SESSION_ALREADY_SETTLED 和记录引用 |
| GET /records、GET /records/{id} | 列表可选 goal_id、start_day、end_day、limit（默认 30，范围 1～100）。不传日期时跨周取最近记录。单条返回 Record 和 ETag |
| PATCH /records/{id} | 至少传一项 duration_sec、position、remaining_min。仅部分完成的原任务可填或清除剩余估时。返回更新后的 Record 和 ETag。[位置同步](05-database-design.md#m4)保留会话中的手动修改 |
| GET /statistics | 可选 start_day、end_day、goal_id，默认本周。返回 duration_sec、record_count、start_day、end_day 和 days 数组，每天含 day、duration_sec、record_count |
| POST /difficulties | 仅接受本人原练习的 session_id 或 record_id。都不传或一起传均返回 422，即使两者对应同一次学习。已放弃会话或补学返回 409。另传 category（knowledge、environment）、description?。201 返回 Difficulty。[M5](#m5) 增加可选的 review_auth_rev |
| GET /difficulties、GET /difficulties/{id} | Difficulty 列表可按 session_id、record_id、state 筛选。单条返回 Difficulty 和 ETag |
| PATCH /difficulties/{id} | 传 record_id 首次补关联本人同一会话的记录，只递增 version，禁止改绑。或单独传 state=resolved、result?，同时更新 source_version，advice 置空。旧补学建议再开始或恢复返回 409 STATE_CONFLICT，已学时间仍可据实结算 |
| POST /recommendations | 保留 stage，新增 scene=fragment、device（phone、computer）、available_min=15，可选 goal_id、task_id、difficulty_id。返回 items（Activity 数组）和 gaps（字符串数组）。[知识困难补学](08-algorithm-design.md#m4)预计 12 分钟，可无匹配 |

**[计时与结算](../backend/app/study_sessions.py)。** 当前登录会话与本段开始时不同（含同日重登）、本段跨本地日期或超过 4 小时，暂停或继续前须提交本段实学秒数 segment_sec。不得超过本段经过时长，未核对不能直接按计时结算。本人也可修正总时长或采用仍有效的估时。按失效估时结算返回 422。

**[记录与统计](../backend/app/records.py)。** 记录按本地结算日归属，跨日不拆分。日期筛选含 start_day、不含 end_day。省略起始日时取本周一，省略结束日时取起始日后第 7 天。起止日相同或倒置返回 422。两者都省略时，统计取本周，记录列表可跨周。[学习记录页](../frontend/src/RecordsView.vue)请求最近 100 笔，页首用时只汇总本周。

| 后端对象与[前端类型](../frontend/src/study.ts) | 主要返回字段 |
| --- | --- |
| Activity | task_id（UUID）、recommendation_id（UUID 或 null）、title、material（沿用 M2，可空）、completion_rule、device（computer、any）、reason、estimated_min（整项剩余或步骤估时，可空）、estimate_source（initial、user、unknown、position、step）、scope_kind（task、step）、stop_at 和 position（可空字符串）、topic_id、goal_ids |
| Session → Attempt | id（UUID）、state（running、paused、settled、abandoned）、version、task_id、recommendation_id、scope_kind、estimated_min、stop_at、position、title、material、completion_rule、started_at、segment_started_at、segment_sec、elapsed_sec（含当前段）、pauses、record_id |
| Record → Entry | id（UUID）、task_id、session_id、result、duration_sec、duration_mode、position、remaining_min、local_day、title、goal_count、scope_kind、recommendation_id、feeling、note、version、etag |
| Difficulty | id（UUID）、task_id、title、session_id、record_id、category、description、state（open、resolved）、version、source_version、reviewed、advice、resolution、etag。[M5](#m5) 增加 job_id（UUID 或 null） |

见[存储与去重](05-database-design.md#m4)和[学习交互](09-ui-design.md#m4)。第 4.3～4.5 节和第 5 节的完整示例为 V1.0 设计。

### 4.1 账号、登录与个人数据 <a id="api1"></a>

M01、M02。除标记「匿名」的入口外均要求已登录。注销撤销限冷静期内重新验证本人。

| 方法与相对路径 | 条件 | 主要输入 | 成功响应与边界 | 需求 |
| --- | :---: | --- | --- | --- |
| `POST /auth/registrations` | K | 匿名。username、password、invite_code | 201 账号摘要。最后一个名额并发只成功一次 | FR-ACC-01 |
| `POST /auth/session` | — | 匿名。username、password | 200 账号摘要、角色、csrf_token，并设置 Cookie | FR-ACC-02、FR-ACC-05 |
| `GET /auth/session` | — | 当前登录 Cookie，无需 X-CSRF-Token | 200 当前账号、有效角色、csrf_token。过期返回 401 | FR-ACC-02 |
| `DELETE /auth/session` | — | 当前会话 | 204 撤销会话并清除 Cookie | FR-ACC-02 |
| `PUT /me/password` | — | current_password、new_password | 204 旧登录全部失效，要求重新登录 | FR-ACC-02、FR-ACC-03 |
| `GET /me/profile` | — | 本人 | 200 档案、有效偏好、来源及 ETag。尚未建立时返回空视图和 exists=false | FR-ACC-04、FR-DATA-01 |
| `PUT /me/profile` | V | 完整档案，允许跳过背景，首次使用创建条件 | 201 或 200，返回当前档案与 ETag | FR-ACC-04 |
| `GET /me/profile-suggestions` | — | state? | 200 推断、依据、适用范围和状态 | FR-DATA-01 |
| `POST /me/profile-suggestions/{id}/decisions` | KB | version、decision 为 accept、edit、reject 或 delete，修改时附 value | 200 处理结果，确认后更新相应偏好。手动设置优先 | FR-DATA-01 |
| `GET /me/consents` | — | 本人 | 200 服务名称 provider_name、模型 model、用途、数据类别、当前决定、auth_rev 和 ETag。缺失视为未授权，不返回服务地址或密钥 | FR-AI-02、FR-DATA-05 |
| `PUT /me/consents` | V | 完整授权清单，含 purpose、category、allowed。AI 总开关、各用途与群体统计分别控制 | 200 最新清单、auth_rev 与 ETag，撤权立即阻止相关出站 | FR-AI-02、FR-DATA-05 |
| `POST /me/exports` | — | current_password、categories、start_day?、end_day?、include_conversations? | 200 本人数据 ZIP，包含版本清单。按需生成，不缓存 | FR-DATA-02 |
| `POST /me/closure-requests` | K | current_password、confirm=true | 201 受理时间和到期时间，撤销会话并停止正常服务 | FR-DATA-04 |
| `POST /auth/closure-reversals` | — | 匿名。username、password、confirm=true | 204 冷静期内撤销，须重新登录。到期不恢复 | FR-DATA-04 |

### 4.2 目标、知识图谱与资源 <a id="api2"></a>

M03、M04、M05。资源列表默认合并本人资料与有效公共材料。历史记录从学习记录读取快照。

| 方法与相对路径 | 条件 | 主要输入 | 成功响应与边界 | 需求 |
| --- | :---: | --- | --- | --- |
| `GET /goals` | — | state?、page? | 200 本人目标摘要，包含类型、优先级、期限、当前阶段、相应进度与最近学习时间 | FR-GOAL-02 |
| `POST /goal-previews` | — | 目标内容字段（不含草稿引用与版本），resource_id?、known_topic_ids?、route_edits? | 200 只读试算，返回目标摘要、首选材料、理由、阶段、里程碑及缺口。无需已有目标 ID，不写入目标、路线或日程 | FR-GOAL-01、FR-PLAN-01、FR-RES-04 |
| `POST /goals` | KB | title、kind、domain_id、criteria?、deadline?、starting_points?、source_ref?、source_version? | 201 本人确认的目标。来自草稿时成对传入来源与版本，直接创建可省略 | FR-GOAL-01、FR-GOAL-03 |
| `GET /goals/{id}` | — | 目标 ID | 200 目标、起点、完成条件与版本 | FR-GOAL-02 |
| `PATCH /goals/{id}` | KV | 修改标题、优先级、期限、知识要求等 | 200 更新后的目标与受影响的计划提示 | FR-GOAL-02 |
| `POST /goals/{id}/transitions` | KB | version、action 为 pause、resume、complete 或 archive，outcome_ids? | 200 新状态和未来安排影响。达成必须本人决定 | FR-GOAL-02、FR-HELP-03、FR-OUT-01 |
| `DELETE /goals/{id}` | KV | 本人确认移入回收站 | 204 保留独立学习记录和其他目标引用 | FR-GOAL-02、FR-DATA-03 |
| `GET /domains` | — | 可用学习领域 | 200 已发布领域与预设入口 | FR-KG-01、FR-GOAL-01 |
| `GET /knowledge/graph` | — | domain_id 或 goal_id，focus_topic_id? | 200 节点、关系类型、掌握状态和复习标记 | FR-KG-01、FR-KG-02、FR-KG-04 |
| `GET /knowledge/topics/{id}` | — | 公共知识点 ID，goal_id? | 200 前置、后续、本人状态、progress_version、依据和可见资源项 | FR-KG-02、FR-KG-03 |
| `POST /knowledge/topics/{id}/assessments` | KB | progress_version、level、reason、evidence_refs?。首次版本取 0 | 201 本人判断和变化依据。冲突须复核 | FR-KG-03、FR-GOAL-03 |
| `GET /resources` | — | scope?、goal_id?、topic_id?、q?、kind?、language?、difficulty?、max_cost?、page? | 200 可用材料，包含来源、费用与覆盖情况。按目标筛选时包括直接关联的私人材料和已选阶段、任务材料，按资源去重 | FR-RES-01、FR-RES-03 |
| `POST /resources` | K | kind、title、url?、metadata?、items?、goal_ids? | 201 私人资源和本人目标关联。实体书可以没有 URL | FR-RES-01、FR-RES-02、FR-RES-03 |
| `GET /resources/{id}` | — | 可见资源 ID | 200 目录、资源项、知识映射和版本。本人私人资源另含直接关联的 goal_ids | FR-RES-02 |
| `PATCH /resources/{id}` | KV | 本人的元数据、目录项、映射改动、goal_ids?，保留未修改项标识 | 200 资源新版本与直接关联目标列表，未知知识点隔离处理 | FR-RES-03、FR-RES-02 |
| `POST /resources/{id}/deletions` | KB | version、current_password、confirm=true，先查看删除影响 | 204 清理本人私人材料和快照，公共发布另行撤回 | FR-RES-03、FR-DATA-03 |
| `POST /goals/{id}/route-previews` | B | goal_version、resource_id?、known_topic_ids?、route_edits? | 200 阶段、活动、前置风险、换课缺口及 input_revision。未选资源时可先预览 | FR-PLAN-01、FR-RES-05、FR-KG-04 |
| `POST /goals/{id}/routes` | KB | input_revision、selected_resources、确认后的阶段调整与任务选择 | 201 已确认路线和任务引用。首次确认路线时目标进入学习中，可先学后排 | FR-PLAN-01、FR-RES-05 |

**关联私人材料。** POST /resources 可直接带 goal_ids。PATCH /resources/{id} 省略该字段保留现状，传数组替换全部直接关联，空数组解除全部直接关联。核验资源和每个目标归属，任一不可见则整批拒绝。关联与资源版本同时提交。仅归类不更换主课、不创建任务。已用于阶段或任务时，解除归类后仍可在相应路线查看，其来源应与直接关联分开显示。

### 4.3 工作台、推荐、时间与周计划 <a id="api3"></a>

M06、M07、M11。日历、阶段路线和周计划各有独立的变更入口。推荐只提供候选，正式变更由对应模块提交。

| 方法与相对路径 | 条件 | 主要输入 | 成功响应与边界 | 需求 |
| --- | :---: | --- | --- | --- |
| `GET /workspace` | — | day?，默认本人今日 | 200 进行中会话、今日任务、下一步、推荐理由、待查作业与未读提示摘要 | FR-LEARN-01 |
| `GET /goals/{id}/route` | — | 目标 ID | 200 已确认的阶段、里程碑、任务和所选材料。V1.0 另返回 input_revision，M2 从预览取得 | FR-PLAN-01 |
| `GET /tasks/{id}` | — | 活动 ID | 200 目标关联、知识点、完成条件、材料、状态、续学位置、remaining_min 与 estimate_source | FR-PLAN-01、FR-LEARN-02 |
| `POST /recommendations` | K | scene、goal_id?、task_id?、resource_id?、available_min?、device?、environment?、difficulty_id?、exclude_ids? | 200 主选、备选、理由、限制及缺口。碎片项返回 task_id（独立活动用 recommendation_id）、范围、估时及步骤停止位置。无匹配返回空列表和原因 | FR-RES-04、FR-RES-06、FR-PLAN-07、FR-HELP-02 |
| `GET /recommendations` | — | state?、goal_id? | 200 本人保存的待处理建议 | FR-HELP-02 |
| `POST /recommendations/{id}/decisions` | KB | version、decision 为 later、dismiss 或 select | 200 处置结果与后续入口。选中补学或换课仍需预览确认 | FR-HELP-02、FR-RES-05 |
| `GET /calendar` | — | start_day、end_day | 200 作息规则、例外、去重后预算、冲突和 input_revision | FR-PLAN-02、FR-PLAN-03 |
| `POST /calendar/rules` | KB | input_revision、scope、时区、日期范围和时段或日周预算，copy_from_week? | 201 新规则、影响范围与最新修订号。支持复制和单次取消 | FR-PLAN-02、FR-PLAN-03 |
| `GET /calendar/rules/{id}` | — | 本人时间规则 | 200 生效区间、时区、时段或预算及 ETag | FR-PLAN-02、FR-PLAN-03 |
| `PATCH /calendar/rules/{id}` | KV | scope 为 once、range 或 future，日期与新规则 | 200 生效范围和新修订号。原正式计划可能存在待处理冲突 | FR-PLAN-03 |
| `DELETE /calendar/rules/{id}` | KV | 只删除指定规则。取消单个时段用单次例外 | 204 受影响的周重新计算可用时间 | FR-PLAN-03 |
| `GET /plans` | — | week_start、view 为 current 或 history | 200 当前周安排或历史列表及 input_revision。无计划时允许空 | FR-PLAN-04、FR-PLAN-06 |
| `POST /plans/previews` | KB | week_start、input_revision、base_plan_id、restore_from_id?、lock_changes?、adjustments? | 201 候选、差异、未排项、期限影响。首份计划基准为 null | FR-PLAN-04、FR-PLAN-05、FR-PLAN-06 |
| `GET /plans/{id}` | — | 本人候选、当前或历史计划 ID | 200 明细、基准、状态、锁定和冲突 | FR-PLAN-05、FR-PLAN-06 |
| `POST /plans/{id}/decisions` | KB | 候选 ID、decision、base_plan_id、input_revision | 200 确认后生效或拒绝后保留原计划。过期返回 409 | FR-PLAN-05、FR-PLAN-06 |

### 4.4 学习会话、记录、日志与草稿 <a id="api4"></a>

M07 协调学习事实的输入。任务和目标归属均由服务端核验。自然语言补录先形成可编辑候选，手动记录不依赖 AI。

| 方法与相对路径 | 条件 | 主要输入 | 成功响应与边界 | 需求 |
| --- | :---: | --- | --- | --- |
| `GET /study-sessions` | — | state?，默认查询未结算会话 | 200 进行中及暂停的学习会话。含位置和本次范围，重新进入时显示恢复选项 | FR-LEARN-02、FR-LEARN-06 |
| `POST /study-sessions` | K | task_id 或选中的 recommendation_id，item_id?、stop_at? | 201 新会话或 200 复用原会话，含标识、状态、版本、起点、位置和本次范围。另一活动正在计时返回 409 | FR-LEARN-01、FR-LEARN-02 |
| `GET /study-sessions/{id}` | — | 学习会话 ID | 200 状态、起点、暂停区间、位置、本次范围、版本和已有结算引用 | FR-LEARN-02、FR-LEARN-06 |
| `POST /study-sessions/{id}/transitions` | KB | version、action 为 pause、resume 或 abandon，position?、segment_sec? | 200 更新会话。放弃不计时，不允许再次结算 | FR-LEARN-02、FR-LEARN-06 |
| `POST /study-sessions/{id}/finish` | KB | version、result、duration_sec?、position?、remaining_min?、feeling?、note?、计时修正方式 duration_mode? | 201 唯一正式记录、任务进度与可选分析状态 | FR-LEARN-03、FR-LEARN-04、FR-LEARN-06 |
| `GET /records` | — | goal_id?、start_day?、end_day?、cursor?、limit? | 200 连续活动与历史材料快照。全局不按目标展开 | FR-LEARN-03、FR-OUT-03 |
| `POST /records` | K | origin_key、local_day、duration_sec?、task_id?、goal_ids?、topic_ids?、item_id?、result?、position? | 201 计划外补录，可无目标或任务。关联任务不默认完成 | FR-LEARN-05 |
| `GET /records/{id}` | — | 记录 ID | 200 位置、本人填写的剩余估时、实际用时、关联、来源与版本 | FR-LEARN-03 |
| `PATCH /records/{id}` | KV | 本人修正的用时、位置、剩余估时、关联或感受 | 200 新版本，重算统计并使旧分析失效 | FR-LEARN-03、FR-LEARN-05 |
| `DELETE /records/{id}` | KV | 移入回收站 | 204 排除统计并提示检查失去依据的判断 | FR-DATA-03 |
| `GET /journals` | — | kind?、start_day?、end_day?、cursor? | 200 日志与笔记摘要。正文按需读取 | FR-LEARN-05 |
| `POST /journals` | K | kind、local_day、body、record_ids?、request_analysis? | 201 已保存原文与关联，授权有效时可附作业引用 | FR-LEARN-05、FR-AI-02 |
| `GET /journals/{id}` | — | 日志 ID | 200 原文、来源、已关联记录、提取状态与版本 | FR-LEARN-05 |
| `PATCH /journals/{id}` | KV | 修改正文、标题或引用 | 200 新版本，旧提取候选失效，已确认记录保留 | FR-LEARN-05 |
| `DELETE /journals/{id}` | KV | 移入回收站 | 204 保留已确认的独立活动 | FR-DATA-03 |
| `POST /journals/{id}/extraction-decisions` | KB | source_version、extraction_id、逐项选择 link、create 或 ignore | 200 关联和新增记录清单。未知引用、版本冲突或任一项无效时不提交 | FR-LEARN-05、FR-AI-03 |
| `GET /drafts` | — | kind?、cursor?、limit? | 200 按最近保存时间和标识倒序列出本人未提交草稿的 kind、key、base_version、saved_at 与下一页游标，不含正文 | FR-LEARN-06 |
| `GET /drafts/{kind}/{key}` | — | 本人编辑对象或未提交草稿键 | 200 服务端副本、base_version、saved_at 和 ETag。目标草稿另含 source_ref、source_version。不存在返回 404 | FR-LEARN-06 |
| `PUT /drafts/{kind}/{key}` | KV | base_version、content。首次使用创建条件 | 201 或 200 保存副本，返回新 ETag 和 key。目标草稿同时返回 source_ref、source_version，不改变正式对象 | FR-LEARN-06 |
| `DELETE /drafts/{kind}/{key}` | KV | 指定草稿版本 | 204 放弃草稿。从目标草稿创建目标时由服务端在事务内清理同一版本 | FR-LEARN-06 |
| `GET /difficulties` | — | topic_id?、state?、session_id?、record_id?、cursor? | 200 困难标识、版本、source_version、会话与记录引用、原始反馈、已采取措施和结果 | FR-HELP-01 |
| `POST /difficulties` | K | category、description?、session_id?、record_id?、topic_id?、item_id?、[review_auth_rev?](#m5) | 201 困难条目含 source_version，允许暂存和请求建议 | FR-HELP-01、FR-HELP-02 |
| `GET /difficulties/{id}` | — | 本人困难条目 | 200 原始反馈、会话与记录引用、处理历史、状态、source_version 与 ETag | FR-HELP-01 |
| `PATCH /difficulties/{id}` | KV | state?、action?、result?、record_id?，至少一项 | 200 更新后的困难、关联、source_version 与 ETag。只允许补关联到本人记录，不能改绑，不自动提升知识状态 | FR-HELP-01 |

**会话并发。** 首页、日历和推荐都按[活动身份](05-database-design.md#transactions)定位。同活动并发创建时只有一个 201，另一请求用不同键返回 200 和同一会话。已有暂停项时原样返回，需要本人选择 resume。开始或恢复另一项时若已有计时，返回 409 SESSION_IN_PROGRESS 及本人正在计时的会话标识。先明确暂停或结束前一项，再用新请求开始。原键重放仍遵循第 3 节。

**恢复计时。** 正常暂停后用 resume 继续，不传 segment_sec。异常返回时，若原会话仍在计时，先由本人核对从最近一次开始或恢复到中断之间学了多久。继续时用 resume 提交这段的 segment_sec（非负整数秒，不超过本段经过时间，缺失或越界返回 422）。服务端按[中断恢复规则](05-database-design.md#transactions)扣除空档，保留前面各段。未核对不得直接按整段经过时间结算。

**困难暂存与补关联。** 计时中可先 POST /difficulties，提交 session_id，不必已有 record_id。结算成功后按 session_id 找回未关联项，按该项 ETag 和独立请求键 PATCH，正文只需 record_id。核实该记录属于同一会话及本人。相同关联重复提交不新增内容，不同记录冲突返回 409，版本过期返回 412 并重新读取。结束时新选的分类直接带 record_id 创建，每项复用自己的请求键。附加步骤失败时只重试该项，不再结束会话或重复发起分析。仅补关联会更新 ETag，分析用的 source_version 保持不变。

### 4.5 成果、数据权利与后台分析 <a id="api5"></a>

M01、M08、M09。只对本人有权访问的对象提供结果，取消或撤权后不返回失效的私人候选。

| 方法与相对路径 | 条件 | 主要输入 | 成功响应与边界 | 需求 |
| --- | :---: | --- | --- | --- |
| `GET /outcomes` | — | goal_id?、page? | 200 成果、来源和知识依据摘要 | FR-OUT-02 |
| `POST /outcomes` | K | goal_id?、title、description 或 url、origin、topic_ids? | 201 成果与引用。本人达成确认走目标状态接口 | FR-OUT-01、FR-OUT-02 |
| `GET /outcomes/{id}` | — | 本人成果 ID | 200 可见成果、相关依据及 ETag | FR-OUT-02 |
| `PATCH /outcomes/{id}` | KV | 标题、说明、引用或来源修正 | 200 新版本，提示复核相关依据 | FR-OUT-02 |
| `GET /statistics` | — | start_day、end_day、goal_id? | 200 唯一活动用时、每日明细、未知时长数、任务进度、成果、已确认知识变化、待复核状态和 fact_rev | FR-OUT-03、FR-OUT-01 |
| `GET /deletion-impact` | — | kind、id | 200 本人的受影响引用、版本和可恢复范围，不直接删除 | FR-DATA-03 |
| `GET /recycle-bin` | — | kind?、page? | 200 本人回收项、版本和到期时间 | FR-DATA-03 |
| `POST /recycle-bin/{kind}/{id}/decisions` | KB | version、decision 为 restore 或 purge，彻底删除需 current_password 和 confirm=true | 200 恢复及未恢复关联清单，或 204 彻底清理。过期安排先预览 | FR-DATA-03 |
| `POST /analyses` | KB | purpose、source_ref、source_version。范围见第 6 节 | 200 有效结果或 202 已接受，关闭时返回可用替代动作 | FR-AI-01、FR-AI-02、FR-AI-03、FR-AI-06、FR-GOAL-01 |
| `GET /jobs` | — | state?、source_ref?、cursor? | 200 本人可见的后台任务摘要，不包含系统维护作业 | FR-AI-04 |
| `GET /jobs/{id}` | — | 本人作业 ID | 200 状态与有效结果或引用，也可返回安全失败原因 | FR-AI-04、FR-AI-06 |
| `GET /me/ai-activity` | — | start_day?、end_day?、cursor? | 200 本人用途、数据类别、模板版本、校验、用量和处置结果 | FR-AI-04、FR-AI-05 |
| `GET /notifications` | — | cursor?，在页面加载时查询 | 200 页面加载时查询本人可见的提示。增强通知启用前可直接使用工作台摘要 | FR-LEARN-07 |

### 4.6 管理员操作 <a id="api6"></a>

M10 作为管理入口，M01、M04、M05 和 M09 维护各自数据。下列接口均要求管理员身份。密钥只能替换，所有响应和审计都要脱敏。

| 方法与相对路径 | 条件 | 主要输入 | 成功响应与边界 | 需求 |
| --- | :---: | --- | --- | --- |
| `GET /admin/invitations` | — | state?、page? | 200 邀请码标识、额度、已用次数、有效期与状态 | FR-ADM-01 |
| `POST /admin/invitations` | K | max_uses、expires_at | 201 新邀请码仅首次成功时显示。重放只返回标识与状态，遗失可撤销重建 | FR-ADM-01 |
| `POST /admin/invitations/{id}/revocations` | K | 确认撤销 | 204 后续注册拒绝该码，既有账号不受影响 | FR-ADM-01 |
| `GET /admin/accounts` | — | status?、page? | 200 账号管理必要信息，不含私人学习资料 | FR-ADM-01、FR-ACC-05 |
| `GET /admin/accounts/{id}` | — | 受管理账号 ID | 200 账号状态、版本和 ETag，无学习数据 | FR-ADM-01 |
| `POST /admin/accounts` | K | username、initial_password，仅创建学习者 | 201 账号摘要，不回显初始密码 | FR-ADM-01 |
| `PATCH /admin/accounts/{id}` | KV | status 为 active 或 disabled、reason | 200 更新状态并使失效会话不可用。不能借启用撤销注销 | FR-ADM-01 |
| `POST /admin/accounts/{id}/password-resets` | KB | version、current_password、new_password、核验结果（无私人材料） | 204 重置成功并撤销目标账号旧登录会话 | FR-ACC-03、FR-ADM-01 |
| `GET /admin/reviews` | — | kind?、state?、page? | 200 审核列表，只含提交的材料和管理元数据 | FR-ADM-02、FR-ADM-03 |
| `POST /admin/reviews` | K | kind、operation、target_id?、base_version?、items，支持批量 | 201 待审目录、知识、关系、材料变更或合并下架提案，附逐项校验结果 | FR-ADM-02、FR-ADM-03 |
| `GET /admin/reviews/{id}` | — | 审核单 ID | 200 输入范围、差异、冲突位置、候选与版本 | FR-ADM-02、FR-ADM-03 |
| `PATCH /admin/reviews/{id}` | KV | 修正候选或映射 | 200 重新校验后的待审版本，不直接发布 | FR-ADM-02、FR-ADM-03 |
| `POST /admin/reviews/{id}/decisions` | KB | version、decision 为 publish 或 reject、reason? | 200 审核决定和生效版本。依赖成环或基准过期不发布 | FR-ADM-02、FR-ADM-03、FR-AI-03 |
| `POST /admin/reviews/{id}/analyses` | KB | version、授权范围内的目录解析用途 | 202 作业引用。人工录入和审核仍可使用 | FR-ADM-04 |
| `GET /admin/ai-settings` | — | 服务配置 | 200 供应商、模型、启用状态、预算、计价、密钥是否已设置及 ETag | FR-ADM-05 |
| `PUT /admin/ai-settings` | V | current_password、模型、开关、月度预算、计价配置及可选替换密钥 | 201 或 200 脱敏配置。首次设置使用创建条件 | FR-ADM-05、FR-AI-04 |
| `GET /admin/prompt-versions` | — | purpose? | 200 模板版本、启用情况和可比较正文，不提供填充后的私人请求 | FR-AI-05 |
| `POST /admin/prompt-versions/{id}/activations` | KB | expected_active_id、reason | 200 切换至指定版本，保留原调用的版本记录 | FR-AI-05 |
| `GET /admin/status` | — | 无 | 200 [服务状态摘要](11-deployment.md#operations)、采集时间、队列、存储及备份状态。缺失或过期的指标标记为未知，不含私人内容 | FR-ADM-05 |
| `GET /admin/usage` | — | month、account_id? | 200 用量、在途预留、费用估算与失败分类，不含私人内容 | FR-ADM-05、FR-AI-04 |
| `GET /admin/audit` | — | category?、start_day?、end_day?、trace_id?、cursor? | 200 授权范围内的必要操作、版本与结果 | FR-ADM-05 |

### 4.7 增强能力预留 <a id="api7"></a>

以下路径只有在对应增强项交付后才开放。客户端以工作台返回的功能开关为准，不把缺少这些路径视作核心流程失败。

| 方法与相对路径 | 条件 | 主要输入 | 成功响应与边界 | 需求 |
| --- | :---: | --- | --- | --- |
| `POST /assistant/responses` | K | message、context_refs?，限本人授权的上下文 | 200 text/event-stream。仅主动对话开启流式响应 | FR-AI-07 |
| `POST /reports` | KB | period_start、period_end、fact_rev、goal_id? | 202 作业引用，结果由报告详情读取 | FR-OUT-04 |
| `GET /reports/{id}` | — | 本人报告 ID | 200 Markdown、来源期间和 stale 标志 | FR-OUT-04 |
| `POST /resources/{id}/submissions` | KB | version、同意提交审核的明确字段范围 | 201 审核单摘要。拒绝或取消分享不影响私人使用 | FR-RES-08 |
| `POST /knowledge/topics/{id}/self-checks` | KB | progress_version、goal_id? | 200 自愿短自检，或 202 等待分析。作答不自动升降知识状态 | FR-KG-05 |

### 4.8 复用已有接口的可选功能

| 需求 | 启用时的接入方式 |
| --- | --- |
| FR-GOAL-04 · S | 在目标预览中支持探索意图和可跳过的短诊断。无期限仍可创建目标 |
| FR-RES-07 · S | 推荐请求可指定 allow_external。仅在材料有缺口且开关、授权均满足时发起补充搜索。先返回库内结果，可附外部候选作业 |
| FR-PLAN-08 · S | 在周计划预览中提供 mode 选项，比较弹性、精确或清单模式，本人确认后切换 |
| FR-LEARN-07 · S | 通过工作台提示、通知、日志笔记及受限查询组合跨页面工具。全局搜索只聚合本人和允许访问的公共结果 |
| FR-LEARN-08 · C | 专注模式复用已有会话、笔记与反馈端点，不增加独立写入 |
| FR-HELP-04、FR-HELP-05 · S | 困难跟踪和恢复建议复用困难、推荐和重排接口。临时减量在预览中说明适用期限 |
| FR-OUT-05 · C | 报告详情可按 Accept: text/markdown 下载单份报告。本人基础导出始终包含已有报告 |
| FR-ADM-06 · C | 在管理用量与审核结果中增加汇总趋势，低样本不返回细分结论，不自动下架资源 |

### 4.9 跨接口通用字段

| 字段 | 约束 |
| --- | --- |
| kind | 按资源区分。目标采用 course、skill、outcome，材料采用 course、video、book、document、project，文字记录采用 journal、note、generated_summary |
| scene | 推荐场景为 stage、continue、fragment、difficulty、replacement。碎片推荐必须提供可用分钟和设备条件。换课需指定当前目标和相应材料 |
| level | unlearned、learning、struggling、understood、applied 对应未学习、学习中、存在困难、基本理解、能够应用。needs_review 与 needs_check 独立返回 |
| result | 会话结束必选 completed、partial 或 unfinished，有任务时指整项任务，完成其中一步用 partial。feeling 和 note 可省略，不能据此自动确认目标达成 |
| duration_mode | measured 由服务端扣除暂停区间，corrected 采用本人修正秒数，estimated 只采用该会话有效的 estimated_min，缺失时拒绝。正常结束可省略，提供 duration_sec 时默认 corrected。中断恢复时要求明确选择 |
| remaining_min | 有任务且提交 partial 时可填写剩余正整数分钟，其他情况不得填写。省略不要求用户估算，修正记录时可传 null 清除自报值。任务查询返回按[碎片时间规则](08-algorithm-design.md#fragment)得出的估时及 estimate_source（user、position、initial 或 unknown） |
| scope_kind、stop_at、estimated_min | 推荐和会话返回本次范围。整项为 task，不传 stop_at。短步骤为 step，开始时原样传回 stop_at。服务端按 task_id 或 recommendation_id 核验停止位置并取该步估时，保存到会话。复用时返回原范围。没有可信估时则返回 null，不套用整项时长 |
| position | 按材料类型提供 episode 与 second、page、chapter 或 step。仅保存本人学习位置，首版不提供视频片段推荐 |
| source_ref | 受限的 kind 与 id 组合。只允许该用途支持的本人对象或已获授权的公共内容。目标草稿使用 goal_draft 与服务端返回的草稿 ID。不能用外部 URL 代替授权 |
| source_version | 来源的正整数版本。目标草稿用草稿自身版本，困难用 analysis_version，其他来源按各自业务版本校验 |
| version、input_revision | 正整数对象版本和非负规划修订号。二者保护的对象不同，不能互换。基准计划标识 base_plan_id 可以为 null |
| scope | 日历修改采用 once、range、future。单次限定日期，区间指定起止，从某日起变更只影响该日及以后 |
| current_password | 敏感操作重新验证专用，响应模型、日志和持久化草稿均排除这个字段 |

## 5. 关键交互示例 <a id="examples"></a>

以下请求中的 ID 都是示意值。为便于阅读，示例省略公共 Cookie、来源校验和 CSRF 头。真实请求须按第 2、3 节携带所需头部。各示例相互独立。

### 5.1 从目标到第一项学习活动

| 顺序 | 调用 | 数据如何传递 |
| --- | --- | --- |
| 1 | POST /goal-previews → POST /goals | 预设或手填「用 Python 合并月报」，先试算。自然语言解析可先走第 6 节。本人确认目标后才创建并返回目标 ID 和版本 |
| 2 | POST /recommendations | 使用 stage 场景和目标 ID，得到主资源、理由、备选与缺口。若无合适材料，仍保留已建目标 |
| 3 | POST /goals/{id}/route-previews | 提供目标版本和选中的材料。返回建议阶段、可核验成果、知识缺口和 input_revision |
| 4 | POST /goals/{id}/routes | 本人确认路线后提交。服务端按原输入复算并核对材料和约束，生成稳定任务 ID |
| 5 | GET /calendar → POST /plans/previews → POST /plans/{id}/decisions | 可跳过本步，直接开始已选任务。已有时段时预览并确认计划。首次创建没有当前计划，base_plan_id 为 null。只给预算时返回清单 |
| 6 | GET /workspace → POST /study-sessions | 首页只需一次聚合查询即可获得活动和理由。用户点击开始后保留会话，再由浏览器打开外部资料 |

[渐进式创建](09-ui-design.md#goals)在用户确认前复用 M11 规则选材和 M06 路线计算，只使用可访问的数据，不触发付费分析。第 2～4 步按创建后的正式目标重新核对本人所选材料、阶段和完成条件。与本人确认的预览相符时可继续保存路线，有实质变化时先展示差异再请本人确认。只保存目标时可暂缓后续步骤。路线失败时保留目标编号，从该目标继续，不重复建号。

如果学习者临时只有 15 分钟且没有电脑，可向 `POST /api/v1/recommendations` 提交以下请求。

```json
{"scene":"fragment","available_min":15,"device":"phone","goal_id":"g_sales"}
```

```json
{
  "data": {
    "items": [
      {
        "task_id": "task_review",
        "title": "回顾如何选择分组字段",
        "scope_kind": "task",
        "estimated_min": 10,
        "reason": "这项复习已在本周计划中，手机可以完成",
        "action": "continue_existing"
      }
    ],
    "gaps": []
  },
  "trace_id": "tr_fragment"
}
```

完成后原任务同步更新。没有可用项时仍返回 200，items 为空，说明设备、时间或材料限制，不临时复制任务。

### 5.2 结束一项由两个目标共享的活动

```http
POST /api/v1/study-sessions/ss_7/finish HTTP/1.1
Content-Type: application/json
Idempotency-Key: 36ba91c4-5840-43b4-866e-4b920413ab71
```

```json
{
  "version": 3,
  "result": "completed",
  "duration_sec": 1800,
  "position": {"chapter": "读取工作表"},
  "note": "已经能读入两张表，字段名不同还不会处理。"
}
```

事务提交后返回 201，Location 为 `/api/v1/records/rec_A`。

```json
{
  "data": {
    "record": {
      "id": "rec_A",
      "session_id": "ss_7",
      "goal_ids": ["g_sales", "g_monthly"],
      "duration_sec": 1800,
      "version": 1
    },
    "task": {"id": "task_read", "state": "completed"},
    "analysis": {"status": "queued", "job_id": "job_7"}
  },
  "trace_id": "tr_finish_1"
}
```

- 正常计时扣除暂停段。中断后可先核对并继续，也可直接修正用时、采用本次有效估时或放弃。无日志也能结束。
- 两个目标都能看到 rec_A，全局只增加 1,800 秒。任务完成不直接改变知识等级。没有分析授权时仍返回 201，analysis.status 为 skipped，并附 reason_code。skipped 是本次未创建作业的说明。
- 提交成功但响应丢失时，同键重发返回 rec_A。不同键再次结束同一会话返回 409 SESSION_ALREADY_SETTLED 及本人可访问的记录引用。页面可以直接查看已有结果。
- 若写记录、更新任务或登记应创建的作业任一失败，整体回滚。若后台分析随后失败，已保存记录不回滚。

### 5.3 从日志提取已有和新增活动

上午学习文件操作的 60 分钟已自动记录，下午看了 30 分钟 Pandas。用户先保存原文，后台分析返回两个候选条目。用户核对后，在 `POST /api/v1/journals/j_3/extraction-decisions` 一次性提交决定。

```json
{
  "source_version": 2,
  "extraction_id": "extract_3",
  "items": [
    {"item_id": "part_1", "action": "link", "record_id": "rec_morning"},
    {
      "item_id": "part_2",
      "action": "create",
      "local_day": "2026-12-21",
      "duration_sec": 1800,
      "goal_ids": ["g_sales"]
    }
  ]
}
```

```json
{
  "data": {
    "linked_record_ids": ["rec_morning"],
    "created_record_ids": ["rec_afternoon"],
    "ignored_item_ids": [],
    "added_duration_sec": 1800
  },
  "trace_id": "tr_link"
}
```

服务端核验条目属于本次提取且不重复。每个新增条目以日志、提取版本和条目标识形成稳定来源键。引用既有记录只增加关联。本例当日已知用时为 90 分钟。若原文已经修改，整批返回 409 SOURCE_CHANGED，页面重新展示新候选和原有记录，不按文字相似度自动合并。

### 5.4 临时取消时段和并发确认

沿用 [SRS 第 8.1 节](02-SRS.md#acceptance)的双目标案例，预算与任务移动过程见[动态重排推演](08-algorithm-design.md#reschedule)。用户先确认本次日历例外，当前正式计划仍可查看。前端读取最新规划修订号 18，向 `POST /api/v1/plans/previews` 提交本周预览请求。

```json
{"week_start":"2026-12-21","base_plan_id":"plan_6","input_revision":18}
```

服务端返回 201 和候选标识。候选只是预览。

```json
{
  "data": {
    "id": "plan_7",
    "status": "candidate",
    "base_plan_id": "plan_6",
    "input_revision": 18,
    "available_min": 240,
    "cap_min": 192,
    "scheduled_min": 180,
    "preserved": [{"task_id":"T1","reason":"completed"},{"task_id":"T3","reason":"locked"}],
    "moves": [{"task_id":"T2","to_day":"2026-12-24"},{"task_id":"T4","to_day":"2026-12-25"}],
    "unplaced": [{"task_id":"T5","reason":"insufficient_capacity","deadline_impact":"needs_review"}]
  },
  "trace_id": "tr_preview"
}
```

用户认可后向 `POST /api/v1/plans/plan_7/decisions` 发送确认命令。

```json
{"decision":"confirm","base_plan_id":"plan_6","input_revision":18}
```

服务端核对候选保存的基准和最新业务事实，锁定本人的规划修订行，重新检查前置、资源、时间、已完成和锁定约束。成功时返回 200 和生效版本。decision 为 reject 时保留 plan_6 和已保存的日历例外，并继续提示冲突。

如果另一个窗口先确认了不同候选，当前请求返回 409，前端保留用户选择，展示新差异后再决定。不可自动把旧确认套到新计划。

```json
{
  "error": {
    "code": "PLAN_STALE",
    "message": "本周计划已更新，请重新查看调整建议。",
    "retryable": false,
    "details": {"current_plan_id":"plan_8","input_revision":19,"next_action":"refresh_preview"}
  },
  "trace_id": "tr_conflict"
}
```

## 6. 后台处理与 SSE <a id="async"></a>

### 6.1 发起分析与查询

<a id="m2-parse"></a>**V0.1 M2 可选同步解析。** [单一部署配置](11-deployment.md#tongji)指向同济大学人工智能服务平台，默认模型 Qwen4-35B-A3B。[Chrome 验收](../frontend/acceptance/goals.spec.ts)已验证页面展示平台、模型和校内额度提示，两项开关默认关闭。勾选、预览和保存授权均不触发解析。失败可手填或本地预览，见[用量与失败处理](07-ai-design.md#m2)。

1. GET /me/consents 返回 available、ai_enabled、items、auth_rev 和供展示的 provider_name、model。配置非法时 model 为 null。响应头 ETag 绑定账号、授权版本与当前配置，PUT /me/consents 用 If-Match 回传。M2 传 ai_enabled 和目标授权（purpose=goal_parse、category=goal_draft、allowed）。[M5](#m5) 扩展第二项。地址或模型变化须重新确认。浏览器不接收地址或密钥，也不能指定模型。
2. 服务可用且两项开关都允许时，本人主动 POST /analyses（KB），传 purpose=goal_parse 和已保存草稿的 source_ref、source_version。命中常见隐私模式返回 422 PRIVATE_INPUT。后端在 TLS 建连后、向平台发送 POST 前复核配置、凭据、授权和来源版本。建连期间撤权返回 403 CONSENT_REQUIRED，草稿保留，解析请求不外发。成功返回 200、analysis_id 和可编辑的 candidate，无需轮询。
3. 采用建议时保留原描述，用 manual 模式把 analysis_id 写入草稿 content。本人确认后，POST /goals 在顶层带相同 analysis_id 和最新草稿来源与版本。两次写入均复核当前配置、授权与来源。撤权后旧建议失效，继续采用返回 403 CONSENT_REQUIRED，可放弃建议重新手填。

**[模拟复验](../backend/tests/test_analyses.py)。** 发送前数据库复查暂时失败，返回 503 SERVICE_UNAVAILABLE，取消预留，未发送请求。等待响应期间部署配置改变，返回 503 AI_DISABLED，丢弃候选并核算已知用量。本地规则预览仍可用。

**实测边界。** 本次同济实测通过授权和草稿接口提交[合成月报目标](../data/test/goal.json)，POST /analyses 返回结构合规的候选和两个追问。拒绝后正式目标未变，本地规则预览仍可用。编辑采用、本人确认和重开首节由迁移前的模拟用例覆盖。

<a id="m5"></a>**V0.1 M5 [本机终验](m5-verification.md#本机复现)（2026-12-27）。** 以 `1f23c14` 和当轮工作区变更为基线，Python 575/575（54.94 秒）、Vitest 20/20、[独立测试库 Chrome](../backend/tests/browser_run.py) 37/37 通过。另复跑 241 项授权、预算、协议与作业用例，全部通过，不重复累计。授权设置折叠后重开、[干净环境初始化与旧库升级](05-database-design.md#m5)均已验证，用户验收待进行。

| Chrome 环境与分组 | 通过数 | 用时 |
| --- | ---: | ---: |
| 测试库 · 基础流程 | 3/3 | 7.0 秒 |
| 测试库 · 目标与日历回归 | 13/13 | 29.6 秒 |
| 测试库 · 学习 | 11/11 | 34.1 秒 |
| 测试库 · [困难分析](../frontend/acceptance/reviews.spec.ts) | 10/10 | 18.2 秒 |
| [演示库 · 工作台](../frontend/e2e/workspace.spec.ts)（另计） | 3/3 | 7.2 秒 |

演示库首轮通过 2/3。断言在全页查找「30 分钟」，把周统计和最近学习中的时长误判为重复记录。改为分别核对两个区域，并打开学习记录确认只有一条，复跑通过。

**此前的独立专项复验。** 后端协议、预算、授权与作业专项 230 项，前端单测 20 项，Chrome `--reviews` 9/9（16.6 秒）。该轮数字单列，不与本次全量相加。困难分析两轮均使用独立测试库，[实际 Worker 逻辑](07-ai-design.md#m5)接收合成响应，未向模型平台发送请求。

沿用 /api/v1、data 包装和[本人会话校验](#m3-session)。写请求带 X-CSRF-Token，各 POST 另带 Idempotency-Key。

| 接口 | 输入与返回 |
| --- | --- |
| GET /me/consents | 保留 M2 字段，增加 review_available（布尔值）。auth_rev 仍是 ETag 和表单使用的全局授权版本。单独调整[月度额度](07-ai-design.md#m5-budget)不改变地址和模型的授权绑定。items 按用途和类别固定为第一项 goal_parse / goal_draft、第二项 difficulty_review / difficulty，各带 allowed |
| PUT /me/consents | 用 If-Match 回传 ETag。传 ai_enabled 与 items，后者可只含一项。同一配置下，单独改一项只使该用途的旧作业和候选失效。关闭总开关使两项均失效，即使省略困难项也清除该授权。重新同意只对新提交有效 |
| POST /difficulties | 沿用 [M4 输入](#m4)，可选 review_auth_rev（严格整数，≥ 0，显式传 null 返回 422）。仍以 201 返回 Difficulty，增加 job_id（UUID 或 null）。自动入队规则见下文 |
| POST /analyses | 部署就绪且已授权时，传 purpose=difficulty_review、source_ref（kind=difficulty，id 为困难 UUID）和 source_version。返回 Job。手动提交与自动登记按[同一来源版本](05-database-design.md#m5)去重。补关联仅改变困难的 version |
| GET /jobs/{id} | 仅本人可读，返回 Job |
| POST /jobs/{id}/decisions | 传作业 version、decision（accept 或 reject）。仅接受时可传修改后的 next_action，返回 Job |

**首次提交困难。** 网页将提交时本人看到且已保存的全局 auth_rev 作为 review_auth_rev 发送。授权状态未知、变更未保存或本次仅在本机保存时，网页传 0。传 0 或版本与服务端全局 auth_rev 不符时，仍保存反馈并返回 201，job_id 为 null。只有正整数版本匹配时才继续检查入队条件。API 客户端省略该字段时，沿用服务端当前授权判定。

自动入队还需部署就绪、本人已授权，且知识困难有具体描述并通过隐私检查。设备限制、空描述、命中隐私规则或未授权均不入队，规则建议仍可用。入队后按[困难分析版本 review_rev](05-database-design.md#m5)复核，单独修改目标解析授权不影响已有困难作业。

**重试保存困难。** review_auth_rev 不计入[业务幂等指纹](#writes)。同一内容、同一请求键已有成功结果时，只返回原困难，不新增作业或重新分析。[网页重试](../frontend/src/study.ts)时，来源、类别和描述不变就沿用原键，授权版本变化则传 0。[工作台补存](../frontend/src/StudyBoard.vue)固定传 0。授权不明时保存失败，重试仍只在本机保存。Chrome 复验中，读取授权失败且首次保存响应丢失，恢复授权读取后仍以原键和 0 重试。返回 201、Idempotency-Replayed: true 和原困难，job_id 仍为 null。

**Job** 含 id（UUID）、status（queued、running、cancelled、stale、failed、needs_review 或 succeeded）、version、source_id（困难 UUID）、source_version、error_code（字符串或 null）、result（ReviewCandidate 或 null）、decision（accept、reject 或 null）、chosen_action（字符串或 null）。

**ReviewCandidate** 仅含 possible_cause、next_action、check，每项为 1～180 字符的文本，不含链接或外部编号。拒绝、撤权或解决困难后隐藏旧候选。各环节的复核和超时处理见 [M5 AI 约定](07-ai-design.md#m5)。

**V1.0 完整设计。** `POST /analyses` 只接受预定义用途和已授权的来源。Web 可立即处理较短请求，长任务写入数据库后由 Worker 执行。提交后台分析的目标是 1 秒内确认受理。用户保存记录、日志或困难时如果已经自动登记相同分析，后续请求复用原作业。不会因为刷新页面再次收费。

| purpose | 合法来源 | 成功结果及采用入口 |
| --- | --- | --- |
| goal_parse | 当前用户保存的目标编辑草稿 | 可编辑的目标候选，确认后调用 POST /goals |
| journal_extract | 本人日志及原文版本 | 提取条目与可能已经记录的活动，由本人通过 extraction-decisions 选择 |
| difficulty_review | 本人反馈、困难或正式记录 | 困难原因、补充材料或改期候选，由本人选择下一步 |
| resource_mapping | 本人的私人材料与可访问目录 | 可核验章节与知识候选，由本人修正并提交资源变更。公共目录走管理审核单的分析入口 |
| profile_review | 本人已授权的行为统计范围和档案版本 | 偏好候选与依据，提交画像决定后才生效 |

客户端不能自定义模型地址、任意提示模板、执行指令或其他用户标识。作业只持有受控来源引用和版本。个人结果由所属业务模块保存，例如日志提取存入对应版本的提取草稿，不能将私人正文复制到公共队列或审计记录。接收、出站及采纳结果前都要核验相关身份、授权和版本。相同用途已有可用结果时可以直接返回 200。

```json
{"purpose":"journal_extract","source_ref":{"kind":"journal","id":"j_3"},"source_version":2}
```

首次受理返回 202，Location 为 `/api/v1/jobs/job_3`，Retry-After 示例值为 2 秒。

```json
{
  "data": {"id":"job_3","kind":"journal_extract","status":"queued","poll_after_sec":2},
  "trace_id":"tr_submit"
}
```

`GET /api/v1/jobs/job_3` 读取状态。查询成功与作业执行成功分别表示，失败作业也可以被正常查询。结果只返回当前仍允许查看的最小候选或业务对象引用。

```json
{
  "data": {
    "id": "job_3",
    "status": "succeeded",
    "result_ref": {"kind":"journal","id":"j_3","version":2},
    "result": {"extraction_id":"extract_3","items":[
      {"item_id":"part_1","duration_sec":3600,"possible_record_id":"rec_morning"},
      {"item_id":"part_2","duration_sec":1800,"possible_record_id":null}
    ]}
  },
  "trace_id":"tr_poll"
}
```

| 对外状态 | 含义 | 前端动作 |
| --- | --- | --- |
| queued、running | 等待名额、退避重试或执行中 | 在当前页面短期轮询，继续使用其他功能 |
| succeeded | 生成有效结果，或可通过业务对象读取 | 停止轮询，展示候选或跳转。不能自动采纳 |
| cancelled、stale | 授权撤回、来源删除、版本变化或任务不再适用 | 停止轮询，隐藏过期内容。内容已变时使用新版本。撤权后遵循[重新授权规则](07-ai-design.md#reconsent) |
| failed | 终止性错误或安全重试次数用尽 | 展示 error_code、可行替代操作与是否允许本人重试 |
| needs_review | 外部执行或计费状态未知 | 停止自动轮询和重发，等待核对。只显示必要状态 |

**轮询默认值为设计建议。** 受理后优先遵循 Retry-After 或 poll_after_sec。无提示时从 2 秒开始，逐步延长到 5 秒，前台连续等待约 30 秒后停止主动查询。页面隐藏、离开或收到终态时停止。下一次进入工作台查询未完成作业，按需刷新结果。停止轮询不取消后台执行。普通通知随页面请求加载，首版不建立 WebSocket 连接。

### 6.2 模型额度与降级

Web 与 Worker 复用[全局并发和预留规则](03-architecture.md#jobs)。同时最多 5 个模型调用，第六个已受理的后台请求进入普通队列。月预算核算已用与在途预留。429 表示客户端触及请求频率限制，名额暂时用尽的已受理作业仍返回 202。预算耗尽、模型关闭或供应商不可用时不得自动切换供应商。

| 发生位置 | 返回结果 |
| --- | --- |
| 保存日志或学习活动时没有授权或额度 | 主操作成功，analysis.status 为 skipped，附 reason_code |
| 用户主动要求未授权的分析 | 403 CONSENT_REQUIRED，返回缺少的用途和类别，不返回私人正文 |
| 用户主动要求已关闭或预算不足的模型能力 | 503 AI_DISABLED 或 AI_BUDGET_EXHAUSTED，提示手填、库内推荐或规则排程，禁止自动重发 |
| 外部服务超时且结果未知 | 已受理作业转为 needs_review。同步请求返回安全错误及可查询的引用，不能假定未收费 |
| 已撤权或来源有变化 | 不再出站，丢弃不允许采用的结果，已发生的用量按调用标识结算一次 |

### 6.3 可选的 AI 对话流

仅 FR-AI-07 启用后开放。前端用同源 fetch 发送 `POST /api/v1/assistant/responses`，携带 JSON 消息、已选上下文引用、幂等键和 CSRF 头，声明 Accept: text/event-stream。服务端在发送首个事件前完成输入与授权检查，成功返回 200 和 text/event-stream。此处采用 POST 响应流，浏览器按 [HTML 标准的事件流格式](https://html.spec.whatwg.org/multipage/server-sent-events.html#event-stream-interpretation)解析，避免把问题原文放入 URL。

```text
event: meta
data: {"call_id":"call_5","trace_id":"tr_chat","status":"running"}

event: delta
data: {"seq":1,"text":"先检查两张表的列名是否相同。"}

event: done
data: {"call_id":"call_5","status":"completed"}

```

- 等待名额期间可先发 meta 表示 queued。第一段真正的对话内容目标为 5 秒内，不能把排队提示或心跳当作回答。反向代理对此路径关闭响应缓冲，部署阶段验证。
- 响应头发出前失败时按普通 JSON 错误返回。开始推流后只能发送 error 事件，包含 code、message 和 trace_id，然后关闭连接。done 与 error 为互斥终态。
- 客户端按 seq 拼接并去除重复片段。中断时标示回答未完成，不自动重发消息，不承诺续传。可从本人 AI 活动查看调用结果和用量。同一请求重放不能重复计费，也不从审计记录重建对话。建议的计划或偏好变更仍须经过独立的业务确认。

## 7. 断网恢复与异常响应 <a id="recovery"></a>

### 7.1 浏览器只保留必要的临时内容

| 场景 | 前端行为 | 服务端保证 |
| --- | --- | --- |
| 编辑目标、日志、笔记、作息或成果 | 在线时按编辑间隔保存草稿，记录最后成功时间及 ETag | 草稿与正式对象分开，读取时同时核对正式版本 |
| 短暂断网 | 当前页面内存保留尚未提交的文字和本次请求标识，提示「等待联网」 | 没有收到服务端确认，不展示「已保存」 |
| 网络恢复 | 验证仍是同一账号。先核对待提交对象，再按原幂等键重试未确认的安全操作 | 成功重放复用原结果。权限或版本变化时停止自动重试 |
| 关闭页面或刷新 | 重新查询当前账号、未结算会话、本人草稿列表和后台作业 | 只能恢复最后一次服务器确认的副本。离线后尚未上传的内容可能丢失 |
| 登录过期或切换账号 | 暂停提交，同一人重新验证后才恢复。切换账号立即清除上一人的内存内容 | 旧令牌和跨账号引用无效 |
| 服务端已有更新 | 并列显示本地输入与新版本，用户选择保留、修改或放弃 | 不用旧草稿覆盖新版，不自动重复确认过期建议 |

重新登录后先调用 `GET /api/v1/drafts?kind=goal`，由本人选择未提交的草稿，再按 kind 和 key 取详情与最新 ETag。新对象尚无正式编号时 base_version 为 null。已提交、已放弃、来源失效或其他账号的草稿不在列表中。删除、覆盖或恢复之前再次核对身份与版本。

**目标草稿提交。** 例如保存键为 d_9 的目标草稿，返回 `{"key":"d_9","source_ref":{"kind":"goal_draft","id":"gd_7"},"source_version":2}`。解析与建目标均原样回传这对值，不解析 ETag。提交前停止自动保存，等待在途保存完成。服务端核对本人、种类、草稿 ID 和版本，在同一事务创建目标、删除该版草稿并保存请求结果。版本变化返回 409 SOURCE_CHANGED，保留新稿。响应丢失时以原键重放，核验本人权限及已建目标后返回原结果，无需已删除的草稿。重登后以服务端列表为准，不自动重建已提交草稿。

例如第一次保存编辑草稿可调用 `PUT /api/v1/drafts/journal/d_9` 并带 `If-None-Match: *`。后续覆盖将服务端返回的 ETag 原样填入 If-Match。base_version 是原正式对象的版本，ETag 保护草稿本身。两者都需核验。

```json
{"base_version":2,"content":{"body":"今天用另一张销售表练习了分组。"}}
```

首版不建设完整的离线写入队列、跨设备离线合并或 PWA。网络恢复时，普通读取和有幂等保护的安全写入建议最多自动补试两次，逐步增加等待间隔。写入内容改变时按新操作提交。销毁、密码修改、注销、审批、正式计划确认和不确定是否产生费用的操作只查结果，未能查明时由本人决定。

### 7.2 错误码与恢复动作

错误正文统一含 error.code、error.message、error.retryable 和 trace_id。可选 details 返回字段位置、允许的操作或当前版本，不含请求原文、数据库语句、内部栈和第三方原始报错。retryable 只表达服务器是否允许稍后重试，前端仍须遵守敏感操作限制。

| HTTP | 业务码示例 | 用户看到的结果或恢复动作 |
| --- | --- | --- |
| 400 | INVALID_REQUEST、IDEMPOTENCY_KEY_REQUIRED | 修正请求格式或补全请求标识 |
| 401 | AUTH_REQUIRED、SESSION_EXPIRED | 保留当前页面可恢复输入，要求重新登录 |
| 403 | CSRF_INVALID | 按[会话校验规则](#m3-session)核验当前登录。换号后清除上一账号的页面数据 |
| 403 | FORBIDDEN、CONSENT_REQUIRED | 拒绝越权或缺少授权的操作。撤权后不自行重新授权 |
| 404 | NOT_FOUND | 对象不存在或当前账号不可见。禁止泄露其他账号的数据 |
| 409 | PLAN_STALE、SOURCE_CHANGED、SESSION_IN_PROGRESS、SESSION_ALREADY_SETTLED、STATE_CONFLICT | 刷新基准、加载已有记录或重新预览 |
| 409 | IDEMPOTENCY_MISMATCH、REQUEST_IN_PROGRESS | 前者核对不同输入，后者遵循 Retry-After 查回原结果 |
| 412、428 | VERSION_MISMATCH、PRECONDITION_REQUIRED | 比较新版本或补充缺失的版本条件 |
| 413、415 | PAYLOAD_TOO_LARGE、UNSUPPORTED_MEDIA_TYPE | 缩小批次或改用允许格式 |
| 422 | VALIDATION_FAILED、DEPENDENCY_CYCLE、INVALID_REFERENCE | 指明可公开的字段、导入项或环路位置，修正后重新提交 |
| 429 | RATE_LIMITED | 按 Retry-After 等待。登录、AI、导出和常规请求单独限频 |
| 500、503 | INTERNAL_ERROR、SERVICE_UNAVAILABLE、AI_DISABLED、AI_BUDGET_EXHAUSTED | 展示安全说明和追踪号，区分核心保存未确认与可跳过的 AI 能力 |

接口校验、身份与业务冲突由 FastAPI 统一异常处理器转换。HTTP 成功但候选没有匹配结果时返回空数据及理由。服务不可用和空数据分别呈现，不能让用户误以为自己的历史已经丢失。

## 8. 需求追踪与接口验收 <a id="verification"></a>

第 4 节在操作旁标明 SRS 编号。以下按验收场景组织联调，所有验证都需要实际请求和对应的数据变化作为证据。接口目录与示例可用于生成测试数据，本节不代表已经通过接口测试。

| 用例 | 需连通的操作 | 重点断言 | 验收场景 |
| --- | --- | --- | --- |
| UC-01 | 邀请注册、建立会话、退出、重置 | 最后一个名额最多成功一次。旧会话无效。本人和管理员都不能查看其他人的私人记录 | AC-01、AC-13 |
| UC-02 | 目标草稿、解析、建目标、手动修正基础 | 关闭 AI 仍能建目标。本人修正优先，跳过诊断仍能获得路线 | AC-02、AC-14 |
| UC-03 | 个人资料导入、推荐、换课预览和确认 | 材料下架后历史仍可读，换课按知识缺口定位，私人材料不出现在他人的候选中 | AC-03、AC-15 |
| UC-04 | 例外时段、计划预览、拒绝、确认及历史恢复 | 重发确认只生效一次。另一份旧候选不能覆盖当前版本，跨目标共享任务只计一次 | AC-04、AC-16 |
| UC-05 | 工作台、碎片推荐、暂停恢复、会话结算、补录、日志关联 | 无日志仍能结束。模拟提交后丢失响应、双击和跨入口重复，核对正式记录数及用时 | AC-05、AC-06、AC-17 |
| UC-06 | 反馈困难、推荐补学、暂停和恢复 | 无电脑与知识困难返回不同建议。忽略建议不改计划，暂停一个目标不影响另一个 | AC-07、AC-08 |
| UC-07 | 保存成果、查看进度、确认达成 | 记录成果后不会自动结束目标。独立实践和共享知识的判断分开 | AC-08 |
| UC-08 | 授权、回收、恢复、导出、注销和注销撤销 | 撤权期间禁止出站，检查导出范围、7 天窗口与群体统计开关 | AC-10、AC-11、AC-12 |
| UC-09 | 内容导入、目录分析、修正及发布 | 错误映射和前置环可定位，审核旧版本被拒绝，原有效版本保留 | AC-09 |
| UC-10 | 管理权限、配置、模板回退、调用和审计 | 密钥不回显。第六个调用等待，真实及模拟适配器共用校验和错误格式 | AC-01、AC-10、AC-18 |

### 8.1 实现阶段的契约检查

1. 以目录中的方法和路径核对自动生成的 OpenAPI。每项操作给出唯一 operationId、所属模块、认证要求、请求头、输入模型、成功与失败响应。对 SSE、无正文、ZIP 和 Markdown 明确媒体类型。
2. 对请求与响应分别验证必填、可空、枚举、时间和单位。测试不可信的角色、用户标识、资源引用和超长正文。检查错误响应和服务日志均不包含凭据或私人原文。
3. 用两个学习者、一个管理员和两个浏览器窗口复现越权与并发。分别测试原键重试、同键不同输入、不同键重复结算、过期 ETag 和过期计划。
4. 区分核心请求、入队确认、等候时间、供应商响应与完整作业耗时。按 [SRS 的容量与性能口径](02-SRS.md#quality)测量查询、提交和排程。即使后台积压也应能查询进度和保存学习。
5. 接口字段或状态码调整时，同步修改本文、生成的 OpenAPI、示例和回归测试。[AI 服务设计](07-ai-design.md)沿用本节的授权与确认边界，列出各用途的最小输入、模板、候选校验和降级策略。
