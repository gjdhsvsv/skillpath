# Could she actually do the work?

Our proof of concept tested observable outcomes with synthetic inputs. Each experiment starts with an assumption that could be wrong. The fictional learner helps connect the questions. No participants were observed.

## 1   Would a route still work under strict preferences?

**Hypothesis.** A chapter-only preview understates what someone can do with a worked example. In Part II, one of eight presets allowed confirmation with the supplied materials. A separate fixture with simulated approvals allowed all eight. This suggested a dependency on catalogue state.

**Method.** Recalculate R5 coverage after filtering. Inspect 48 previews from six configurations of eight presets, plus a targeted monthly route. Classify each retained step by its best available support.

| R5 selection | Chapter | Example only | Neither |
|---|---:|---:|---:|
| Default, all eight presets | 16 | 54 | 0 |
| Chinese and free, all eight | 8 | 62 | 0 |
| Monthly, Chinese, already reads sheets | 0 | 5 | 0 |

**Decision.** Show the three counts before commitment and start at the first usable step, even when its only material is local. A chapter count measures coverage. It says nothing about how many learners understood the lesson. The original confirmation test and these step counts use different units.

## 2   Can an example teach a checkable operation?

**Hypothesis.** If the explanation is specific enough, the same method should survive changes in column order, labels and input size.

**Method and result.** Execute each bundled example and reopen the output. In group 01 the first shop lists 120 and 80 under one heading. The second uses a different heading for 50. Summing just the first column returns 200. Checking meaning and units before renaming gives three rows totalling 250. Groups 02 and 03 each give four rows totalling 200. Group 04 adds 35. Its five rows group into three shops with 100, 100 and 35.

**Transfer check.** We used the same principle for offline HTML tables and API responses. Four of ten cases should write CSV, including a valid empty result with headers. The other six should stop. Each behaved as expected. A missing field must stay distinguishable from zero.

**Decision.** Pair each example with expected rows and a counterexample. Preserve local access without treating an exercise as an assessment or a newly approved chapter.

[Coverage E1](evidence/README.md#E1) · [Fixtures E2–E3](evidence/README.md#E2) · [Offline samples](evidence/SkillPath-R5-samples.zip) · [Part II probes](evidence/part-ii.md)

---

# What should survive an interruption?

## 3   Does looking around move the return point?

**Hypothesis.** A saved choice is a better rule for resuming than the last page viewed. We tested the rule itself. User preference would require a different study.

**Method and result.** In Chrome and Edge, save solutions in groups 02 and 04. Sign in again, look up a dictionary, then read the earlier solution in 02. The stored group stayed at 04 throughout. Explicit continuation changed it to 03. Keeping two drafts later restored the selected draft in 02. These actions created zero activities, timers or task marks.

**Decision.** Store explicit continuation separately. This also clarifies the calendar. In a separate shared-task test, two goals with the same title had different check states. Twelve scheduled minutes coexisted with 900 actual seconds. The personal total check found one fifteen-minute activity.

## 4   Is a successful response fast enough?

**Hypothesis.** The local stack can complete a typical burst with the 95th percentile at or below 500 ms for both the workspace and saving.

**Method.** On one Windows host, use temporary PostgreSQL 17 databases, 200 accounts and a simulated worker. For each of two worker conditions, warm up for 120 seconds and run three ten-minute trials. Each trial launches 20 concurrent operations every 12 seconds for 50 batches. Rank successful durations per operation and trial.

**Result and decision.** All 6,000 requests succeeded. Workspace P95 ranged from 697 to 772 ms and saving from 664 to 740 ms. These two paths are the priority for separate measurements of query, connection and application time. A shared host cannot establish the cause.

## 5   Can a snapshot restore intent?

**Hypothesis.** Restoring the database plus replaying acknowledged requests will recover the correct state. We interrupted a synthetic run just before the next half-hourly snapshot and checked six confirmations in a second local cluster.

**Result and decision.** The snapshot restored 01–03. Independent evidence supported one compensating entry for 04. There was insufficient information for 05. Entry 06 had been erased. Blind replay would violate that decision. The snapshot also predated a write pause. A separate reconciliation tool corrected the test copy while it remained closed. This motivates durable records of pauses and erasures outside the rollback window.

[Return and calendar E4](evidence/README.md#E4) · [Latency E5](evidence/README.md#E5) · [Recovery E6](evidence/README.md#E6)
