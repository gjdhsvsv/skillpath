# R5 targeted replay · R5 专项复验

[Evaluation / 概念验证](../04-Evaluation-实验.md) · [E8 / 整体验收记录](README.md#E8) · [Source revision / 源码版本](https://github.com/gjdhsvsv/skillpath/tree/4163998ba63a172354abf497499f1a1ed0c06dd5)

**190 distinct backend cases passed across 16 files.** This review checked selected behaviours against the R5 source. It overlaps with E8 and adds no cases to the historical total. These are engineering checks on synthetic data. They cannot establish how much people learn.

**共核查 16 个测试文件，190 个不同的后端用例均通过。** 按测试模块和完整用例名去重。这些用例与 E8 存在重合，未计入新增数量。测试使用合成数据，结论仅适用于相应的系统行为。

| Test file / 测试文件 | Local test cluster / 本机测试库 | Isolated restore / 隔离恢复 | Distinct / 去重合计 |
| --- | ---: | ---: | ---: |
| [`test_accounts.py`](../../backend/tests/test_accounts.py) | 16 | 0 | 16 |
| [`test_plans.py`](../../backend/tests/test_plans.py) | 20 | 0 | 20 |
| [`test_privacy.py`](../../backend/tests/test_privacy.py) | 14 | 0 | 14 |
| [`test_r1_export.py`](../../backend/tests/test_r1_export.py) | 3 | 0 | 3 |
| [`test_r1_practice_drafts.py`](../../backend/tests/test_r1_practice_drafts.py) | 8 | 1 | 9 |
| [`test_r2_position.py`](../../backend/tests/test_r2_position.py) | 4 | 1 | 5 |
| [`test_recommendation_matrix.py`](../../backend/tests/test_recommendation_matrix.py) | 24 | 0 | 24 |
| [`test_s1_activity.py`](../../backend/tests/test_s1_activity.py) | 10 | 0 | 10 |
| [`test_s1_mastery.py`](../../backend/tests/test_s1_mastery.py) | 11 | 0 | 11 |
| [`test_s3_discovery.py`](../../backend/tests/test_s3_discovery.py) | 19 | 1 | 20 |
| [`test_s3_plans.py`](../../backend/tests/test_s3_plans.py) | 13 | 0 | 13 |
| [`test_s4_materials.py`](../../backend/tests/test_s4_materials.py) | 5 | 0 | 5 |
| [`test_s5_search.py`](../../backend/tests/test_s5_search.py) | 5 | 0 | 5 |
| [`test_s6_ai.py`](../../backend/tests/test_s6_ai.py) | 12 | 0 | 12 |
| [`test_s6_calendar.py`](../../backend/tests/test_s6_calendar.py) | 11 | 0 | 11 |
| [`test_s6_shared.py`](../../backend/tests/test_s6_shared.py) | 12 | 0 | 12 |
| **Total / 合计** | **187** | **3** | **190** |

## Test environments · 运行方式

1. An initial run used a disposable cluster on a random port. Of 190 cases, 167 passed. The D07 fixture stopped 23 during setup because it permits only the designated local test cluster. Each of these 23 subsequently passed there.
2. On the dedicated PostgreSQL 17 test cluster at `127.0.0.1:55434`, 187 cases passed. Three recovery cases were skipped because they require their own temporary cluster.
3. The [isolated recovery runner](../../backend/tests/s1_isolated.py) created a separate disposable cluster. All three skipped cases passed there. The two sets of passing case identifiers cover the full selection.

首次在随机端口临时库执行，167 项通过，23 项被 D07 测试环境校验拦截。改用指定的本机测试库后，187 项通过，其中包括上述 23 项。另有 3 项恢复测试要求独立临时库，使用专用脚本运行后全部通过。复验不连接演示库，也不需要真实用户数据。

### Recovery cases · 独立恢复用例

- `tests/test_r1_practice_drafts.py::test_upgrade_twice_guard_downgrade_and_replay_erase_on_old_snapshot`
- `tests/test_r2_position.py::test_upgrade_old_work_twice_and_replay_removals`
- `tests/test_s3_discovery.py::test_restore_does_not_resurrect_deleted_discovery`

For reproduction, use the backend test environment with a dedicated, disposable database. The first column identifies the files selected for pytest. Run the three recovery cases from the backend directory with `python -B tests/s1_isolated.py --bin <PostgreSQL-17-bin> -q` followed by the three identifiers above. The run uses the PostgreSQL installation's binary directory.

复现时使用独立测试环境，按表中路径选择用例。恢复脚本中 `--bin` 的值为 PostgreSQL 17 安装目录中的 `bin` 目录。请勿将测试指向包含个人数据的数据库。
