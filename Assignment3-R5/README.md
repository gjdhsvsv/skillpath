# SkillPath · Assignment 3 · R5

SkillPath lets learners try a task, choose a starting point and plan several goals around the same available time. They can change materials, resume practice and review their progress. The report follows these decisions through the design, implementation and evaluation.

学习者可以先体验一项任务，再决定从哪里开始。多个目标共用一份时间预算，练习途中可以换材料、保留草稿、继续学习并回顾进度。报告围绕这些选择介绍系统设计、原型实现及验证结果。

| Edition / 版本 | Word | PDF |
| --- | --- | --- |
| English | [Editable report](SkillPath-R5.docx) | [Read online](SkillPath-R5.pdf) |
| 中文 | [可编辑报告](SkillPath-R5-ZH.docx) | [在线阅读](SkillPath-R5-ZH.pdf) |

For offline reading, extract the complete folder and open [index.html](index.html). 解压整个目录后打开双语阅读页即可切换语言。指向仓库代码的链接需要联网。

## Chapters · 报告章节

| § | English | 中文 |
| --- | --- | --- |
| 1 | [Design summary](01-Summary-总结.md) | [设计总结](01-Summary-总结.md) |
| 2 | [Refined design and key decisions](02-Design-设计/README.md) | [细化设计与关键决策](02-Design-设计/README.md) |
| 3 | [Working prototype and proof of concept](03-Prototype-原型/report.md) | [可运行原型与概念验证](03-Prototype-原型/report.md) |
| 4 | [Proof-of-concept evaluation](04-Evaluation-实验.md) | [概念验证与评估](04-Evaluation-实验.md) |
| 5 | [Progress towards production](05-Roadmap-路线.md) | [向生产系统推进的进度](05-Roadmap-路线.md) |
| 6 | [Reflection on agentic development](06-Agentic-迭代.md) | [智能体开发反思](06-Agentic-迭代.md) |
| 7 | [Open questions and risks](07-Risks-边界.md) | [未解决问题与风险](07-Risks-边界.md) |
| 8 | [Critical reflection on AI tools](08-AI-工具.md) | [AI 工具使用反思](08-AI-工具.md) |
| 9 | [Team member contributions](09-Contributions-成员贡献.md) | [团队成员贡献](09-Contributions-成员贡献.md) |

## Reproduction and evidence · 复现与证据

- [Run guide / 本地启动](03-Prototype-原型/README.md) · [Source archive / 源码包](03-Prototype-原型/SkillPath-R5-source.zip) · [Repository / 项目分支](https://github.com/gjdhsvsv/skillpath/tree/assignment3-r5)
- [Part II design comparison / 第二次提交至 R5 的设计变更](evidence/part-ii.md) · [Implementation iterations / 开发迭代](evidence/iterations.md)
- [Experiments E1–E8 / 原始实验](evidence/README.md) · [Targeted replay / 190 个用例专项复验](evidence/targeted-replay.md) · [Practice data / 合成练习数据](evidence/SkillPath-R5-samples.zip)
- [Classroom slides / 课堂展示](presentation/SkillPath-R5.pptx) · [90-second example / 单一场景演示](presentation/SkillPath-R5-demo.mp4)

## Try it offline · 离线复核

With Python 3.10 or newer, run from the folder containing this README. Both commands use the standard library and read local files only.

```sh
python -B 03-Prototype-原型/verify.py
python -B evidence/recheck.py
```

[Findings E1–E8 · 精简证据](evidence/README.md)  ·  [Data · 匿名数据](evidence/findings.json)  ·  [Iteration trail · 迭代依据](evidence/iterations.md)

For a hands-on example, extract the [synthetic samples · 合成练习包](evidence/SkillPath-R5-samples.zip) into an empty folder. Open a terminal there. The first two commands verify the contents and create a separate practice copy. The third uses only the standard library.

```sh
python -I -B -X utf8 prepare.py
python -I -B -X utf8 prepare.py --prepare work
python -I -B -X utf8 work/api/success/response.py
```

The CSV keeps a valid zero and a value of twelve. An item with a missing count is reported separately. To reproduce the monthly story, use an environment with pandas and openpyxl installed. The reference run used Python 3.12.16, pandas 3.0.1 and openpyxl 3.1.5.

```sh
python -I -B -X utf8 work/monthly/01/report.py
python -I -B -X utf8 work/monthly/04/report.py
```

Compare the new workbooks in each group’s `outputs` folder with `expected.json`. Group 01 has three rows totalling ¥250. Group 04 uses a different input set and has five rows totalling ¥235. The two workbooks contain detail and shop subtotals. These exercises use local synthetic data and do not change progress in the application.
