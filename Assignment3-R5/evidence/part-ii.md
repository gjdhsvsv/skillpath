# From the Part II design report to R5

[Report, Section 2.4](../SkillPath-R5.pdf#page=6) · [Submission overview](../README.md)

Part I defined a planner for 24 Python topics, time constraints and quiz evidence. Part II connected them in a learning cycle. The comparison uses the submitted Part II design report dated 20 November 2026. The middle column distinguishes the working prototype from the proposed course pilot. The last column identifies changes that can be inspected or reproduced in R5.

| Area | Basis in the Part II report | Final implementation and evidence |
| --- | --- | --- |
| Starting point | Section 5.1 starts with a goal, available time and a first plan. | Learners can try a task and bookmark it before planning. The [bookmark test](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_s3_discovery.py#L92-L126) restores choices at sign-in with no goals, tasks or calendar entries. |
| Goal types | Sections 1 and 3.1 focus on 24 Python topics. | Course, skill and project goals can each have a route. All share one learner profile and time budget. |
| Knowledge | Sections 3.2–3.3 separate quiz-based mastery from review timing. | The pilot keeps historical evidence. Learners select known topics. Flagging one to revisit leaves the plan intact. See [map tests](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_s1_mastery.py#L160-L197). |
| Materials | Sections 2.1 and 2.7 refer to approved resources by ID. | Public chapters require review. Private materials require owner selection. A preview distinguishes examples from gaps. See [material tests](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_s4_materials.py). |
| Scheduling | Sections 2.8 and 3.5 reserve time and protect locked work. | A weekly budget covers all goals. The [preview](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_plans.py#L163-L229) lists moves, unplaced work and conflicts before the user confirms. |
| Review | Sections 3.6 and 5 link quizzes, journals and reports. | A learner may save only a draft or time. A [shared activity](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_s6_shared.py) counts once. Task marks stay separate and history is searchable across pages. |
| Data rights | Sections 3.7–3.8 propose expiring links and a seven-day closure window. | [Authenticated exports](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/privacy.py#L98-L121) download immediately. Moving a journal entry to the recycle bin leaves it recoverable for 30 days unless the owner erases it sooner. Requesting account closure ends access immediately. The seven-day cancellation period remains. See [Section 2.4](../SkillPath-R5.pdf#page=6). |
| AI scope | Sections 2.7–2.8 consider model-generated plans. | Local rules determine feasible routes and schedules. Optional assistance interprets goals and difficulties with consent. |
| Deployment | Sections 2.2 and 2.3 describe the SQLite prototype and propose a single-host SQLite pilot with a gateway. | Vue, FastAPI and PostgreSQL support account-specific access. PostgreSQL supports concurrent web and maintenance writes. The team did not benchmark the two databases under matched loads. See G02 and G03. |
