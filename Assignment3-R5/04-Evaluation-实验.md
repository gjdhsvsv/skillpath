[Assignment 3](README.md) · [English PDF](SkillPath-R5.pdf) · [中文 PDF](SkillPath-R5-ZH.pdf)

---

# 4 Proof-of-concept evaluation

We evaluated whether learners can choose a starting point, coordinate goals and keep their work private. We distinguish three sources of evidence. [E1–E8](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/README.md) retain synthetic inputs and observations. A [targeted replay](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/targeted-replay.md) checked 190 cases across 16 test files. Earlier engineering experiments provide scheduling and model comparisons. Each uses its own sample.

## 4.1 Learner choice and prior knowledge

We expected exploration, bookmarks and review flags to offer direction without creating obligations. We compared goals, tasks, calendars and routes before and after the actions and checked ownership using another account.

| Question and method | Observation | Design decision |
| --- | --- | --- |
| [Intent](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_s3_plans.py#L72-L145). Preview 40 phrases in nine categories. | Interpretations matched expectations. Counts in 15 business tables stayed constant. | Offer clarification. Fixed inputs do not estimate accuracy for unfamiliar language. |
| [Bookmarks](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_s3_discovery.py#L92-L126). Save four examples and a draft, then sign in again. | One private record survived. Goals, tasks and calendar entries stayed at zero. A peer could not see it. | Keep bookmarking separate from creating a goal. |
| [Map](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_s1_mastery.py#L160-L197). Change a historical status, then select known topics. | Only the learner’s choice changed the route. A revisit flag scheduled nothing. | Let learners decide what to skip using past records as context. |

## 4.2 Resource constraints and coverage

Can a chapter count show where practice is possible? We applied six conditions to eight routes and added one Chinese monthly route. [E1](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/README.md#E1) covers 49 previews and 425 step observations. Each step counted once, with chapters taking precedence.

| Preview condition | Chapter | Example only | Neither |
| --- | ---: | ---: | ---: |
| Eight default routes | 16 | 54 | 0 |
| All eight, Chinese and free | 8 | 62 | 0 |
| Monthly route in Chinese, first three steps skipped | 0 | 5 | 0 |
| All eight with the additional content disabled | 16 | 23 | 31 |

Removing the extra content left the same chapter count but 31 unsupported steps. We show all three categories. In [ten paired checks](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/docs/m6-verification.md#L105-L107) all 20 inputs matched rule expectations, including correct reports of gaps. Satisfaction was not measured.

## 4.3 Verifying exercises against their outputs

A worked example should give the learner a way to locate errors. We ran the [offline exercises](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/SkillPath-R5-samples.zip) and checked dates, shops, amounts and repeated rows. In [group 01](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/README.md#E2), sales of 120 and 80 sit under “amount”, while 50 sits under “amount in yuan”. Summing the first column gives ¥200. After checking meaning and units, aligning the headings recovers all three sales totalling ¥250.

| Group | Change in the input | Rows | Total (CNY) |
| --- | --- | ---: | ---: |
| 01 | One heading includes the unit | 3 | 250 |
| 02 | New data and reordered columns | 4 | 200 |
| 03 | The same field is labelled “sales” | 4 | 200 |
| 04 | A new sale of ¥35 added to group 03 | 5 | 235 |

Group 04 produced subtotals of 100, 100 and 35 yuan. Of ten [HTML and API inputs](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/README.md#E3), four produced CSV files and six stopped as expected. Valid zeroes survived and missing fields received separate handling. Examples therefore need both expected output and explicit stopping conditions.

## 4.4 Protecting commitments during a change

We tested whether previews expose the consequences of a change while protecting locked work. One case replaced a chapter. Another removed one evening from a calendar shared by two goals.

| Change | Observed result | Implication |
| --- | --- | --- |
| [New chapter](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_s4_materials.py#L141-L250) exceeds a locked 12-minute slot. | The preview warned of the mismatch. The material changed but the step, notes and slot survived. | A course change cannot silently extend the schedule. |
| [Remove Tuesday](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/docs/m3-verification.md#L5-L17). Available time falls from 300 to 240 minutes. | The 80% cap fell from 240 to 192. Shared 30-minute and locked 45-minute tasks stayed once each. Two tasks moved. Four used 180 minutes and one remained unplaced. | Show changes and unplaced work. The test verifies the arithmetic. It cannot establish that 80% suits learners. |
| [Reject and retry](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_plans.py#L163-L229). Two windows confirm one candidate. | Rejection kept the old plan. Concurrent confirmations returned 200 and 409. Only one plan was published. | Separate availability from publication and refresh stale previews. |

## 4.5 Interruptions and shared study

[E4](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/README.md#E4) tested whether the most recent page identifies where to resume. In Chrome and Edge we saved groups 02 and 04, signed in again, consulted a dictionary and reread 02. The return point stayed at 04 until we chose 03. After retaining two drafts, the selected draft in 02 reopened at sign-in. These actions created no activity, timer or task mark.

In a separate test two goals with identical names shared one exercise. The plan allowed 12 minutes, actual study lasted 900 seconds and only one goal was checked. The personal total rose by 15 minutes once. We kept [activity and task marks](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_s6_shared.py) separate from both planned time and goal achievement.

## 4.6 Account boundaries, personal data and suggestions

Part II identified isolation, deletion and consent as pilot questions. We tested cross-account requests, fresh exports after deletion, declined consent and service failure, checking what the system actually stored or sent.

| Hypothesis and test | Result | Decision and limit |
| --- | --- | --- |
| [Ownership](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_privacy.py#L255-L314). An administrator targets another account’s note. | Reading, restoring and purging failed. The administrator’s own export omitted the note. | Check role permissions and ownership separately. |
| [Export](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_r1_export.py#L60-L122). Two accounts span New Year. Delete writing and export again. | The new ZIP omitted peer and next-day records. Deleted text disappeared while the activity remained. Restoring the writing brought it back. | Explain date scope and exclusions. Earlier local downloads remain under the learner’s control. |
| [Simulated requests](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_s6_ai.py#L176-L281). Decline, revoke, retry or switch accounts. | No transfer followed refusal or revocation. One approved call was sent. Reuse returned 409 and access by a peer returned 404. | Check consent by purpose. Suggestions do not change plans automatically. |

The [fallback experiment](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_fallback_journey.py#L25-L94) covered disabled service, no consent, timeout, service error and budget exhaustion. All five preserved the input without creating a goal. Manual entry still led to course selection, scheduling and two activities totalling 600 seconds. Local rules remain available throughout.

### 4.6.1 Can journal extraction replace confirmation?

A journal can describe completed work, a future intention or a classmate’s activity. The [local rule experiment](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/docs/m6-verification.md#L109-L138) once credited a classmate’s exercise to the learner. After correction all 30 annotated activities matched on familiar inputs. Of eight new sentences, two matched fully, two partly and four failed.

We therefore retain the original text for comparison and ask the learner to check ownership, date and duration before recording an activity. These results concern local extraction rules. Section 8.3 covers external models.

## 4.7 Response times for six core operations

[E5](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/README.md#E5) used one Windows host, PostgreSQL 17 and 200 synthetic accounts. Simulated worker delays of 100 and 500 ms each had three trials. After warm-up each ten-minute trial sent 20 requests every twelve seconds. The table shows the range of six per-trial 95th percentiles (P95) against the [design targets](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/docs/10-test-plan.md#L361-L378).

| Operation | Per trial | P95 range (ms) | Target (ms) |
| --- | ---: | ---: | ---: |
| Open workspace | 350 | 697.4–772.2 | 500 |
| Save study record | 200 | 663.7–740.1 | 500 |
| Read weekly calendar | 150 | 709.2–796.7 | 1,000 |
| Preview route | 100 | 696.8–776.9 | 2,000 |
| Propose weekly plan | 100 | 824.9–868.9 | 3,000 |
| Queue analysis job | 100 | 709.2–754.6 | 1,000 |

All 6,000 requests succeeded. Four operations met their targets in all six trials. Opening and saving exceeded 500 ms every time, so we will trace connection, query and processing time first. Part II’s classroom and stress scenarios used different operations. This local test cannot certify those scenarios or a multi-host deployment.

## 4.8 Can a backup preserve later decisions?

In [E6](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/README.md#E6) a simulated failure occurred just before the next half-hour snapshot. We restored a second cluster on the same machine, kept access closed and checked six acknowledged writes. We expected replaying every absent write to restore the correct state. Entry 06 disproved that assumption.

| Entry | Observation | Decision |
| --- | --- | --- |
| 01–03 | Present in the snapshot. | Keep the original records and avoid duplicates. |
| 04 | An independent copy supports the entry. | Insert one compensating record, identifiable as a new entry. |
| 05 | Evidence is insufficient. | Keep the entry unresolved pending review. |
| 06 | A later deletion applies. | Keep the content erased and add a rejection marker without the text. |

A reconciliation tool reduced writable accounts from 50 to 49. Repeating it added no marker. Reopening now depends on verifying deletions and write pauses first. The [observation extract](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/findings.json) and [offline calculator](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/recheck.py) support independent checks of these figures.

---

# 4 概念验证与评估

我们要验证的是学习者能否自主选择起点、安排多项目标并安全地保留学习记录。以下结果来自三类证据。[实验记录 E1 至 E8](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/README.md)保留了合成输入和观测值，[专项复验](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/targeted-replay.md)以 16 个测试文件核对了 190 个用例，另有项目开发期间保留的排程和模型对照实验。各组样本独立解释。

## 4.1 自主选择与知识记录

我们假设，探索、收藏和回看可以提供下一步的线索，同时不产生新的学习义务。为此，我们在操作前后核对目标、任务、日历与路线，并加入第二个账号检查归属。

| 问题与方法 | 观察结果 | 设计决定 |
| --- | --- | --- |
| [意图预览](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_s3_plans.py#L72-L145)。按 9 类输入 40 条固定表达。 | 解释和预览符合预期，15 张业务表的行数未变。 | 保留澄清入口。固定表达的结果无法推算自由输入准确率。 |
| [收藏](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_s3_discovery.py#L92-L126)。保存 4 项与一份探索草稿后重新登录。 | 仅一条私人探索记录。目标、任务、日历条目仍为 0，另一个账号不可见。 | 允许先收藏或留待以后决定，建目标需要单独操作。 |
| [图谱](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_s1_mastery.py#L160-L197)。变更历史知识状态，再由本人选择已会内容。 | 仅变更历史状态不移动起点。主动选择才改变路线。标记回看不新增排程。 | 历史记录帮助回顾，学习者决定是否跳过。 |

## 4.2 筛选条件与可用材料

如果只统计章节，能否准确说明学习者可以完成哪些练习？我们对八条路线分别设置六种条件，再单测一条中文月报路线。[E1](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/README.md#E1) 共 49 次预览、425 个步骤观测值。每个步骤按最佳可用资源计一次。

| 预览条件 | 匹配章节 | 仅有示例 | 两者皆无 |
| --- | ---: | ---: | ---: |
| 八条默认路线 | 16 | 54 | 0 |
| 八条路线，仅中文且免费 | 8 | 62 | 0 |
| 中文月报路线，跳过前三步 | 0 | 5 | 0 |
| 八条路线，关闭扩展示例内容 | 16 | 23 | 31 |

移除扩展内容后，章节数未变，31 个步骤却失去材料。预览因此分列三类。另在[十对单条件对照](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/docs/m6-verification.md#L105-L107)中，20 个输入均符合规则预期，包含正确报告缺口的场景，不能解读为推荐满意率。

## 4.3 用实际输出检验练习材料

若示例可以支持自学，学习者应能用输入和预期结果定位错误。我们运行[离线样例](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/SkillPath-R5-samples.zip)，逐笔核对日期、门店、金额与重复次数。在[月报第 01 组](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/README.md#E2)中，120 和 80 位于“金额”列，50 位于“金额（元）”列。只加总前一列得到 200 元，确认含义与单位一致后统一表头，三笔合计为 250 元。

| 练习组 | 输入变化 | 行数 | 合计（元） |
| --- | --- | ---: | ---: |
| 01 | 金额列的表头含单位 | 3 | 250 |
| 02 | 更换数据并调整列顺序 | 4 | 200 |
| 03 | 同一字段改称“销售额” | 4 | 200 |
| 04 | 第 03 组新增一笔 35 元的销售 | 5 | 235 |

第 04 组按门店汇总为 100、100 和 35 元。[网页表格和 API](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/README.md#E3)的十个输入中，四个生成 CSV，六个在预期位置停止。有效的零值保留，缺失字段单独处理。因此每个示例都应给出可核验的输出和停止条件。

## 4.4 用户改课或改期时，哪些决定应被保留

我们检验预览能否充分说明影响，同时保护已锁定的安排。第一个场景更换课程章节。第二个场景让两个目标共用活动，并临时取消一个晚上的学习时间。

| 改变的条件 | 观察到的结果 | 设计影响 |
| --- | --- | --- |
| [更换教材](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_s4_materials.py#L141-L250)。新章节超过已锁定的 12 分钟。 | 预览显示警告。确认后材料改变，原步骤、笔记与锁定时长保留。 | 换课仅替换选定材料。延长日程需另行决定。 |
| [取消周二](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/docs/m3-verification.md#L5-L17)。每周可用时间由 300 降至 240 分钟。 | 80% 上限从 240 降至 192 分钟。共享 30 分钟和锁定 45 分钟各保留一次。两项移动，四项共 180 分钟，一项待排。 | 保留预览差异与待排原因。此例验证预算计算，不能证明 80% 最适合学习者。 |
| [拒绝与并发确认](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_plans.py#L163-L229)。重新预览后，两窗口确认同一候选。 | 拒绝后原计划仍在。两次并发确认分别返回 200 和 409，只发布一次。 | 把可用时间的变更与新计划发布分开，过期窗口须重新预览。 |

## 4.5 中断与共享学习记录

[E4](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/README.md#E4) 检查“最近浏览”能否代表“继续学习”。在 Chrome 和 Edge 中先后保存第 02 和 04 组，重新登录、查阅词典并回看第 02 组。最近浏览已变，续学仍指向第 04 组。主动选择第 03 组后位置才改变。保留两份草稿后，重新登录打开了最后选择的第 02 组。全过程没有新增活动、计时或任务勾选。

另一个独立实验让两个同名目标共用一项练习。计划为 12 分钟，实际记录 900 秒，只勾选其中一个目标。个人总计只增加 15 分钟。由此保留独立的[活动与完成状态](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_s6_shared.py)，区分计划时长、实际投入和目标达成。

## 4.6 账号、个人数据与外部建议

第二次报告把账号隔离、删除和模型授权列为试点问题。我们分别测试越权访问、删除后的再次导出、拒绝授权和模型失败，并核对每次操作实际保存或发送了什么。

| 假设与测试 | 结果 | 决定与边界 |
| --- | --- | --- |
| [账号隔离](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_privacy.py#L255-L314)。管理员尝试操作另一账号的私人笔记。 | 无法读取、恢复或清除该笔记，管理员个人导出也不含它。 | 管理权限与私人记录的归属分别校验。 |
| [日期与删除](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_r1_export.py#L60-L122)。两账号跨年记录，删除本人日志和笔记后重新导出。 | 新 ZIP 排除了同伴和次日内容。删除后正文消失，保留的活动仍在，恢复后正文重现。 | 明确日期范围和排除项。下载到个人设备的旧副本由本人管理。 |
| [模拟模型请求](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_s6_ai.py#L176-L281)。拒绝、撤销、重发同一请求或换账号读取。 | 拒绝或撤销后无外发。授权后发一次，重复请求返回 409，另一个账号查询返回 404。 | 按用途核对授权。候选不自动写入计划，失败时避免重复外发。 |

[降级实验](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/tests/test_fallback_journey.py#L25-L94)分别关闭模型、拒绝授权、模拟超时、服务出错及预算耗尽。五种情形都保留输入，未自动建目标。改用手填后可以换课、排程并完成两项活动，合计 600 秒。核心流程因此保留本地规则入口。

### 4.6.1 日志提取能否代替本人确认

学习日志需要区分已完成的事、未来打算和他人的活动。[本地规则实验](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/docs/m6-verification.md#L109-L138)曾把同桌的练习计入本人。修正后，已知样本中的 30 项活动全部匹配，但独立增加的 8 句话中，仅 2 句完整符合预期，2 句部分符合，4 句不符。

因此我们要求候选内容能与原句对照，归属、日期和时长由本人核对后再记入。这里评估的是本地提取规则，第 8.3 节单独考察外部模型。

## 4.7 六类核心操作的响应时间

[E5](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/README.md#E5) 使用单台 Windows 主机、PostgreSQL 17 和 200 个合成账号。模拟后台延时分别为 100 和 500 毫秒，每种条件三轮。预热后每轮 10 分钟，每 12 秒并发 20 个请求。下表对照[设计目标](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/docs/10-test-plan.md#L361-L378)，每轮按操作分别计算第 95 百分位响应时间（P95），列出六轮最小值至最大值。

| 操作 | 每轮请求 | P95 区间（毫秒） | 目标（毫秒） |
| --- | ---: | ---: | ---: |
| 打开工作台 | 350 | 697.4–772.2 | 500 |
| 保存学习记录 | 200 | 663.7–740.1 | 500 |
| 查询周历 | 150 | 709.2–796.7 | 1,000 |
| 预览学习路线 | 100 | 696.8–776.9 | 2,000 |
| 生成周计划候选 | 100 | 824.9–868.9 | 3,000 |
| 分析任务入队 | 100 | 709.2–754.6 | 1,000 |

6,000 次请求均成功，四项操作每轮都在目标内。工作台和保存每轮均超过 500 毫秒，应优先分解连接、查询与应用耗时。第二次报告第 2.5、6 节的五人课堂场景及 20 并发测试采用不同操作组合。本次同机数据不能代替原场景或异机验收。

## 4.8 旧备份能否恢复最新决定

[实验 E6](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/README.md#E6)在下一次半小时快照前模拟故障。将数据库恢复到同机另一集群，保持访问关闭，再逐项核对六次已确认写入。最初假设只要重放所有缺失请求就能恢复正确状态。第 06 项推翻了这个假设。

| 项目 | 恢复时发现的事实 | 处理决定 |
| --- | --- | --- |
| 01–03 | 快照中已有原记录。 | 直接保留，避免重复写入。 |
| 04 | 独立副本能证明原操作。 | 用一条新记录补录，保留与原操作的区别。 |
| 05 | 缺少足以重建的证据。 | 保持待核，避免凭猜测补写。 |
| 06 | 快照之后已有删除决定。 | 不重建正文，补入无正文的拒绝标记。 |

辅助工具将可写账号数从 50 调整为 49，再次执行时没有新增标记。恢复流程因此增加了一个前提，先核对删除与暂停写入的决定，再考虑重新开放。可用[原始观测摘录](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/findings.json)和[离线复算程序](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/recheck.py)核对数据。
