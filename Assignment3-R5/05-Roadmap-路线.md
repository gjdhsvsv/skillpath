[Assignment 3](README.md) · [English PDF](SkillPath-R5.pdf) · [中文 PDF](SkillPath-R5-ZH.pdf)

---

# 5 Progress towards production

## 5.1 What the prototype supports today

R5 connects goal selection, knowledge maps, course materials, a shared calendar and review records on one host. Invited accounts can be enabled or paused separately. The distribution includes migrations, exercise builds and a single-host gateway configuration. It supports local demonstrations and isolated tests. A wider pilot depends on the checks below.

The [independent evaluation E8](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/README.md#E8) counts backend, frontend and browser checks separately. Our [targeted replay](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/targeted-replay.md) revisited selected behaviours. Repeated runs add no new cases to those totals.

| Scope | Recorded result | How to interpret the count |
| --- | --- | --- |
| Backend | 1,573 distinct cases passed. | The full run passed 1,559. A focused run added 14 previously skipped cases. Two Linux permission checks remain. |
| Frontend | 257 tests passed. | These check client behaviour. Integration still needs its own evidence. |
| Browser | 14 scenario groups and 141 screenshots. | Screens capture transitions across pages. Several images can belong to one scenario. |

## 5.2 Engineering work before a controlled pilot

A lost deletion decision during recovery would undo an existing privacy control. We therefore put recovery first, then address everyday delays. Material review and educational assessment require separate evidence.

| Priority | Design and implementation work | Evidence needed to proceed |
| --- | --- | --- |
| 1  Recovery | Store minimal erasure and pause decisions outside the rollback window. Integrate reconciliation into restoration. | Restore on a second host. Interrupt and repeat. Verify permissions, no duplicates and no restored deleted text. |
| 2  Performance | Separate client and server hosts. Trace connection waits, queries, processing and browser feedback. | Meet each target in Section 4.7 and check correctness, errors and conflicts. |
| 3  Content | Review permissions and examples. Reserve fresh journal inputs and questions for evaluation. | Check outputs and extraction errors. For retention, use new items covering the same concepts and independent scoring. |
| 4  Operations | Rehearse the gateway, Linux permissions, monitoring, alerts and rollback. Keep the rule-based path available. | Exercise login, planning, saving and pauses with synthetic accounts. Track monthly availability before expanding. |

The [roadmap](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/05-Roadmap-%E8%B7%AF%E7%BA%BF.md) leaves learner research to a separate study. The present evidence cannot establish learning gains or production availability.

---

# 5 向生产系统推进的进度

## 5.1 当前可以交付什么

R5 已在本机把目标选择、知识图谱、课程材料、跨目标日历和回顾记录连接起来。受邀账号可以单独启用或暂停写入。代码包含数据库迁移、练习包构建和单机网关配置。当前交付范围是本地演示和隔离测试，正式试点仍需完成下列验证。

[独立验收 E8](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/README.md#E8) 分别统计后端、前端和浏览器验证。本次[专项复验](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/targeted-replay.md)重新检查了其中一部分行为，未将重复执行计入新增用例。

| 检查范围 | 记录结果 | 统计口径 |
| --- | --- | --- |
| 后端 | 1,573 个不同用例通过。 | 全量运行通过 1,559 项，专项运行补验其中原先跳过的 14 项。仍有两项 Linux 权限检查。 |
| 前端 | 257 个测试通过。 | 检查客户端行为，不能替代前后端联动验证。 |
| 浏览器 | 14 组场景，141 张截图。 | 记录跨页面的状态变化。截图数与测试数分开计算。 |

## 5.2 从原型到受控试点的开发顺序

恢复时丢失一次删除决定会让隐私控制失效。我们据此把恢复放在首位，再优化日常操作，并把内容审核和教学评估交给不同的验证过程。

| 优先事项 | 下一步设计与实现 | 进入下一步需要的证据 |
| --- | --- | --- |
| 1  恢复与隔离 | 独立保存删除、停写和必要的请求标识。将核对程序纳入恢复流程。 | 在第二台主机隔离恢复。中断后重复执行，已删内容不重现，权限正确，无重复记录。 |
| 2  性能与运行 | 分离压测端和服务端，跟踪连接等待、查询、应用处理与浏览器反馈。 | 六类操作分别达到第 4.7 节目标，复核数据正确性、错误率和冲突。 |
| 3  内容与反馈 | 复核示例来源、许可与反例。加入未用于调试的新日志和练习题，分别评估建议和学习效果。 | 逐项核对示例输出，记录误提取和遗漏。延迟复测需要同概念新题及独立判据。 |
| 4  试点准备 | 在目标主机演练网关、Linux 权限、监控、告警和回退。保留不依赖模型的路径。 | 先用合成账号验证登录、排课、保存与停写。按月记录可用性，再评估扩展范围。 |

[实施计划](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/05-Roadmap-%E8%B7%AF%E7%BA%BF.md)中的真人评估需要另行设计。本次尚未据此作出学习效果或生产可用性的结论。
