"""Replay frozen synthetic histories against the old code and a phase-one reference."""
import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from legacy_replay import BASELINE, run_legacy

HERE = Path(__file__).resolve().parent
SHANGHAI = timezone(timedelta(hours=8))
MIN_DELAY = timedelta(hours=24)
PRACTICE_TARGET = {"K10": "range-stop-boundary", "K09": "for-given-sequence"}


def instant(value):
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise ValueError(f"Fixture timestamps need an explicit UTC offset: {value}")
    return parsed.astimezone(SHANGHAI)


def history(fixture, case):
    parent = case.get("history")
    prefix = history(fixture, fixture["histories"][parent]) if parent else []
    return prefix + case["events"]


def graded_events(fixture, case):
    """Use the frozen marking record to supply the same grades to both replays."""
    events = history(fixture, case)
    times = [instant(event["at"]) for event in events]
    ids = [event["id"] for event in events]
    if times != sorted(times) or len(ids) != len(set(ids)):
        raise ValueError(f"History out of order or duplicate event ID: {case['id']}")
    issued = {}
    result = []
    for event in events:
        if event["type"] == "issue":
            form = event["form"]
            if not form.startswith(case["topic"] + "-"):
                raise ValueError(f"Wrong topic for {form}")
            key_form = fixture["form_aliases"].get(form, form)
            issued[event["id"]] = key_form
            event = {**event, "keys": fixture["answer_key"][key_form]}
        if event["type"] == "submit":
            form = issued[event["quiz"]]
            key = fixture["answer_key"][form]
            marking = event.get("marking")
            responses = fixture["marking"][marking] if marking else key
            if len(key) != 3 or len(responses) != 3:
                raise ValueError(f"Expected three answers in {form}")
            trace = []
            for expected, response in zip(key, responses):
                correct = expected["response"] == response["response"]
                if correct == bool(response.get("error")):
                    raise ValueError(f"Inconsistent grading tag for {expected['item']}")
                if expected["item"] != response["item"]:
                    raise ValueError(f"Item order does not match {form}")
                trace.append({
                    "item": expected["item"], "version": form.split("@")[1],
                    "first_response": response["response"],
                    "correct": correct,
                    "error": response.get("error"),
                })
            event = {**event, "items": trace,
                     "answers": [item["error"] or item["correct"] for item in trace]}
        result.append(event)
    return result


def performance(rows):
    return {
        "batches": len(rows), "correct": sum(batch["correct"] for batch in rows),
        "questions": 3 * len(rows), "basis_ids": [batch["id"] for batch in rows],
    }


def review_action(delayed, due):
    if not delayed:
        return {"kind": "start_review" if due else "wait_for_review", "basis": None}
    latest = delayed[-1]
    if latest["correct"] >= 2:
        return {"kind": "follow_plan", "basis": latest["id"]}
    return {"kind": "practice_error", "basis": latest["id"], "form": latest["form"],
            "target": PRACTICE_TARGET[latest["form"].split("-")[0]],
            "errors": [item for item in latest["items"] if not item["correct"]]}


def proposed_snapshot(check, formal, submissions, ledger, review_due):
    """Phase-one observables scoped to a single synthetic learner and topic."""
    now = instant(check["at"])
    month = now.strftime("%Y-%m")
    daily = {batch["date"]: batch for batch in formal}
    window = list(daily.values())[-3:]
    counts = performance(window)
    score = round(100 * counts["correct"] / counts["questions"], 1) if window else None
    state = "unassessed"
    if window:
        passed = len(window) >= 2 and score >= 80 and window[-1]["correct"] >= 2
        state = "mastered" if passed else "learning"
    monthly = [batch for batch in formal if batch["date"].startswith(month)]
    delayed = [batch for batch in formal if batch["measurement"] == "delayed"]
    due = review_due is not None and review_due <= now.date()
    view = {
        "mastery": {**counts, "score": score, "state": state},
        "trend": {day: batch["id"] for day, batch in daily.items() if day.startswith(month)},
        "monthly": {
            name: performance([batch for batch in monthly if batch["measurement"] == name])
            for name in ("immediate", "delayed")
        },
        "recommendation": review_action(delayed, due),
        "review_due": due,
        "delayed_evidence": "observed" if delayed else "missing",
        "submissions": dict(submissions),
        "research": dict(ledger),
    }
    if "seal" in check:
        sealed = [batch for batch in formal if batch["date"].startswith(check["seal"])]
        view["sealed"] = {
            "month": check["seal"], **performance(sealed),
            **{name: performance([batch for batch in sealed if batch["measurement"] == name])
               for name in ("immediate", "delayed")},
        }
    return view


def run_proposed(events):
    formal, submissions, ledger, snapshots = [], {}, {}, {}
    issued, seen = {}, set()
    site, offline, review_due = None, None, None
    for event in events:
        at = instant(event["at"])
        event_id = event["id"]
        kind = event["type"]
        if kind == "study":
            site = (event_id, at, kind)
        elif kind in {"research", "offline"}:
            offline = (event_id, at, event.get("exact", True))
            if kind == "research":
                ledger[event_id] = {"form": event["form"], "correct": sum(event["answers"]),
                                    "questions": len(event["answers"]), "at": event["at"]}
            else:
                ledger[event_id] = {key: event[key] for key in ("action", "at", "exact")}
        elif kind == "issue":
            item_ids = {item["item"] for item in event["keys"]}
            issued[event_id] = (event, site, offline, bool(item_ids & seen))
            seen.update(item_ids)
            site = (event_id, at, kind)
        elif kind == "submit":
            quiz_id = event["quiz"]
            quiz, anchor, prior_offline, seen_before = issued[quiz_id]
            issuance = instant(quiz["at"])
            gap = issuance - anchor[1] if anchor else None
            timing_ok = gap is not None and gap >= MIN_DELAY
            interrupted = site[0] != quiz_id
            hinted = quiz.get("hinted", False)
            measurement = "practice"
            if not (interrupted or seen_before or hinted):
                same_day_study = anchor and anchor[2] == "study" and anchor[1].date() == issuance.date() == at.date()
                if quiz["entry"] == "immediate" and same_day_study:
                    measurement = "immediate"
                elif quiz["entry"] == "review" and timing_ok and review_due and review_due <= issuance.date():
                    measurement = "delayed"
            independent = "not_delayed"
            if quiz["entry"] == "review":
                if offline != prior_offline:
                    independent = "excluded_after_issue"
                elif prior_offline and (not anchor or prior_offline[1] > anchor[1]) and not prior_offline[2]:
                    independent = "interval_unknown"
                elif prior_offline and issuance - prior_offline[1] < MIN_DELAY:
                    independent = "reschedule"
                elif measurement == "delayed":
                    independent = "eligible"
            batch = {
                "id": quiz_id, "date": at.date().isoformat(), "measurement": measurement,
                "correct": sum(item["correct"] for item in event["items"]), "form": quiz["form"],
                "items": event["items"], "seen_before": seen_before, "hinted": hinted,
                "onsite_anchor": anchor[0] if anchor else None,
                "onsite_gap_minutes": int(gap.total_seconds() / 60) if gap is not None else None,
                "onsite_timing_ok": timing_ok, "onsite_interrupted": interrupted,
                "offline_contact": offline[0] if offline else None,
                "offline_gap_minutes": (int((issuance - prior_offline[1]).total_seconds() / 60)
                                        if prior_offline and prior_offline[2] else None),
                "independent": independent,
            }
            submissions[quiz_id] = batch
            if measurement in {"immediate", "delayed"}:
                formal.append(batch)
                delay = 3 if measurement == "delayed" and batch["correct"] >= 2 else 1
                review_due = at.date() + timedelta(days=delay)
            site = (quiz_id, at, "feedback")
        elif kind == "check":
            snapshots[event_id] = proposed_snapshot(event, formal, submissions, ledger, review_due)
        elif kind != "sample":
            raise ValueError(f"Unknown fixture event: {kind}")
    return snapshots


def run_immediate(events):
    """Baseline A reads only the first completed immediate batch in the history."""
    immediate_ids, snapshots = set(), {}
    first = {"basis": None, "correct": 0, "questions": 0}
    for event in events:
        if event["type"] == "issue" and event["entry"] == "immediate":
            immediate_ids.add(event["id"])
        if event["type"] == "submit" and event["quiz"] in immediate_ids and first["basis"] is None:
            first = {"basis": event["quiz"], "correct": sum(item["correct"] for item in event["items"]),
                     "questions": len(event["items"])}
        if event["type"] == "check":
            snapshots[event["id"]] = first
    return snapshots


def compare(actual, expected, path):
    if isinstance(expected, dict):
        for key, value in expected.items():
            if key not in actual:
                raise AssertionError(f"{path}.{key}: missing")
            compare(actual[key], value, f"{path}.{key}")
    elif actual != expected:
        raise AssertionError(f"{path}: expected {expected!r}, got {actual!r}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print every actual checkpoint")
    args = parser.parse_args()
    fixture = json.loads((HERE / "replay.json").read_text(encoding="utf-8"))
    if fixture["baseline"] != BASELINE or fixture["origin"] != "synthetic":
        raise ValueError("Unexpected source or baseline for the fixture")
    results = {}
    official_p0 = {}
    for case in fixture["scenarios"]:
        events = graded_events(fixture, case)
        proposed = run_proposed(events)
        immediate = run_immediate(events)
        legacy = run_legacy(case["topic"], events)
        checks = {}
        for event in events:
            if event["type"] != "check":
                continue
            name = event["id"]
            actual = {"immediate": immediate[name], "legacy": legacy[name], "proposed": proposed[name]}
            if set(event["expect"]) != set(actual):
                raise ValueError(f"Checkpoint {name} must include all three replay views")
            compare(actual, event["expect"], f"{case['id']}.{name}")
            if event.get("same_official_as"):
                official = {key: value for key, value in actual["proposed"].items() if key in
                            ("mastery", "trend", "monthly", "recommendation", "sealed")}
                original = official_p0.setdefault(event["same_official_as"], official)
                if official != original:
                    raise AssertionError(f"{case['id']}.{name}: official views differ")
            checks[name] = actual
        results[case["id"]] = checks
        if not args.json:
            print(f"PASS {case['id']} ({len(checks)} checkpoints)")
    if args.json:
        print(json.dumps({"origin": fixture["origin"], "baseline": fixture["baseline"],
                          "results": results}, ensure_ascii=True, indent=2))
    else:
        count = sum(len(checks) for checks in results.values())
        print(f"{len(results)} scenarios / {count} checkpoints; synthetic histories only.")


if __name__ == "__main__":
    main()