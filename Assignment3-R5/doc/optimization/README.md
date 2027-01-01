# SkillPath optimisation and independent review

[Final report](../../SkillPath-R5.pdf#page=6) · [Development changes](../Development-Changes.md) · [Design files](../README.md) · [Classroom feedback tests](../../evidence/feedback-results.json)

This collection follows the work from the original desktop prototype to the R5 review. Start with the three English accounts below. The numbered folders preserve the team's Chinese planning and review records. A proposed target, a check on an earlier build and the behaviour of the submitted build can differ.

| Read in order | Question | Supporting record |
| --- | --- | --- |
| [1. Plan and revised rules](plan.md) | Which decisions should belong to the learner? | [Original plan](01-plan/plan-original.md) and [confirmed rules](02-stages/S0-decisions.md) |
| [2. Stages S0–S7](stages.md) | What did the reviewer test and return for correction? | [Review of all 48 items](03-reviews/48-checks.md) and [S0–S7 retrospective](03-reviews/S0-S7.md) |
| [3. Follow-up rounds R1–R5](rounds.md) | Which gaps remained when the team combined the workflows? | [Original decisions](04-rounds/summary.md) and [R5 release review](04-rounds/R5.md) |

## What changed for a learner

| Starting concern | Decision in R5 | How to check |
| --- | --- | --- |
| A broad interest may give no clear starting task. | Explore examples or save a bookmark before planning. A saved goal can wait for a route. | [S3 review](02-stages/S3.md) and [exploration tests](../../evidence/feedback-results.json) |
| A default result may turn an attempt into a claim of success. | Keep a draft or record time without a compulsory result. Mark each goal's task separately. | [S1 review](02-stages/S1.md) and [form regression](../../evidence/iterations.md) |
| A new schedule or a quick lookup can displace unfinished work. | Restore skipped steps, reject calendar changes and keep the selected exercise as the return point. | [S6 review](02-stages/S6.md), [R2 correction](04-rounds/R2.md) and [E4](../../evidence/README.md#E4) |
| Removing an entry and rolling back a database can give different answers. | Exclude removed text from new exports. Verify later erasures and write pauses before reopening after a restore. | [R1 checks](04-rounds/R1.md) and [E6 recovery drill](../../evidence/README.md#E6) |

## Original records

### Planning and revisions

- [Original implementation and acceptance plan](01-plan/plan-original.md) and [48-item tracker](01-plan/acceptance-tracker.xlsx). The workbook records the original planning state. Read the [item-by-item review](03-reviews/48-checks.md) for subsequent findings.
- [Initial business rules](01-plan/requirements-original.md), [requirements matrix](01-plan/requirements-matrix.xlsx), [experience baseline](01-plan/experience-baseline.xlsx) and [content review](01-plan/content-review.md).
- [Initial review](02-stages/S0-review.md), [revision one](02-stages/S0-rev1-retest.md), [revised rules](01-plan/rules-rev2.md), [interface notes](01-plan/interfaces-rev2.md), [revision checklist](01-plan/revision-checks.csv) and [revision two retest](02-stages/S0-retest.md).
- The [confirmed decisions](02-stages/S0-decisions.md) take precedence over conflicting proposals. Browsing history starts enabled for 14 days with a 30-day option. A shared session counts once. Timers use the local settlement day and backdated entries use the selected date. A pending goal can be achieved or archived directly.

### Stage conclusions

[S0 Baseline](02-stages/S0.md) · [S1 Activity records](02-stages/S1.md) · [S2 Monthly exercise](02-stages/S2.md) · [S3 Intent and routes](02-stages/S3.md) · [Pre-S4 corrections](02-stages/pre-S4.md) · [S4 Resources](02-stages/S4.md) · [S5 History](02-stages/S5.md) · [S6 Shared calendar](02-stages/S6.md) · [S7 Release review](02-stages/S7.md)

See the [S0–S3 retrospective](03-reviews/S0-S3.md), [individual findings](03-reviews/S0-S3-items.md), [recommendations before S4](03-reviews/before-S4.md) and [S4–S7 summary](03-reviews/S4-S7.md).

### Decisions after the retrospective

[R1 Protect work](04-rounds/R1.md) · [R2 Resume correctly](04-rounds/R2.md) · [R3 Fill exercise gaps](04-rounds/R3.md) · [R4 Navigation and access](04-rounds/R4.md) · [R5 Recovery and performance](04-rounds/R5.md)

R1–R4 passed within their local functional scope. R5 did not clear the release criteria for wider access. The submission supports an isolated demonstration with synthetic data. The team deferred participant observation. The [subsequent navigation fix](../../evidence/targeted-replay.md#navigation-checks) and the 15 classroom feedback checks do not establish production readiness.

## How to read the archive

Historical reports refer to the builds and environments available at the time. The working files retain their original language and test IDs. We replaced workstation paths, redirected links to included records and kept descriptive labels for evidence outside this selection. Screenshots, private traces, databases and obsolete application builds are excluded. The [evidence guide](../../evidence/README.md) identifies the calculations and tests readers can reproduce. The [catalogue](../catalogue.csv) records the SHA-256 digest of each packaged document.

For editable figures, open the [three report diagrams](../report-figures/), [31 engineering drawings](../diagrams/), [Part I model](../history/part-i/SkillPath_models.drawio), [Part II model](../history/part-ii/SkillPath_Phase2.drawio) or [earlier prototype figures](../history/early-prototype/). The [design guide](../README.md) explains the numbering.
