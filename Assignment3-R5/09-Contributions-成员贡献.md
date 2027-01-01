[Assignment 3](README.md) · [English PDF](SkillPath-R5.pdf) · [中文 PDF](SkillPath-R5-ZH.pdf)

---

# 9 Team member contributions

Liang Hanwen (梁瀚文) and Li Jiayu (李佳雨) each contributed 50% of the total work. Liang focused on how learners choose a goal, a starting point and materials. Li focused on how those choices shape the calendar, practice sessions and reviews. Both were responsible for how these parts worked together.

## 9.1 Contributions to design, development and evaluation

| Area | Liang Hanwen (50%) | Li Jiayu (50%) |
| --- | --- | --- |
| Design | Defined how exploration and bookmarks lead to a goal. Designed topic prerequisites, starting point selection and material filters. | Designed the time budget shared across goals, task states and rescheduling rules. Identified which plan changes need learner approval. |
| Development | Developed bookmarks, selection of familiar topics and material previews so learners could try an activity before committing to a plan. | Developed calendar change previews, draft recovery and journal confirmation so learners could pause and resume practice. |
| Evaluation | Checked goal and task counts after bookmarking, tested how knowledge flags affect routes and compared chapter and example coverage under different filters. | Checked locked tasks and shared time during rescheduling, tested resume points and journal attribution, and compared model outputs against the task requirements. |
| Overall solution | Documented the logical architecture and design changes, showing how course, skill and project goals use the same knowledge map and learner profile. | Documented how to run the prototype, interpreted the experiments and used performance and recovery findings to set pilot priorities. |

## 9.2 Joint decisions and review

Both members reviewed the path from trying an activity to scheduling it. For example, a bookmark should survive the next sign-in while leaving the calendar unchanged. This case connects the discovery page’s save behaviour to the scheduler’s rules for creating tasks. It informed the check in Section 4.1.

Both members reviewed account isolation, deletion and backup recovery, checked the conclusions against the evidence and completed both language editions. Each member’s 50% includes this shared work.

---

# 9 团队成员贡献

梁瀚文和李佳雨各承担项目总工作量的 50%。梁瀚文侧重学习者如何选择目标、起点和材料，李佳雨侧重如何把选择落实到日历、练习和回顾中。两人共同负责各环节之间的衔接。

## 9.1 设计、开发与评估分工

| 工作内容 | 梁瀚文（50%） | 李佳雨（50%） |
| --- | --- | --- |
| 系统设计 | 梳理探索、收藏和建立目标之间的关系。设计知识图谱中的前置关系、起点选择和材料筛选规则。 | 设计多目标共用的时间预算、任务状态和改期规则。明确哪些计划变更需要本人确认。 |
| 原型开发 | 完善示例收藏、已会知识点选择和课程材料预览，使学习者可以先试学，再决定是否制订计划。 | 完善日历调整预览、练习草稿恢复和学习日志确认，使学习者可以中断练习并从原处继续。 |
| 概念验证 | 核对收藏前后的目标和任务数量，检查知识标记对路线的影响，比较不同筛选条件下的章节和示例覆盖情况。 | 核对改期时锁定任务和共享时长的处理，检查续学位置与日志归属，比较模型建议满足业务条件的情况。 |
| 整体方案 | 整理逻辑架构和设计变更，说明课程、技能和项目目标如何共用知识图谱与学习档案。 | 整理原型复现步骤、实验结果和试点计划，说明性能与恢复测试怎样影响上线顺序。 |

## 9.2 共同决策与交叉复核

两人共同核对了从试学到排程的完整流程。例如，收藏一个示例后，学习者下次登录仍应看到它，日历中却不应增加任务。这个场景把探索页的保存规则和排程服务的写入条件联系起来，也是第 4.1 节的验收依据。

两人还共同评审了账号隔离、数据删除与备份恢复方案，复核实验结论并完成中英文报告。上述共同工作已计入各自的 50%。
