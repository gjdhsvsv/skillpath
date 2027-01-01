# SkillPath · Assignment 3

SkillPath helps independent learners try a task, choose a starting point and fit several goals into one calendar. The R5 prototype saves unfinished work so learners can return to the same exercise after signing in again.

**[Download the English submission (ZIP)](https://github.com/gjdhsvsv/skillpath/raw/refs/heads/main/SkillPath-Assignment3-Final-EN.zip)** · [Browse the submission](Assignment3-R5/README.md)

| Material | Where to start |
| --- | --- |
| [Design report](Assignment3-R5/SkillPath-R5.pdf) | The 18-page report covers all nine assessment items. Section 2.6 addresses classroom feedback and page 10 reports the checks. |
| [Development changes](Assignment3-R5/doc/Development-Changes.md) | How the design evolved from Part II and what 15 targeted checks verified. |
| [Design source guide](Assignment3-R5/doc/README.md) | Editable Word report, architecture figures, engineering documents and historical diagrams. |
| [Prototype and setup](Assignment3-R5/prototype/README.md) | A fresh local installation with two synthetic accounts. |
| [Evaluation evidence](Assignment3-R5/evidence/README.md) | Experiments, sample data, verification scripts and the scope of the recorded results. |

The [classroom slides](classroom/SkillPath-R5.pptx) and [90-second demonstration](classroom/SkillPath-R5-demo.mp4) remain available separately for presentation use.

## Run

Extract the submission ZIP, open `Assignment3-R5` and follow the [two-window setup guide](Assignment3-R5/prototype/README.md). The Windows demo uses Python 3.12, uv, Node.js 24, npm and Docker Desktop with Linux containers. The launcher creates local credentials. The optional AI integration can remain disabled.

For a quick offline check, run these commands inside `Assignment3-R5` with Python 3.10 or later.

```powershell
python -B prototype/verify.py
python -B evidence/recheck.py
```

The first command verifies the 472 application files in the course archive. The second recomputes results from the recorded observations. Both use the Python standard library.

## Pilot plan

The current prototype supports controlled local demonstrations. Before a pilot, the team would first rehearse restoring data on a second host and confirm that deletion and access decisions survive recovery. The next checks cover response times, material coverage and safe operation of the deployment gateway. Section 5 of the report sets out the sequence and the evidence needed at each stage.

Learner studies remain separate from these engineering checks. A future study would examine how learners choose starting points, interpret recommendations and apply a skill to a new task. The current synthetic tests do not establish learning gains.

## Repository layout

The root application files match the source archive in [prototype](Assignment3-R5/prototype). The [engineering documents](docs) preserve the requirements, architecture diagrams and experimental records cited by the report. The [test environments and replay steps](https://github.com/gjdhsvsv/skillpath/blob/main/Assignment3-R5/evidence/targeted-replay.md#test-environments) describe how the team checked the prototype. The original developer instructions are in the README at revision `b575e60`.
