# SkillPath improvement plan and revised rules

[Development changes](../Development-Changes.md) · [Stage reviews](stages.md) · [Follow-up reviews](rounds.md)

## What the team set out to change

The original plan took the working desktop prototype at revision `b2690d6` as its starting point. It asked whether someone could use SkillPath for a real task before committing to a course, a timetable or an assessment. The team chose a Python exercise about monthly sales reports because the learner can inspect the result and explain why a sale went missing.

The first proposed demonstration began with a learner comparing two column headings. The learner could read an explanation, write down a correction, look up a term and close the browser. On the next visit, one action from Home should reopen the exercise with the note intact. This journey should work with the external model disabled and without a timer, quiz or self-rating.

**How to read this plan.** S0–S7 identify the improvement stages. M1–M6 refer to earlier engineering milestones. The draft estimated twelve five-day iterations with two contingency iterations for migration and follow-up work. These were planning assumptions. The later R1–R5 labels identify a separate set of reviews after S7. The reviews linked above record actual outcomes and remaining limitations.

## Priorities and boundaries

1. **Protect existing work.** Keep older accounts and histories readable. Check ownership, retries, rollback, accessibility and privacy from the first change. A missing chapter should leave the rest of a route usable.
2. **Make one journey complete.** Support discovery, a meaningful first exercise, optional help, personal corrections and a return visit. If time runs short, reduce the number of polished examples while keeping published functions accessible.
3. **Test whether the design transfers.** Reuse the monthly report in a chart exercise. Test a second goal, a shared session, changing a course and optional scheduling.
4. **Defer speculative features.** Additional domains, a native mobile client, complex editing, semantic search and further model-driven personalisation depend on evidence from later use.

## Planned scope and acceptance criteria

| Stage and proposed iterations | Design or development task | What an independent reviewer should check |
| --- | --- | --- |
| S0 · 1 | Record the baseline. Review F01–F53, 11 business rules, 18 acceptance conditions and existing journeys. Prototype the main screens and inventory usable material. | Classify old requirements as retained, revised or retired. Document a reason and a replacement check for each retired rule. Include empty states and failed saves. |
| S1 · 2–3 | Separate recorded effort, completion marks and a learner's chosen position. Update readers before enabling writes in the new format. | Read an old session, retry a new write and compare activity, duration, task marks, exports and owner access. Stop new writes if history changes unexpectedly. |
| S2 · 4 | Connect the monthly report exercise, help, a personal note and the return action. | Close the page after a lookup and sign in again. Check the selected exercise, note and activity count. Repeat with an interrupted timer and a failed request. |
| S3 · 5–6 | Provide starting points for someone exploring, someone naming a subject and someone with a concrete task. Let each learner choose prior knowledge and preview a route. | Try an ambiguous request, bookmark an example and leave. Check that no goal or calendar entry appears. For a clear goal, the proposed usability target was a route within five minutes and an explanation of the first step. |
| S4 · 7–8 | Match reviewed resources to purpose, language and cost. Provide four spreadsheet examples, alternatives and optional help. | Compare each dated sale and store as well as the total. Expect CNY 250, 200, 200 and 235 across the four fixtures. These values check the teaching materials. Learners need no passing score. |
| S5 · 9–10 | Search and revisit past work across dates and goals. Let learners record later use of a result. | Search more than 100 synthetic records across two weeks. Find the earlier correction and append a later use without rewriting the original period. Exclude other accounts, deleted items and hidden browsing records. |
| S6 · 11 | Connect the report to a chart exercise and test shared work under a weekly budget. | Return from the second example, inspect each goal's marks and verify that protected appointments survive a change. Repeat without the external model. |
| S7 · 12 | Review the integrated application, check recovery and decide whether to widen access. | Replay interrupted work and failed writes. Check the restored state, including permissions and deletions. Record blocking failures separately from successful cases. |

## Four decisions confirmed during S0

The second S0 revision clarified the four rules below. It retained the earlier test identifiers and expanded the replacement set to 43 assertions. Each example describes the intended check. Agreement on a rule did not establish that the implementation or the migration had passed.

| Rule | Confirmed decision | Example of a check that could expose a defect |
| --- | --- | --- |
| I · Browsing | Browsing history starts enabled with 14 days of retention. The learner may select 30 days. | Change the retention period and inspect expiry from the original opening time. Clear the history and reopen the chosen exercise. The return point should survive. |
| J · Shared work | Each goal has its own check mark. A shared study period contributes once to the personal total. | Record 900 seconds for two goals, then mark one task complete. The other should remain open and the total should increase by 900 seconds. |
| K · Dates | A timer belongs to its local settlement date. A manually entered activity belongs to the date the learner specifies. | Settle ten minutes from December and five from January on 1 January. Expect fifteen minutes in January. Enter a separate activity for 31 December and check that it appears in December. |
| L · Pending goals | The learner may mark a goal achieved or archive it before choosing a route. | Save a goal without a plan. Test achievement and archiving separately. Neither action should require creating artificial tasks or a schedule. |

The revision also proposed tests for older bookmarks and entry points, conflicting assertions in legacy tests, and the learning flow with AI disabled. Details such as the treatment of stale requests and version conflicts required separate service and database checks. An interactive prototype could demonstrate the choices on screen but could not verify those protections.

## How a decision would be accepted

The proposed review compared the initial state, the learner's action, the request, the stored state and the next sign-in. A second reviewer would replay any failure against the correction and check adjacent paths. An ownership breach, loss of history, duplicate duration or mandatory self-rating would block the affected change even if other checks passed.

The original schedule included participant walkthroughs and return visits. The team deferred those observations. The [feedback replay](../../evidence/feedback-results.json) covers selected application behaviours using synthetic accounts. Whether people understand the options unaided, feel less pressure or transfer a skill remains open.
