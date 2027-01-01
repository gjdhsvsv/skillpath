# SkillPath R5 · 从一个月报问题开始

**System Analysis and Design · Assignment 3 · Design refinement and implementation**

Two shops report ¥250. A learner’s spreadsheet shows ¥200. Before she commits to a course, can she try an approach, keep her work and pick up where she left off?

**[Open the offline reader · 离线阅读入口](index.html)**  ·  [Editable report · Word 报告](SkillPath-R5.docx)  ·  [Illustrated report · 英文报告](SkillPath-R5.pdf)  ·  [Summary · 独立摘要](01-Summary-总结.md)  ·  [Run locally · 本机复现](03-Prototype-原型/README.md)

[Class slides · 课堂展示](presentation/SkillPath-R5.pptx)  ·  [Silent demonstration · 英文字幕演示](presentation/SkillPath-R5-demo.mp4)

The nine-slide presentation pauses after slide 2 for a 90-second silent demonstration with English captions. The sequence uses actual screenshots from synthetic test sessions.

## Reading guide · 阅读导航

| In the report | Companion files | What to look for |
|---|---|---|
| 01 · p. 1 | [Summary · 项目摘要](01-Summary-总结.md) | How a missing ¥50 led us to rethink a learning route. |
| 02 · pp. 2–5 | [Design and change log · 架构与演进](02-Design-设计/README.md) | Editable [logical](02-Design-设计/logical.svg), [deployment](02-Design-设计/deployment.svg) and [technology](02-Design-设计/technology.svg) diagrams. |
| 03 · p. 6 | [Prototype · 源码与运行](03-Prototype-原型/README.md) | Local demo, two synthetic accounts, server-selected pilot and [course source](03-Prototype-原型/SkillPath-R5-source.zip). |
| 04 · pp. 7–8 | [PoC evaluation · 实验](04-Evaluation-实验.md) | Five questions about materials, learning continuity, latency and recovery. |
| 05 · p. 9 | [Production roadmap · 工程路线](05-Roadmap-路线.md) | What works locally and the next engineering experiments. |
| 06 · p. 10 | [Agentic development · 智能体迭代](06-Agentic-迭代.md) | How legacy requests and a real restore challenged generated code. |
| 07 · p. 11 | [Open issues and risks · 工程边界](07-Risks-边界.md) | Preserving a deletion decision, delivering files and interpreting coverage. |
| 08 · p. 12 | [AI tools · 工具反思](08-AI-工具.md) | Design dialogue, coding assistance and the optional product model. |

## Which version? · 版本依据

**Part II** is the [working V1.0 prototype](evidence/part-ii.md) handed over on `dev-v2` at `b2690d6`. Its Vue, FastAPI and PostgreSQL application already supported route previews, multiple goals, shared tasks, timers and saved positions.

**Part III** follows that prototype through S0–S7 and five refinement rounds. Use the included R5 snapshot for this demonstration. The [assignment3-r5 branch](https://github.com/gjdhsvsv/skillpath/tree/assignment3-r5) contains the application at its root and the submission in `Assignment3-R5/`. The [source note](03-Prototype-原型/README.md) explains the single personal-path substitution in the course copy. Application measurements describe the evaluated local build. The learner in the report is fictional. No participant study or public deployment is claimed.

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
