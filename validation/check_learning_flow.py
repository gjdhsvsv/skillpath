"""Run the 5 local regression suites without modifying saved profiles or stored reports."""
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
SUITES = ("check_phase3_poc", "check_plan_pairing", "check_report_decisions",
          "check_profile_boundaries", "check_demo_api")


def main():
    failed = []
    for suite in SUITES:
        run = subprocess.run([sys.executable, "-B", "-X", "utf8", str(HERE / (suite + ".py"))],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf8")
        if run.returncode:
            failed.append(suite)
            print(run.stdout, file=sys.stderr)
        else:
            count = next(line for line in run.stdout.splitlines() if line.startswith("Ran "))
            print(f"{suite}: {count} OK", flush=True)
    if failed:
        sys.exit("Failed: " + ", ".join(failed))
    print("All five local suites passed. Temporary SQLite and synthetic events only.")


if __name__ == "__main__":
    main()
