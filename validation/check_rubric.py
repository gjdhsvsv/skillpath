"""R1 marking and snapshot regressions. Only synthetic data and temporary SQLite."""
import io
import json
import unittest
from datetime import timedelta
from unittest.mock import patch
from zipfile import ZipFile

if __package__:
    from . import check_phase3_poc as poc
else:
    import check_phase3_poc as poc

from pilot_questions import FORMS, grade, normalize


class MarkingTest(unittest.TestCase):
    def check_response(self, question, raw, tag=None):
        with self.subTest(question=question["id"], raw=raw):
            row = grade(question, raw)
            self.assertEqual((row["first_response"], row["rubric_version"]), (raw, "v2"))
            self.assertIs(row["correct"], tag is None)
            self.assertEqual(row["error_tag"], tag)
            self.assertIs(row["needs_review"], tag == "unclassified")
            if tag in (None, "unclassified", "no_response"):
                self.assertNotIn("signal", row)
            else:
                self.assertEqual(row["signal"]["id"], tag)

    def test_integer_zero_and_only_supported_glyphs(self):
        for raw in (0, "0次", "零次", " 〇 条 ", "０ 次", "＋０", "－0", "零"):
            self.check_response(FORMS["K09-I"][2], raw)
        for raw in ("0次或1次", "零次，实际一次", "00.0", "⁰", "⓪", "０次次", "１？", "两个"):
            self.check_response(FORMS["K09-D"][2], raw, "unclassified")
        self.check_response(FORMS["K09-D"][2], "１条", "for_empty_runs_once")

    def test_explicit_empty_sequence_and_omission_are_distinct(self):
        item = FORMS["K10-I"][2]
        for raw in ([], "[]", "［ ］", "【】", "()", "（ ）", "没有任何值", "没有值",
                    "空列表", "空序列", "不生成任何整数", "不生成任何值", "没有元素", "无元素"):
            self.check_response(item, raw)
        for raw in (None, "", "　\n "):
            self.check_response(item, raw, "no_response")
        for raw in ("[］", "（)", "[] 或 [7]", "没有值，只有7", "0", "无", "不知道"):
            self.check_response(item, raw, "unclassified")
        self.check_response(item, "[７]", "range_equal_endpoints_one_value")

    def test_order_repetitions_and_only_unambiguous_error_tags(self):
        for raw in ("４，５，６，７", "［４,5、６；7］", "（4;5 6\n7）", [4, 5, 6, 7]):
            self.check_response(FORMS["K10-D"][0], raw)
        self.assertEqual(normalize("－２;＋１;０", "integer_list"), [-2, 1, 0])
        item = FORMS["K09-D"][0]
        self.check_response(item, "５；２ ，５")
        self.check_response(item, "5、2", "for_drops_repeated_value")
        for raw in ("2 5 5", "5,2，", "[5,2]或[0,1,2]", "5,,2", "5 2 ?"):
            self.check_response(item, raw, "unclassified")
        conflicting = {"response": [5, 2], "tag": "for_iterates_indices"}
        self.check_response({**item, "mistakes": [*item["mistakes"], conflicting]}, "5 2", "unclassified")

    def test_original_parser_remains_available_without_widening_old_keys(self):
        for item, raw in ((FORMS["K09-I"][2], "零次"), (FORMS["K10-I"][2], "不生成任何整数"),
                          (FORMS["K10-D"][0], "4;5;6;7"), (FORMS["K10-D"][0], "４，５，６，７")):
            with self.subTest(raw=raw):
                original = grade({**item, "rubric_version": "v1"}, raw)
                self.assertFalse(original["correct"])
                self.assertTrue(original["needs_review"])
                self.check_response(item, raw)


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.case = poc.PhaseThreePocTest()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()

    def archive(self):
        url = self.case.export()["download_url"]
        with ZipFile(io.BytesIO(self.case.request("GET", url))) as archive:
            return json.loads(archive.read("skillpath.json"))

    def test_public_version_frozen_key_first_response_and_retry(self):
        case = self.case
        paper = case.start_immediate("K09")
        self.assertEqual(paper["form_id"], "K09-I@v1")
        path = "/api/quizzes/" + paper["id"]
        exported = next(row for row in self.archive()["quizzes"] if row["id"] == paper["id"])
        for view in (paper, case.request("GET", path), exported):
            self.assertNotIn("answers", view)
            self.assertNotIn("result", view)
            for question in view["questions"]:
                self.assertEqual(set(question), {"id", "version", "text", "answer_kind", "rubric_version"})
                self.assertEqual((question["version"], question["rubric_version"]), ("v1", "v2"))
        raw = [" ７、４、７ ", "６", "\t零次　"]
        with patch.dict(FORMS["K09-I"][2], answer=9, rubric_version="v1"):
            result = case.answer(paper, raw)
        case.assert_grade(result, "immediate", 3)
        rows = result["results"]
        self.assertEqual([item["first_response"] for item in rows], raw)
        self.assertEqual([item["rubric_version"] for item in rows], ["v2"] * 3)
        case.server.app = case.app(case.db)
        self.assertEqual(case.answer(paper, raw)["results"], rows)
        case.answer(paper, [*raw[:2], "0次"], 409)
        self.assertEqual(case.request("GET", path)["result"]["results"], rows)

    def test_untagged_pending_paper_uses_v1_after_reopen(self):
        case = self.case
        paper = case.start_immediate("K09")

        def remove_version(data, now, db):
            for item in data["quizzes"][paper["id"]]["questions"]:
                del item["rubric_version"]

        case.server.app.run(remove_version)
        case.server.app = case.app(case.db)
        resumed = case.request("GET", "/api/quizzes/" + paper["id"])
        self.assertEqual([q["rubric_version"] for q in resumed["questions"]], ["v1"] * 3)
        result = case.answer(resumed, ["7，4、7", "６", "0次"])
        case.assert_grade(result, "immediate", 2)
        self.assertEqual([item["rubric_version"] for item in result["results"]], ["v1"] * 3)
        self.assertTrue(result["results"][1]["needs_review"])

        # A grade already persisted before the upgrade must be returned as stored.
        def legacy_result(data, now, db):
            saved = data["quizzes"][paper["id"]]["result"]["results"]
            for item in saved:
                del item["rubric_version"], item["needs_review"]
            return saved

        old = case.server.app.run(legacy_result)
        case.server.app = case.app(case.db)
        self.assertEqual(case.answer(resumed, ["7，4、7", "６", "0次"])["results"], old)

    def test_invalid_values_do_not_consume_paper_or_hide_omissions(self):
        case = self.case
        paper = case.start_immediate("K09")
        for value in (False, 1.5, 10**12, "0" * 401, {}, [0]):
            case.answer(paper, [[7, 4, 7], 6, value], 400)
        body = {"answers": {"K09-I01": "  ", "K09-I03": "０次或１次"}}
        result = case.request("POST", case.submit_path(paper), body)
        case.assert_grade(result, "immediate", 0)
        rows = result["results"]
        self.assertEqual([r["error_tag"] for r in rows], ["no_response", "no_response", "unclassified"])
        self.assertEqual([r["first_response"] for r in rows], ["  ", None, "０次或１次"])
        self.assertEqual([r["needs_review"] for r in rows], [False, False, True])
        self.assertTrue(all("signal" not in row for row in rows))

    def test_unsupported_key_does_not_fall_back_or_publish_a_grade(self):
        case = self.case
        paper = case.start_immediate("K10")

        def future_version(data, now, db):
            data["quizzes"][paper["id"]]["questions"][-1]["rubric_version"] = "future"

        case.server.app.run(future_version)
        before = case.state()
        error = case.answer(paper, poc.K10["immediate"], 409)
        self.assertEqual(error["error"]["code"], "rubric_unavailable")
        self.assertEqual(case.state(), before)
        self.assertNotIn("result", case.request("GET", "/api/quizzes/" + paper["id"]))

    def test_seal_and_export_after_restart(self):
        case = self.case
        first = case.start_immediate("K10")
        case.answer(first, ["２ ３ ４ ５", "８、６、４", "不生成任何整数"])
        case.now += timedelta(hours=48)
        review = case.start_review()
        case.answer(review, ["４，５，６，７，８", "9 6 3 0", "[]"])
        practice = case.issue(practice_error="range_stop_included")
        case.answer(practice, ["１２；９；６"])
        case.now = case.now.replace(month=12, day=1, hour=0, minute=5)
        seal = case.state()["report_history"][0]
        case.server.app = case.app(case.db)
        archive = self.archive()
        self.assertEqual(next(row for row in archive["reports"] if row["month"] == "2026-11"), seal)
        case.assert_formal_counts(seal["observed"]["formal_performance"], 3, 1)
        self.assertEqual(seal["observed"]["practice_activity"]["questions"], 1)
        self.assertNotIn("basis_ids", json.dumps(seal["observed"]))
        for paper in (first, review, practice):
            self.assertNotIn(paper["id"], json.dumps(seal))
            saved = next(row for row in archive["quizzes"] if row["id"] == paper["id"])
            evidence = next(row for row in archive["quiz_evidence"] if row["id"] == paper["id"])
            self.assertEqual(saved["result"]["results"], evidence["items"])
            for item in evidence["items"]:
                self.assertEqual(item["rubric_version"], "v2")
                self.assertEqual(item["first_response"], saved["answers"][item["id"]])


if __name__ == "__main__":
    unittest.main()
