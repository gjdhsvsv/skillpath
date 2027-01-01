# SkillPath · Assignment 3

**Liang Hanwen and Li Jiayu** · R5 · Final submission

SkillPath helps learners turn an interest into a concrete task, share a weekly schedule across goals and return to unfinished work. In the monthly report example, a learner finds ¥50 omitted because two worksheets label the same amount differently.

## Reading order

| Material | Where to start |
| --- | --- |
| [System design report](SkillPath-R5.pdf) | The 18-page report covers all nine assessment items. Page 6 compares R5 with Part II and addresses feedback from class. Page 10 reports the checks. Page 18 records contributions. |
| [Development changes](doc/Development-Changes.md) | Three instructor comments, the choices they affected and the tests we ran. |
| [Design documents and editable sources](doc/README.md) | English report source, three final architecture diagrams, the engineering records and an indexed collection of earlier drawings. The original engineering records retain their Chinese terminology. |
| [Optimisation plan and independent reviews](doc/optimization/README.md) | Original plan, revised rules, 48 review items, stage decisions and the five follow-up rounds. |
| [Runnable prototype](prototype/README.md) | Source, checksums, a Windows setup guide and two synthetic accounts. |
| [Evaluation evidence](evidence/README.md) | Experiments E1–E8, sample workbooks, a targeted replay and [15 classroom feedback checks](evidence/feedback-results.json). |

## Source and access

[GitHub repository on main](https://github.com/gjdhsvsv/skillpath/tree/main) · [Application archive](prototype/SkillPath-R5-source.zip) · Application revision `f3def63`

The application runs locally. The launcher creates credentials on the demonstration machine. The workflow needs no external model key. Follow the [setup guide](prototype/README.md) for a fresh installation. The current code and the configuration for a future pilot have different operating boundaries.

## Quick checks without starting a server

Extract the submission first. From the folder containing this README, run the following commands with Python 3.10 or later.

~~~powershell
python -B prototype/verify.py
python -B evidence/recheck.py
~~~

The first command checks the 472 application files. The second recomputes the stored observations for E1–E8. Both use the standard library. The [offline practice archive](evidence/SkillPath-R5-samples.zip) has a separate English guide for the spreadsheet, HTML and API examples.
