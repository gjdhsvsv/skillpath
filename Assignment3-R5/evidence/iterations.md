# Three reviews that changed the implementation

File locations below refer to the included [course source](../prototype/README.md) after extraction. Early observations refer to superseded test copies. The adverse cases are preserved here as findings, without distributing account data or the earlier builds.

## A form that implied success

At handover (`b2690d6`), the form assigned a default result to a new entry. The [current form](https://github.com/gjdhsvsv/skillpath/blob/main/frontend/src/journal.ts#L33-L39) leaves the result empty when a learner only records time. The first independent S1 replay used the old request shape with `result="completed"` and a new request key.

| Operation | Pilot writes paused | Pilot writes enabled | R5 pilot, incompatible client |
|---|---|---|---|
| Manual record | 201 created | 201 created | 409, upgrade required |
| Create from journal | 200 accepted | 200 accepted | 409, upgrade required |

A replay of the original successful operation remains readable. Compare `backend/tests/test_s1_activity.py` lines 62–135. Check the ordinary-account behaviour separately from the two pilot modes. The four failures above came from `test_old_default_in_form`, variants manual-R, manual-W, extraction-R and extraction-W.

Original observation SHA-256 `cb4fcd0b70e3acdb4fe3588ddb8e7255f70528f67ceaa5f0447c1de2f5521fe5`.

## A restored constraint that looked different

R2’s first cross-database restore kept counts and sequences but changed the grouping of the alias length test. The strict inventory check combines schema revision, structure, counts and sequences. A match on counts alone was insufficient.

Read `backend/migrations/versions/0031_practice_resume.py` lines 31–34 for the final flat bounds. Compare `backend/app/backup.py` lines 564–629 and 792 for the unchanged inventory comparison. Three independent restoration scenarios then succeeded. In a further privacy check, the surviving unchanged draft kept its name, the renamed draft lost its old label and the deleted draft stayed absent. A name added after the snapshot cannot be reconstructed from it.

Original difference report SHA-256 `05299fe9386891b7061e34ab24da595376374bee6d6178a097fc9b632b7520fb`.

## A checker that could lose its checks

The [65 recorded negative cases](verifier-cases.json) include omitted scripts, missing acknowledgement fields, a changed key time, duplicate rows and Python optimisation flags. Inspect `correct_rejections` against the length of `cases`. All 65 altered cases were rejected. The original input set remained unchanged.

The verifier in that observation belongs to the **R5 restoration experiment**. The smaller [evidence calculator](recheck.py) and [course source verifier](../prototype/verify.py) serve different purposes. Neither runs a database recovery.

[Agentic development reflection](../SkillPath-R5.pdf#page=15) · [Recovery sequence](README.md#E6)
