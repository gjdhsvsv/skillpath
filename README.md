# SkillPath 第二阶段

第31组系统分析与设计课程项目。SkillPath 用 Python 基础课程的24个知识点演示目标、计划、学习、测验和复习闭环。

## 课程试点应用模式

课程试点面向受邀学习者。学生登录后在浏览器中管理个人的 Python 基础学习目标、计划、练习与复习，并查看自己的测验证据。试点先邀请 5 人，在验证会话与记录隔离、代表性负载和备份恢复后，再扩至最多 20 人。人数指参与者总数。

试点目标为单台主机、单个 Web 实例，由 HTTPS 同源提供界面和 API。服务端通过登录会话识别学习者并校验记录归属，SQLite 使用持久卷并定期备份。导出和到期清理由进程内或同机任务处理。排程以规则生成，可选模型建议须经学习者同意，未授权、超预算或调用失败时继续使用规则方案。[设计报告 §2.1](31小组_SkillPath_Assignment2_设计报告.docx) · [部署架构 G03](models/phase2/G03_deployment.svg)

## 运行原型

在项目根目录下启动本地服务，然后访问 [SkillPath 本地原型](http://127.0.0.1:8765/)。Windows 使用 Python Launcher，其他平台可用 `python3`。

```powershell
py -3 design/demo_server.py
```

本地服务监听 `127.0.0.1`，使用一份合成的学习者档案，通过同源 API 将数据保存在 `~/.skillpath-demo/skillpath.sqlite3`。如需一份新的演示数据，可以用 `--db` 指定另一个 SQLite 文件。直接在浏览器打开 [ui/index.html](ui/index.html) 可以查看预置资料和界面。测验提交、持久化、计划发布及数据权利流程请使用本地服务。

试演可先从「学习路径」查看节点分数依据，再打开「计划调整」预览并确认方案。到「账户与数据」可以申请数据导出、删除日志、撤回授权或申请和撤销注销。导出压缩包含 JSON 和 CSV。演示服务使用确定性排程和样例题库。课程试点的登录与隔离、部署及外部模型评测属于后续验证范围。[演示 API 与数据说明](design/README_演示服务.md)

## 知识点跟踪与学习月报

在「学习路径」打开一个节点，可以一起看到近期测验说明和复习日期。复习到期时，节点保留此前的成绩与掌握度。打开「月度报告」查看本月练习、符合条件的延迟复测、掌握度走势和概念易错点，再用任务完成与日志记录核对学习过程。原型以合成档案演示路径。月报个人结果从本机提交的有效作答开始累计。

保持率估计需要同一学习者在同一知识点有足够的延迟复测记录。固定演示题组反映的是这组题的作答表现。[双维度状态图 G05](models/phase2/G05_mastery_state.svg) · [学习效果设计与验收](31小组_SkillPath_Assignment2_设计报告.docx)

使用新演示档案时，可在首页完成 K10 的学习任务，再从当天的 K10 测验任务交卷，查看月报的即时表现。到达该节点的复习日期后，从复习提醒发起测验。距离上次同主题的站内学习或测验至少 24 小时，才会出现延迟复测成绩。固定时钟的自动化用例可复现跨日判定。

## 账户生命周期与数据操作

在「账户与数据」可查询导出进度、下载 ZIP、预览并删除日期区间内的日志、管理计划及日志的模型授权，或申请与撤销注销。导出就绪后，可在申请起 24 小时内下载。删除日志会同步清除关联困难，更新当前月报告，并使含相关日志的服务端导出失效。封账月报保留原汇总数值及删除影响标记。

可用 `py -3 design/demo_server.py --db "$env:TEMP/skillpath-account-trial.sqlite3"` 启动独立测试档案。申请注销后，界面显示北京时间截止点。固定时钟用例可直接验证到期清除。[账户操作图 G11](models/phase2/G11_account_sequence.svg) · [数据操作契约](design/README_演示服务.md#账户与数据保留)

## 核心技术设计

交卷基于冻结题目快照，首次提交把计分结果、证据和关联任务一起提交。计划候选保存预览时的计划版本、资料版本和替换范围，发布前在同一事务中与当前状态核对。规则排程按可用时间、容量、依赖与保护任务给出候选，模型候选依次经过 JSON Schema 和同一业务规则校验。[计划发布 G08](models/phase2/G08_plan_sequence.svg) · [提交计分 G09](models/phase2/G09_quiz_sequence.svg) · [候选校验 G13](models/phase2/G13_validation.svg)

本机服务用 SQLite 单档案事务验证重试与并发冲突。课程试点目标选用单实例 Python 应用、关系表的唯一约束和版本列，另行验证多账户隔离及负载。模型适配器提供可离线复现的响应校验。[API 算例与运行方式](design/README_API与规则说明.md)

## 设计与提交材料

| 材料 | 文件 |
| --- | --- |
| 第二阶段报告与九项交付物 | [设计报告](31小组_SkillPath_Assignment2_设计报告.docx) |
| 原六分钟课堂展示 | [课堂展示](31小组_SkillPath_Assignment2_课堂展示.pptx) |
| 设计模型与可编辑源 | [13 张第二阶段模型](models/phase2/)、[diagrams.net 源文件](models/phase2/SkillPath_Phase2.drawio) |
| 原型及界面截图 | [新版原型](ui/index.html)、[界面截图](ui/phase2/) |
| 本地服务契约 | [演示 API 与数据说明](design/README_演示服务.md) |
| 一阶段基线 | [SRS v2.0](31小组_SkillPath_SRS.docx)、[原版原型](ui/phase1.html) |

设计报告的需求表是对 SRS v2.0 的增量。成员贡献表根据草稿和第一阶段记录整理，提交前由成员核对。课堂展示的讲者和时间安排在备注里。实际展示场次以 Canvas 公告为准。

## 验证

```powershell
py -3 validation/check_reference_rules.py
py -3 validation/check_package.py
node validation/check_prototype_script.cjs
py -3 validation/check_demo_api.py
```

第一阶段检查继续使用原版 SRS 和原型。演示 API 检查采用临时数据验证本地契约。
