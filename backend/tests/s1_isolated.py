"""Run backend tests in a disposable PostgreSQL cluster, never the configured app DB."""

import argparse
import os
import secrets
import socket
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import psycopg


@contextmanager
def cluster(bindir: Path) -> Iterator[tuple[int, Path]]:
    bindir = bindir.resolve(strict=True)
    if not all(
        (bindir / (n + (".exe" if os.name == "nt" else ""))).is_file()
        for n in ("pg_ctl", "initdb", "postgres")
    ):
        raise RuntimeError("Specify a PostgreSQL bin directory.")
    # This directory is allocated here rather than accepted from the caller.
    with tempfile.TemporaryDirectory(prefix="skillpath-s1-") as name:
        root = Path(name).resolve()
        data = root / "data"
        credentials = root / ".skillpath" / "skillpath-test"
        credentials.mkdir(parents=True, mode=0o700)
        for key in ["pg_admin", "db_password"]:
            file = credentials / key
            file.write_text(secrets.token_urlsafe(32), encoding="ascii")
            file.chmod(0o600)
        child = {k: v for k, v in os.environ.items() if not k.upper().startswith("PG")}
        port = 55434
        while port in (55432, 55433, 55434):
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]

        def pg(name: str, *args: str) -> None:
            subprocess.run(
                [str(bindir / name), "-D", str(data), *args],
                check=True,
                env=child,
                stdout=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )

        pg(
            "initdb",
            "-A",
            "scram-sha-256",
            "-U",
            "postgres",
            "--encoding=UTF8",
            "--locale=C",
            "--pwfile=" + str(credentials / "pg_admin"),
        )
        pg(
            "pg_ctl",
            "-l",
            str(root / "lab.log"),
            "-w",
            "-o",
            f"-h 127.0.0.1 -p {port} -c timezone=UTC",
            "start",
        )
        try:
            with psycopg.connect(
                host="127.0.0.1",
                user="postgres",
                dbname="postgres",
                port=port,
                password=(credentials / "pg_admin").read_text("ascii"),
                autocommit=True,
            ) as conn:
                actual = conn.execute("SHOW data_directory").fetchone()
                if not actual or Path(actual[0]).resolve() != data:
                    raise RuntimeError("Unexpected PostgreSQL cluster")
                conn.execute("CREATE DATABASE skillpath_test")
            yield port, root
        finally:
            pg("pg_ctl", "-m", "fast", "-w", "stop")


def setup(port: int, root: Path) -> None:
    for key in list(os.environ):
        if key.upper().startswith(("PG", "SP_")) or key == "APP_ENV":
            del os.environ[key]
    os.environ.update(USERPROFILE=str(root), HOME=str(root))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from app.config import ENVIRONMENTS, Settings

    ENVIRONMENTS["test"] = ("skillpath-test", port)
    target = root / ".skillpath" / "skillpath-test"
    env = root / ".env.test"
    env.write_text(
        f"APP_ENV=test\nDB_HOST=127.0.0.1\nDB_PORT={port}\nDB_NAME=skillpath_test\n"
        "DB_USER=skillpath_app\nCOMPOSE_PROJECT_NAME=skillpath-test\n"
        "SITE_ORIGIN=http://127.0.0.1:5173\n"
        f"DB_PASSWORD_FILE={target.as_posix()}/db_password\n"
        f"PG_ADMIN_FILE={target.as_posix()}/pg_admin\n",
        encoding="utf-8",
    )
    os.environ["SP_ENV_FILE"] = str(env)
    s = Settings.load()
    if s.directory != target or s.environment != "test" or s.port != port:
        raise RuntimeError("Refusing to run outside the temporary cluster.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, required=True)
    opts, args = parser.parse_known_args()
    if not args:
        args = ["tests", "-k", "test_s1_"]
    with cluster(opts.bin) as (port, root):
        setup(port, root)
        import pytest

        return int(pytest.main(["-p", "no:cacheprovider", *args]))


if __name__ == "__main__":
    sys.exit(main())
