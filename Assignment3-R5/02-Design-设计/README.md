# A choice at the point of need

The learner has two shops’ files. Before committing to a course, she needs to see whether the proposed operation keeps the rows she cares about. The logical architecture gives each decision a distinct, reversible effect.

![Logical view of discovery, commitment, practice and independent records](logical.svg)

## Why split the actions?

**Discovery.** V1.0 could preview a route. R5 adds a smaller experiment before that preview. Two rows plus one should yield three for an append. Matching an address by ID should leave the original two rows intact. Five sales across three shops should yield three subtotals. An uncertain request can stay open or be edited. A single “merge” preset would be simpler, but a wrong default changes the data.

**Continuity.** “Open” and “continue” have different costs. A last-opened-page rule is cheap to implement and wrong after a dictionary lookup. Saving an answer, keeping a draft or explicitly choosing to continue establishes the exercise group. A temporary view cannot take over that position. A separate browsing history defaults to 14 days and supports 30 days, stopping and clearing.

**Independence.** A learner can finish a goal with steps untouched. An unplanned goal can be archived or marked achieved directly. Recording effort never requires an assessment.

**Time.** A timer belongs to the local day it is settled. A backdated entry uses the chosen day. A quick untimed entry retains its first accepted local date, even when its receipt is retried after midnight.

[Figure 1 · editable SVG](logical.svg) · [Observed return and time behaviour](../evidence/README.md#E4) · [Part II comparison](../evidence/part-ii.md)

---

# Where the system runs

Part II already used a browser, a Python service and PostgreSQL. The local R5 demo retains this shape. The two views below distinguish the environment used for evaluation from the topology described by the deployment files.

![Local loopback evaluation and separate Compose design](deployment.svg)

## Why retain a small deployment?

**One application, separate processes.** A single database transaction can protect a goal, a saved position and its retry receipt. Splitting learning and planning into network services would add coordination work to that transaction. The cost of keeping one application is shared capacity. The workload experiment gives us a reason to measure contention before partitioning the system.

**One gateway.** Nginx serves the compiled interface and exercises and proxies API requests. The configured host port binds to loopback. Only the web application joins both proxy and data networks. The worker uses the data network for scheduled maintenance. Setup runs separately from request handling.

**Operational consequence.** A database copy is only one part of recovery. Rollout changes and erasure decisions made after the snapshot must also survive. We tested this on two local clusters. A second machine remains a separate experiment.

[Figure 2 · editable SVG](deployment.svg) · [Run environments](../03-Prototype-原型/README.md) · [Recovery evidence](../evidence/README.md#E6) · Source file `compose.prod.yaml`

---

# How a save becomes a return point

The V1.0 stack remains in place. R5 changes the contracts behind it. A learner can write “I checked the currency” in group 04, retry after a lost response and come back to the same work.

![Technology view from Vue through a guarded API to separate PostgreSQL records](technology.svg)

## Three decisions on the write path

**Compatibility.** Keep existing v1 account and goal operations alongside v2 learning operations. The client advertises its contract version. The server looks up membership, feature permissions and write mode. Enabling a button in the browser cannot grant those permissions. Keeping both contracts costs extra tests, particularly for an older form that sends a default result.

**Concurrency.** A retry key identifies one operation for one account. The stored input fingerprint distinguishes a replay from a changed request. A version check addresses a different problem, a stale edit in another tab. Last-write-wins would hide lost answers. Rejecting the stale edit asks the learner to reconcile it.

**Data lifetime.** A private draft belongs to an account, goal, step and group. A position can refer to that draft or a saved solution. An activity and a task mark have different identities. This costs more joins but preserves both the learner’s intent and the integrity of totals.

[Figure 3 · editable SVG](technology.svg) · Source under `backend/app/` in [the snapshot](../03-Prototype-原型/README.md) · `s1.py`, `writes.py`, `practice_drafts.py`, `practice_position.py`

---

# What changed since the handover

The comparison starts at the supplied V1.0 application on `dev-v2`, commit `b2690d6`, schema `0020_retry_receipts`. S0 recorded behaviour before development. The R5 candidate retains the R4 application inputs and reaches `0031_practice_resume`. R5 concentrated on measuring and packaging the resulting system.

| Learner decision | V1.0 behaviour | Refinement and evidence |
|---|---|---|
| What can I do with Python? | Presets, manual goals and free text existed. Three broad probes produced no concrete use case. | S3 added tryable examples and editable intent. R4 brings exploration, bookmarks and pending plans to the home page. See UX-04/05 and `discovery_intent.py`. |
| Where do I start? | Preview and skipping were available. Missing approved chapters could prevent confirmation. | S1–S4 separated a route step from its assigned material. A learner can inspect a change, cancel it or apply it. R3 explains example-only coverage before selection. See E1–E3. |
| Can I leave now? | A position and a deliberately saved draft could survive. Timed saving required an outcome. | S1–S2 separate recording, task marking and a personal memo. R1 protects unsaved work. R2 restores a chosen practice group. See UX-20 and E4. |
| What counts twice? | Goals could share tasks and a calendar. A shared row alone cannot express two independent intentions. | S6 associates one activity with several goals and keeps marks separate. R2 filters by stable goal ID. R4 distinguishes the last position from today’s plan. See E4. |
| Can I find my reasoning? | In 103 activities the initial list exposed 100. Keyword search missed a visible note too. | S5 searches history beyond the visible list. R2 resets paging when filters change. R1 explains export dates and exclusions. See S0-E and `history_search.py`. |
| Can we trust the result? | The desktop build already held personal data and retry receipts. | S7 rehearsed restoration. R1–R4 added and tested private state. R5 measured full recovery windows and request latency. See E5–E8. |

## A practical rule for recommendations

First remove materials that violate the learner’s language, cost or other hard constraints and those without the required approval. Then compare the remaining choices for this task. A tutorial that demonstrates reading a workbook is more useful at this step than a reference page for unrelated calls. If nothing qualifies, label the local example honestly. An impressive catalogue count would tell the learner very little about what she can do today.

[Starting build and recorded probes](../evidence/part-ii.md) · [R5 findings E1–E8](../evidence/README.md) · [Code and reproduction](../03-Prototype-原型/README.md)
