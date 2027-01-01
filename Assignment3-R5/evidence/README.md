# SkillPath R5 · Reproducible findings

[Report, Chapter 4](../SkillPath-R5.pdf#page=10) · [Design changes](part-ii.md) · [Development reviews](iterations.md) · [Targeted replay](targeted-replay.md) · [Offline exercises](SkillPath-R5-samples.zip)

The practice archive contains an English guide and an updated manifest for that guide. All exercise programs, input data and expected results match the original practice archive. The original Chinese labels are part of the test data.

**How far can one learner get with the material on hand?** Start with a monthly sales report, keep an unfinished solution, then return from a second goal. E1–E4 trace that example through synthetic data. E5–E8 measure what the local system did under repeatable conditions. No participant observations were collected.

Run `python -B evidence/recheck.py` from the submission root with Python 3.10 or later. The [script](recheck.py) reads [findings.json](findings.json) offline using only the standard library. It recomputes counts, row matches, percentiles and time differences from retained observations. Repeating the original application experiments requires the original environment.

<a id="E1"></a>
## E1 · Choosing a route

Each character in a route string such as `E1.default.by_route.excel-monthly` represents one step in order. **C** means a matched chapter, even if an example is also present. **E** means an example alone. **`-`** means neither. A chapter can recur on several routes.

| Preview condition | Routes | Chapter | Example only | Neither |
|---|---:|---:|---:|---:|
| Default | 8 | 16 | 54 | 0 |
| Chinese and free | 8 | 8 | 62 | 0 |
| Tutorials excluded | 8 | 14 | 56 | 0 |
| References excluded | 8 | 6 | 64 | 0 |
| Chinese monthly route, first three steps known | 1 | 0 | 5 | 0 |
| S4 content disabled | 8 | 16 | 23 | 31 |
| S4 disabled and writes paused | 8 | 16 | 23 | 31 |

The default monthly route has eight chapter matches. Chinese and free leaves two. Skipping file discovery, reading and dictionaries under the Chinese filter starts the learner at header normalization. All five remaining steps have examples. The 49 previews contain 425 step observations across repeated conditions. Coverage describes availability, without judging teaching quality.

### How the earlier release compares with Section 4.2

The [70-step comparison](route-coverage.csv) records the historical R3 change. The HTML table route gained seven examples and the API route gained eleven. Six other routes stayed unchanged. The count of steps without either a chapter or an example fell from 18 to zero. The 16 chapter matches stayed the same. Example-only coverage rose from 36 to 54.

Section 4.2 of the report also examines a different condition. Disabling the broader set of S4 additions in the final prototype leaves 31 gaps across the eight routes. That experiment and the historical change use different baselines.

<a id="E2"></a>
## E2 · Following every yuan

Group 01 contains 120 and 80 under `金额`, and another 50 under `金额（元）`. Adding only values under the exact heading `金额` gives **CNY 200**. The exercise establishes the same unit and meaning, so the reconciled amount is **CNY 250**. The recheck compares each dated store and amount, preserving duplicate counts, against two recorded outputs per group.

| Group | Change | Rows | Total CNY |
|---|---|---:|---:|
| 01 | Unit in one heading | 3 | 250 |
| 02 | New data with reordered columns | 4 | 200 |
| 03 | A matching field called `销售额` | 4 | 200 |
| 04 | Group 03 plus one store | 5 | 235 |

Group 04 has three store subtotals of 100, 100 and 35. Its extra workbook depends on group 03. The original runs also stopped on an unknown unit, wrong sheet, missing amount or duplicate normalized heading. The recheck retains these four outcomes as labels only.

<a id="E3"></a>
## E3 · Trying two other tasks

The HTML table and API routes supplied 10 and 14 code snippets respectively. Ten **separate input cases** tested CSV behavior. Both table variants kept `上海,浦东` in one field. The API kept the zero for ID 7, omitted ID 8 with missing data, and retained 12 for ID 9. A valid empty list wrote a header alone. A merged table and five API faults produced no CSV. The recheck compares the original and independent exit codes for every case.

<a id="E4"></a>
## E4 · Coming back without losing work

Chrome and Edge recorded the same ten states. Saving solutions 02 and 04 set the return point to 04. Sign-in, a dictionary visit, previewing 01 and reading 02 through search kept it there. Choosing 03 moved it. Selecting 04 before withdrawing that exercise preserved its position and earlier work. Keeping two drafts after editing 03 then 02 restored 02 at the next sign-in. Study records, timer sessions and completion checks stayed at zero.

In a separate calendar case, two goals shared a title and a reading task. A **12-minute plan** accompanied **900 seconds of actual activity** with one goal checked and one unchecked. A second run checked the personal total independently and found one 900-second record.

<a id="E5"></a>
## E5 · Measuring response time

The R5 D07 test used one Windows host, PostgreSQL 17.12 and local simulated jobs. Each measured round ran 50 batches of 20 requests over ten minutes. Simulated response times were 100 ms in the first three rounds and 500 ms in the next three. The extract excludes warm-up and an earlier interrupted window. For each operation in each round, the script sorts the individual milliseconds and takes rank `ceil(0.95 × n)`.

| P95 in milliseconds | Base 1 | Base 2 | Base 3 | Slow 1 | Slow 2 | Slow 3 |
|---|---:|---:|---:|---:|---:|---:|
| Workspace, 350 per round | 716.5 | 772.2 | 720.5 | 713.1 | 750.2 | 697.4 |
| Save, 200 per round | 725.5 | 719.7 | 703.6 | 663.7 | 703.8 | 740.1 |

All 6,000 requests succeeded across six operations. The workspace and save paths share a 500 ms P95 design target. Trace their database and application time separately in the next run. A separate lookup run measured 3,081.923 ms for search and 505.710 ms for review totals, 150 calls each.

Chrome 159 measured navigation to an actionable control at 1440 × 900, alongside 19 HTTP calls per navigation. Each page had 30 fresh-context and 30 cache-reuse samples. Workspace P95 was 1,626.2 and 1,282.4 ms respectively. The knowledge graph measured 1,856.7 and 1,605.7 ms. These 120 navigations have a separate denominator. The timing extract omits their background calls. The shared host limits inference about production capacity.

<a id="E6"></a>
## E6 · Recovering acknowledged work

A fault near the end of a 30-minute backup interval left a **1,799.964534 s** gap from the last continuously recovered confirmation. Closed verification finished **211.949554 s** after the fault. Both times come from three UTC timestamps on one host.

Of six acknowledged writes, 01–03 survived intact. An independent copy supported **one new compensating entry** for 04. Entry 05 remained unresolved. Entry 06 had been erased and stayed excluded. With service access closed, the snapshot still allowed a previously suspended writer and lacked the erased request's rejection marker. Auxiliary reconciliation reduced write permissions from 50 to 49 and added one content-free marker. Repeating it added zero. This was a controlled recovery drill with extra tooling.

<a id="E7"></a>
## E7 · Counting delivered files

The routine flow received 28 files. A separate burst switched cases and triggered 16 downloads within 94 ms. After ten more seconds, 14 had arrived. Comparing counts by filename **and** SHA-256 leaves one `response.json` and one `response.py` missing. Five cases shared the same script bytes, so the missing script cannot be attributed to a single case. This observation describes an automated stress condition.

<a id="E8"></a>
## E8 · Counting independent checks

For the subsequent navigation fix, see the [browser checks and repeat frontend run](targeted-replay.md#navigation-checks).

The full backend run passed 1,559 cases and skipped 16. A 126-case specialist run covered 14 of those skips. Counting only those additions gives **1,573 distinct passes**. Two Linux permission checks remained platform-specific. The frontend suite passed 257 tests. Fourteen independent browser groups captured 141 screenshots. These counts refer to different units.

## Classroom feedback checks

[Section 2.6 of the report](../SkillPath-R5.pdf#page=6) explains three requests raised in class. The [development notes](../doc/Development-Changes.md) map each request to the final behaviour. The [15-case regression record](feedback-results.json) contains the source checksum, versions, run instructions, selectors and case results. The isolated run passed all three purpose checks, five checks on optional outcomes and seven flexibility checks. These overlap earlier test runs.

## Which results can be reproduced?

- The course archive contains the implementation and the tests selected for the classroom feedback replay. Its 12 pytest selectors expand to 15 test cases. The separate [190-case run](targeted-replay.md) documents additional environment requirements.
- The offline calculator checks the E6 timeline and ledger. The write permissions and rejection marker counts came from a controlled restoration drill with additional tools. Recalculating the timestamps does not repeat that drill.
- E8 is a historical count. The full and specialist runs overlap. Four specialist modules among the recovered skips were external to the application archive. Their names are `test_r1_restore_external`, `test_r2_restore_external`, `test_r5_loss_external` and `test_s7_restore_ext`. The supplied records allow the count to be checked. Repeating the entire historic specialist run requires those external test fixtures.
- The 257 frontend passes in E8 describe the measured build. The later navigation regression suite passed 261. Both runs included the original cases.

## Provenance and scope

The `sources` object records the relative archive names and SHA-256 digests for two R5 archives and 35 raw members. Archive 03 contains independent checks. Archive 04 contains the implementation experiments. E1–E3 use the content runs, E4 the return and calendar traces, E5 the timed requests, E6 the recovery ledger, E7 the download events and E8 the independent totals.

The extract retains synthetic worksheet rows, outputs, state transitions and timing arrays. It omits accounts, written solutions, personal identifiers and request traces. The original archives are unnecessary for the calculations. A custodian with both archives can also run `python -B evidence/recheck.py --archives R5` from the submission root, replacing `R5` with the folder that contains archives 03 and 04 in their original subfolders, to verify archive and member digests. This optional check compares file identities. It does not replay the application.
