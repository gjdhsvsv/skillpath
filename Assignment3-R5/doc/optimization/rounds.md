# Five rounds of independent review after S7

[Development changes](../Development-Changes.md) · [Recorded observations](../../evidence/README.md) · [Checks readers can reproduce](../../evidence/README.md#which-results-can-be-reproduced)

**Decision.** R1–R4 met their local functional criteria. R5 failed the release review. The evidence supports an isolated demonstration with synthetic accounts. Expanding the pilot or using real learner records requires further work.

The S7 review followed a learner who discovered a missing sale, began an explanation and returned later. Each feature had its own test, yet switching exercises, losing a response or crossing a month boundary could still change what the learner found on return. We prioritised protecting work, then returning to it, extending practice and simplifying navigation. We assessed release readiness last.

The implementation agent delivered a candidate for each round. A separate acceptance agent froze a copy, constructed test accounts and checked the interface, requests and stored effects. The reviewer returned failures for correction and repeated the relevant cases. All figures below describe historical engineering checks. No learner observation or follow-up study took place.

| Round | Acceptance question | Backend cases passed | Frontend cases passed | Decision |
| --- | --- | ---: | ---: | --- |
| R1 | Can a learner leave without losing text or counting a retry twice? | 118 | 212 | Local pass |
| R2 | Does a learner return to the intended exercise and see the right goal status? | 145 | 224 | Local pass after a restore correction |
| R3 | Does every default step offer a usable starting point? | 178 | 241 | Local pass for availability and technical checks |
| R4 | Does Home offer a suitable action without exceeding account permissions? | 125 | 257 | Local pass with two separate issues recorded |
| R5 | Can the service safely reopen and meet its operating targets? | 1,573 | 257 | Release withheld |

R1–R4 used selected backend suites of different sizes. R5 combined a full run and a specialist run. The rounds overlap. Adding their counts would double-count cases.

## R1. Protect unfinished work and preserve dates

The original review found that a learner could switch exercises and leave without noticing an unsaved correction. A failed request for older drafts could also block Home. The revised interface tracks pending edits across exercises, offers a choice before leaving and lets a failed section retry independently.

The reviewer edited groups 02 and 03, returned to 01 and saw both warnings. After an offline save failed, a retry preserved both drafts. Another account could see neither. Submitting 03 left 02 intact and created no study activity. An older tab could not overwrite a newer version. Saving explicitly is necessary for recovery after sign-in.

The export flow now explains that items in the recycle bin are excluded. Three downloaded archives confirmed the date boundaries. In a separate month-end test, the reviewer withheld the response to a successful quick entry and retried after refreshing. Both attempts identified one stored record on the account’s accepted date. Timers use the local settlement day. Backdated entries retain the selected day.

## R2. Resume a deliberate choice and separate shared progress

After a learner saved 04, briefly opened 01 and consulted a dictionary, the older build reopened 01. The revised return point follows an explicit choice. Saving 04 and looking back at 02 still reopened 04. Retaining a draft in 03 then changed the return point to 03. With 41 older drafts, three pages covered every item exactly once.

Two goals with identical names shared a planned 12-minute task. The learner marked just one goal complete. The personal total rose once by the actual 15 minutes. The [recorded return and calendar checks](../../evidence/README.md#E4) distinguish the exercise position, time spent and the two task marks.

The first database restore failed despite matching row and sequence counts. PostgreSQL had regrouped a constraint on draft names. The team made the bounds explicit and retained the strict schema check. Three fresh cross-database scenarios passed after correction. They used one machine. A later rename could suppress an obsolete name without recovering a new name absent from the snapshot. See the [migration review](../../evidence/iterations.md).

## R3. Close gaps in practice material

Across eight default routes, 18 of 70 step positions lacked both a chapter and an example. Adding examples at seven HTML table positions and eleven API positions reduced that count to zero. Chapter matches stayed at 16. Example-only positions rose from 36 to 54. The [route comparison](../../evidence/route-coverage.csv) counts positions, so the same concept can occur in multiple contexts. The separate [E1 experiment](../../evidence/README.md#E1) disabled a broader set of material and left 31 gaps.

The spreadsheet exercise reproduced the missing ¥50 and corrected the total from ¥200 to ¥250. A later five-row exercise produced ¥235. The reviewer reopened the workbooks and checked each transaction and store subtotal. All 24 HTML and API solution fragments ran with their prerequisites. Of ten offline inputs, four produced the expected CSV files and six stopped as intended. [E2](../../evidence/README.md#E2) and [E3](../../evidence/README.md#E3) document the examples. These checks establish availability and output correctness. Teaching quality and independent transfer remain open.

## R4. Separate the next action from the calendar

The review found nine desktop entry points and ambiguous next actions when a saved exercise differed from a scheduled task. The revised interface groups navigation into six areas and distinguishes resuming practice from opening the calendar. A scheduled task and the return point share one display when they coincide.

The reviewer exercised 12 Home states, 25 route visits and 17 existing direct links. Returning from the calendar preserved group 04 without starting a timer, marking a task or changing the plan. Seven independent access cases checked invitation handling, pilot eligibility, paused and restored write access, earlier records and account changes.

Two observations remained open. A title ending in a version label such as `_r4` could trigger a false language conflict. Downloads succeeded with spacing between clicks but fast sequences timed out. R5 tested the latter separately.

## R5. Decide whether to release

The 468 comparable files matched R4. Four configuration inputs brought the measured set to 472. R5 added recovery, evaluation and replay materials. The independent reviewer checked the candidate, ran application scenarios and recalculated the implementation team’s timing and recovery observations. The reviewer also ran a separate five-entry restore exercise. The following findings determined the release decision.

| Check | Result | Required before wider access |
| --- | --- | --- |
| [Recovery](../../evidence/README.md#E6) | Of six acknowledged writes, three survived, one had sufficient evidence for compensation, one remained unresolved and one had been erased. The snapshot still permitted a paused writer and lacked a rejection marker for the erased request. | Reconcile independent deletion and access decisions before opening. Keep access closed if trustworthy evidence is unavailable. Repeat on a second host. |
| [Response times](../../evidence/README.md#E5) | All 6,000 requests succeeded across six trials. Workspace P95 ranged from 697.4 to 772.2 ms and record saving from 663.7 to 740.1 ms. Both exceeded 500 ms in every trial. | Trace connection waits, queries and application processing. Repeat all six trials with the intended gateway and separate client and server hosts. |
| [File delivery](../../evidence/README.md#E7) | The routine flow received 28 files. A burst of 16 requests in 94 ms yielded 14 files after ten seconds. One JSON file and one script were missing. | Compare expected and received files, support retries and repeat the burst. The [offline pack](../../evidence/SkillPath-R5-samples.zip) provides a demonstration fallback. |
| Operating controls | A temporary gateway returned the expected status for 66 requests. Two Linux permission checks remained outstanding. | Verify production permissions, certificates, monitoring, alerts, rollback and content ownership. |

The same-host recovery gap was 1,799.965 seconds. Verification concluded 211.950 seconds after the fault while access remained closed. The team did not measure when learners could resume service. Auxiliary reconciliation reduced writable accounts from 50 to 49 and added one content-free rejection marker. A repeat added none. Integrating that safeguard into normal recovery remains a release condition.

## How to read the final counts

The full backend run passed 1,559 cases and skipped 16. The 126-case specialist run covered 14 of those skips. Counting each case once gives 1,573 passes. Some specialist fixtures were external to the application archive. [E8](../../evidence/README.md#E8) also records 14 browser groups and 141 screenshots. The [later navigation fix](../../evidence/targeted-replay.md#navigation-checks) added four frontend checks, bringing the suite from 257 to 261. The [15 classroom feedback cases](../../evidence/feedback-results.json) revisit existing behaviours. These later checks leave the R5 release decision unchanged.
