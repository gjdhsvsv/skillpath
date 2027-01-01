# SkillPath API 接口设计

| 文档属性 | 内容 |
| --- | --- |
| 设计基线 | V1.0 · 2026 年 12 月 27 日 · 第六阶段 |
| 上游依据 | [产品设计](01-product-design.md) · [需求与验收](02-SRS.md) · [系统架构](03-architecture.md) · [模块详细设计](04-module-design.md) · [数据库设计](05-database-design.md) |
| 使用对象 | Vue 前端、FastAPI 后端、测试人员和课程评审 |
| 状态 | 原型接口见 [M2](#m2)、[M3](#m3)、[M4](#m4) 和 [M5 本机回归](#m5)。[M4 本地验证](m4-verification.md#证据位置)保留该阶段结果。[原型盘点](v0.1-coverage.md)保留 V0.1 的差距。[M6 接口调整](#m6)与[实测记录](m6-verification.md#evidence)随开发更新。 |

**阅读索引**　[调用约定](#contract) · [会话与权限](#access) · [幂等与并发](#writes) · [接口目录](#catalog) · [关键交互](#examples) · [后台与流式响应](#async) · [断网与错误](#recovery) · [验收](#verification)

## 1. 调用约定 <a id="contract"></a>

学习者结束读表练习时，Web 在一个事务中保存学习记录并更新任务。若同时反馈困难，界面用已保存的记录编号另行提交困难，按授权申请分析。**分析失败后，已保存的学习记录仍然有效。**

| 用户操作 | 调用方式 | 何时算成功 |
| --- | --- | --- |
| 打开首页、继续学习、查询计划 | 普通 HTTP 请求 | 返回本人有权查看的当前数据 |
| 结束活动、手工补录、保存日志 | 普通 HTTP 写入，带幂等键 | 服务端已提交业务事务，返回正式对象标识 |
| 提交长分析、生成报告 | HTTP 提交后短期轮询 | 202 只表示已受理。状态为 succeeded 后才读取结果 |
| 主动与 AI 交谈 | 增强功能启用后用 SSE 接收增量内容 | 收到完成事件。任何正式变更仍要单独提交 |
| 重新打开页面 | 重新查询会话、草稿和作业 | 以服务端最后一次成功保存的内容为准 |

### 1.1 地址、格式和版本

- 浏览器通过同源前缀 `/api/v1` 访问。本机开发与演示由 Vite 代理，Linux 单机部署由 Nginx 转发。目录中的路径均省略此前缀。Worker 与业务模块沿用[内部接口](04-module-design.md#modules)，没有给浏览器调用的数据库、队列领取或直接模型代理端点。
- JSON 使用 UTF-8 和 snake_case。请求体发送 `Content-Type: application/json`。例外为无正文响应、流式事件和导出文件。新增可选字段仍属 v1。删除字段、改变单位或改变既有业务含义需要新主版本及迁移说明。
- 对外 ID 统一使用不透明字符串。示例中的前缀只为便于阅读，客户端原样回传。后端根据资源类型解析标识并校验归属，禁止直接返回数据库行、密码哈希、会话摘要、内部租约或模型密钥。
- 业务时刻用含时区的 ISO 8601 字符串，日期用 YYYY-MM-DD。周起点为用户所在地的周一。查询日期范围使用含起点、不含终点的 start_day 和 end_day，[M3 周日历](#m3)的 end_day 包含当周周日。作息规则的生效日期 start_date、end_date 均包含当日，区间时刻前闭后开。
- 实际用时用 duration_sec，计划估时与预算字段以 _min 结尾。未知时长返回 null，统计同时给出 unknown_count。金额用十进制字符串并注明币种。PATCH 未传字段保持原值，显式 null 只允许清空可选字段。拒绝未知写入字段。
- FastAPI 使用独立的请求模型与响应模型。实现阶段从路由和 Pydantic 模型生成 OpenAPI，目标地址为 `/api/v1/openapi.json`，交互文档为 `/api/v1/docs`。开发与测试环境开放，正式环境默认关闭或仅允许管理访问。路径和开放策略属于项目配置，参考 [FastAPI 的 OpenAPI 说明](https://fastapi.tiangolo.com/tutorial/first-steps/#openapi)。

### 1.2 响应和分页

每次 HTTP 尝试都有独立的 X-Request-ID，服务端生成并回传，和 JSON 中的 trace_id 一致。JSON 成功响应带 data 和 trace_id，可选 meta。普通列表的 data 为数组，[M3 周计划列表](#m3)将数组放在 data.plans，以便一并返回输入修订号。新建返回 201。存在可单独读取的新资源时附 Location，异步受理返回 202、作业地址与建议轮询间隔。204 不带 JSON 正文，追踪号仍在响应头。私有响应使用 Cache-Control: no-store。

普通列表采用 page 和 page_size，页码从 1 开始，默认每页 20 条，上限 100 条。连续记录、活动与审计采用 cursor 和 limit，默认 20、上限 100，按时间与标识稳定排序。游标绑定用户、排序和筛选条件，只能沿用同一查询。next_cursor 为 null 表示结束。以上数量为首版建议默认值，后续通过负载验证。

以下是 `GET /api/v1/records?limit=1` 的响应节选。此列表用 limit 限制条数，记录放在 data.items，不返回翻页游标。

```json
{
  "data": {
    "items": [
      {"id": "rec_A", "local_day": "2026-12-21", "duration_sec": 1800, "goal_ids": ["g_sales", "g_monthly"]}
    ]
  },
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

1. 先核验当前身份、CSRF、对象访问范围和敏感操作条件，再按主体、操作和幂等键查找[请求去重记录](05-database-design.md#g7)。未登录注册使用独立注册上下文。输入指纹包含业务参数和版本条件，排除明文凭据及每次变化的追踪号。[提交困难](#m6)的 review_auth_rev 仅用于判断是否自动入队，不计入业务幂等指纹。
2. 同一键和相同输入已经成功时，重新检查结果的可见性，返回原业务对象或既有作业引用，响应头增加 Idempotency-Replayed: true。重放先于对新写入的版本比较，防止上次成功写入本身造成冲突。[分析编号已失效](#retry-receipts)、结果已删除或无权查看时不恢复对象、不重发外部调用。
3. 同键不同输入返回 409 IDEMPOTENCY_MISMATCH。原请求仍在处理时返回 409 REQUEST_IN_PROGRESS，附 Retry-After。业务事实、去重结果及必要作业同一事务提交。明确回滚后允许按原键重试。
4. 建议保留请求键至少 24 小时，超出后应先核对当前结果。单会话唯一结算、补录 origin_key、日志提取条目、计划候选、邀请码和发布状态继续受业务约束保护。涉及计费且结果未知的请求先查状态，不自动重发。

### 3.2 版本条件解决多人或多窗口修改

- **V** 表示编辑同一资源。读取单个可编辑资源时返回强 ETag。PATCH、覆盖式 PUT 或 DELETE 以 If-Match 原样回传。首次创建指定地址的草稿、档案或配置使用 `If-None-Match: *`。未提供必需条件返回 428，已有版本不符返回 412 VERSION_MISMATCH。客户端保留本地编辑，展示服务端新版本供比较。版本条件遵循 [RFC 9110 的 If-Match 语义](https://www.rfc-editor.org/rfc/rfc9110.html#section-13.1.1)。
- **B** 表示跨对象业务命令。请求携带表中列明的基准版本或已绑定版本的候选标识。创建目标时仅从草稿提交需要此校验。服务端在同一事务内复核当前状态和约束，过期时返回 409 及重新查询方式。不能把旧决定套在新候选上。
- 同一写请求可同时要求 K 与 V 或 K 与 B。原键只查询原作业，不能触发第二次分析。对撤权、注销、销毁、修改凭据等敏感动作，前端不得在结果未知时静默重放。

## 4. 接口目录 <a id="catalog"></a>

[账号与档案](#api1) · [目标、知识与资源](#api2) · [工作台与计划](#api3) · [学习与草稿](#api4) · [成果、数据权利与分析](#api5) · [管理](#api6) · [未开放规划](#api7) · [字段约定](#api-fields)

**V1.0 本地功能版**　4.1～4.6 按[后端路由](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/main.py)和本机 OpenAPI `1.0.0` 列出 **99 条路径、134 个操作**，均省略前缀 `/api/v1`。每个操作只列一次。服务开关、用途授权和角色仍会限制可用性。4.7～4.8 保留设计意图，不计入上述数字。

按[第 3 节](#writes)，K 要求 `Idempotency-Key`，V 要求 HTTP 版本条件，B 核对业务版本或候选基准。横线表示无这三类附加条件。问号标记可选字段。GET 的筛选条件放在查询串，写入字段一般放在 JSON 正文。[身份与 CSRF](#access)规则始终适用。表中列出主要输入和成功状态，包含处理函数在运行时设置的 201、202 等分支。

### 4.1 账号、登录与个人数据 <a id="api1"></a>

M01、M02。除标记「匿名」的入口外均要求已登录。群体统计与模型用途分别授权。

| 方法与相对路径 | 条件 | 主要输入 | 成功响应与边界 | 需求 |
| --- | :---: | --- | --- | --- |
| `POST /auth/registrations` | K | 匿名。username、password、invite_code | 201 账号摘要。最后一个名额并发只成功一次 | FR-ACC-01 |
| `POST /auth/session` | — | 匿名。username、password | 200 账号摘要、角色、csrf_token，并设置 Cookie | FR-ACC-02、FR-ACC-05 |
| `GET /auth/session` | — | 当前登录 Cookie，无需 X-CSRF-Token | 200 当前账号、有效角色、csrf_token。过期返回 401 | FR-ACC-02 |
| `DELETE /auth/session` | — | 当前会话 | 204 撤销会话并清除 Cookie | FR-ACC-02 |
| `PUT /me/password` | — | current_password、new_password | 204 旧登录全部失效，要求重新登录 | FR-ACC-02、FR-ACC-03 |
| `GET /me/profile` | — | 本人 | 200 档案、有效偏好和来源。已有档案附 ETag，未建立时 exists=false | FR-ACC-04、FR-DATA-01 |
| `PUT /me/profile` | V | 完整手填档案及 disabled_inferences。首次用创建条件 | 201 首次创建或 200 覆盖，返回偏好、来源和 ETag | FR-ACC-04 |
| `GET /me/profile-suggestions` | — | state? | 200 推断、依据、适用范围和状态 | FR-DATA-01 |
| `POST /me/profile-suggestions` | K | 空请求体或 `{}`，按本人有效会话的实学时长中位数生成本机建议 | 201 时长偏好候选。模型建议另走 [M6 服务作业](#m6) | FR-DATA-01 |
| `POST /me/profile-suggestions/{sid}/decisions` | KB | version、decision 为 accept、edit、reject 或 delete，修改时附 value | 200 处理结果，确认后更新相应偏好。手动设置优先 | FR-DATA-01 |
| `GET /me/consents` | — | 本人 | 200 目标和困难授权在 items，另四项在 extensions，availability 按用途列出服务可用性。含 auth_rev，响应头 ETag 供[M6 新请求](#m6)核对授权 | FR-AI-02 |
| `PUT /me/consents` | V | ai_enabled 与 items，传 1～6 个互异用途及配对的 category、allowed | 200 最新授权与 ETag。可只更新一项，关闭总开关时全部 AI 用途失效 | FR-AI-02 |
| `GET /me/group-consent` | — | 本人 | 200 群体统计授权、版本与 ETag | FR-DATA-05 |
| `PUT /me/group-consent` | V | allowed | 200 更新后的群体统计授权与 ETag | FR-DATA-05 |
| `POST /me/exports` | — | current_password、categories、start_day?、end_day?、include_conversations? | 200 本人数据 ZIP，包含版本清单。按需生成，不缓存。仅关联会话的困难也随该会话的结算记录移入回收站而隐藏 | FR-DATA-02 |
| `POST /me/closure-requests` | K | current_password、confirm=true | 201 受理时间和到期时间，撤销会话并停止正常服务 | FR-DATA-04 |
| `POST /auth/closure-reversals` | — | 匿名。username、password、confirm=true | 204 冷静期内撤销，须重新登录。到期不恢复 | FR-DATA-04 |

### 4.2 目标、知识图谱与资源 <a id="api2"></a>

<a id="m2"></a>**目标与路线（M03、M04、M05）。** [本机预览](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/goals.py)只试算，模型解析须[单独授权](#m6)。预设用 `template_id`，自选用非空 `target_topic_ids` 并填写标题和完成条件，两者互斥。预览和创建时保留所选预设编号，改标题不改路线。仅传标题时，省略编号可按标题匹配，显式传 null 解除匹配。提交时将预览的 goal.options 展开到请求顶层。

[八个预设](11-deployment.md#python-content)只返回已载入且先修有效的项。仅有原包时只返回[月报](m2-verification.md)。`known_topic_ids` 限于本路线与 starting_points 的交集。language、free_only、excluded_media_types 是硬限制，preferred_language、media_types、session_min 影响排序。selected_resources 按阶段序号指定主选，如 `{"4":"pandas-api"}`。

| 方法与相对路径 | 条件 | 主要输入 | 成功响应与边界 | 需求 |
| --- | :---: | --- | --- | --- |
| `GET /domains` | — | 无 | 200 已发布领域、知识选项和档案默认值。Python 的 presets[] 含 id、title、criteria、topic_ids（含全部必要先修，按依赖排序去重） | FR-KG-01、FR-GOAL-01 |
| `GET /goals` | — | 无 | 200 本人目标列表，含状态、版本和选项。任务进度另查 progress | FR-GOAL-02 |
| `POST /goal-previews` | — | template_id?、description?、title?、目标字段和路线选项 | 200 本机试算的 goal、plan、input_revision 或待澄清的 missing | FR-GOAL-01、FR-PLAN-01、FR-RES-04 |
| `POST /goals` | K，草稿另验 B | title、template_id?、目标字段与选项。来自草稿时传 source_ref、source_version，采用解析另传 analysis_id | 201 建立 pending 目标。缺材料可保存，与预设草稿的编号不符返回 409 SOURCE_CHANGED | FR-GOAL-01、FR-GOAL-03 |
| `GET /goals/{goal_id}` | — | 目标 ID | 200 目标、完成条件、选项、版本与 ETag | FR-GOAL-02 |
| `PATCH /goals/{goal_id}` | KV | title、criteria、deadline、priority、experience 中要改的字段 | 200 更新后的目标及影响 | FR-GOAL-02 |
| `POST /goals/{goal_id}/transitions` | KB | version、action 为 pause、resume、complete 或 archive，outcome_ids? | 200 新状态和未来安排影响。达成必须本人决定 | FR-GOAL-02、FR-HELP-03、FR-OUT-01 |
| `DELETE /goals/{goal_id}` | KV | 本人确认移入回收站 | 204 保留独立学习记录和其他目标引用 | FR-GOAL-02、FR-DATA-03 |
| `GET /goals/{goal_id}/progress` | — | 目标 ID | 200 completed、total、任务、成果、未解决困难和 achieved_at。跳过项不计入总数，待复核项不计完成 | FR-GOAL-02、FR-OUT-01 |
| `POST /goals/{goal_id}/route-previews` | B | goal_version 及路线选项 | 200 候选阶段、步骤、依赖、缺口和 input_revision | FR-PLAN-01、FR-RES-05、FR-KG-04 |
| `POST /goals/{goal_id}/routes` | KB | input_revision 及预览时的选项 | 201 确认路线，目标转为 active。旧预览返回 409 PLAN_STALE，仍有缺口返回 409 MATERIAL_GAP | FR-PLAN-01、FR-RES-05 |
| `GET /goals/{goal_id}/route` | — | 目标 ID | 200 已保存的阶段及任务。待学章节失效或不再满足目标硬限制时，保留任务并返回 material=null | FR-PLAN-01 |
| `POST /goals/{goal_id}/tasks` | KB | 目标 version、action（add、skip、restore、remove、move），按动作传任务、知识点、材料项或序号 | 200 调整学习中的路线，返回目标和受影响任务 | FR-PLAN-01、FR-GOAL-02 |
| `GET /knowledge/graph` | — | domain_id?、goal_id?、focus_topic_id? | 200 节点、关系类型、掌握状态和复习标记 | FR-KG-01、FR-KG-02、FR-KG-04 |
| `GET /knowledge/topics/{topic_id}` | — | 知识点 ID，goal_id?、for_goal_id? | 200 前置、后续、本人状态、progress_version、依据和可见资源项 | FR-KG-02、FR-KG-03 |
| `POST /knowledge/topics/{topic_id}/assessments` | KB | progress_version（首次为 0）、level、reason、evidence_refs?、confirm_conflict?、review_requested? | 201 返回判断和依据。[冲突](08-algorithm-design.md#evidence)未确认时保留原级别，标记 needs_review=true。旧版本返回 409 VERSION_MISMATCH | FR-KG-03、FR-GOAL-03 |

**资源库与换课。** [本人材料](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/library.py)的 goal_ids 只管归类。修改时省略保留，传数组替换，空数组解除直接关联。已选的阶段或任务材料仍可在路线中查看。更换主课要另做[比较、预览与确认](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/library_switch.py)。

| 方法与相对路径 | 条件 | 主要输入 | 成功响应与边界 | 需求 |
| --- | :---: | --- | --- | --- |
| `GET /library/context` | — | 无 | 200 本人目标、阶段、可用知识点和可见的未解决困难 | FR-RES-01、FR-RES-04 |
| `GET /resources` | — | scope?、goal_id?、topic_id?、q?、kind?、language?、difficulty?、max_cost?、page? | 200 可用材料，包含来源、费用与覆盖情况。按目标筛选时包括直接关联的私人材料和已选阶段、任务材料，按资源去重 | FR-RES-01、FR-RES-03 |
| `POST /resources` | K | kind、title、url?、metadata?、items?、goal_ids?、verified? | 201 私人资源和本人目标关联。实体书可以没有 URL | FR-RES-01、FR-RES-02、FR-RES-03 |
| `GET /resources/{code}` | — | 可见资源 ID | 200 目录、资源项、知识映射和版本。本人私人资源另含直接关联的 goal_ids | FR-RES-02 |
| `PATCH /resources/{code}` | KV | 元数据、items?、goal_ids?、verified? 等 | 200 资源新版本和关联目标。已有目录项沿用原标识 | FR-RES-03、FR-RES-02 |
| `PATCH /resources/{code}/items/{item_id}/position` | KV | position，If-Match 用该项的 position_etag | 200 更新本人书签并返回资源详情。空字符串清除位置 | FR-RES-02、FR-RES-03、FR-LEARN-02 |
| `GET /resources/{code}/history` | — | 可见资源编号 | 200 历史版本、本人记录、书签和换课历史。旧版本不提供下架链接 | FR-RES-03、FR-RES-05 |
| `GET /resources/{code}/deletion-impact` | — | 本人私人资源编号 | 200 受影响的引用、未结束会话、version 和影响预览 ETag | FR-RES-03、FR-DATA-03 |
| `POST /resources/{code}/deletions` | KVB | version、current_password、confirm=true，If-Match 用删除影响 ETag | 204 删除私人材料。仍有未结束会话时返回 409 | FR-RES-03、FR-DATA-03 |
| `GET /library/support` | — | difficulty_id | 200 与本人困难相关的补充材料 | FR-RES-06、FR-HELP-02 |
| `POST /library/recommendations` | K | goal_id、stage，可选 preferred_language、free_only、session_min、max_difficulty | 200 当前主课、候选材料、剩余任务和缺口 | FR-RES-04、FR-RES-05 |
| `POST /resources/{code}/replacement-previews` | K | 目标与阶段，沿用比较条件 | 200 返回 choices、suggested_start、familiar、requirements、uncovered、blocked 和 input_revision | FR-RES-05 |
| `POST /resources/{code}/replacements` | KB | 相同条件、input_revision、start_item_id、confirm_shared?、reason? | 201 确认换课，返回更换记录，保留已学事实 | FR-RES-05 |

[换课预览](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/library_switch.py)的 choices 列出各起点的 prerequisites 和 focus_topic_ids，familiar 标出已掌握的部分。requirements 按任务给出 shared_goals 和 schedule_warnings。若有 `repair_shared=true`，须核对关联目标并传 `confirm_shared=true`（默认 false）。[页面](https://github.com/gjdhsvsv/skillpath/blob/main/frontend/src/LibraryCompare.vue)更换起点后清除勾选。漏确认、input_revision 不符或 blocked 非空返回 409 STATE_CONFLICT。起点不在 choices 中返回 422 INVALID_REFERENCE。

### 4.3 工作台、推荐、时间与周计划 <a id="api3"></a>

**首页入门材料。** `GET /workspace` 的 starter 为可空章节对象。仅本人无活跃或待确认目标且无未结束会话时，读取已审核、已上架且仍有效的官方 py.run 章节。非公开、撤下、失效或缺少映射时返回 null。demo_videos 标识本机演示或隔离测试环境，网页还要求本地访问和匹配的官方材料才显示可选分集。

M06、M07、M11。工作台给出可学活动。按阶段或碎片时间取得的推荐仅供选择，材料比较和换课见[资源库](#api2)。

`study.today[].scheduled` 表示任务是否已排在当天生效的计划中。按日预算排入的任务没有具体时刻，仍为 true。仅因当天产生记录而出现的任务为 false，归入自主学习，不产生计划提醒。`start_min` 仅表示开始分钟，可以为空。

| 方法与相对路径 | 条件 | 主要输入 | 成功响应与边界 | 需求 |
| --- | :---: | --- | --- | --- |
| `GET /workspace` | — | day? | 200 本人目标摘要、最近记录、starter、demo_videos 和 study，含本周用时、今日任务、可学活动、会话和未解决困难 | FR-LEARN-01 |
| `GET /tasks/{task_id}` | — | 活动 ID | 200 目标关联、知识点、完成条件、材料（当前失效或不符合活动目标的限制时为 null）、状态、续学位置、remaining_min 与 estimate_source | FR-PLAN-01、FR-LEARN-02 |
| `POST /recommendations` | K | scene=stage 传 goal_id。scene=fragment 传 device（phone、computer）、available_min，可选 goal_id、task_id、difficulty_id | 200 items 和 gaps。阶段返回主选、备选及理由，碎片活动可含估时和短步骤停止点。无匹配时给出原因 | FR-RES-04、FR-RES-06、FR-PLAN-07、FR-HELP-02 |

<a id="m3"></a>**日历与排程。** [M3 日历](m3-verification.md#p3-回放)按周一至周日读取，过去周只读。时段由 weekday（1～7）、start_min、end_min 表示，同日左闭右开，按 30 分钟对齐。M6 同时支持按日或整周给出分钟预算。只给整周预算时按 list_order 排列，day、start_min 为空。

| 方法与相对路径 | 条件 | 主要输入 | 成功响应与边界 | 需求 |
| --- | :---: | --- | --- | --- |
| `GET /calendar` | — | start_day?（周一）、end_day?（同周周日，含），默认本周 | 200 规则、例外、预算、当前计划、冲突和 input_revision | FR-PLAN-02、FR-PLAN-03 |
| `POST /calendar/rules` | KB | week_start、input_revision、scope、source?。slots、daily_min（7 项）、weekly_min、copy_from_week 四选一 | 201 更新后的日历，附规则地址和 ETag。时段可 replace、add、cancel | FR-PLAN-02、FR-PLAN-03 |
| `GET /calendar/rules/{rule_id}` | — | 本人时间规则 | 200 生效区间、时区、时段或预算及 ETag | FR-PLAN-02、FR-PLAN-03 |
| `PATCH /calendar/rules/{rule_id}` | KVB | 新规则与 week_start、input_revision、scope，If-Match 用规则 ETag | 200 更新后的日历和规则 ETag。已确认安排可能提示冲突 | FR-PLAN-03 |
| `DELETE /calendar/rules/{rule_id}` | KV | 只删除指定规则。取消单个时段用单次例外 | 204 受影响的周重新计算可用时间 | FR-PLAN-03 |
| `GET /plans` | — | week_start、view?（默认 current，可选 history） | 200 data.plans 和 input_revision。无计划时列表为空 | FR-PLAN-04、FR-PLAN-06 |
| `POST /plans/previews` | KB | week_start、input_revision、base_plan_id、restore_from_id?、lock_changes?、adjustments?、reorder? | 201 候选、差异、未排项、期限影响。首份计划基准为 null | FR-PLAN-04、FR-PLAN-05、FR-PLAN-06 |
| `GET /plans/{plan_id}` | — | 本人候选、当前或历史计划 ID | 200 明细、基准、状态、锁定和冲突 | FR-PLAN-05、FR-PLAN-06 |
| `POST /plans/{plan_id}/decisions` | KB | decision（confirm 或 reject）、base_plan_id、input_revision | 200 返回决定后的计划。拒绝保留原计划和日历例外 | FR-PLAN-05、FR-PLAN-06 |

保存作息后，用日历的 input_revision 和 current.id（首次为 null）预览。候选 items 中的 change 分为 retained、added、moved、unplaced，另列原因和期限影响。确认时原样回传候选基准，过期返回 409 PLAN_STALE，硬冲突返回 409 PLAN_CONFLICT。见[并发确认示例](#examples)和[跨周复验](m3-verification.md#缺陷与复验)。

### 4.4 学习会话、记录、日志与草稿 <a id="api4"></a>

<a id="m4"></a>**学习与续学（M07）。** 工作台、日历和路线共用[会话](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/study_sessions.py)。同一活动并发开始，只有一个请求新建会话。不同键的另一请求返回已有会话。暂停项须本人选择 resume，另一活动仍在计时则返回 409 SESSION_RUNNING。见 [M4 回归](m4-verification.md#证据位置)。

| 方法与相对路径 | 条件 | 主要输入 | 成功响应与边界 | 需求 |
| --- | :---: | --- | --- | --- |
| `GET /study-sessions` | — | 无 | 200 data.items，含本人运行中及暂停的会话 | FR-LEARN-02、FR-LEARN-06 |
| `POST /study-sessions` | K | task_id 或补学的 recommendation_id，item_id?、stop_at? | 201 新会话，或 200 复用原范围和位置 | FR-LEARN-01、FR-LEARN-02 |
| `GET /study-sessions/{sid}` | — | 学习会话 ID | 200 状态、起点、暂停区间、位置、本次范围、版本和已有结算引用 | FR-LEARN-02、FR-LEARN-06 |
| `POST /study-sessions/{sid}/transitions` | KB | version、action（pause、hold、resume、abandon、position）、position?、segment_sec? | 200 更新会话。position 动作须传位置，放弃后不能结算 | FR-LEARN-02、FR-LEARN-06 |
| `POST /study-sessions/{sid}/finish` | KB | version、result、duration_mode?、duration_sec?、position?、remaining_min?、feeling?、note? | 201 data 为唯一正式记录。同键重放返回原记录，换键重复结算返回 409 SESSION_ALREADY_SETTLED | FR-LEARN-03、FR-LEARN-04、FR-LEARN-06 |
| `GET /records` | — | goal_id?、journal_id?、start_day?、end_day?、limit?（默认 30，1～100） | 200 data.items。省略日期可跨周取最近记录 | FR-LEARN-03、FR-OUT-03 |
| `POST /records` | K | origin_key、local_day，可附标题、用时、任务、目标、知识点、材料项、结果、位置、感受和笔记 | 201 计划外补录，无须绑定任务。关联任务不会自动完成任务 | FR-LEARN-05 |
| `GET /records/{rid}` | — | 记录 ID | 200 位置、本人填写的剩余估时、实际用时、关联、来源与版本 | FR-LEARN-03 |
| `PATCH /records/{rid}` | KV | duration_sec、remaining_min、position、note、feeling 中要改的字段 | 200 新记录与 ETag。更正位置时保留会话中本人手动改写的位置 | FR-LEARN-03、FR-LEARN-05 |
| `DELETE /records/{rid}` | KV | 移入回收站 | 204 排除统计并提示检查失去依据的判断 | FR-DATA-03 |

**计时核对。** [同日重登、跨日或本段超过 4 小时](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/study_sessions.py)时，暂停或继续前核对本段实学秒数 segment_sec，不得超过本段经过时长。正常暂停后恢复无需传秒数。结算按本人本地结算日记一次，跨日不拆分。

**结束与保存分开。** 页面点「结束学习」时，正常运行的会话先发 pause。已暂停的会话不重复暂停。服务端要求核对而未提供本段时间时返回 422 和 `details.missing = "segment_sec"`。页面可直接发 hold，或收到该明确拒绝后改发 hold。hold 只接受运行中的会话，不可传 segment_sec。它停止计时并冻结上一段的时间，保留已确认的 elapsed_sec，待核对秒数由 segment_sec 返回。待核对时可以修正总时长、采用有效估时或先核对再继续。零秒按普通暂停处理。暂停成功不创建记录，只有 finish 成功才计入统计。

**日志与困难。** 手填和本机提取均可独立使用。先保存原文，提取后按条目确认。另见[日志示例](#examples)与[自动入队条件](#m6)。

| 方法与相对路径 | 条件 | 主要输入 | 成功响应与边界 | 需求 |
| --- | :---: | --- | --- | --- |
| `GET /journal-options` | — | 无 | 200 本地日期及可选的本人目标、任务、知识点和材料 | FR-LEARN-05 |
| `GET /journals` | — | kind?、start_day?、end_day?、cursor?、limit? | 200 data.items 和 next_cursor，正文按需读取 | FR-LEARN-05 |
| `POST /journals` | K | body、local_day、kind?、title?、record_ids?、draft? | 201 保存原文。request_analysis 只能省略或为 false，提取另行确认 | FR-LEARN-05、FR-AI-02 |
| `GET /journals/{jid}` | — | 日志 ID | 200 原文、来源、已关联记录、提取状态与版本 | FR-LEARN-05 |
| `PATCH /journals/{jid}` | KV | title?、body?、local_day?、record_ids?、draft? | 200 新版本，旧提取候选失效，已确认记录保留 | FR-LEARN-05 |
| `DELETE /journals/{jid}` | KV | 移入回收站 | 204 保留已确认的独立活动 | FR-DATA-03 |
| `POST /journals/{jid}/extractions` | KB | source_version、confirmed=true。默认本机提取，可传 service_job_id 或 use_accepted=true 使用相同正文的已采纳建议 | 200 本人手写日志的 extraction_id 和候选，不新增学习记录 | FR-LEARN-05、FR-AI-03 |
| `POST /journals/{jid}/extraction-decisions` | KB | source_version、extraction_id、items。逐项传 item_id 和 decision（link、create、ignore） | 200 关联及新增记录。同一决定不重复入账，原文变化返回 409 SOURCE_CHANGED，任一项无效整批回滚 | FR-LEARN-05、FR-AI-03 |
| `GET /difficulties` | — | topic_id?、state?、session_id?、record_id? | 200 困难标识、版本、source_version、会话与记录引用、原始反馈、已采取措施和结果 | FR-HELP-01 |
| `POST /difficulties` | K | session_id、record_id 二选一。category?、categories?、description?、topic_id?、item_id?、[review_auth_rev?](#m6) | 201 多类原因去重，仅描述时归 other。缺版本、传 0 或版本过期只给本机建议 | FR-HELP-01、FR-HELP-02 |
| `GET /difficulties/{did}` | — | 本人困难条目 | 200 原始反馈、会话与记录引用、处理历史、状态、source_version 与 ETag | FR-HELP-01 |
| `PATCH /difficulties/{did}` | KV | state=resolved、action 或 result，或单独补 record_id、单独传 decision=reject | 200 困难与 ETag。拒绝建议或解决困难不会自动提升知识等级 | FR-HELP-01 |

**补关联。** 计时中用 session_id 提交困难。结算后，按困难的 ETag 和独立请求键只提交 record_id，限同一会话的本人记录。补关联只改变 version，分析用的 source_version 保持不变。失败时只重试补关联，不能重复结算或发起分析。

**[目标草稿](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/drafts.py)和[其他草稿](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/journal_drafts.py)。** 两类列表的 limit 默认为 20，范围 1～100。meta.has_more 为真时将 next_cursor 原样作为 cursor 传回。首次保存用 `If-None-Match: *`，覆盖和放弃用草稿的 ETag。正式提交与对应版本的草稿清理在同一事务完成，见[断网恢复](#recovery)。

| 方法与相对路径 | 条件 | 主要输入 | 成功响应与边界 | 需求 |
| --- | :---: | --- | --- | --- |
| `GET /drafts` | — | kind?（仅 goal）、cursor?、limit? | 200 本人目标草稿摘要，按保存时间及标识倒序 | FR-LEARN-06 |
| `GET /drafts/goal/{key}` | — | 目标草稿键 | 200 content、source_ref、source_version 和 ETag | FR-LEARN-06 |
| `PUT /drafts/goal/{key}` | KV | content 仅在 mode=preset 时可指定 template_id，缺省沿用 excel-monthly。base_version 省略或为 null | 201 新建或 200 覆盖，返回解析和建目标所需的来源、版本与 ETag | FR-LEARN-06 |
| `DELETE /drafts/goal/{key}` | KV | 目标草稿版本 | 204 放弃该版草稿 | FR-LEARN-06 |
| `GET /working-drafts` | — | kind?（journal、note、calendar、outcome）、cursor?、limit? | 200 本人草稿摘要，不含正文 | FR-LEARN-06 |
| `GET /working-drafts/{kind}/{key}` | — | 草稿种类与键 | 200 正文副本、base_version、saved_at 和 ETag | FR-LEARN-06 |
| `PUT /working-drafts/{kind}/{key}` | KV | content、base_version?。编辑已有日志还须保留 content.base_etag | 201 新建或 200 覆盖，返回新 ETag。正式对象保持不变 | FR-LEARN-06 |
| `DELETE /working-drafts/{kind}/{key}` | KV | 指定草稿版本 | 204 放弃草稿，保留正式对象 | FR-LEARN-06 |

### 4.5 成果、数据权利与后台分析 <a id="api5"></a>

M01、M08、M09。记录与统计按本人本地结算日归属，start_day 含当天，end_day 不含当天。任务完成依据被删除后，可在[回收站](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/privacy.py)查看待复核任务。

| 方法与相对路径 | 条件 | 主要输入 | 成功响应与边界 | 需求 |
| --- | :---: | --- | --- | --- |
| `GET /outcomes` | — | goal_id?、archived?、kind?、page?、limit? | 200 成果、来源和知识依据摘要 | FR-OUT-02 |
| `POST /outcomes` | K | title、description 或 url、goal_id?、topic_ids?、kind?（exam、project、milestone）、origin?（self、reference）、local_day?、archived?、draft? | 201 成果与引用。本人达成确认走目标状态接口 | FR-OUT-01、FR-OUT-02 |
| `GET /outcomes/{oid}` | — | 本人成果 ID | 200 可见成果、相关依据及 ETag | FR-OUT-02 |
| `PATCH /outcomes/{oid}` | KV | 标题、说明、引用、来源修正或切换 archived | 200 新版本，提示复核相关依据 | FR-OUT-02 |
| `DELETE /outcomes/{oid}` | KV | 本人成果及当前 ETag | 204 移至回收站 | FR-OUT-02、FR-DATA-03 |
| `GET /statistics` | — | start_day?、end_day?、goal_id?，默认本周 | 200 用时、唯一记录数、每日明细、未知时长数、目标进度、成果数、知识依据、待复核数及 fact_rev | FR-OUT-03、FR-OUT-01 |
| `GET /deletion-impact` | — | kind、id | 200 本人的受影响引用、版本和恢复范围。私人资源也可直接查资源删除影响 | FR-DATA-03 |
| `GET /recycle-bin` | — | kind?、page?、page_size? | 200 本人回收项、版本和到期时间。meta 含待复核数及 pending_tasks | FR-DATA-03 |
| `POST /recycle-bin/{kind}/{id}/decisions` | KB | version、decision（restore、purge）。彻底删除另传 current_password 和 confirm=true | 200 恢复及未恢复关联清单，或 204 彻底清理。可用 If-Match 核对回收项的影响预览 | FR-DATA-03 |
| `POST /me/task-reviews/{id}/decisions` | KB | pending_tasks 中的任务 ID 和 version，decision 为 keep_completed 或 reopen | 204 保持完成或重开任务，解除待复核标记。依据变化返回 409 | FR-DATA-03、FR-OUT-03 |

**可选分析。** [第 6.1 节](#m6)列出各用途的授权和版本条件。轮询只读已有结果。关闭服务、缺少授权或用尽额度时，仍可手填和使用本机规则。

| 方法与相对路径 | 条件 | 主要输入 | 成功响应与边界 | 需求 |
| --- | :---: | --- | --- | --- |
| `POST /analyses` | KVB | purpose（goal_parse、difficulty_review）、source_ref、source_version。If-Match 用授权 ETag。仅目标解析可选 `Prefer: respond-async` | 200 可用结果或 202 已受理。目标按 analysis_id 查询，困难按作业 id 查询 | FR-AI-01、FR-AI-02、FR-AI-03、FR-AI-06、FR-GOAL-01 |
| `GET /analyses/{analysis_id}` | — | 本人目标解析编号 | 202 仍在处理，200 返回可编辑候选。[已失效的旧编号](#retry-receipts)返回 404 | FR-AI-01、FR-AI-03、FR-GOAL-01 |
| `GET /jobs/{jid}` | — | 本人困难分析作业编号 | 202 排队或运行中，200 返回终态及可见建议或错误码 | FR-AI-04、FR-AI-06 |
| `POST /jobs/{jid}/decisions` | KB | 作业 version、decision（accept、reject），接受时可改 next_action | 200 处理后的困难分析作业，拒绝后隐藏候选 | FR-AI-03、FR-HELP-02 |
| `GET /service-materials` | — | 无 | 200 供比较的已审核公共材料项，含 item_code、标题和分钟数 | FR-RES-04、FR-AI-03 |
| `GET /service-profile-preview` | V | If-Match 用授权 ETag，不接收自报统计 | 200 本人的样本数、中位秒数、上下界分钟数和预览 ETag。有效样本不足 3 次返回 409 | FR-DATA-01、FR-AI-02 |
| `POST /service-jobs` | KV | purpose、confirmed=true。文本用途另传 text 和授权 ETag。profile_review 只用统计预览 ETag，不传 text | 202 排队或运行中，复用终态返回 200。Location 指向具体作业 | FR-AI-01、FR-AI-02、FR-AI-04 |
| `GET /service-jobs/{jid}` | — | 本人服务作业编号 | 200 状态、有效候选或错误码及作业 ETag。处理中附 Retry-After | FR-AI-04、FR-AI-06 |
| `POST /service-jobs/{jid}/decisions` | KVB | 作业 version、decision（accept、reject），If-Match 用作业 ETag | 200 处理后的作业。接受时长建议即确认该偏好，手填优先。其余候选仍须业务确认 | FR-AI-03、FR-DATA-01 |
| `GET /me/ai-activity` | — | cursor?、limit?（1～100） | 200 近 90 天的本人活动、模板、用量和处置结果。到期隐藏不冲销账目 | FR-AI-04、FR-AI-05 |

[文本用途](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/service_candidates.py)包括 journal_extract（日志提取）、resource_mapping（目录映射）和 resource_recommendation（资源比较）。比较须传 2～5 个不同的 item_codes。仅管理员处理公共目录映射时可传 public_review=true。候选通过校验也不会直接发布材料或新增学习记录。

### 4.6 管理员操作 <a id="api6"></a>

M10 提供管理入口，M01、M04、M05 和 M09 维护各自数据。下列操作均要求管理员身份。账号管理不授予查阅私人学习内容的权限。

| 方法与相对路径 | 条件 | 主要输入 | 成功响应与边界 | 需求 |
| --- | :---: | --- | --- | --- |
| `GET /admin/invitations` | — | state?、page?、page_size? | 200 邀请码标识、额度、已用次数、有效期与状态 | FR-ADM-01 |
| `POST /admin/invitations` | K | max_uses、expires_at | 201 新邀请码仅首次成功时显示。重放只返回标识与状态，遗失可撤销重建 | FR-ADM-01 |
| `POST /admin/invitations/{invitation_id}/revocations` | K | confirm=true | 204 后续注册拒绝该码，既有账号不受影响 | FR-ADM-01 |
| `GET /admin/accounts` | — | status?、page?、page_size? | 200 账号管理必要信息，不含私人学习资料 | FR-ADM-01、FR-ACC-05 |
| `GET /admin/accounts/{account_id}` | — | 受管理账号 ID | 200 账号状态、版本和 ETag，无学习数据 | FR-ADM-01 |
| `POST /admin/accounts` | K | username、initial_password，仅创建学习者 | 201 账号摘要，不回显初始密码 | FR-ADM-01 |
| `PATCH /admin/accounts/{account_id}` | KV | status 为 active 或 disabled、reason | 200 更新状态并使失效会话不可用。不能借启用撤销注销 | FR-ADM-01 |
| `POST /admin/accounts/{account_id}/password-resets` | KB | version、current_password、new_password、identity_verified=true | 204 重置成功并撤销目标账号旧登录会话 | FR-ACC-03、FR-ADM-01 |

**知识与材料。** [知识批次](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/knowledge_admin.py)预览后整体提交。必要先修只允许同领域的有效知识点，跨域返回 422 INVALID_REFERENCE，成环返回 422 DEPENDENCY_CYCLE。[公共材料](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/library_reviews.py)先建审核单，审核决定才影响公共库。目录分析只提供候选，见[服务作业](#api5)。

| 方法与相对路径 | 条件 | 主要输入 | 成功响应与边界 | 需求 |
| --- | :---: | --- | --- | --- |
| `GET /admin/knowledge` | — | 无 | 200 领域、知识点、关系、汇总阈值及版本 | FR-ADM-02 |
| `POST /admin/knowledge/previews` | B | version 及 domains、topics、edges、merges、group_minimum 中的变更 | 200 数量、警告和 input_revision。关系成环时返回 422 | FR-ADM-02 |
| `POST /admin/knowledge/decisions` | KB | 原批次 batch、预览的 input_revision | 200 复核后发布。批次或基准已变需重新预览 | FR-ADM-02 |
| `GET /admin/materials` | — | q?、page? | 200 公共材料清单和可用知识点 | FR-ADM-03 |
| `GET /admin/materials/{code}` | — | 公共材料编号 | 200 当前材料、章节、映射和版本 | FR-ADM-03 |
| `GET /admin/material-reviews` | — | state?（默认 pending，另有 published、rejected）、page? | 200 审核单摘要和 more | FR-ADM-03 |
| `POST /admin/material-reviews` | K，按操作 B | operation 为 create、update 或 withdraw。新建传 1～25 份 items，修改或下架传 target_id、base_version，修改另传 1 份 items | 201 待审单及校验结果 | FR-ADM-03 |
| `GET /admin/material-reviews/{key}` | — | 审核单编号 | 200 详情、问题、目标材料及 ETag | FR-ADM-03 |
| `PATCH /admin/material-reviews/{key}` | KV | 修订后的 items | 200 更新待审内容及校验结果 | FR-ADM-03、FR-ADM-04 |
| `POST /admin/material-reviews/{key}/decisions` | KB | version、decision（publish、reject）、reason? | 200 发布、下架或拒绝结果。发布前再核对材料版本和映射 | FR-ADM-03、FR-AI-03 |

**[服务管理](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/services.py)。** 以下四项写操作都须传管理员自己的 current_password。地址、模型与密钥由部署端管理，HTTP 请求不接收模型密钥。

| 方法与相对路径 | 条件 | 主要输入 | 成功响应与边界 | 需求 |
| --- | :---: | --- | --- | --- |
| `GET /admin/ai-settings` | — | 无 | 200 模型、开关、部署状态、预算、计价、轮换状态和 ETag | FR-ADM-05 |
| `PUT /admin/ai-settings` | V | enabled、六项 switches、monthly_tokens、input_price、output_price（单价可同时为 null） | 200 最新配置。可选传幂等键 | FR-ADM-05、FR-AI-04 |
| `POST /admin/ai-settings/rotation` | KV | step 为 start 或 finish，If-Match 用配置 ETag | 200 轮换交接状态。仅支持已配置受保护凭据的本机演示环境，完成交接后服务仍关闭 | FR-ADM-05 |
| `GET /admin/prompt-versions` | — | 无 | 200 各用途的模板原文、版本、激活状态和 ETag，不含私人输入 | FR-AI-05 |
| `POST /admin/prompt-versions/{template_id}/activations` | KVB | expected_active_id、reason（comparison、rollback、improvement），If-Match 用模板列表 ETag | 200 切换或回退后的版本列表。历史调用保留原版本 | FR-AI-05 |
| `GET /admin/usage` | — | month?、account_id? | 200 用量、费用估算、失败分类、全局占用及跨月待核对项 | FR-ADM-05、FR-AI-04 |
| `POST /admin/ai-calls/{cid}/settlements` | K | confirmed_ended=true、input_tokens、output_tokens | 200 返回核定的调用编号。仅核对已结束且用量待确认的调用，不重发 | FR-ADM-05、FR-AI-04 |
| `GET /admin/ai-audit` | — | 无 | 200 最近 180 天内至多 50 条服务管理事件，含操作者标识、动作、时间与必要详情 | FR-ADM-05、FR-AI-05 |

### 4.7 未开放的规划路径 <a id="api7"></a>

**以下均未在 RC.1 开放。** 保留原设计用途供后续评估，客户端只调用 4.1～4.6 列出的操作。

| 规划路径 | 原设计意图 | RC.1 的实际边界 |
| --- | --- | --- |
| `/admin/reviews` 及单号下的详情、decisions、analyses | 统一提案、批量审核、修正、分析与发布 | [管理端](#api6)分别处理知识批次和公共材料审核单。目录映射走服务作业 |
| `/admin/status`、`/admin/audit` | 汇总队列、存储、备份状态并按类别查询全系统审计 | 只提供服务配置、用量和 AI 管理审计。部署检查见[运行维护](11-deployment.md#operations) |
| `/jobs` 集合的 GET | 统一列出本人待处理作业 | [分析](#api5)分目标、困难和服务作业按编号查询。个人 AI 活动提供历史与用量 |
| `/recommendations` 的 GET、`/recommendations/{id}/decisions` | 列出已保存建议，支持稍后处理、忽略或选中 | 该集合当前仅支持 POST 获取阶段或碎片候选。换课、排程和困难建议分别确认 |
| `/notifications` | 页面加载时读取本人通知 | [工作台](#api3)提供学习摘要，未提供通知列表或未读计数 |
| `/assistant/responses`、`/reports`、`/reports/{id}` | FR-AI-07 流式对话、FR-OUT-04 按事实版本生成和查询报告 | [流式示例](#async)仅为设计。现有统计和本人数据导出可独立使用 |
| `/resources/{id}/submissions`、`/knowledge/topics/{id}/self-checks` | FR-RES-08 主动分享私人材料、FR-KG-05 自愿短自检 | 私人材料与公共审核分开。本人可手动修正知识判断 |

### 4.8 复用已有接口的可选功能

以下为可选扩展方向。预留字段不属于 RC.1 请求模型，已有能力以目录和相应请求模型为准。

| 需求 | 后续设计意图 |
| --- | --- |
| FR-GOAL-04 · S | 在目标预览中增加探索意图和可跳过的短诊断 |
| FR-RES-07 · S | 库内材料有缺口时，按开关和授权选择联网补充。当前不传 allow_external |
| FR-PLAN-08 · S | 在周计划预览中比较排程模式后切换。当前按日历输入决定计划模式 |
| FR-LEARN-07 · S、FR-LEARN-08 · C | 组合跨页提示、受限搜索与专注模式，复用会话和笔记 |
| FR-HELP-04、FR-HELP-05 · S | 结合困难跟踪、补学和重排，预览临时减量期限 |
| FR-OUT-05 · C | 支持单份报告的 Markdown 下载 |
| FR-ADM-06 · C | 增加审核与服务趋势汇总，低样本不返回细分结论 |

### 4.9 跨接口通用字段 <a id="api-fields"></a>

| 字段 | 约束 |
| --- | --- |
| kind | 目标为 project、course 或 skill。材料为 course、video、book、document、project、tutorial 或 reference。可写文字为 journal、note，summary 的生成正文只读 |
| scene | 通用推荐只接受 stage、fragment。碎片推荐要传可用分钟数和设备，换课另走资源库 |
| level | unknown、learning、struggling、understood、applied 分别表示未知、学习中、存在困难、基本理解、能够应用。复核状态另行记录 |
| result | 结算取 completed、partial 或 unfinished。短步骤不能完成整项任务，完成任务也不自动确认目标达成 |
| duration_mode | measured 扣除暂停段，corrected 用本人修正的 duration_sec，estimated 只用仍有效的估时。省略时，有秒数按 corrected，无秒数按 measured |
| remaining_min | 原任务部分完成时可填剩余正整数分钟。修正记录时可传 null 清除自报值。任务查询另有 estimate_source，见[碎片时间规则](08-algorithm-design.md#fragment) |
| scope_kind、stop_at | 整项为 task，短步骤为 step。开始短步骤须原样传回 stop_at，服务端核对停止位置及估时。复用时保留原范围 |
| position | 字符串，例如“第 3 章第 12 页”。学习记录、会话位置与资源项书签各有自己的更新入口 |
| source_ref、source_version | 目标解析用目标草稿返回的 goal_draft 引用和版本。困难分析用 difficulty、困难 ID 及 source_version，不能以编辑版本 version 替代 |
| version、input_revision | 按查询或预览原样回传。周计划使用整数修订号，知识批次和换课使用各自预览返回的字符串。首次排程的 base_plan_id 为 null |
| scope | 日历规则取 once、range、future。日期范围包含结束日。仅传 slots 时，future 设置每周作息，once 设置本周取消清单 |
| current_password | 敏感操作时验证操作者本人，不进入响应、日志或持久化草稿 |

## 5. 关键交互示例 <a id="examples"></a>

下列路径用花括号标出待替换的参数，ID 为示意值。响应只摘录相关字段。示例省略公共 Cookie、来源校验和 CSRF 头，真实请求按第 2、3 节携带相应头部。各示例相互独立。

### 5.1 从目标到第一项学习活动

| 顺序 | 调用 | 数据如何传递 |
| --- | --- | --- |
| 1 | POST /goal-previews → POST /goals | 预设或手填「用 Python 合并月报」，先试算。自然语言解析可先走第 6 节。本人确认目标后才创建并返回目标 ID 和版本 |
| 2 | POST /recommendations | 使用 stage 场景和目标 ID，得到主资源、理由、备选与缺口。若无合适材料，仍保留已建目标 |
| 3 | POST /goals/{goal_id}/route-previews | 提供 goal_version 和选材条件，取得阶段、步骤、依赖、材料缺口及 input_revision |
| 4 | POST /goals/{goal_id}/routes | 本人确认后回传相同选项和 input_revision。服务端复算并核对材料和约束，生成任务 ID |
| 5 | GET /calendar → POST /plans/previews → POST /plans/{plan_id}/decisions | 可跳过本步，直接开始已选任务。已有时段时预览并确认计划。首次创建没有当前计划，base_plan_id 为 null。只给预算时返回清单 |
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
        "reason": "这项练习可用手机完成，预计需要 10 分钟。"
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
POST /api/v1/study-sessions/{sid}/finish HTTP/1.1
Content-Type: application/json
Idempotency-Key: 36ba91c4-5840-43b4-866e-4b920413ab71
```

```json
{
  "version": 3,
  "result": "completed",
  "duration_sec": 1800,
  "position": "读取工作表",
  "note": "已经能读入两张表，字段名不同还不会处理。"
}
```

以 sid=ss_7 为例。事务提交后返回 201，Location 为 `/api/v1/records/rec_A`。

```json
{
  "data": {
    "id": "rec_A",
    "session_id": "ss_7",
    "task_id": "task_read",
    "goal_ids": ["g_sales", "g_monthly"],
    "result": "completed",
    "duration_sec": 1800,
    "duration_mode": "corrected",
    "version": 1
  },
  "trace_id": "tr_finish_1"
}
```

- 正常计时扣除暂停段和结束后填写反馈的时间。中断后可先核对并继续，也可直接修正用时、采用本次有效估时或放弃。无日志也能结束。
- 两个目标都能看到 rec_A，全局只增加 1,800 秒。任务完成不直接改变知识等级。
- 提交成功但响应丢失时，同键重发返回 rec_A。不同键再次结束同一会话返回 409 SESSION_ALREADY_SETTLED 及本人可访问的记录引用。页面可以直接查看已有结果。
- 记录和任务状态在同一事务提交。若还要反馈困难，另向 `POST /difficulties` 传 record_id 和反馈内容。可选分析的 job_id 由困难接口返回，分析失败不影响已保存的记录。

### 5.3 从日志提取已有和新增活动

上午学习文件操作的 60 分钟已有记录，下午看了 30 分钟 Pandas。先保存日志，再向 `POST /journals/{jid}/extractions` 传 `{"source_version":2,"confirmed":true}` 做本机提取。核对返回的 extraction_id、item_id 和已有记录后，向 `POST /journals/{jid}/extraction-decisions` 一次提交决定。

```json
{
  "source_version": 2,
  "extraction_id": "extract_3",
  "items": [
    {"item_id": "part_1", "decision": "link", "record_id": "rec_morning"},
    {
      "item_id": "part_2",
      "decision": "create",
      "activity": {
        "title": "学习 Pandas",
        "local_day": "2026-12-21",
        "duration_sec": 1800,
        "goal_ids": ["g_sales"]
      }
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
    "items": [
      {"task_id":"T1","change":"retained","completed":true},
      {"task_id":"T3","change":"retained","locked":true},
      {"task_id":"T2","change":"moved","day":"2026-12-24"},
      {"task_id":"T4","change":"moved","day":"2026-12-25"},
      {"task_id":"T5","change":"unplaced","day":null,"reason":"可用时段不足"}
    ]
  },
  "trace_id": "tr_preview"
}
```

用户认可后，以 plan_7 替换 plan_id，向 `POST /api/v1/plans/{plan_id}/decisions` 发送确认命令。

```json
{"decision":"confirm","base_plan_id":"plan_6","input_revision":18}
```

服务端核对候选保存的基准和最新业务事实，锁定本人的规划修订行，重新检查前置、资源、时间、已完成和锁定约束。成功时返回 200 和生效版本。decision 为 reject 时保留 plan_6 和已保存的日历例外，并继续提示冲突。

如果另一个窗口先确认了不同候选，当前请求返回 409，前端保留用户选择，展示新差异后再决定。不可自动把旧确认套到新计划。

```json
{
  "error": {
    "code": "PLAN_STALE",
    "message": "作息、任务或周计划已变化，请刷新后重新预览。",
    "retryable": false
  },
  "trace_id": "tr_conflict"
}
```

## 6. 后台处理与 SSE <a id="async"></a>

### 6.1 发起分析与查询

<a id="m2-parse"></a>**V0.1 M2 可选同步解析。** [单一部署配置](11-deployment.md#tongji)指向同济大学人工智能服务平台，默认模型 Qwen4-35B-A3B。[Chrome 验收](https://github.com/gjdhsvsv/skillpath/blob/main/frontend/acceptance/goals.spec.ts)已验证页面展示平台、模型和校内额度提示，两项开关默认关闭。勾选、预览和保存授权均不触发解析。失败可手填或本地预览，见[用量与失败处理](07-ai-design.md#m2)。

1. GET /me/consents 返回 available、ai_enabled、items、auth_rev 和供展示的 provider_name、model。配置非法时 model 为 null。响应头 ETag 绑定账号、授权版本与当前配置，PUT /me/consents 用 If-Match 回传。M2 传 ai_enabled 和目标授权（purpose=goal_parse、category=goal_draft、allowed）。[M5](#m5) 扩展第二项。地址或模型变化须重新确认。浏览器不接收地址或密钥，也不能指定模型。
2. 服务可用且两项开关都允许时，本人主动 POST /analyses（KB），传 purpose=goal_parse 和已保存草稿的 source_ref、source_version。命中常见隐私模式返回 422 PRIVATE_INPUT。后端在 TLS 建连后、向平台发送 POST 前复核配置、凭据、授权和来源版本。建连期间撤权返回 403 CONSENT_REQUIRED，草稿保留，解析请求不外发。成功返回 200、analysis_id 和可编辑的 candidate，无需轮询。
3. 采用建议时保留原描述，用 manual 模式把 analysis_id 写入草稿 content。本人确认后，POST /goals 在顶层带相同 analysis_id 和最新草稿来源与版本。两次写入均复核当前配置、授权与来源。撤权后旧建议失效，继续采用返回 403 CONSENT_REQUIRED，可放弃建议重新手填。

**[模拟复验](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_analyses.py)。** 发送前数据库复查暂时失败，返回 503 SERVICE_UNAVAILABLE，取消预留，未发送请求。等待响应期间部署配置改变，返回 503 AI_DISABLED，丢弃候选并核算已知用量。本地规则预览仍可用。

**实测边界。** M2 同济实测通过授权和草稿接口提交[合成月报目标](https://github.com/gjdhsvsv/skillpath/blob/main/data/test/goal.json)，POST /analyses 返回结构合规的候选和两个追问。拒绝后正式目标未变，本地规则预览仍可用。编辑采用、本人确认和重开首节由迁移前的模拟用例覆盖。

<a id="m5"></a>**V0.1 M5 [本机终验](m5-verification.md#本机复现)（2026-12-27）。** 以 `1f23c14` 和当轮工作区变更为基线，Python 575/575（54.94 秒）、Vitest 20/20、[独立测试库 Chrome](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/browser_run.py) 37/37 通过。另复跑 241 项授权、预算、协议与作业用例，全部通过，不重复累计。授权设置折叠后重开、[干净环境初始化与旧库升级](05-database-design.md#m5)均已验证，用户验收待进行。

| Chrome 环境与分组 | 通过数 | 用时 |
| --- | ---: | ---: |
| 测试库 · 基础流程 | 3/3 | 7.0 秒 |
| 测试库 · 目标与日历回归 | 13/13 | 29.6 秒 |
| 测试库 · 学习 | 11/11 | 34.1 秒 |
| 测试库 · [困难分析](https://github.com/gjdhsvsv/skillpath/blob/main/frontend/acceptance/reviews.spec.ts) | 10/10 | 18.2 秒 |
| [演示库 · 工作台](https://github.com/gjdhsvsv/skillpath/blob/main/frontend/e2e/workspace.spec.ts)（另计） | 3/3 | 7.2 秒 |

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

**首次提交困难。** 网页将提交时本人看到且已保存的全局 auth_rev 作为 review_auth_rev 发送。授权状态未知、变更未保存或本次仅在本机保存时，网页传 0。传 0 或版本与服务端全局 auth_rev 不符时，仍保存反馈并返回 201，job_id 为 null。只有正整数版本匹配时才继续检查入队条件。V0.1 M5 允许 API 客户端省略该字段并沿用服务端授权。[M6](#m6) 已改为省略时仅保存到本机。

自动入队还需部署就绪、本人已授权，且知识困难有具体描述并通过隐私检查。设备限制、空描述、命中隐私规则或未授权均不入队，规则建议仍可用。入队后按[困难分析版本 review_rev](05-database-design.md#m5)复核，单独修改目标解析授权不影响已有困难作业。

**重试保存困难。** review_auth_rev 不计入[业务幂等指纹](#writes)。同一内容、同一请求键已有成功结果时，只返回原困难，不新增作业或重新分析。[网页重试](https://github.com/gjdhsvsv/skillpath/blob/main/frontend/src/study.ts)时，来源、类别和描述不变就沿用原键，授权版本变化则传 0。[工作台补存](https://github.com/gjdhsvsv/skillpath/blob/main/frontend/src/StudyBoard.vue)固定传 0。授权不明时保存失败，重试仍只在本机保存。Chrome 复验中，读取授权失败且首次保存响应丢失，恢复授权读取后仍以原键和 0 重试。返回 201、Idempotency-Replayed: true 和原困难，job_id 仍为 null。

**Job** 含 id（UUID）、status（queued、running、cancelled、stale、failed、needs_review 或 succeeded）、version、source_id（困难 UUID）、source_version、error_code（字符串或 null）、result（ReviewCandidate 或 null）、decision（accept、reject 或 null）、chosen_action（字符串或 null）。

**ReviewCandidate** 仅含 possible_cause、next_action、check，每项为 1～180 字符的文本，不含链接或外部编号。拒绝、撤权或解决困难后隐藏旧候选。各环节的复核和超时处理见 [M5 AI 约定](07-ai-design.md#m5)。

<a id="m6"></a>**M6 实现调整。** 以下路径均相对 `/api/v1`，成功结果在 data 内。本人数据读取及 POST 均带 X-CSRF-Token，提交分析与决定还需 Idempotency-Key。原统一入口构想保留为设计，本节的日志作业示例按 RC.1 展示。

**新请求如何核对授权。** 用 `If-Match` 原样回传下表指定的 ETag。[consent_tag](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/service_policy.py) 将授权页版本绑定到本人、全局 auth_rev、服务地址和模型。已受理作业仍按对应用途的授权版本复核。服务可用时，未授权返回 403 CONSENT_REQUIRED。已授权但缺少必需版本返回 428 PRECONDITION_REQUIRED，版本不符返回 412 VERSION_MISMATCH。两种版本错误均不预留额度、不发送请求，重新核对后再提交。

| 请求 | If-Match 取自 |
| --- | --- |
| `POST /analyses` 目标解析（同步、异步）或手动困难分析 | `GET /me/consents` 的 ETag，另验正文 source_version |
| `POST /service-jobs` 日志提取、目录映射、资源比较 | `GET /me/consents` 的 ETag |
| `GET /service-profile-preview` 获取时长统计 | `GET /me/consents` 的 ETag |
| `POST /service-jobs` 提交时长分析 | 本人核对过的统计预览 ETag |

**保存困难。** `POST /difficulties` 使用正文 [review_auth_rev](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/difficulties.py)（严格整数 ≥ 0）。省略、传 0 或与当前全局 auth_rev 不符，仍返回 201 和本机建议，job_id 为 null。版本须为匹配的正整数，且本人已明确授权、服务可用。只有单一知识困难、描述具体且通过隐私检查才可入队。[同键重试](#m5)不扩大授权。

- [目标解析](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/analyses.py)沿用 `POST /analyses`、purpose=goal_parse 和 M2 草稿引用。[网页](https://github.com/gjdhsvsv/skillpath/blob/main/frontend/src/learning.ts)发送 `Prefer: respond-async` 选择异步处理。
- 不带 Prefer 时同步执行，同版本正在处理则返回 409 REQUEST_IN_PROGRESS。异步解析由 Web 进程在后台执行，新受理或复用在途请求返回 202、`{analysis_id,status:"pending"}` 和 `Preference-Applied: respond-async`。已成功的有效结果直接返回 200、`{analysis_id,candidate}`。
- `GET /analyses/{id}` 只读原调用。处理中仍返回 202，两个 202 响应均带 `Location: /api/v1/analyses/{id}` 和 `Retry-After: 1`。成功同上。后台执行和轮询均按原预留的目标用途授权版本复查本人、部署配置及草稿版本。非本人或非目标解析返回 404，撤权 403，草稿变更 409 SOURCE_CHANGED，执行失败 503，保留本机预览。网页每秒查询一次，最多 20 次，超时不重发 POST。见[异步用例](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_async_goal.py)及[本机验证](m6-verification.md#evidence)。
- 困难分析仍向 `POST /analyses` 提交，查询走 `GET /jobs/{id}`，不受该 Prefer 选项影响。其余四种用途走[服务作业](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/service_jobs.py)。

- 日志提取 `journal_extract`、目录映射 `resource_mapping`、资源比较 `resource_recommendation` 向 `POST /service-jobs` 提交 purpose、confirmed=true 和 text。比较从 `GET /service-materials` 选取 2～5 个不同的已审核公共材料项编号 item_codes，只有管理员处理公共目录映射可传 public_review=true。
- [单次时长建议](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/profile.py)须有 `profile_review / profile_statistics` 授权。`GET /service-profile-preview` 返回 sample_count、median_sec、lower_min、upper_min 及 ETag，少于 3 次有效会话返回 409 INSUFFICIENT_SAMPLES。核对后向 `POST /service-jobs` 仅传 `{"purpose":"profile_review","confirmed":true}`。服务端复算这四项统计，不发送档案原文或个人记录。
- 这四类作业提交时，排队或运行中返回 202，复用终态作业返回 200。按 Location 查询 `GET /service-jobs/{id}` 返回 200，排队或运行中附 `Retry-After: 2`。决定时向 `POST /service-jobs/{id}/decisions` 传 version、decision（accept 或 reject），If-Match 使用作业 ETag。时长候选的 session_min 必须与 basis 选定的下四分位数（lower）、中位数（median）或上四分位数（upper）对应的分钟数相符。接受即确认该偏好，手填优先，无需再次确认。见[两轮实测](m6-verification.md#tongji)。
- M6 管理端按对象分开审核。[知识批次](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/knowledge_admin.py)先 POST `/admin/knowledge/previews`，再 POST `/admin/knowledge/decisions` 回传 batch 和 input_revision。材料走 [/admin/material-reviews](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/library_reviews.py)，接受目录候选不发布材料。[服务管理](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/services.py)用 POST `/admin/ai-settings/rotation` 登记交接、POST `/admin/ai-calls/{id}/settlements` 核定未明用量、GET `/admin/ai-audit` 查审计。

<a id="retry-receipts"></a>**M6 主动重试与原键重放。** [0020](https://github.com/gjdhsvsv/skillpath/blob/main/backend/migrations/versions/0020_retry_receipts.py) 适用于目标解析和四类服务作业。只有确认前一次未发出，才允许本人核对当前授权及输入后用新的 `Idempotency-Key` 主动重试。已发送或发送结果未明时不重发。对同一来源或输入，若用途授权、服务版本、地址、模型及相关上下文均未改变，沿用原编号。任一条件改变后主动重试，返回新编号，旧地址和原键均不能读取新结果。

| 已换号后的请求 | 约定响应 |
| --- | --- |
| 访问旧 `GET /analyses/{id}` 或 `GET /service-jobs/{id}` | 404 NOT_FOUND |
| 原键、原请求重放 `POST /analyses` 目标解析 | 409 SOURCE_CHANGED |
| 原键、原请求重放 `POST /service-jobs` | 404 NOT_FOUND |

原键重放须保留原请求的版本条件。使用原键改传新 ETag 属于[同键不同输入](#writes)。[0020 本机复验](m6-verification.md#retry-receipts)中，目标解析和日志提取的旧查询地址与原键重放均按上表返回，未读到新结果。

**原统一入口示例（规划）。** 下表保留按来源引用统一发起各类分析的设计意图，目标是 1 秒内确认后台受理。RC.1 的 `POST /analyses` 只接受 goal_parse 和 difficulty_review。日志、目录、资源比较和时长分析见[现行分流](#api5)。

| purpose | 合法来源 | 成功结果及采用入口 |
| --- | --- | --- |
| goal_parse | 当前用户保存的目标编辑草稿 | 可编辑的目标候选，确认后调用 POST /goals |
| journal_extract | 本人日志及原文版本 | 提取条目与可能已经记录的活动，由本人通过 extraction-decisions 选择 |
| difficulty_review | 本人反馈、困难或正式记录 | 困难原因、补充材料或改期候选，由本人选择下一步 |
| resource_mapping | 本人的私人材料与可访问目录 | 可核验章节与知识候选，由本人修正并提交资源变更。公共目录走管理审核单的分析入口 |
| profile_review | 本人已授权的行为统计范围和档案版本 | 偏好候选与依据，提交画像决定后才生效 |

客户端不能自定义模型地址、任意提示模板、执行指令或其他用户标识。作业只持有受控来源引用和版本。个人结果由所属业务模块保存，例如日志提取存入对应版本的提取草稿，不能将私人正文复制到公共队列或审计记录。接收、出站及采纳结果前都要核验相关身份、授权和版本。相同用途已有可用结果时可以直接返回 200。

**RC.1 日志作业示例。** 本人确认发送范围后，向 `POST /api/v1/service-jobs` 提交以下内容，用 If-Match 回传授权 ETag，另带幂等键。无需外部分析时可直接按[第 5.3 节](#examples)做本机提取。

```json
{"purpose":"journal_extract","confirmed":true,"text":"上午学习文件操作60分钟，下午学习 Pandas 30分钟。"}
```

首次入队返回 202，Location 为 `/api/v1/service-jobs/job_3`，Retry-After 为 2 秒。以下响应只摘录相关字段。

```json
{
  "data": {"id":"job_3","purpose":"journal_extract","status":"queued"},
  "trace_id":"tr_submit"
}
```

用 job_3 替换 jid，调用 `GET /api/v1/service-jobs/{jid}`。查询成功返回 200，作业是否完成由 status 表示。

```json
{
  "data": {
    "id": "job_3",
    "purpose": "journal_extract",
    "status": "succeeded",
    "result": {
      "activities": [
        {"label":"学习文件操作","duration_min":60,"evidence":"上午学习文件操作60分钟"},
        {"label":"学习 Pandas","duration_min":30,"evidence":"下午学习 Pandas 30分钟"}
      ],
      "questions": []
    }
  },
  "trace_id": "tr_poll"
}
```

本人采纳时向 `POST /service-jobs/{jid}/decisions` 传作业 version、decision=accept 和作业 ETag。再向 `POST /journals/{jid}/extractions` 传 `{"source_version":2,"confirmed":true,"service_job_id":"job_3"}`，此处 jid 换成日志编号，正文须与发送内容一致。返回 extraction_id 和按秒计时的候选，逐项确认后才写记录。

| 对外状态 | 含义 | 前端动作 |
| --- | --- | --- |
| queued、running | 等待领取或执行中 | 在当前页面短期轮询，继续使用其他功能 |
| succeeded | 生成有效结果，或可通过业务对象读取 | 停止轮询，展示候选或跳转。不能自动采纳 |
| cancelled、stale | 授权撤回、来源删除、版本变化或任务不再适用 | 停止轮询，隐藏过期内容。内容已变时使用新版本。撤权后遵循[重新授权规则](07-ai-design.md#reconsent) |
| failed | 执行失败 | 展示 error_code 和替代操作，按[重试条件](#retry-receipts)处理 |
| needs_review | 外部执行或计费状态未知 | 停止自动轮询和重发，等待核对。只显示必要状态 |

**轮询默认值为设计建议。** 受理后优先遵循 Retry-After 或 poll_after_sec。无提示时从 2 秒开始，逐步延长到 5 秒，前台连续等待约 30 秒后停止主动查询。页面隐藏、离开或收到终态时停止。下一次进入工作台查询未完成作业，按需刷新结果。停止轮询不取消后台执行。普通通知随页面请求加载，首版不建立 WebSocket 连接。

### 6.2 模型额度与降级

Web 与 Worker 复用[全局并发和预留规则](03-architecture.md#jobs)。开发期单次输入与输出合计预算 1,000,000 Token，月上限 20,000,000 Token。[预留与结算](07-ai-design.md#budget)由服务端处理。5 个并发名额用尽时，目标解析返回 429 AI_BUSY，已受理的后台作业排队等待。预算耗尽、模型关闭或供应商不可用时保留手填、库内推荐和规则排程，不自动切换供应商。

`GET /me/ai-activity` 和 `GET /admin/usage` 的 `usage.fallback_calls` 统计已发出但结果无效或未明的调用，按调用创建月份归属。本人查看当月，管理员可按月和账号筛选，见[降级计数](07-ai-design.md#fallback-count)。

| 发生位置 | 返回结果 |
| --- | --- |
| 保存日志或学习活动 | 保存接口返回日志或学习记录。提取日志和分析困难分别申请，缺少分析授权不影响主操作 |
| 用户主动要求未授权的分析 | 403 CONSENT_REQUIRED，提示核对授权，不返回私人正文 |
| 服务关闭或预算不足 | 服务关闭返回 503 AI_DISABLED。缩减输出后预留仍超单次预算返回 503 AI_CALL_BUDGET_EXCEEDED，月余额不足本次预留返回 503 AI_BUDGET_EXHAUSTED。已返回 202 的后台作业若在领取时超预算，标记 failed 并记录对应错误码，不出站 |
| 外部服务超时且结果未知 | 已受理作业转为 needs_review。同步请求返回安全错误及可查询的引用，不能假定未收费 |
| 已撤权或来源有变化 | 不再出站，丢弃不允许采用的结果，已发生的用量按调用标识结算一次 |

### 6.3 可选的 AI 对话流

**预留示例，RC.1 未开放。** FR-AI-07 启用后，前端拟用同源 fetch 向 `/api/v1/assistant/responses` 发送 POST 请求，携带 JSON 消息、已选上下文引用、幂等键和 CSRF 头，声明 Accept: text/event-stream。服务端在发送首个事件前完成输入与授权检查，成功返回 200 和 text/event-stream。此处采用 POST 响应流，浏览器按 [HTML 标准的事件流格式](https://html.spec.whatwg.org/multipage/server-sent-events.html#event-stream-interpretation)解析，避免把问题原文放入 URL。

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

例如首次保存一篇新日志的草稿，调用 `PUT /api/v1/working-drafts/{kind}/{key}`，将 kind 换成 journal、key 换成 d_9，带幂等键和 `If-None-Match: *`。覆盖时用 If-Match 回传草稿 ETag。若编辑已有日志，key 用日志 ID，base_version 和 content.base_etag 分别保留原日志的版本和 ETag。

```json
{"base_version":null,"content":{"body":"今天用另一张销售表练习了分组。"}}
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
| 409 | PLAN_STALE、SOURCE_CHANGED、SESSION_RUNNING、SESSION_ALREADY_SETTLED、STATE_CONFLICT | 刷新基准、加载已有记录或重新预览 |
| 409 | IDEMPOTENCY_MISMATCH、REQUEST_IN_PROGRESS | 前者核对不同输入，后者遵循 Retry-After 查回原结果 |
| 412、428 | VERSION_MISMATCH、PRECONDITION_REQUIRED | 比较新版本或补充缺失的版本条件 |
| 413、415 | PAYLOAD_TOO_LARGE、UNSUPPORTED_MEDIA_TYPE | 缩小批次或改用允许格式 |
| 422 | VALIDATION_FAILED、DEPENDENCY_CYCLE、INVALID_REFERENCE | 指明可公开的字段、导入项或环路位置，修正后重新提交 |
| 429 | RATE_LIMITED、AI_BUSY | 限频时按 Retry-After 等待。模型名额已满时可先在本机预览，不自动重发 |
| 500、503 | INTERNAL_ERROR、SERVICE_UNAVAILABLE、AI_DISABLED、AI_CALL_BUDGET_EXCEEDED、AI_BUDGET_EXHAUSTED | 展示安全说明和追踪号，区分核心保存未确认与可跳过的 AI 能力 |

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
