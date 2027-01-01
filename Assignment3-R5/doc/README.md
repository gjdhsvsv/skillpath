# SkillPath design guide

Start with Sections 2 and 3 of the [R5 report](../SkillPath-R5.pdf) for the submitted design and the workflows you can try. The [editable report](SkillPath-R5.docx) and [three report figures](report-figures/) accompany it. The engineering archive preserves the original Chinese text and figure labels so that requirement IDs, terms and cross-references remain searchable.

Read the [development changes](Development-Changes.md) for the response to classroom feedback, what changed since Part II and how to repeat the checks. The [file catalogue](catalogue.csv) lists each source, its stage and SHA-256 digest. It excludes itself.

## Optimisation plan and independent acceptance

Follow the [optimisation record](optimization/README.md) from the [original plan](optimization/01-plan/plan-original.md) through [S0–S7](optimization/stages.md) and [R1–R5](optimization/rounds.md). The English guides explain how to interpret the original tracking sheets and the decisions that superseded the first draft.

## Report figures

| Report page | Editable source | What the figure explains |
| --- | --- | --- |
| 3 | [G01 Logical architecture](report-figures/G01-logical.svg) | How the learner, discovery, planning, practice and review interact |
| 4 | [G02 Deployment](report-figures/G02-deployment.svg) | Which components ran locally and what the Compose configuration defines |
| 5 | [G03 Technology architecture](report-figures/G03-technology.svg) | Which layer makes decisions and where the optional model connects |

The report uses these three English SVG designs. Its two interface screenshots show the working prototype. The diagrams below preserve the design history. Figure numbers start again at each stage. For example, Part II G03 and R5 G02 both describe deployment.

## How the design changed

| Stage | Design decision and evidence |
| --- | --- |
| Part I | The first model linked a Python goal to a path, daily practice, replanning and a monthly review. It identified the domain objects needed to preserve evidence. |
| Part II | A single-profile prototype started from a goal and a time budget. The team proposed a small invitation-only pilot. [The comparison with Part II](../evidence/part-ii.md) distinguishes the prototype from the proposal. |
| Engineering baseline · `f142ce1` | The team recorded requirements, candidate interfaces, transaction boundaries and a [prototype plan](v0.1-implementation-plan.md). The numbered design documents include later annotations. Their diagrams describe intended behaviour at that stage. |
| First working cycle · `1dbd482` | The team connected sign-in, goal interpretation, a weekly schedule, study sessions and feedback. The [coverage review](v0.1-coverage.md) and [four experiments](v0.1-experiments.md) identify what the team could verify at the time. |
| Expanded prototype · `303db98` to `b2690d6` | The team added support for multiple goals, material selection and personal data controls. See [functional checks](v1-verification.md) and [material review](v1-materials.md). These records explain earlier choices, including when the interface asked for a result. |
| R5 · `4163998` and navigation update `f3def63` | Learners can clarify an interest, try a task before making a plan, record time without declaring success and choose which goal to mark complete. A later session check keeps the current screen visible while the application verifies access. See the [review cases](../evidence/iterations.md), [evaluation records](../evidence/README.md) and [targeted replay](../evidence/targeted-replay.md). |

## Engineering documents and editable diagrams

The engineering collection contains 27 Markdown documents and 31 SVG drawings. Open an SVG in a browser to inspect it or in a vector editor to change its text, lines and shapes. The numbers below refer to the [engineering drawings](diagrams/). The report uses its own G01–G03 numbering.

| Question | Design records | SVG numbers and subject |
| --- | --- | --- |
| Who uses the system and why? | [01 Product](01-product-design.md) · [02 Requirements](02-SRS.md) · [Learning assessment](learning-assessment.md) | 01–04 · Context, use cases, learning flow and goal states |
| Where does each decision happen? | [03 Architecture](03-architecture.md) · [04 Modules](04-module-design.md) | 05–09 · Logical and technology views, deployment, jobs and dependencies |
| How does the application preserve a learner's choices? | [05 Data](05-database-design.md) · [06 API](06-api-design.md) | 10–12 · Goal, shared activity and replanning sequences. 13–17 · Entity relationships |
| Which suggestions require a learner's decision? | [07 AI](07-ai-design.md) · [08 Algorithms](08-algorithm-design.md) | 18–21 · AI boundaries, journal extraction, shared tasks and rescheduling |
| What does the learner see? | [09 Interaction](09-ui-design.md) | 22–31 · Screen designs and navigation. Report figures UI01 and UI02 show the working application. |
| How would the team assess and operate a pilot? | [10 Test plan](10-test-plan.md) · [11 Deployment](11-deployment.md) · [12 Roadmap](12-roadmap.md) | See 07–08 for deployment and maintenance. The roadmap includes work still to do. |

## Milestone records

- [M1 Access](m1-verification.md) → [M2 Goal and first material](m2-verification.md) → [M3 Weekly plan](m3-verification.md) → [M4 Resume study](m4-verification.md) → [M5 Feedback and end-to-end checks](m5-verification.md).
- [M6 Verification](m6-verification.md) · [Model comparison](m6-model-comparison.md) · [Performance](m6-performance.md) · [Operations](m6-operations.md). Each record describes its own build, sample and conditions. The final evaluation identifies which measurements carry forward.

## Earlier design sources

Open each .drawio file in diagrams.net to edit individual nodes and connectors. The SVGs also open directly in a browser. The two original JSON manifests preserve the authors’ identifiers. Git revisions identify the origin of the drawings. The earlier prototype illustrates a design that preceded the current application.

| Stage and revision | Source | What it documents |
| --- | --- | --- |
| Part I, 71bce28 | [Seven editable pages](history/part-i/SkillPath_models.drawio) and [seven SVG views](history/part-i/) | Two use cases, four business processes and one domain model |
| Part II, f081296 | [Thirteen editable pages](history/part-ii/SkillPath_Phase2.drawio) and [thirteen SVG views](history/part-ii/) | Context, logical and deployment designs, domain classes, state changes, interaction sequences, user flows and verification |
| Early prototype, 80664ce | [Six SVG views](history/early-prototype/) | Mastery state, reporting, restoration and three earlier architecture views |

The seven Part I and thirteen Part II figure exports were matched to their respective report images. The current report figures were checked against the images embedded in the editable R5 report. The design set contains 60 SVG files in total, including the historical views. The 20 draw.io pages are alternative editing formats for corresponding historical views.

## Reading the engineering records offline

The 27 engineering records preserve their original wording and diagram references. Links outside the document collection lead to the [current source on main](https://github.com/gjdhsvsv/skillpath/tree/main) or the [local setup guide](../prototype/README.md). The [original repository layout](https://github.com/gjdhsvsv/skillpath/tree/main/docs) remains available. For an offline source check, extract the [application archive](../prototype/SkillPath-R5-source.zip) and resolve the paths under its skillpath-srs folder.

## What remains open

The team tested R5 locally with synthetic accounts. Wider access depends on a second-host recovery exercise that preserves deletions and write restrictions, faster workspace and save operations, and deployment checks. Whether learners can choose suitable goals or apply a skill independently still requires a learner study. Sections 5 and 7 of the report explain these limits.
