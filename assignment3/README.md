# SkillPath | Assignment 3

**Group 33 · System Analysis and Design · Part III · 14 December 2026**

The [14 December implementation review](../validation/phase3/learning-flow.md) covers the current branch. The classroom slides retain the 9 December measurements. The fallback recording uses the revised browser flow.

Editable submission draft. Technical results come from local synthetic runs. Member confirmation, class feedback, and Canvas submission are pending.

Course brief · *System Analysis and Design, Group Project Assignment 3, Part III*, §§2–4.

[Classroom slides](SkillPath_Assignment3.pptx) · [Fallback browser demo](SkillPath_Assignment3_Demo.mp4) · [Re-recording procedure and source](record_demo.py) · [Local reproduction instructions](#3-prototype-and-poc)

## Artifact index

| No. | Artifact | Where to review |
| --- | --- | --- |
| 1 | Summary | [Summary](#1-summary) |
| 2 | Refined Design | [Architecture, decisions, and change log](#2-refined-design) |
| 3 | Prototype and PoC | [Repository, run instructions, and demo route](#3-prototype-and-poc) |
| 4 | PoC Evaluation | [Evidence results, isolation, recovery, and load](#4-poc-evaluation) |
| 5 | Progress toward the Production System | [Local progress and release gates](#5-progress-toward-the-production-system) |
| 6 | Agentic Development Reflection | [Iterations, verification, and harness](#6-agentic-development-reflection) |
| 7 | Open Issues and Risks | [Remaining gaps and mitigations](#7-open-issues-and-risks) |
| 8 | AI Tools Reflection | [Tool contributions, reliability, and costs](#8-ai-tools-reflection) |
| 9 | Team member contributions | [Member confirmations and classroom feedback](#9-team-member-contributions) |

## 1. Summary

SkillPath is a browser-based system for planning, practising, and reviewing introductory Python. Part II provided a local prototype with deterministic planning, quiz snapshots, a learning report, and account data controls. Part III tested whether the report could support a learning decision when a student answered three immediate questions correctly and later encountered a different question set. We implemented the exercise first for K10, the stopping boundary of Python's `range`, and then applied the same workflow to K09, tracing a `for` loop over a supplied sequence. Each topic has a versioned immediate set and one later set, with three questions per set and explicit marking criteria.

We froze three views of the same synthetic histories. The immediate-only view sees identical 3/3 results for learners whose later results are 3/3 and 1/3. The Part II report takes the last batch on each day for mastery, so a same-day 3/3 retake raised the score from 66.7 to 100 after a 1/3 delayed attempt. The Part III report retains 4/6 formal answers and a score of 66.7 in that case. Its trend and sealed monthly counts retain the original delayed batch. A student can inspect the question version, first response, and error tag, then open a practice question about including the stopping value. Study, question presentation, and feedback on the site affect the exposure clock, while a separate research sheet records off-site exposure and follow-up conditions.

The revised application reuses snapshot-based grading and a single write transaction for the grade, evidence, and task state. Matching retries return the original result. A changed answer on an already submitted snapshot returns a conflict. The invited local mode binds sessions, quizzes, reports, journals, and exports to separate accounts. Restoring an older SQLite backup replays an independent deletion ledger before publication, invalidates backed-up sessions, and reserves account identifiers referenced by that ledger. Those protections address two reproduced failures involving a revoked session and a reused account identifier.

The frozen replay passed 17 scenarios at 21 checkpoints. Our follow-up review found that a shortcut could complete a planned quiz using practice questions, opening a review too early changed its eligibility, and retries could consume a second attempt. The home page, learning path and report now consult one eligibility decision. An open paper keeps its first deadline. Rescheduling protects both study and assessment. A clean profile starts with zero recorded grades. We repeated the local HTTP, Chrome, account separation and recovery tests, then added a mixed workload with exports. We retained over-limit runs to show how queueing can affect the 20-session target.

The prototype is ready for a local technical demonstration. Human review of question comparability, recruitment and 48–72 hour follow-ups, report comprehension, and hosted HTTPS access remain pending. The next release gate combines two member reviews with paired learner sessions, tracking participants who fail to return and any intervening help. A shared five-person trial follows deployment checks. A decision to expand needs observed onboarding results, complete isolation and recovery checks in the intended environment, and a repeat of the performance workload there.

[Part III evidence and runbook](../validation/phase3/README.md) · [Measured load data](../validation/phase3/multi-performance.json)

## 2. Refined Design

### Logical architecture

```mermaid
flowchart LR
    S[Invited learner] --> P[Goals and daily plan]
    P --> L[Study task]
    L --> G{Server checks eligibility}
    G -->|Study completed| I[Immediate assessment]
    G -->|Open paper| RES[Resume before original deadline]
    RES -->|Eligible first submission| E
    I --> W[Wait for the due date and 24 hours since last contact]
    W --> D[Due review with unseen items]
    I --> E[Formal evidence]
    D --> E
    E --> R[Mastery, monthly trend and sealed counts]
    E --> N[Review action and response trace]
    N --> X[Targeted practice]
    X --> C[On-site exposure history]
    L --> C
    I --> C
    D --> C
    C --> W
    O[Offline research sheet] --> H[Independent follow-up evaluation]
```

The formal clock measures 24 hours from the most recent observable same-topic exposure to question issue and checks exposure again at submission. Issue consumes unseen status even if no answer arrives. Beijing submission time determines the report month. The separate research ledger handles other contact and supports the longer 48–72 hour appointment window. [Formal items and scoring](../validation/phase3/questions.md) · [Research protocol](../validation/phase3/research-sheet.md)

### Deployment architecture

```mermaid
flowchart TB
    subgraph Local["Validated local deployment"]
        B["Browser on 127.0.0.1"] -->|Same-origin HTTP| A["One Python service and maintenance worker"]
        A --> DB[("SQLite WAL pilot database")]
        A -->|Sync authorized erasures| DL["Independent deletion ledger"]
        DB -->|SQLite online backup| BK["Older consistent snapshot"]
        BK --> REC["Offline recovery to unused path"]
        DL --> REC
        REC -->|Verified before publication| NEW[("Restored SQLite database")]
    end
    subgraph Target["Planned course deployment"]
        T["Invited learners"] -->|HTTPS| H["Single same-origin host"]
        H --> W["One application instance"]
        W --> V[("Persistent database volume")]
        W --> IL["Separately protected ledger"]
    end
```

Local HTTP uses host and origin restrictions, HttpOnly and SameSite cookies, salted PBKDF2 password hashes, and expiring random sessions whose token digests are stored server-side. The hosted target needs TLS and secure cookie verification, controlled invitations, protected persistence and ledger copies, and an operator recovery rehearsal. [Authentication](../design/pilot_auth.py) · [Server](../design/demo_server.py) · [Recovery](../design/pilot_recovery.py)

### Technology architecture

```mermaid
flowchart LR
    JS["HTML, CSS and JavaScript"] --> API["Python HTTP routing"]
    API --> AUTH["Authentication and account scope"]
    AUTH --> FLOW["Quiz, task, journal and plan workflows"]
    FLOW --> BANK["Frozen snapshots and deterministic grading"]
    FLOW --> PROJ["Evidence and report projection"]
    FLOW --> LIFE["Export, sealing and erasure lifecycle"]
    FLOW --> WR["One profile request at a time per local service"]
    WR --> DB[("SQLite account profiles and scoped export blobs")]
    DB --> PAGES["Owner-scoped immutable pages of 64 graded papers"]
    PROJ --> DB
    LIFE --> DB
    LIFE --> LEDGER["Synced deletion intents"]
```

The invited service reuses a serialized SQLite connection for profile requests. Each JSON profile holds ordered quiz references, open papers, recent grades, evidence, tasks, logs and plans. [Immutable pages](../design/quiz_storage.py) store groups of 64 completed snapshots in the same transaction. Deleting the account removes its pages. A backup must include the whole database. Relational account and session tables, indexed maintenance, and archive keys scoped by account support the invited mode. Reads use snapshots. The server can project the response after committing the mutation. The core demonstration uses deterministic grading and planning. The retained model adapter supports offline candidate validation. [Workflows](../design/demo_workflows.py) · [Projection](../design/knowledge_tracking.py) · [Adapter contract](../design/README_API与规则说明.md)

### Critical submission sequence

```mermaid
sequenceDiagram
    actor Student
    participant API as Account-scoped API
    participant Rules as Quiz and evidence rules
    participant Store as SQLite
    Student->>API: Read eligibility without issuing questions
    Student->>API: Confirm issue with request ID
    API->>Rules: Check ownership, task, exposure and item IDs
    alt Same request or eligible open paper
        Store-->>API: Owned snapshot
        API-->>Student: Original public prompts and deadline
    else Eligible first issue
        Rules->>Store: Freeze issue and advance plan revision
        API-->>Student: Public prompts and snapshot ID
    else Too early or no new form
        API-->>Student: 409 with reason, no additional exposure
    end
    Student->>API: Submit first responses with snapshot ID
    API->>Store: Begin write and load owned snapshot
    alt First submission
        API->>Rules: Grade and recheck exposure
        Rules->>Store: Save grade, evidence and eligible task state
        API->>Store: Commit once
        API-->>Student: Return result and refreshed report
    else Same answers on a graded snapshot
        API-->>Student: Return stored result
    else Changed answers on a graded snapshot
        API-->>Student: 409 Conflict
    end
```

Ineligible reviewed submissions use the practice classification. A foreign snapshot lookup fails within the caller's scope. Formal counts and the response trace share the evidence selected for the report. [Single-profile and retry checks](../validation/check_phase3_poc.py) · [Account isolation checks](../validation/check_phase3_multi.py)

### Decisions and alternatives

| Decision | Alternative considered | Rationale and conditions for reconsideration |
| --- | --- | --- |
| Version formal forms and track exposure. | Reuse the fixed bank at each review or rely on immediate scores. | Both can conceal difficulty on new items. A larger, independently reviewed bank would support repeated formal measurements. |
| Use explicit formal batches for pilot mastery, trend, advice and sealing. | Keep the last daily batch across all quiz types. | A same-day retake must leave delayed performance and its original error trace visible. Existing sealed reports remain historical snapshots. |
| Keep transactional snapshots and return the first grade on matching retries. | Grade against the live bank or revise a graded attempt. | Frozen prompts and keys make scoring, provenance and retry behaviour reproducible. Task completion and grading commit together. |
| Keep SQLite, WAL and one application writer. | Move directly to PostgreSQL or multiple hosted writers. | The fixed local load met the two-second gate after tuning. Write queueing remains the observed pressure point. Hosted evidence governs migration. |
| Replay independently stored deletion intents before restoring access. | Restore the database and its sessions as-is. | Older snapshots can carry revoked sessions and deleted accounts, journals and archives. Recovery validates the ledger and requires fresh authentication. |
| Keep live AI outside the scoring and plan path. | Use a model for scoring, advice or plan decisions. | Deterministic keys and rules keep the PoC traceable. A live-model evaluation needs separate reliability, consent and cost evidence. |

### Change log since Part II

| Version | Verified change | Evidence |
| --- | --- | --- |
| `7adeccd` | Part II used one local profile, fixed forms and daily last-batch mastery. | [Archived baseline replayer](../validation/phase3/legacy_replay.py) |
| `80255ee` | Froze K10 then K09, the research sheet, and three comparison views. | [Replay cases](../validation/phase3/replay.json) |
| `2e3bd8b` | Connected formal issue, scoring, evidence, reporting and practice to the normal UI and API. | [PoC tests](../validation/check_phase3_poc.py) |
| `be0e0ca` | Added invited local profiles, scoped session and archive handling, load tuning and recovery. | [Pilot runbook](../validation/phase3/README.md#第-3-期本地多账户技术候选) |
| Assignment 3 packaging | Assembled the technical report and classroom materials. | [Presentation and feedback](#presentation-and-feedback) |
| `ef2643b` after `8c55fef` | Separated access from grades, paired the study and quiz, protected live attempts during rescheduling, and separated practice totals from formal trends. The original page structure and styles are unchanged. | [Acceptance record](../validation/phase3/learning-flow.md) |

| Refinement during Part III | Resulting scope and evidence |
| --- | --- |
| Narrowed the offline original-item comparison. | Use one new original-item sitting after formal follow-up and the application item. Preserve an existing comparable original answer only when its exposure, version and time are known. [Study procedure](../validation/phase3/research-sheet.md) |
| Made the immediate-only baseline independent of the proposed report. | Derive the first immediate submission directly from frozen events. Compare its output with the archived model and the proposed projection. [Replay implementation](../validation/phase3/replay.py) |
| Reserved one delayed v1 set per pilot topic. | Issue consumes the set's unseen status. The app uses the 24-hour on-site clock, while the study still requires individual 48–72 hour appointments and verified contact records. [Forms and review](../validation/phase3/questions.md) |
| Revised restoration after two failed cases. | Explicit restore clears old sessions and advances the account ID allocation high-water mark beyond ledger IDs. Fresh login and a new account surviving restart were checked. [Recovery exercise](../validation/check_pilot_recovery.py) |
| Retained the two-second gate and SQLite after tuning. | Failed initial and response-only runs led to a writer gate, indexed maintenance, and less repeated projection. The retained full and load-only runs passed with zero unexpected errors. [PoC Evaluation](#4-poc-evaluation) |


## 3. Prototype and PoC

The configured origin is [SkillPath SRS on GitHub](https://github.com/gjdhsvsv/skillpath-srs). Run Part III from the included checkout containing `be0e0ca` or a later Assignment 3 commit. Publication of this revision and instructor access remain to be confirmed. The application needs Python 3.10+ and its standard library. Use `python3` in place of `py -3` on macOS or Linux. [Implementation runbook](../validation/phase3/README.md)

### Start the single-learner prototype

On Windows, double-click [start-skillpath.cmd](../start-skillpath.cmd) to resume a persistent demonstration. In CMD or PowerShell run `.\start-skillpath.cmd fresh` for a separate demonstration. The following alternative is specific to PowerShell. Run each line separately and open [local SkillPath](http://127.0.0.1:8765/).

```powershell
$pocDb = Join-Path $env:TEMP ("skillpath-poc-" + [guid]::NewGuid() + ".sqlite3")
py -3 -B design/demo_server.py --phase3-poc --db $pocDb
```

In **今日任务**, complete the K10 study task and open the planned formal quiz. Open **待复习与复测** for the delayed set when eligible, then **月度报告 → 正式测验与下一步** to inspect the first responses and launch **练习停止边界**. A regular browser uses the real clock. The test-clock HTTP suite can reproduce across-day and across-month behaviour in seconds. K09 uses the same workflow with given-sequence questions. [K10 and K09 answer keys](../validation/phase3/questions.md)

### Start the invited local pilot

Create a second database for the multi-account mode. The invite command prompts for the password and confirmation. Repeat it with another synthetic username to check isolation. A hosted address and trial account are pending deployment. [Pilot and recovery runbook](../validation/phase3/README.md#备份恢复和复跑)

```powershell
$pilotDir = Join-Path $env:TEMP ("skillpath-pilot-" + [guid]::NewGuid())
$pilotDb = Join-Path $pilotDir "pilot.sqlite3"
$ledger = Join-Path $pilotDir "independent/deletions.jsonl"
py -3 -B design/demo_server.py --multi-pilot --phase3-poc --db $pilotDb --deletion-log $ledger --invite pilot-a
py -3 -B design/demo_server.py --multi-pilot --db $pilotDb --deletion-log $ledger
```

The example explicitly creates a synthetic account. Omit `--phase3-poc` on invitations for a clean learner starting at K01. An operator who has checked prerequisites may add `--admit-pilot` to a clean invitation. The permission expires in 21 days and grants no marks. For single-profile use, choose `--learner` and a new database. Each pilot topic has one formal delayed set. Human learning and usability results, hosted access, production operations, and live model behaviour remain open. [Production gates](#5-progress-toward-the-production-system)

### Re-run the evidence

```powershell
py -3 -B validation/phase3/replay.py
py -3 -B validation/check_learning_flow.py
py -3 -B validation/check_reference_rules.py
node validation/check_prototype_script.cjs
py -3 -B validation/check_phase3_multi.py
py -3 -B validation/check_pilot_recovery.py
py -3 -B validation/check_mixed_workload.py
```

The archive replay needs the Git object for `7adeccd`. The HTTP suites use synthetic profiles, temporary databases, and local loopback, with no requirement for classroom credentials or a paid model API. [Recorded checks](../validation/phase3/README.md)

The 45.56-second, 1600 × 900 fallback MP4 is captioned and silent. It shows a local Chrome run with a temporary synthetic profile and a test clock advancing two days. Follow the recording script's Chrome, Playwright and FFmpeg prerequisites, then run `py -3 -B assignment3/record_demo.py --output review-copy.mp4` with a new output path. [Recording procedure and source](record_demo.py) · [Playback](SkillPath_Assignment3_Demo.mp4)

## 4. PoC Evaluation

### Assessment evidence and the retake

Synthetic K10 P0 uses an immediate `3/3`, an unseen delayed `1/3` two days later, and an offline original-item comparison of `3/3` that day. The legacy replay models the comparison as an on-site retake. Mastery moves `66.7 → 100`, and the legacy seal includes three batches and nine questions. The proposed reference and local implementation keep `66.7`, formal evidence `4/6`, and a two-batch, six-question seal. The recommendation cites both boundary errors on the delayed batch. Changing the offline comparison in replay leaves formal outputs identical. The prototype also verified that on-site practice stays outside the formal denominator while adding a real exposure. [P0 and policy comparison](../validation/phase3/README.md) · [HTTP evidence check](../validation/check_phase3_poc.py)

| Question | Method and actual outcome | Implication |
| --- | --- | --- |
| Does immediate accuracy distinguish later performance? | Two K10 cases with immediate `3/3` had synthetic delayed `3/3` and `1/3`. The stronger result follows the plan and the weaker result opens boundary practice. K09 exercised the same rules with a given sequence. | Display delayed evidence separately. Evaluate difficulty and transfer with learners. |
| Which events qualify? | Frozen forks verify 23h59 versus 24h, intervention before issue or submission, missing review, issue without submission, and Beijing month boundaries. Demo sample data yield zero observed formal questions. | Keep issue history and explicit missingness. Log offline exposure and reschedule or exclude per the study protocol. |
| Can a snapshot be retried safely? | Local HTTP verified five concurrent matching retries, a stored result, altered-answer conflicts, and persisted evidence and seal checks. | Keep grade, evidence and task state transactional and scoped. |
| Are accounts isolated? | Two synthetic accounts used the same item IDs with separate histories. The suite checked sessions, submissions, journals, plans, reports, seals and downloads. A five-session mixed run completed five submissions, five report reads, and five plan publications in 298.1 ms. | Invite-only isolation works on loopback. Verify network and hosted operations before shared use. |
| Can an old backup resurrect deleted data? | Independent review flagged cookie resurrection and account ID reuse. The recovery implementer reproduced both using HTTP and an older backup. The retained post-fix checks reject the old cookie, permit a fresh login for the retained user, keep deleted data absent, and preserve a new account and its journal across restart. | Use the latest independent ledger and restore to a new path before starting the service. |

The implementation evidence includes 17 frozen scenarios at 21 checkpoints and 72 local regression tests covering quiz issuance (17), planning and admission (12), reporting (12), profile boundaries (6) and compatibility (25). The 13 legacy script checks target phase1.html. The [Chrome regression](../validation/check_learning_ui.py) exercises the served index.html, including K10, K09, draft recovery, keyboard controls, the 24-hour boundary, practice and account switching. Period seals are tested through HTTP. Report comprehension and independent learning outcomes await human trials.

The recovery implementer reported the original HTTP observations in the work chat. The revoked cookie returned 200, and a fresh account reusing an erased ID returned 401 after restart. The repository retains the passing post-fix exercise. [Recovery checker](../validation/check_pilot_recovery.py)

### Local concurrency and recovery

The table below is the **9 December baseline** used by the slides. See [14 December results](../validation/phase3/learning-flow.md) for repeated tests of the revised service. They include separate profile admission waits, writer waits, errors and a mixed workload containing formal assessments, report reads and archive creation.

For implementation `ef2643b`, the same-operation test measured 1,220.97 ms for reads and 1,520.24 ms for writes at P95. Three mixed rounds each ran 100 reads and 100 writes with no errors or conflicts. The highest mixed write P95 was 1,995.49 ms, just 4.51 ms below the limit. Hosted trials require a fresh capacity check. [Latest raw results](../validation/phase3/learning-flow-results.json)

The 9 December 20-session test used a barrier each round and profiles with 24 topics, 31 planned days and 500 quiz records. The retained full-suite run used Windows 11, Intel Core i7-14700HX, about 15.8 GiB of memory, CPython 3.14.3 and SQLite 3.50.4. P95 uses nearest rank and includes decoding the complete HTTP response on loopback.

| Full-suite workload | Operations | P95 | Unexpected errors and business conflicts |
| --- | --- | ---: | --- |
| Read profile and monthly report | 100 HTTP 200 | 924.34 ms | 0 and 0 |
| Journal, quiz issue and submit, plan preview and publish | 60 HTTP 200, 40 HTTP 201 | 1490.18 ms | 0 and 0 |

Initial write P95 was 2796.99 ms. After response calculation moved outside the transaction, a rerun still exceeded the limit and returned one `storage_busy` response. A writer gate, indexed maintenance and less repeated projection met the two-second gate on the retained run. Write `BEGIN IMMEDIATE` P95 was 15.59 ms and in-process write queue P95 was 1357.24 ms. The 0.82 ms read metric is elapsed deferred `BEGIN`. A separate retained load-only run measured 837.66 ms read P95 and 1621.95 ms write P95, with zero errors. The queue was the largest measured component of write delay. [Raw load data and settings](../validation/phase3/multi-performance.json)

A retained Python 3.10.11 Windows run took 18.22 ms to restore, replay and publish the database and 704.60 ms through HTTP checks. Two ledger records removed one account, one journal and one related archive. A repeated replay removed nothing further. A surviving user retained unaffected reports and exports. The existing seal preserved its counts with a deletion marker. Invalid, wrong or missing ledgers left no restored database. These timings are from one local exercise. [Recovery results](../validation/phase3/README.md#第-3-期实测结果) · [Recovery checks](../validation/check_pilot_recovery.py)

## 5. Progress toward the Production System

| Gate | Current state | Evidence still needed |
| --- | --- | --- |
| Formal assessment prototype | Complete for local synthetic K10 and K09. | Repeat the HTTP checks and browser walkthrough against the submitted checkout. |
| Question preparation | Versioned items and a blank protocol exist. | Two members independently confirm difficulty, comparability, exposure leakage and scoring. Prepare additional unseen forms before repeated independent measures. |
| Paired learner checks | Real recruitment and follow-up booking are pending. | Run 3–5 independent profiles, book 48–72 hour follow-ups, and track intervention and missingness. Check whether at least 80% of completers can explain one report basis and next action within two minutes. |
| Shared five-person pilot | Synthetic local isolation, recovery and workload checks passed. | Verify a single same-origin HTTPS instance, cookie security, persistent storage, a current separate ledger and operator recovery. Confirm actual learner access and re-run the networked isolation and load cases. |
| Expansion to up to 20 learners | Local load evidence supports a further check. | At least four of the initial five learners should set goals and availability and find today's task within ten minutes. Re-check isolation, recovery and workload performance before expansion. |

Repeat the representative workload after storage and deployment changes. Reconsider SQLite if hosted writes routinely breach the goal after query and queue tuning. Ordinary changes made after the backup lie outside the recovered snapshot. Hosted recovery-point and service-level commitments still need design and observation. [Local pilot boundaries](../validation/phase3/README.md) · [Blank learner study records](../validation/phase3/research-sheet.md)


## 6. Agentic Development Reflection

A coordinating chat set the design question and acceptance conditions for each work package. Implementation and review were delegated in bounded changes. Gate checks compared the archived baseline, a reference implementation, and the actual local server. The human team still needs to sign off on question comparability, learner study execution, and member contributions.

| Iteration | What worked | Failure or correction and verification |
| --- | --- | --- |
| Formal task and replay design | Agents built versioned fixtures and a fixed-clock comparator for P0 and its contrast cases. The actual archived business functions supplied the Part II comparison. | Review found an overly coupled immediate-only comparison. The baseline was derived independently from frozen entry and first submission, and the checkpoints were rerun. |
| Workflow and export | Agentic coding connected frozen grading, focused practice advice and endpoint-based retry checks. | An early generated export change failed to cover the added `mistakes` field after a line-ending-sensitive edit. A public-field allowlist and a real export regression replaced the field-by-field exclusions. |
| Local performance | The harness separated HTTP latency, SQLite write acquisition and the application queue. | Moving response projection outside the transaction alone failed the write target, and a rerun exposed `storage_busy`. The final fixes were measured with the same workload. The read `BEGIN` metric was corrected from purported lock wait to elapsed deferred setup. |
| Recovery | A separate test used a pre-delete backup and actual authenticated HTTP calls. | A live-revoked copied cookie initially worked after restore. ID reuse initially deleted a new user on restart. The final harness shows old-cookie rejection and survival of a newly invited account after both fixes. |
| Original UI and formal evidence | A second implementation chat owned the eligibility and quiz endpoints. Parallel reviews exercised the actual home shortcut, plan changes and first answers. | The original tests missed practice completing a planned assessment and retries consuming new evidence. Chrome and HTTP now reproduce the same cases. We kept the existing page structure and changed the decisions behind its controls. |
| Mixed local workload | We measured a profile admission wait in addition to the transaction queue and repeated the test with exports. | A passing run did not reproduce consistently. After timeout-free requests still exceeded two seconds, we moved groups of completed papers out of the mutable profile and checked restart, retry, export and deletion against two accounts with identical quiz IDs. |

The harness combines test clocks, independent histories, actual HTTP, temporary SQLite files, and retained measurements. It accelerated technical feedback on timing, boundaries, and persistence. Human report use and learning transfer require a separate protocol. [Archived replay](../validation/phase3/legacy_replay.py) · [HTTP PoC checks](../validation/check_phase3_poc.py) · [Recovery exercise](../validation/check_pilot_recovery.py)

## 7. Open Issues and Risks

| Risk | Consequence | Mitigation or next evidence |
| --- | --- | --- |
| One delayed form per topic and unconfirmed equivalence | Prior issue exhausts the form, and difficulty may affect paired scores. | Two independent reviews and additional validated forms with stable IDs. |
| Off-site prompts and follow-up missingness | Reported scores may reflect help or selective attendance. | Record recent contact, prompt timing, completion, rescheduling and exclusions. |
| Automated answer interpretation | Unusual but valid wording can require adjudication. | Preserve the original response and use the frozen marking key for manual review. |
| Single-instance write contention | Application queueing may increase in a hosted or larger trial. | Measure latency, application queues, write begin time, conflicts and error rates. Reconsider the database if thresholds repeatedly fail. |
| Backup and ledger operations | An old backup omits later ordinary work. An old copy of a matching ledger can omit later deletions. | Restore with writers stopped, use the latest independent ledger, then verify authentication, exports and restore times before service. |
| Hosted access and account operations | Loopback checks leave internet-facing session and operating conditions untested. | Verify TLS, cookie settings, access, protected storage, monitoring and incident handling before invitations. |
| Interpretation of synthetic results | Technical success can be mistaken for a measured learning effect or validated prediction. | Label synthetic results and collect independent study and comprehension data. |

[Formal item review record](../validation/phase3/questions.md) · [Research records](../validation/phase3/research-sheet.md) · [Pilot scope](../validation/phase3/README.md)

## 8. AI Tools Reflection

| Tool or mode | Contribution | Reliability and usefulness |
| --- | --- | --- |
| Codex implementation agents | Prototyped forms and endpoint behaviour, implemented workflow and recovery changes, and assembled focused tests. | Useful for bounded changes with explicit invariants. The export-key omission shows why generated edits need execution at the actual API boundary. |
| Codex coordination and independent review | Compared evidence views, challenged denominator and exposure choices, and replayed recovery failures. | Useful when the reviewer devises an independent failing history. A shared model or fixture can share assumptions. Group approval and learner observations remain separate evidence. |
| Part II planning adapter and offline response examples | Retained a path to validate candidate JSON and deterministic business rules. | An inspectable boundary for optional model use. The Part III result comes from rule-based code, and the project has no new live-model performance measurement. |

Git, Python test scripts, and Chromium provided verification. Actual human review time, AI tool charges for Part III, and hosted spending have not been consolidated. The Part II cost worksheet is a set of estimates. [Part II cost assumptions](../ai_artifacts/phase2_costs.py) · [Offline adapter and dependencies](../design/README_API与规则说明.md)

## 9. Team member contributions

Each member should add and confirm a row before Canvas submission. Attach the design change, commit, rerun record, study record, or demonstration that supports the contribution. Record AI assistance separately from member ownership and approval. Names and attributions await team confirmation.

| Member name or agreed identifier | Design contribution and evidence | Implementation and evidence | Evaluation and verification | Demonstration or other contribution | Confirmed on |
| --- | --- | --- | --- | --- | --- |
| Awaiting member entry |  |  |  |  |  |

### Presentation and feedback

The Assignment 3 brief allocates 12 minutes in Week 15 or 16, including Q&A, with every member present. Plan roughly ten minutes for the design, two cases with equal immediate scores, the K10 error-to-practice demo, recovery and load findings, AI-assisted development, and open issues. Confirm the slot on Canvas. Slides and the fallback demo recording are due before that session. Final materials are due on Canvas on **1 January 2027 at 19:00**.

Record actual feedback here and link revised artifacts and verification. Class feedback and Canvas upload are pending.

| Feedback or question | Decision and reason | Owner | Changed artifact or commit | Verification and status |
| --- | --- | --- | --- | --- |
| Awaiting classroom feedback |  |  |  |  |
