# Why is the report ¥50 short?

A learner wants to try Python. She has two monthly spreadsheets and a familiar annoyance. Adding up sales gives ¥200, but the shops report ¥250. She wants to understand the discrepancy before deciding whether a Python course is worth her time. We used this fictional learner to test a design question. How much can SkillPath let someone try before asking them to make a commitment?

## What changed after Part II

The Part II handover was a working local application, SkillPath V1.0 at `b2690d6`. It already supported several goals, route previews, shared tasks, optional scheduling, timers and saved positions. Our first scripted walkthrough exposed a gap between those capabilities and a beginner’s starting point. Three broad requests produced no concrete use case. Once a timer was running, none of three attempts could save an activity without choosing an outcome.

Feedback about discovering a purpose and avoiding compulsory proof of learning shaped our redesign. In the R5 pilot the learner can explore uses for Python, compare possible outputs and try an example. Appending shop transactions, adding an address by customer ID and grouping sales by shop all sound like “merging Excel files”. Showing what happens to the rows makes the choice tangible. She can bookmark an example, keep a draft, save a goal for later or confirm a route.

## One decision at a time

Our learner can already read spreadsheets. Skipping three familiar steps takes her to the fourth, where she discovers that the shops used different headings. After checking that both fields mean sales in the same currency and unit, she standardises the headings and recovers the missing ¥50. With Chinese materials selected, the five remaining steps have no matching catalogue chapters. Worked examples keep all five usable without quietly changing her preference.

Later she saves a solution in exercise group 04. Looking up a dictionary or revisiting group 02 leaves her return point intact. The home page takes her back without displaying her answer. She can record fifteen minutes once for two goals, tick just one task and find her reasoning again in review. She decides when the goal has served its purpose.

We took the same approach to extracting tables from a web page and processing API responses. Both routes include offline examples that distinguish missing data from a genuine zero.

## What the implementation taught us

The most consequential changes concerned what a click means. Previewing a route, saving work and reporting progress need separate effects. We learned this through failures. A default value in an older form could declare completion. A seemingly harmless database constraint could prevent a backup from being verified after restoration. Independent replay exposed both.

R5 runs locally with synthetic accounts. Across eight presets we verified 16 step positions with a matching chapter and 54 with examples alone. Six workload trials helped us prioritise faster workspace loading and saving. A recovery drill showed why a learner’s deletion decision must survive an older backup. These experiments establish what the software does. Whether the choices help real learners find a purpose remains an open research question.

[Part II observations](evidence/part-ii.md) · [Reproducible findings](evidence/README.md) · [Run the prototype](03-Prototype-原型/README.md)
