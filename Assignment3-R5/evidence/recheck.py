"""Recompute the eight R5 exhibits offline with the Python standard library."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile


def require(condition, where):
    if not condition:
        raise ValueError("Evidence mismatch in " + where)


def date(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def coverage(data):
    routes = positions = 0
    for name, case in data.items():
        codes = "".join(case["by_route"].values())
        observed = [codes.count(c) for c in "CE-"]
        require(observed == case["reported"] and sum(observed) == len(codes), name)
        routes += len(case["by_route"])
        positions += len(codes)
        print(f"E1 {name:12} chapter / example only / neither = {observed}")
    require((routes, positions) == (49, 425), "preview totals")
    require(data["zhRead"]["steps"][0] == "py.rename", "monthly entry")


def workbooks(data):
    for group, case in data["groups"].items():
        inputs = []
        literal_sum = 0
        for source in case["inputs"].values():
            for row in source["rows"]:
                cols = dict(zip(source["columns"], row, strict=True))
                # These aliases have the same meaning and unit only in these fixtures.
                amounts = [cols[k] for k in ("金额", "金额（元）", "销售额") if k in cols]
                require(len(amounts) == 1, "amount column")
                literal_sum += cols.get("金额", 0)
                inputs.append((cols["日期"], cols["门店"], amounts[0]))
        total = sum(row[2] for row in inputs)
        stores = defaultdict(lambda: [0, 0])
        for _, store, amount in inputs:
            stores[store][0] += 1
            stores[store][1] += amount
        require(len(case["runs"]) == 2, "repeat run")
        for run in case["runs"]:
            require(Counter(inputs) == Counter(map(tuple, run["rows"])), "row identity " + group)
            require([run["rowCount"], run["total"], run["byStore"]] ==
                    [len(inputs), total, dict(stores)], "group totals " + group)
        print(f"E2 group {group} | {len(inputs)} rows | CNY {total} | literal column {literal_sum}")


def extensions(data):
    cases = data["cases"]
    ok = {"clean", "issues", "success", "empty"}
    require(len(cases) == 10 and len(set(data["snippets"])) == 24, "exercise count")
    for name, case in cases.items():
        require(case["status"] == case["independent_exit"] == int(name not in ok), name)
        if name in ok:
            require(case["repeated"] and case["rows"], "output " + name)
        else:
            require("rows" not in case and case["skipped"], "failed input " + name)
    web = cases["clean"]["rows"]
    api = cases["success"]["rows"]
    require(web == cases["issues"]["rows"] and web[1] == ["上海,浦东", "8"], "HTML")
    require(api[1:] == [["7", "0"], ["9", "12"]] and cases["empty"]["rows"] == api[:1], "API")
    print(f"E3 HTML and API | {len(ok)} CSV outputs | {len(cases)-len(ok)} rejected fixtures")


def continuity(data):
    require(data["chrome"] == data["msedge"], "browser agreement")
    rows = data["chrome"]
    require([r[0] for r in rows] == [None, "02", "04", "04", "04", "04", "03", "04", "02", "02"],
            "resume order")
    require(rows[-1][1:4] == ["draft", 2, 2] and all(r[4:] == [0, 0, 0] for r in rows),
            "draft isolation")
    shared, personal = data["shared"], data["personal_separate_run"]
    require(shared["same_title"] and shared["checked"] == [True, False], "independent checks")
    require(personal["record_count"] == 1 and personal["duration_sec"] == shared["logged_seconds"],
            "shared time")
    print(f"E4 resume | {len(rows)} states per browser | planned {shared['slot_minutes']} min "
          f"| recorded once {personal['duration_sec']/60:g} min")


def timings(data):
    main = ["base1", "base2", "base3", "slow1", "slow2", "slow3"]
    sizes = {"workspace": 350, "records": 200, "calendar": 150, "goal-previews": 100,
             "plans/previews": 100, "service-jobs": 100}
    for name in main + ["lookup", "browser"]:
        run = data[name]
        counts, tail = {}, {}
        for path, series in run["paths"].items():
            values = sorted(series["ms"])
            n = counts[path] = len(values)
            require(series["states"] == {"ok": n} and n > 0, name + " states")
            tail[path] = values[(95 * n + 99) // 100 - 1]
            require(tail[path] == series["reported_p95"], name + " percentile " + path)
        if name in main:
            require(counts == sizes and run["batches"] == 50, name + " sample sizes")
        elif name == "lookup":
            require(counts == {"search": 150, "summary": 150}, "lookup sizes")
        else:
            require(sorted(counts.values()) == [30] * 4, "Chrome sizes")
        print("E5", name, "P95 ms |", " | ".join(f"{k} {v:.3f}" for k, v in tail.items()))


def recovery(data):
    window = data["window"]
    fault, last, ready = (date(window[k]) for k in ("T0", "T1", "T2"))
    gap = (fault - last).total_seconds()
    elapsed = (ready - fault).total_seconds()
    require(gap == window["RPO_s"] and elapsed == window["RTO_s"], "recovery times")
    rows = data["ledger"]
    require([r["no"] for r in rows] == list(range(1, 7)), "ledger")
    require(all(r["http"] == 201 and date(r["confirmed"]) <= fault for r in rows), "receipts")
    require(max(date(r["confirmed"]) for r in rows if r["original_http"] == 200) == last,
            "last restored confirmation")
    require([r["after"] for r in rows] == ["restored"]*3 + ["compensated", "unresolved", "purged"],
            "dispositions")
    require([r["additional_writes"] for r in rows] == [0, 0, 0, 1, 0, 0], "compensation")
    print(f"E6 recovery | gap {gap} s | closed recovery {elapsed} s | 1 replacement")


def downloads(data):
    need = Counter((name, digest) for _, name, digest in data["expected"])
    seen = Counter((r["name"], r["sha256"]) for r in data["observed"] if not r["failure"])
    clicks = data["clicks"]
    require(need.total() == len(clicks) and all(c["trusted"] for c in clicks), "browser clicks")
    wait = (date(data["cutoff_utc"]) - date(data["finished_clicks_utc"])).total_seconds()
    require(wait >= 10 and seen <= need, "download window")
    missing = sorted(name for name, _ in (need - seen).elements())
    print(f"E7 received {seen.total()}/{need.total()} | {clicks[-1]['at']-clicks[0]['at']:g} ms "
          f"| missing {', '.join(missing)}")


def totals(data):
    back, front, browser = data["backend"], data["frontend"], data["browser"]
    covered, other = set(back["full_skipped_now_covered"]), set(back["full_still_skipped"])
    require(not covered & other and len(covered | other) == back["full"]["skipped"], "skip sets")
    unique = back["full"]["passed"] + len(covered)
    require(unique == back["passed_unique"], "distinct backend tests")
    require(front["numPassedTests"] == front["numTotalTests"], "frontend tests")
    require(all(g["passed"] for g in browser.values()), "browser checks")
    shots = sum(g["screenshots"] for g in browser.values())
    print(f"E8 backend {unique} distinct passes | frontend {front['numPassedTests']} passes "
          f"| {len(browser)} browser groups | {shots} screenshots")


def verify_sources(root, sources):
    for name, source in sources.items():
        path = root / name
        digest = hashlib.sha256()
        with path.open("rb") as f:
            for block in iter(lambda: f.read(1024 * 1024), b""):
                digest.update(block)
        require(digest.hexdigest() == source["sha256"], name)
        with ZipFile(path) as archive:
            for member, expected in source["members"].items():
                require(hashlib.sha256(archive.read(member)).hexdigest() == expected, member)
        print(f"Archive {name[:2]} and {len(source['members'])} member digests match")


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--archives", type=Path, help="optional root holding the two original R5 archives")
    root = args.parse_args().archives
    raw = Path(__file__).with_name("findings.json").read_bytes()
    require(hashlib.sha256(raw).hexdigest() ==
            "29593bbc93488e595d4b00afdbd95ba9e5645a5662d1fa6515543b3940c308f4", "extract digest")
    evidence = json.loads(raw)
    for i, check in enumerate([coverage, workbooks, extensions, continuity, timings, recovery,
                               downloads, totals], 1):
        check(evidence[f"E{i}"])
    if root is not None:
        verify_sources(root, evidence["sources"])

