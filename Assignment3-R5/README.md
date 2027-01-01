# SkillPath · Assignment 3

**Liang Hanwen and Li Jiayu** · R5 · English submission

SkillPath lets learners try a task before making a plan, fit several goals into one calendar and resume unfinished work. The example in the presentation follows a learner who recovers ¥50 missed when two spreadsheets use different column names.

## Submission contents

| Material | Where to start |
| --- | --- |
| [System design report](SkillPath-R5.pdf) | All nine assessment items, including the design changes from Part II in Section 2.4 and team contributions on page 18. |
| [Presentation](SkillPath-R5.pptx) | Nine slides with English speaker notes. |
| [Demonstration](SkillPath-R5-demo.mp4) | A 90-second walkthrough with English captions and the original Chinese interface. |
| [Runnable prototype](prototype/README.md) | Source archive, file manifests, installation instructions and a walkthrough using two synthetic accounts. |
| [Evaluation evidence](evidence/README.md) | Retained observations, calculations and practice materials for the report and presentation. |

## Source and access

- [GitHub repository · main](https://github.com/gjdhsvsv/skillpath/tree/main)
- [Source archive for this submission](https://github.com/gjdhsvsv/skillpath/blob/main/Assignment3-R5/prototype/SkillPath-R5-source.zip) · Application revision `f3def63`

The application runs locally. The setup script creates credentials on the demonstration machine. No public trial server or external AI key is required. For a fresh installation, open the [setup guide](prototype/README.md) and complete both PowerShell steps.

## Quick checks without starting a server

Extract this submission first. From the folder containing this README, use Python 3.10 or later to check the source archive and recalculate the retained evidence.

~~~powershell
python -B prototype/verify.py
python -B evidence/recheck.py
~~~

Both commands use only the Python standard library. The first checks all 472 application files. The second recalculates the recorded results for E1–E8. To try the spreadsheet, HTML or API examples independently, extract the [offline practice pack](evidence/SkillPath-R5-samples.zip) and follow its English README.
