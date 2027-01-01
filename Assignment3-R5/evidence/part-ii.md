# Part II prototype comparison · 原型对照依据

The starting point is the desktop prototype supplied for this iteration, [SkillPath V1.0 on `dev-v2`](https://github.com/gjdhsvsv/skillpath/blob/b2690d64d7ee64a554422a3dc6c01fab59630ac4/README.md#L3-L17), committed on 29 December 2026. It already supported presets, free text, manual goals, multiple goals in one calendar and saved positions. Learners could skip the external model and schedule setup.

## One learner’s month-end report

The 31 December **S0-02 learning experience baseline** used scripted scenarios. The identifiers below locate each observation. The last column points to checks in the supplied [R5 prototype](../03-Prototype-原型/README.md), relative to `backend/tests/`. These checks cover software behaviour with synthetic data. They cannot establish learning outcomes.

| Decision | Starting behaviour | R5 pilot and reproducible checks |
|---|---|---|
| Explore Python | UX-04/05. None of three broad prompts yielded a concrete use case. One request to match by ID suggested appending rows. | Compare outputs before creating a goal. Preserve the learner’s wording while trying alternatives. `test_s3_plans.py:72`, `test_s3_discovery.py:92` |
| Choose material | UX-03/09/10. One of eight presets offered confirmation with the supplied catalogue. All eight offered it after simulated approvals in a separate fixture. A Chinese-only monthly route lacked six of eight chapters. Skipping three familiar steps was already possible. | Keep the language filter, show local examples separately from chapters and allow a route with gaps. `test_s1_routes.py:37`, `test_r3_preset_coverage.py:46` |
| Finish a session | UX-20/28. Timed saving without an outcome succeeded in 0 of 3 attempts. The [timer required a choice](https://github.com/gjdhsvsv/skillpath/blob/b2690d64d7ee64a554422a3dc6c01fab59630ac4/frontend/src/SessionCard.vue#L144-L146) while [manual entry defaulted to completed](https://github.com/gjdhsvsv/skillpath/blob/b2690d64d7ee64a554422a3dc6c01fab59630ac4/frontend/src/journal.ts#L33-L35). | Record activity independently. Let the learner tick each goal separately while counting shared time once. `test_s1_activity.py:104`, `test_s6_shared.py:178` |
| Return and review | UX-18/24. The saved location survived sign-in. Unsaved text disappeared and global search missed a saved note. | Save draft answers by exercise group, resume the chosen group and search across pages. `test_r1_practice_drafts.py:48`, `test_r2_position.py:51`, `test_s5_search.py:149` |

## Independent replay · S0-E

Two synthetic accounts ran the same build at schema `0020_retry_receipts`. Both recovered manual positions after closing the browser. Neither recovered unsaved text. In the historical account replay (4–11 seconds), a saved draft could be restored, but the save button still required an outcome. This separate attempt is excluded from UX-20’s denominator.

At 11–20 seconds, the initial list showed 100 of 103 activities. Global search missed both an early note (`蓝松果`) and a visible recent note (`橘海棠`). Filtering by date recovered the earliest three records. The distinction matters because finding an older page alone would still leave the visible note undiscoverable by its text.
