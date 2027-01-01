# R5 targeted replay

[Report, Chapter 4](../SkillPath-R5.pdf#page=10) · [E8](README.md#E8) · [Source revision for this replay](https://github.com/gjdhsvsv/skillpath/tree/4163998ba63a172354abf497499f1a1ed0c06dd5)

**190 distinct backend cases passed across 16 files.** This review checked selected behaviours against the R5 source. It overlaps with E8 and adds no cases to the historical total. These are engineering checks on synthetic data. They cannot establish how much people learn.

| Test file | Local test cluster | Isolated restore | Distinct total |
| --- | ---: | ---: | ---: |
| [`test_accounts.py`](https://github.com/gjdhsvsv/skillpath/blob/b575e60aaae3e1c5c5bd05cd9468a40a9569527d/backend/tests/test_accounts.py) | 16 | 0 | 16 |
| [`test_plans.py`](https://github.com/gjdhsvsv/skillpath/blob/b575e60aaae3e1c5c5bd05cd9468a40a9569527d/backend/tests/test_plans.py) | 20 | 0 | 20 |
| [`test_privacy.py`](https://github.com/gjdhsvsv/skillpath/blob/b575e60aaae3e1c5c5bd05cd9468a40a9569527d/backend/tests/test_privacy.py) | 14 | 0 | 14 |
| [`test_r1_export.py`](https://github.com/gjdhsvsv/skillpath/blob/b575e60aaae3e1c5c5bd05cd9468a40a9569527d/backend/tests/test_r1_export.py) | 3 | 0 | 3 |
| [`test_r1_practice_drafts.py`](https://github.com/gjdhsvsv/skillpath/blob/b575e60aaae3e1c5c5bd05cd9468a40a9569527d/backend/tests/test_r1_practice_drafts.py) | 8 | 1 | 9 |
| [`test_r2_position.py`](https://github.com/gjdhsvsv/skillpath/blob/b575e60aaae3e1c5c5bd05cd9468a40a9569527d/backend/tests/test_r2_position.py) | 4 | 1 | 5 |
| [`test_recommendation_matrix.py`](https://github.com/gjdhsvsv/skillpath/blob/b575e60aaae3e1c5c5bd05cd9468a40a9569527d/backend/tests/test_recommendation_matrix.py) | 24 | 0 | 24 |
| [`test_s1_activity.py`](https://github.com/gjdhsvsv/skillpath/blob/b575e60aaae3e1c5c5bd05cd9468a40a9569527d/backend/tests/test_s1_activity.py) | 10 | 0 | 10 |
| [`test_s1_mastery.py`](https://github.com/gjdhsvsv/skillpath/blob/b575e60aaae3e1c5c5bd05cd9468a40a9569527d/backend/tests/test_s1_mastery.py) | 11 | 0 | 11 |
| [`test_s3_discovery.py`](https://github.com/gjdhsvsv/skillpath/blob/b575e60aaae3e1c5c5bd05cd9468a40a9569527d/backend/tests/test_s3_discovery.py) | 19 | 1 | 20 |
| [`test_s3_plans.py`](https://github.com/gjdhsvsv/skillpath/blob/b575e60aaae3e1c5c5bd05cd9468a40a9569527d/backend/tests/test_s3_plans.py) | 13 | 0 | 13 |
| [`test_s4_materials.py`](https://github.com/gjdhsvsv/skillpath/blob/b575e60aaae3e1c5c5bd05cd9468a40a9569527d/backend/tests/test_s4_materials.py) | 5 | 0 | 5 |
| [`test_s5_search.py`](https://github.com/gjdhsvsv/skillpath/blob/b575e60aaae3e1c5c5bd05cd9468a40a9569527d/backend/tests/test_s5_search.py) | 5 | 0 | 5 |
| [`test_s6_ai.py`](https://github.com/gjdhsvsv/skillpath/blob/b575e60aaae3e1c5c5bd05cd9468a40a9569527d/backend/tests/test_s6_ai.py) | 12 | 0 | 12 |
| [`test_s6_calendar.py`](https://github.com/gjdhsvsv/skillpath/blob/b575e60aaae3e1c5c5bd05cd9468a40a9569527d/backend/tests/test_s6_calendar.py) | 11 | 0 | 11 |
| [`test_s6_shared.py`](https://github.com/gjdhsvsv/skillpath/blob/b575e60aaae3e1c5c5bd05cd9468a40a9569527d/backend/tests/test_s6_shared.py) | 12 | 0 | 12 |
| **Total** | **187** | **3** | **190** |

## Test environments

1. An initial run used a disposable cluster on a random port. Of 190 cases, 167 passed. The D07 fixture stopped 23 during setup because it permits only the designated local test cluster. Each of these 23 subsequently passed there.
2. On the dedicated PostgreSQL 17 test cluster at `127.0.0.1:55434`, 187 cases passed. Three recovery cases were skipped because they require their own temporary cluster.
3. The [isolated recovery runner](https://github.com/gjdhsvsv/skillpath/blob/b575e60aaae3e1c5c5bd05cd9468a40a9569527d/backend/tests/s1_isolated.py) created a separate disposable cluster. All three skipped cases passed there. The two sets of passing case identifiers cover the full selection.

### Recovery cases

- `tests/test_r1_practice_drafts.py::test_upgrade_twice_guard_downgrade_and_replay_erase_on_old_snapshot`
- `tests/test_r2_position.py::test_upgrade_old_work_twice_and_replay_removals`
- `tests/test_s3_discovery.py::test_restore_does_not_resurrect_deleted_discovery`

For reproduction, use the backend test environment with a dedicated, disposable database. The first column identifies the files selected for pytest. Run the three recovery cases from the backend directory with `python -B tests/s1_isolated.py --bin <PostgreSQL-17-bin> -q` followed by the three identifiers above. The run uses the PostgreSQL installation's binary directory.
