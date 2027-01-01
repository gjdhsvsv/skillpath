"""Verify the course distribution offline. Optionally cross-check the frozen R5 ZIP."""

import argparse
import csv
import io
from hashlib import sha256
from pathlib import Path
from zipfile import BadZipFile, ZipFile

HERE = Path(__file__).resolve().parent
PREFIX = "skillpath-srs/"
EDIT = "backend/app/backup.py"
LINE = br'DOCKER = str(Path.home() / r"AppData\Local\Programs\DockerDesktop\resources\bin\docker.exe")' + b"\n"
REMAINDER = "25e8f4c51206cfbd3b84774125d858dabe467da4c3dbddfb9979f50a1d9b4307"
ORIGINAL_LINE = "e692c48af93057e2f3c01a1b871bedc77b4b1dc79b157c56354f7a9d34f7dfab"
ORIGINAL = "b5e3bc29e78640b2f47f4140ee6c0a9d05d30d109064e56f9665e34505339fdf"
SOURCE = "9fc029953518f9f08b9c21210b6d95f5ce74cba07e94e38029d1fea38b8ad570"


NAVIGATION = {
    "frontend/src/App.vue",
    "frontend/src/AppShell.vue",
    "frontend/src/DiscoveryHome.vue",
    "frontend/src/main.ts",
    "frontend/src/store.test.ts",
    "frontend/src/store.ts",
    "frontend/src/style.css",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def checked(path, digest):
    data = path.read_bytes()
    require(sha256(data).hexdigest() == digest, f"Unexpected SHA-256 for {path.name}")
    return data


def manifest(name, digest):
    rows = list(csv.DictReader(io.StringIO(checked(HERE / name, digest).decode("utf-8-sig"))))
    files = {r["File"]: (int(r["Bytes"]), r["SHA256"].lower()) for r in rows}
    require(len(files) == len(rows) == 472, f"Unexpected entries in {name}")
    return files


def inspect_zip(path, digest, files, *, original=False):
    with ZipFile(io.BytesIO(checked(path, digest))) as archive:
        names = archive.namelist()
        expected = {PREFIX + p for p in files}
        require(len(names) == len(set(names)), "Duplicate ZIP entry")
        require(expected <= set(names), "Missing application input")
        if not original:
            require(set(names) == expected, "Unexpected ZIP entry")
        for p, expected_hash in files.items():
            data = archive.read(PREFIX + p)
            require((len(data), sha256(data).hexdigest()) == expected_hash, f"Mismatch in {p}")
            if p == EDIT:
                lines = data.splitlines(keepends=True)
                changed = lines.pop(36)
                require(sha256(b"".join(lines)).hexdigest() == REMAINDER, "Other lines changed")
                if original:
                    require(sha256(changed).hexdigest() == ORIGINAL_LINE, "Original line differed")
                else:
                    require(changed == LINE, "Unexpected Docker path expression")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--original", type=Path, help="Also verify the locally held original ZIP")
    args = cli.parse_args()
    old = manifest("application-inputs.csv", "6c93a620db2cda8a3c5372ab94d6be615583ceaaa8e581434b997e9e20ed0331")
    new = manifest("package-files.csv", "5b46eca07c46d79c81f233b213b9733faff032d1e3ed0123c8970bdd6b663eec")
    require(old.keys() == new.keys(), "Application input paths changed")
    require({p for p in old if new[p] != old[p]} == NAVIGATION | {EDIT}, "Unexpected file changes")
    inspect_zip(HERE / "SkillPath-R5-source.zip", SOURCE, new)
    print("Course ZIP verified. 464 original inputs match. Seven frontend files and backup.py line 37 differ.")
    if args.original:
        inspect_zip(args.original, ORIGINAL, old, original=True)
        print("Original ZIP also verified. All 472 original application inputs match.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, BadZipFile, ValueError) as error:
        raise SystemExit(str(error)) from None
