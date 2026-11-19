# SkillPath 第二阶段

第31组系统分析与设计课程项目。SkillPath 用 Python 基础课程的24个知识点演示目标、计划、学习、测验和复习闭环。

## 运行原型

在项目根目录下启动本地服务，然后访问 [SkillPath 本地原型](http://127.0.0.1:8765/)。Windows 使用 Python Launcher，其他平台可用 `python3`。

```powershell
py -3 design/demo_server.py
```

本地服务使用一份演示账户，通过同源 API 将数据保存在 `~/.skillpath-demo/skillpath.sqlite3`。如需一份新的演示数据，可以用 `--db` 指定另一个 SQLite 文件。直接在浏览器打开 [ui/index.html](ui/index.html) 可以查看预置资料和界面。测验提交、持久化、计划发布及数据权利流程请使用本地服务。

试演可先从「学习路径」查看节点分数依据，再打开「计划调整」预览并确认方案。到「账户与数据」可以申请数据导出、删除日志、撤回授权或申请和撤销注销。导出压缩包含 JSON 和 CSV。演示服务使用确定性排程和样例题库。登录隔离、完整预审题库、外部模型评测与目标部署使用报告中的 Part III 验证计划。

## 设计与提交材料

| 材料 | 文件 |
| --- | --- |
| 第二阶段报告与九项交付物 | [设计报告](31小组_SkillPath_Assignment2_设计报告.docx) |
| 六分钟课堂展示 | [课堂展示](31小组_SkillPath_Assignment2_课堂展示.pptx) |
| 设计模型与可编辑源 | [13 张第二阶段模型](models/phase2/)、[diagrams.net 源文件](models/phase2/SkillPath_Phase2.drawio) |
| 原型及界面截图 | [新版原型](ui/index.html)、[界面截图](ui/phase2/) |
| 本地服务契约 | [演示 API 与数据说明](design/README_演示服务.md) |
| 一阶段基线 | [SRS v2.0](31小组_SkillPath_SRS.docx)、[原版原型](ui/phase1.html) |

设计报告的需求表是对 SRS v2.0 的增量。成员贡献表根据草稿和第一阶段记录整理，提交前由成员核对。课堂展示的讲者和时间安排在备注里。实际展示场次以 Canvas 公告为准。

## 学习效果分析试点

打开「月度报告」查看学习投入、能力证据和下一步。报告中的试点入口可以开始定向补测，也可以在「测验中心」进入。试点覆盖 K09 的逐项遍历，以及 K10 的停止值判断和列表索引应用。

报告区分首次独立作答、已用提示的练习、延迟复测和新情境应用。每条能力判断可回看相应的作答条件与题目。早期题库的批次成绩继续用于常规测验与排程。试点的题目、可比性、选题策略和后续验证见[学习效果分析优化设计](design/学习效果分析优化设计.md)。

使用一份新的演示数据库时，可以从「range 停止边界」开始。首次作答若把 `range(2, 5)` 的停止值 5 算进去，回到月报即可查看对应错因线索，并从该卡片启动下一道对照题。

## 验证

```powershell
py -3 validation/check_reference_rules.py
py -3 validation/check_package.py
node validation/check_prototype_script.cjs
py -3 validation/check_demo_api.py
```

第一阶段检查继续使用原版 SRS 和原型。演示 API 检查采用临时数据库和可控时钟，覆盖常规测验及学习效果试点。
