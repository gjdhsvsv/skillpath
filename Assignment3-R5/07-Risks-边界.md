[Assignment 3](README.md) · [English PDF](SkillPath-R5.pdf) · [中文 PDF](SkillPath-R5-ZH.pdf)

---

# 7 Open questions and risks

## 7.1 When can a restored service reopen?

The [operating targets](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/docs/02-SRS.md#L270-L271) allow at most one hour of data loss and two hours to restore core service. In Section 4.8, the gap from the last continuously recovered acknowledgement to failure was 1,799.965 seconds. Closed verification finished 211.950 seconds after failure. That interval does not measure time to reopen service on another host.

An old snapshot allowed a paused account to write and lacked a rejection marker for an erased request. If later decisions cannot be obtained independently, keep access closed until reconciliation is complete.

## 7.2 Risks to learners

| Issue | Evidence and possible harm | Control and check |
| --- | --- | --- |
| Personal copies | A fresh export can omit erased text. An earlier downloaded ZIP can retain it. | Explain local retention before download. Repeat owner, export and deletion checks after restoration. |
| Repeated actions | Search P95 reached 3.08 seconds. Slow opening and saving may prompt another click. | Show pending and conflicting changes. Reuse the key for a retry and check the write count. |
| Materials | Examples alone support 54 of 70 steps. [E7](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/README.md#E7) delivered 28 files normally and 14 of 16 in a separate 94 ms burst. | Offer a bundle and manifest. Check file delivery separately from educational quality. |
| Misinterpretation | A title ending in _r4 caused a language conflict. A journal can mention someone else’s activity. | Keep the original wording and confirm actor, action and date. Test on unseen inputs. |

## 7.3 Learning questions carried forward from Part II

The monthly learning report in Part II compared practice with a later test at least 24 hours apart. The sales spreadsheet in Section 4.3 checks program output. Retention requires fresh assessment items, comparable intervals and sufficient individual responses.

We still need to know whether learners can choose a starting point unaided and whether the weekly 80% cap fits their schedules. A future study could examine independent choices, explanations, resumption and actual time use. No participant observation took place.

---

# 7 未解决问题与风险

## 7.1 恢复后何时可以重新开放

[当前运行目标](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/docs/02-SRS.md#L270-L271)要求恢复点距故障不超过 1 小时，核心业务在 2 小时内恢复。第 4.8 节的本机演练中，故障距最后一条连续恢复的确认记录为 1,799.965 秒。从故障到隔离核对完成为 211.950 秒。后者仅衡量关闭访问期间的处理过程，未测出第二台机器恢复服务所需的时间。

风险来自快照之后的决定。旧副本曾允许已停写账号继续写入，也缺少一条已删除请求的拒绝标记。若无法取得独立的决定记录，应保持关闭，逐项核对后再放行。

## 7.2 影响学习者的主要风险

| 问题 | 证据与可能后果 | 控制与复核条件 |
| --- | --- | --- |
| 个人数据残留 | 新导出可排除已删除的正文，但已经下载的 ZIP 不会随服务端删除而更新。 | 下载前说明范围，恢复后重新检查归属、导出和删除结果。 |
| 等待与重复操作 | 搜索 P95 约 3.08 秒，工作台和保存超出目标。等待中用户可能再次点击。 | 显示处理中和冲突状态。重试复用原请求键，检查实际写入次数。 |
| 材料与下载 | 默认 70 步中 54 步仅有示例。[E7](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/README.md#E7) 常规下载收到 28 份，另一次在 94 毫秒内触发 16 次，仅收到 14 份。 | 提供整包和逐项清单。下载完整性与示例教学质量分别审核。 |
| 误解学习意图 | 标题后缀 _r4 曾触发语言误判。日志提取也可能把他人的操作算到本人。 | 保留原文，请本人确认归属、动作和日期。用未参与调试的表达复测。 |

## 7.3 第二次报告提出的学习效果问题

第二次报告第 3.3 节的月报比较个人即时练习与至少相隔 24 小时的延迟复测。第 4.3 节的销售月报只用于核对程序输出。评估保持效果仍需独立的新题、可比较的复测间隔和充分的个人作答记录。

当前材料也无法说明学习者能否独立选到合适的起点，或每周安排 80% 的可用时间是否合理。今后的研究可分别记录独立选择、解释推荐理由、恢复练习的表现和实际用时。本次未开展真人观察。
