# Independent review of stages S0–S7

The team started from the working prototype at revision `b2690d6`. One agent implemented each change. A separately instructed reviewer tried the learner actions, checked the stored state and returned failures for correction. These records cover the reviews of 31 December 2026 and 1 January 2027. Later R5 measurements appear in the [evaluation evidence](../../evidence/README.md).

The original checklist contained 48 items. S0 covered four baseline decisions and checks, S1–S6 covered 39 functional items, and S7 covered five release questions. The 39 functional items passed local review. The team deferred participant observation. A local pass could establish that an action worked with synthetic data. It could not establish whether a learner understood it.

## S0. Agree on the rules before changing the prototype

**S0-01 to S0-04.** The first review returned the proposal for revision. The team traced 53 mandatory requirements, retaining 26, revising 26 and retiring one. The reviewer compared a fresh profile with a synthetic history of 103 activities, reconstructed seven workbooks and repeated the walkthrough. The same 21 scenarios improved from 12 passes to 21 after the first revision. The second revision passed two separate sets of 20 checks for the original flow and browsing history.

Four decisions governed the implementation.

- Browsing history starts enabled with 14 days of retention. Learners can choose 30 days, pause recording or clear it.
- A shared activity contributes its duration once. Each goal has its own completion mark.
- A timer uses the local date on which the learner settles it. A backdated entry uses the selected date.
- A learner may mark an unscheduled goal achieved or archive it without first creating a route.

The second revision allowed isolated development to begin. At this stage, 15 content tasks still needed named owners. The planned three-person walkthrough had not taken place.

## S1. Preserve records without requiring a rating

**S1-01 to S1-07.** The reviewer upgraded both an empty database and a copy containing earlier records twice. Existing outcomes, durations, ownership and running timers survived. Manual entries, timers and journal extraction preserved the distinction between an unknown duration, zero seconds and no declared result. Repeating a request created no duplicate. An older form supplied a default completion value, so the reviewer added the original request shape to the [regression checks](../../evidence/iterations.md).

A shared 15-minute activity counted once. A temporary dictionary lookup kept the learner’s selected step. Separate checks covered access restrictions, export and deletion. These checks used isolated copies. Recovery on a different host remained open.

## S2. Leave a task and return to the same work

**S2-01 to S2-06.** The monthly sales exercise exposed a missing CNY 50. Aligning equivalent column headings changed CNY 200 to CNY 250. Six entry paths reopened the same step and note after a lookup. The reviewer simulated lost responses, offline retries and a stale second window. An old edit could not silently overwrite a newer one.

With a controlled clock, 300 recorded seconds plus 600 confirmed seconds produced one 900-second activity. Nine hours away contributed nothing. Learners could finish a goal without a score or submission. Signing in again tested persistence. Independent recall the next day remains unmeasured.

## S3. Support different starting points

**S3-01 to S3-07.** The reviewer tried an uncertain interest, a broad topic and a specific task. A bookmark survived sign-in while goals, tasks and calendar entries stayed at zero. An ambiguous spreadsheet request prompted clarification. A saved goal could wait for a route. Selecting familiar topics reduced eight steps to five, and reversing the choice restored all eight.

The reviewer checked seven Home states, from a blank workspace to an achieved goal. The first functional sample missed a starting-position error on four other routes. The team paused before expanding the content.

## Before S4. Test five changes together

| Concern | What the independent replay showed |
| --- | --- |
| Content visibility | Across 70 step positions, 16 had matching chapters, 23 had examples alone and 31 had neither at this point. The preview distinguished all three. |
| Starting position | Four routes had reopened at steps 6, 4, 7 and 4 despite previewing step 1. All four reopened at step 1 after correction. The four manual-selection cases also passed. |
| Material choices | Changing the session length preserved two manual selections. Confirming a different starting point removed only the choice for the skipped stage. |
| Purpose | Matching IDs, appending rows and producing store totals led to different examples. A header-only query showed one step. |
| Interrupted work | Retrying an interrupted route confirmation reused the goal. Desktop and narrow-screen views indicated a saved note without revealing its text on Home. |

These checks covered 56 browser observations in six groups. The material counts refer to a separate review of route records. [E1](../../evidence/README.md#E1) explains the later coverage measurements.

## S4. Test the actual teaching materials

**S4-01 to S4-07.** The reviewer downloaded four exercise packs, read seven workbooks and compared dates, stores, amounts and row counts. Independent calculations and the supplied solutions agreed on CNY 250, 200, 200 and 235. Cancelling a material change preserved the route. Confirming it retained the note and position. Saving a correction created no activity or grade.

At this stage, 54 of 70 positions lacked a matching chapter. Worked examples could support practice, but teaching quality still needed review.

## S5. Retrieve and reuse earlier work

**S5-01 to S5-07.** Searching across six pages returned all 109 notes and corrections for one goal with no duplicates. A five-day period crossing New Year contained four activities on three days and 30 known minutes. The lifetime total was five activities and 40 minutes. A missing duration stayed distinct from zero.

Clearing browsing history left the bookmark, note and saved position intact. A historical record without a chapter snapshot retained its chapter identifier. The reviewer corrected a test that had assumed the current chapter described that earlier session.

## S6. Share time across goals and preserve commitments

**S6-01 to S6-05.** Four of five additional cross-goal checks initially failed. The corrected implementation respected each goal’s prerequisites, preserved a lock in a different week, recognised weekly tasks without invented dates and avoided duplicate prerequisites during a course change. All five passed on replay.

Changing or undoing a goal mark left one 900-second activity. A third goal added later inherited no earlier time. Removing an evening reduced the weekly scheduling limit from 240 to 192 minutes. Rejecting a proposed revision kept the existing plan. The reviewer also compared chart values against workbook totals and tested the local path with AI unavailable.

## S7. Decide whether to expand access

| Item | Decision at candidate RC3 | Evidence or outstanding condition |
| --- | --- | --- |
| S7-01 Regression | Local pass | The backend suite passed 1,474 cases and skipped 11. A separate 130-case run covered nine skips. Two Linux permission checks remained. The frontend passed 194 tests. |
| S7-02 First use | Deferred | No participants completed the six planned observations. |
| S7-03 Return after 24–72 hours | Deferred | No participants completed the six planned follow-ups. |
| S7-04 Upgrade and recovery | Local pass | Two drills recovered three writes inside the snapshot. A fourth write acknowledged after the snapshot was absent. Both drills used one host. |
| S7-05 Release | Expansion withheld | A second host, deployment checks, operating evidence and learner observations were still needed. |

The RC3 runs overlap and cannot be added to later R5 totals. Recovering a snapshot demonstrated a remaining loss window. It did not establish that reopening was safe.

## Why the work continued

The cross-stage review followed one learner through changing exercises, closing a page, exporting a deleted journal and crossing a month boundary. It exposed four risks that individual tests had missed. A draft could disappear on a group change. Export guidance could imply that deleted writing was included. A failed draft request could block resumption. A page left open overnight could use the previous month for a new entry.

The team prioritised preserving work and recording time correctly, then revisited continuity, material coverage and recovery. The [five follow-up rounds](rounds.md) describe the decisions and the remaining limits.
