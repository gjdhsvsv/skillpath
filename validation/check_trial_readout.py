"""Synthetic feasibility exercises. Never a participant dataset."""
from datetime import timedelta
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent / 'phase3'))
import trial_readout as trial

REVIEW = [dict(zip(trial.REVIEW, [r, k, 'online-v1-rubric-v2', 'yes', '2026-12-15']))
          for r in ('R01', 'R02') for k in trial.TOPICS]


def sample(person=1, topic="K10", hours=48, **changes):
    now = trial.stamp("2026-12-15T18:00:00+08:00")
    at = now + timedelta(hours=hours)
    text = [f"S{person:02}", topic, "submitted", now.isoformat(), (now+trial.HOUR*24).isoformat(),
            now.isoformat(), at.isoformat(), (at+timedelta(minutes=5)).isoformat(), "3", "1",
            "no", "no", "no", "no", "yes", "120", "yes", "yes", "yes", "no", "600"]
    return {**dict(zip(trial.FIELDS, text)), **changes}


def report(*rows):
    return trial.readout(rows, REVIEW, synthetic=True)


class Trial(unittest.TestCase):
    def test_boundaries(self):
        self.assertEqual(report(sample(), sample(2, hours=72))['eligible_pairs'], 2)
        for hours in (47.99, 72.01):
            self.assertEqual(report(sample(hours=hours))['eligible_pairs'], 0)
        for time, count in [("18:00:00", 1), ("18:00:01", 0)]:
            self.assertEqual(report(sample(last_contact=f"2026-12-16T{time}+08:00"))['eligible_pairs'], count)

    def test_prior_exposure(self):
        for key in ("prior_seen", "outside_practice", "helped", "intervened"):
            for flag in ("", "unknown", "yes"):
                result = report(sample(**{key: flag}))
                self.assertEqual(result["eligible_pairs"], 0)
                self.assertEqual(result["reading"]["entered"], 1)

    def test_missing(self):
        blank = dict.fromkeys(trial.FIELDS[15:20], "")
        missed = sample(2, status="absent", delayed="", issued_at="", submitted_at="", **blank)
        abandoned = sample(3, status="issued", delayed="", submitted_at="", **blank)
        result = report(sample(), missed, abandoned)
        self.assertEqual((result["absent_both_or_only"], result["returned_for_issue"]), (1, 2))
        self.assertIsNone(result["pairs"][2]["delayed_of_3"])
        self.assertFalse(result['reading']['threshold_met'])
        self.assertEqual(report(sample(delayed="0"))['pairs'][0]['delayed_of_3'], 0)

    def test_per_person_and_limits(self):
        people = [sample(i) for i in range(1, 5)]
        last = sample(5, prompted="yes", setup_seconds="601")
        for n in (2, 3):
            self.assertFalse(report(*people[:n], last)["reading"]["threshold_met"])
            self.assertTrue(report(*people[:n+1])["reading"]["threshold_met"])
        second = sample(1, 'K09', 50, **dict.fromkeys(trial.FIELDS[15:], ""))
        result = report(*people, last, second)
        self.assertEqual(result["reading"], {"passed": 4, "entered": 5, "threshold_met": True})
        self.assertTrue(result['onboarding']['threshold_met'])
        self.assertEqual(result["eligible_pairs"], 6)
        with self.assertRaises(ValueError):
            report(second, sample(hours=52))

    def test_missing_reviews_and_bad_rows(self):
        self.assertEqual(trial.readout([sample()], REVIEW[:3])["eligible_pairs"], 0)
        for rows in ((sample(), sample()), (sample(instant="4"),), (sample(delayed=""),), (sample(1, "K01"),)):
            with self.assertRaises(ValueError):
                report(*rows)


if __name__ == '__main__':
    unittest.main(verbosity=2)
