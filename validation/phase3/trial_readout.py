"""Offline, coded K10/K09 readout. No database, names, free text or network access."""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timedelta
import json
from pathlib import Path
import re

FIELDS = ("code topic status immediate_at due_at last_contact issued_at submitted_at "
          "instant delayed prior_seen outside_practice helped intervened confirmed "
          "reading_seconds located explained acted prompted setup_seconds").split()
REVIEW = ("reviewer", "topic", "version", "agreed", "signed_on")
TOPICS = {"K09", "K10"}
STATUSES = {"scheduled", "absent", "rescheduled", "issued", "submitted"}
HOUR = timedelta(hours=1)


def need(condition, why):
    if not condition:
        raise ValueError(why)


def stamp(value):
    if not value:
        return None
    result = datetime.fromisoformat(value)
    need(result.utcoffset() == 8 * HOUR, "Use Beijing dates with +08:00")
    return result


def number(text, limit):
    if not text:
        return None
    need(text.isascii() and text.isdecimal() and 0 <= int(text) <= limit, "Invalid count")
    return int(text)


def approvals(rows, version):
    approved = defaultdict(set)
    for row in rows:
        key, person = row["topic"], row["reviewer"]
        need(key in TOPICS and re.fullmatch(r"R[0-9]{2}", person), "Invalid review code")
        need(person not in approved[key], "Repeated sign-off")
        if row["version"] == version and row["agreed"] == "yes" and row["signed_on"]:
            approved[key].add(person)
    return all(len(approved[k]) >= 2 for k in TOPICS)


def readout(rows, reviews=(), *, version="online-v1-rubric-v2", synthetic=False):
    signed = approvals(reviews, version)
    signed_at = max((datetime.strptime(r["signed_on"], "%Y-%m-%d").date() for r in reviews
                     if r["version"] == version and r["agreed"] == "yes" and r["signed_on"]), default=None)
    people = defaultdict(dict)
    pairs, reasons, statuses = [], Counter(), Counter()
    for row in rows:
        code, key, status = (row[f] for f in ("code", "topic", "status"))
        need(re.fullmatch("S[0-9]{2}", code) and key in TOPICS, "Use S01, S02 etc. and K10 or K09")
        need(key not in people[code] and status in STATUSES, "Duplicate code/topic or invalid status")
        people[code][key] = row
        statuses[status] += 1
        inst, due, contact, issued, submitted = [stamp(row[f]) for f in FIELDS[3:8]]
        score, delayed = [number(row[f], 3) for f in ("instant", "delayed")]
        need(inst and score is not None, "One row for each topic with submitted immediate evidence")
        need((status in {"issued", "submitted"}) == bool(issued) and
             (status == "submitted") == bool(submitted) == (delayed is not None), "Missing or stray scores")
        need(not issued or inst <= issued, "Review before learning")
        need(not submitted or issued <= submitted, "Submission before issue")
        need(not contact or contact >= inst, "Last contact must include the immediate result")
        for field in FIELDS[10:15] + FIELDS[16:20]:
            need(row[field] in ("yes", "no", "unknown", ""), "Use yes/no/unknown")
        excluded = []
        gap = (issued - inst) / HOUR if issued else None
        if not signed or signed_at > inst.date():
            excluded.append("unsigned_bank")
        if status != "submitted":
            excluded.append(status)
        else:
            if not 48 <= gap <= 72:
                excluded.append("outside_48_72")
            if not due or issued < due or not contact or issued - contact < 24 * HOUR:
                excluded.append("eligibility_not_confirmed")
            if submitted - issued > timedelta(minutes=30) or row["confirmed"] != "yes":
                excluded.append("formal_not_confirmed")
            for field in ["prior_seen", "outside_practice", "helped", "intervened"]:
                if row[field] != "no":
                    excluded.append(field + ("_unknown" if row[field] != "yes" else ""))
        reasons.update(excluded)
        pairs.append({"code": code, "topic": key, "status": status, "immediate_of_3": score,
                      "delayed_of_3": delayed, "hours": gap, "excluded": excluded,
                      "context": {field: row[field] or "unknown" for field in FIELDS[10:15]}})
    reading, onboard, entered, returned = [], [], [], []
    for code, group in sorted(people.items()):
        done = [r for r in group.values() if r["status"] == "submitted"]
        if any(r["status"] in ("issued", "submitted") for r in group.values()):
            returned.append(code)
        setup = [number(r["setup_seconds"], 86400) for r in group.values() if r["setup_seconds"]]
        need(len(setup) <= 1, "Only one onboarding task per person")
        if setup and setup[0] <= 600:
            onboard.append(code)
        records = [r for r in group.values() if any(r[f] for f in FIELDS[15:20])]
        first = min(done, key=lambda r: (stamp(r["submitted_at"]), r["topic"] != "K10")) if done else None
        need(not records or records == [first], "Record reading only for the first submitted review")
        if records:
            entered.append(code)
            seconds = number(first["reading_seconds"], 86400)
            if seconds is not None and seconds <= 120 and first["prompted"] == "no" and all(
                    first[f] == "yes" for f in ("located", "explained", "acted")):
                reading.append(code)
    subjects = len(people)
    fractions = {"passed": len(reading), "entered": len(entered),
                 "threshold_met": 3 <= len(entered) <= subjects <= 5 and len(reading)*5 >= 4*len(entered)}
    return {"source": "synthetic" if synthetic else "coded_unverified", "version": version,
            "review_entries_complete": signed, "participants_with_immediate": subjects,
            "returned_for_issue": len(returned),
            "absent_both_or_only": sum(all(r["status"] == "absent" for r in g.values()) for g in people.values()),
            "without_reading": subjects - len(entered), "reading": fractions,
            "onboarding": {"within_10_minutes": len(onboard), "denominator": subjects,
                           "threshold_met": subjects == 5 and len(onboard) >= 4},
            "by_pair_status": dict(statuses), "exclusions_overlap": dict(reasons),
            "eligible_pairs": sum(not row["excluded"] for row in pairs), "pairs": pairs}


def load(path, fields):
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        table = csv.DictReader(handle)
        need(tuple(table.fieldnames or ()) == tuple(fields), "Use the supplied headers")
        records = [row for row in table if any(row.values())]
        need(all(None not in row and None not in row.values() for row in records), "Check column counts")
        return records


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("--init", action="store_true", help="Create empty sheets without overwriting")
    cli.add_argument("--synthetic", action="store_true")
    args = cli.parse_args()
    sheets = {"pairs.csv": FIELDS, "reviews.csv": REVIEW}
    if args.init:
        args.folder.mkdir(parents=True, exist_ok=True)
        for filename, columns in sheets.items():
            with (args.folder / filename).open("x", encoding="utf-8-sig", newline="") as stream:
                csv.writer(stream).writerow(columns)
    else:
        print(json.dumps(readout(*(load(args.folder / name, cols) for name, cols in sheets.items()),
                                 synthetic=args.synthetic), indent=2))
