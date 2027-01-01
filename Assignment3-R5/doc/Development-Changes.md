# SkillPath development changes

[Design report, sections 2.4–2.6](../SkillPath-R5.pdf#page=6) · [Source guide](README.md) · [Run the prototype](../prototype/README.md) · [Test record](../evidence/feedback-results.json)

The Part II submission of 20 November 2026 described a planner built around a 24-topic Python course. The final R5 design also supports someone who knows what they want to accomplish but cannot name the skill or estimate how long it will take. The comparison below uses the submitted Part II report as the baseline and the packaged R5 application as the endpoint.

The [optimisation archive](optimization/README.md) links the plan, its revisions, the [48-item review](optimization/03-reviews/48-checks.md) and the [five follow-up decisions](optimization/rounds.md). A stage sign-off applies to its stated environment and scope.

## Classroom feedback and the response in R5

The instructor raised three concerns. We summarise them here, then identify an observable decision for each. We checked the final implementation against these concerns using synthetic accounts. The checks establish what the system allows. They leave open how easily learners discover the options.

### 1. Help the learner identify a purpose

**Why it matters.** A broad interest such as “I want to learn Python” gives little guidance on the first exercise. Even “merge two sheets” leaves the intended output unclear.

**Change.** Explore offers concrete uses before asking for a goal. Learners can choose to append transactions, match a key or calculate a total per store. They can try an example and keep a bookmark. The choice to create a goal comes separately.

**Try it.** Sign in as the learner and choose 想学 Python. Compare the examples, keep one and return Home. No scheduled task should appear. Try “合并两张表” and compare the available interpretations with a request to append every transaction.

**Verification.** Three cases passed. [Forty fixed inputs](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_s3_plans.py#L72-L144) produced the expected interpretations without changing counts in 15 business tables. Separate checks distinguished course, skill and troubleshooting requests and verified [bookmark ownership and persistence](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_s3_discovery.py#L92-L126). These examples do not estimate performance on unfamiliar language.

### 2. Allow study without a compulsory outcome

**Why it matters.** The earlier form supplied a default completion result. A learner who had spent time investigating an error could appear to have completed the work.

**Change.** A learner can leave an exercise as a draft or save time alone. The service keeps the duration, the result, each goal’s task mark and overall goal achievement separate. The pilot asks an outdated client to upgrade if it tries to create a new record using the old default. A retry can still recover the original receipt.

**Try it.** Start the monthly report exercise, save an unfinished solution and sign in again. Reopening the draft should leave study time unchanged. In a study session choose 只记录这次学习 (record this session only). Check the recorded duration and the unchanged task mark.

**Verification.** Five cases passed, including a [900-second session](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_s1_activity.py#L218-L261) with an empty result, no checked route node and no completed task. The [draft check](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_r1_practice_drafts.py#L48-L85) verifies private restoration without an activity. The [earlier form replay](../evidence/iterations.md) explains why API-only checks had missed the problem.

### 3. Let the learner revise the route and the schedule

**Why it matters.** Existing skills and weekly availability change independently. A learner may know where to begin without being ready to schedule a week.

**Change.** The learner can adjust a starting point, reverse a skip, save an unscheduled goal, mark it achieved or archive it. A review flag leaves the calendar alone. A proposed change stays separate until the learner accepts it.

**Try it.** Select 自动合并 Excel 月报 (merge monthly Excel reports), choose 已经能读表 (can already read spreadsheets) and filter for Chinese material. Check that five steps remain. Restore the earlier steps to see eight. With the planner account, preview a change and reject it. The published week should stay intact.

**Verification.** Seven cases passed. These cover [changing the starting point](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_s3_plans.py#L166-L185), [deferring a route and deciding later](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_s3_plans.py#L271-L383), [private revisit flags](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_s1_mastery.py#L420-L452) and [rejecting a calendar revision](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_plans.py#L163-L203).

## Other changes since Part II

| Part II decision | R5 change and reason | Evidence |
| --- | --- | --- |
| A quiz and review timeline guided progress. | Historical evidence provides context. Learners choose which familiar topics to skip. An exercise result alone cannot establish lasting knowledge. | [Knowledge and review tests](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_s1_mastery.py#L160-L197) |
| The planner selected approved resources by identifier. | Routes distinguish a suitable chapter, a worked example alone and an uncovered step. The distinction keeps a high example count from obscuring missing chapters. | [E1, 49 previews](../evidence/README.md#E1) |
| A plan used available time and protected locked tasks. | Several goals now share a weekly budget. A shared session contributes its actual time once. Each goal has its own mark. | [E4, interruption and shared activity](../evidence/README.md#E4) |
| FR26 removed journal text on confirmation. | A journal entry goes to a 30-day recycle bin so an accidental removal can be reversed. The owner can erase it sooner. New exports exclude removed text. | [Retention rules](https://github.com/gjdhsvsv/skillpath/blob/main/backend/app/privacy_recycle.py#L198-L208) |
| FR27 let the learner continue using the account during the cancellation window. | A closure request ends sessions and stops scheduling and analysis immediately. The learner can revoke the request within seven days, then sign in and grant permissions again. | [Session checks](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_accounts.py#L706-L715) |
| The proposed pilot used SQLite on a single host. | R5 keeps one application but separates maintenance from requests. PostgreSQL supports concurrent writers and row locks. Pooling, backup and recovery add work. A matched database benchmark remains open. | [Deployment configuration](https://github.com/gjdhsvsv/skillpath/blob/main/compose.prod.yaml#L135-L203) |
| Model-assisted planning required a fallback. | Local checks enforce time limits, prerequisites and protected tasks. Suggestions require consent. A learner can follow the core workflow with the model disabled. | [Fallback tests](https://github.com/gjdhsvsv/skillpath/blob/main/backend/tests/test_fallback_journey.py#L25-L94) |

## Final implementation checks

The January 2027 review found a page flash during routine account checks. R5 keeps the current view visible and temporarily blocks input while it checks access. An expired session or changed account still hides private data. [Browser checks](../evidence/targeted-replay.md#navigation-checks) found no full workspace disappearance in 34 transitions after the change. The updated frontend passed 261 tests.

On 1 January 2027 we extracted the submitted source, checked all 472 files and ran 12 selected pytest targets against a disposable PostgreSQL 17.12 cluster. Parameterised inputs produced 15 cases. All 15 passed, with no skips. The [record](../evidence/feedback-results.json) includes the archive digest, environment, selectors and results. It uses existing Python dependencies and covers backend behaviour. It does not certify a clean installation or measure learning gains.

The feedback checks overlap historical tests. Keep their count separate from the [190-case replay](../evidence/targeted-replay.md) and [E8 totals](../evidence/README.md#E8). Reopening after recovery, meeting workspace and save latency targets, and observing learners remain open. See sections 5 and 7 of the report.
