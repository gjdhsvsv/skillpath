[Assignment 3](README.md) · [English PDF](SkillPath-R5.pdf) · [中文 PDF](SkillPath-R5-ZH.pdf)

---

# 1 Design summary

SkillPath is a web application that helps university students and other independent learners manage their studies. Learners often work with courses, videos and textbooks spread across several platforms. They need to decide where to begin, how to divide limited time among competing goals and how to resume after an interruption. SkillPath connects learning goals, topics and study materials to a personal calendar. It recommends a task the learner can start now, explains why it matters and helps the learner decide what to do next. The current application focuses on Python fundamentals, office automation, data analysis and web data collection.

A learner can set a goal to finish a course, acquire a skill or complete a project. Someone who is still exploring can try worked examples and compare their results before choosing a direction. Once the learner selects a goal, SkillPath uses prior knowledge and topic prerequisites to suggest a starting point. It organises the route into stages with activities, exercises and expected outcomes. Learners can preview the route, skip familiar steps or save the goal and schedule it later.

A shared knowledge map shows how topics relate to one another. Personal records show which topics the learner has studied and where difficulties arose. SkillPath uses this information to recommend relevant chapters, videos and readings within language and cost preferences. Learners can inspect the reasons for a recommendation, compare alternatives, import their own materials or change courses. If no chapter matches a step, the preview shows whether a worked example is available or further material is needed.

Each goal has its own route. All goals draw on the same calendar and available study time. Learners can plan around a weekly routine or choose a short exercise that fits the time they have today. When availability or progress changes, they can compare the proposed schedule with the current one before confirming a revision. A single activity can support several goals. Its duration counts once towards personal study time, and learners mark each goal’s task independently.

Learners can reopen a saved exercise from Home, continue a draft and search earlier notes and difficulties. Building SkillPath taught us to distinguish time spent, task completion and the ability to apply a skill independently. The system records activities, task status and personal feedback separately to inform review and planning. With permission, an AI assistant can interpret goals, analyse difficulties and suggest next steps. Learners can select materials, practise, plan and review their records with the external model disabled.

We built R5 as a working local prototype with separate accounts, a Vue 3 and TypeScript client, a FastAPI backend and PostgreSQL storage. The server checks ownership and write permissions and handles retries and conflicting edits. We used synthetic accounts to test the learning workflow, measure response times and rehearse recovery. Before expanding access, we need to shorten delays and ensure that deletions and write restrictions survive a restore. The prototype supports local demonstrations and functional evaluation. Its effect on learning remains to be studied.

---

# 1 设计总结

SkillPath 是一款面向大学生和其他自主学习者的个人学习管理 Web 应用。当课程、视频和教材散落在不同平台时，学习者往往很难判断从哪里开始、如何分配有限的时间，以及中断后该从哪一步继续。SkillPath 将学习目标、知识点、学习材料和个人日历联系起来，帮助学习者选择当下可以完成的任务，了解推荐理由，并根据实际进展调整下一步。当前系统以 Python 为主要学习领域，涵盖编程基础、办公自动化、数据分析和网络数据获取。

学习者可以把修完一门课程、掌握一项技能或完成一个项目作为目标。对于还没有明确方向的人，系统提供可动手尝试的示例，让他们先了解不同任务能做出什么，再决定是否深入学习。目标明确后，系统结合学习者已有的基础和知识点之间的前置关系，推荐学习起点，按阶段列出学习内容、练习和预期成果。学习者可以预览路线，跳过熟悉的步骤，也可以先保存目标，稍后再安排时间。

公共知识图谱展示知识点之间的联系，个人学习记录则说明学习者接触过哪些内容、在哪里遇到过困难。系统据此选择与当前任务相关的课程章节、视频或教材，并考虑语言和费用等限制。学习者可以查看选材理由、比较备选资源、导入自己的材料或更换课程。没有匹配章节时，路线会标明哪些步骤有示例可供练习，哪些仍需补充材料。

每个目标都有独立的学习路线，系统根据学习者的可用时间，把不同目标的任务安排在同一份日历中。学习者可以按每周作息安排任务，也可以只选一个时长，利用零散时间完成短练习。时间或进度发生变化时，系统展示调整前后的差异，由学习者确认。一次活动可以同时服务于多个目标，个人总时长只计算一次，各目标下的任务可以分别勾选。

学习者可以从首页返回上次保存的练习，继续编辑草稿，或在回顾页面检索笔记和困难记录。开发过程中，我们发现，投入时间、完成任务和独立运用知识是三个不同的判断。系统分别记录学习活动、任务状态和个人反馈，供学习者决定是否复习或调整路线。经本人授权，AI 可以辅助理解目标、分析困难并提出建议。即使关闭外部模型，学习者也能选材、练习、安排计划和回顾记录。

我们已完成支持多账号的 R5 本地原型。浏览器端采用 Vue 3 和 TypeScript，后端由 FastAPI 提供接口，PostgreSQL 保存各账号的目标、计划与学习记录。服务端核对记录归属和写入权限，并在保存时处理重复请求与版本冲突。我们用合成账号验证了从选择目标到恢复练习的主要流程，并开展了负载测试和备份恢复演练。当前版本适合本地演示与功能评估。扩大试用前仍需缩短常用操作的响应时间，并确保恢复备份后继续执行删除和暂停写入的决定。实际学习效果有待进一步评估。
