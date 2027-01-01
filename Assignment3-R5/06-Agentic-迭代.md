[Assignment 3](README.md) · [English PDF](SkillPath-R5.pdf) · [中文 PDF](SkillPath-R5-ZH.pdf)

---

# 6 Reflection on agentic development

## 6.1 How we divided and checked the work

Part II (Section 7.1) proposed defining the problem, limiting the generated change, independently checking it and deciding what to do next. We applied those steps to observable behaviour. One agent implemented the learner action. A separately instructed agent received the same build and expected outcome and looked for an input that could disprove the claim.

| Step | What we did | Evidence retained |
| --- | --- | --- |
| Define | Specify what may change when a learner keeps a practice draft. | Expected group, draft contents and activity counts. |
| Implement | Constrain account, input and permission. Inspect both the client request and the server write. | Request fixtures, migrations, interface changes and regression tests. |
| Reproduce | Try an old form, a second tab, a retry or a restored database. | Browser state, status codes, write counts and schema differences. |
| Decide | Replay the failing input, then check ordinary, paused and writable accounts. | [Review records](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/iterations.md) documenting the failure, correction and acceptance condition. |

## 6.2 From generated code to a reproducible decision

Test scripts fixed the account, clock and inputs. We compared browser state, API responses and stored records. Playwright checked navigation, pytest inspected writes and PostgreSQL restored the data. We replayed failures before testing adjacent cases. Three iterations changed the interface, migration and verifier.

### 6.2.1 A form supplied an outcome on the learner’s behalf

Our first test omitted the result field to check that a learner could log time alone. The actual older form sent completed by default. Both manual entry and journal extraction could record completion, even during a write pause.

After the fix, a fresh incompatible write returns 409 and asks the client to upgrade. A retry of a previously accepted request can still retrieve its receipt. We kept an actual form payload as a regression fixture so that the test no longer shared the implementation’s mistaken assumption.

### 6.2.2 A restore failed despite matching row counts

After a dump and restore, row counts and sequences matched, but grouping in a draft-name constraint changed the schema fingerprint. We kept the strict comparison and expressed the same rule as three flat conditions in the [migration](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/migrations/versions/0031_practice_resume.py). Three cross-database scenarios then passed. A count-only check would have missed the difference.

### 6.2.3 Testing the verifier itself

Python optimisation could remove assertions. Iterating over supplied receipts could miss an absent one. The recovery verifier now rejects optimised execution, checks the expected set and compares the erased request’s original key time. It rejected all [65 altered inputs](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/verifier-cases.json).

## 6.3 What made the review useful

Generated variations worked well for fixed rules. For open-ended advice, two reviews can share the same assumption. Keeping fresh inputs out of development proved more informative than adding similar success cases, as the journal experiment in Section 4.6.1 shows.

---

# 6 智能体开发反思

## 6.1 如何分工与验收

第二次报告第 7.1 节提出定义问题、限定生成、独立核对和决定下一轮。本次我们把这四步用在具体行为上。实现智能体拿到学习者动作和业务规则，验收智能体拿到同一份版本与预期结果，独立寻找能够推翻实现结论的输入。

| 环节 | 具体操作 | 保留的证据 |
| --- | --- | --- |
| 定义预期 | 把“允许自由练习”改写为保存一份草稿后哪些数据应变、哪些应不变。 | 选定练习组、草稿内容和活动计数的预期值。 |
| 限定实现 | 给出账号、输入、权限和作用范围，核对前端请求与服务端写入。 | 固定请求、数据迁移、接口改动和回归用例。 |
| 独立复现 | 换用旧表单、第二个标签页、重复请求或恢复后的数据库。 | 浏览器状态、返回码、实际写入条数与结构差异。 |
| 修正并复验 | 先复跑失败输入，再检查普通账号、暂停写入和正常使用情形。 | 失败与修正的[对照记录](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/iterations.md)，以及复验通过的条件。 |

## 6.2 从生成代码到可复验的判断

我们用测试脚本固定账号、时钟和输入，分别观察浏览器显示、接口返回和数据库结果。Playwright 核对跨页行为，pytest 检查实际写入，PostgreSQL 负责还原数据。验收时先重放失败输入，再复测相邻场景。下面三次迭代分别改变了接口、迁移和校验程序。

### 6.2.1 旧表单替学习者选择了结果

最初的测试省略了结果字段，验证了学习者可以只记录时长。独立验收改用实际旧表单的请求，发现表单会默认发送 completed。手动记录和从日志提取都可能误记完成，即使试点账号已暂停写入。

修正后，不兼容客户端发出的新写入请求返回 409，提示升级。以前已经成功的同一请求仍能读到原回执。这次复验让我们把真实请求样本纳入回归测试，避免测试与实现共享同一个错误假设。

### 6.2.2 数据相同，恢复检查仍然失败

数据库导出后重新恢复，行数和序列一致，草稿别名的长度约束却因表达式分组变化导致结构指纹不同。我们保留严格比对，在[迁移脚本](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/backend/migrations/versions/0031_practice_resume.py)中把同一规则改写为三个平铺条件。随后三个跨库恢复场景通过。只核对记录数会漏掉这个差异。

### 6.2.3 测试程序也会漏检

Python 优化模式可能移除断言。只遍历收到的回执也会漏掉整条缺失的记录。恢复实验的校验器改为拒绝优化模式、检查完整集合并复核删除项的原始请求时间。[65 组变异输入](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/evidence/verifier-cases.json)全部被拒绝。

## 6.3 哪种分工有效

对固定规则，批量生成边界输入很有效。对开放式建议，两次模型解释可能重复相同假设。保留一组开发阶段未见的输入，往往比增加同类成功用例更能暴露问题。第 4.6.1 节的日志实验说明了这一点。
