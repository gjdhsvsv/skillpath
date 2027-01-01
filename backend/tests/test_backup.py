"""Offline checks for backup boundaries. No database, Docker or local secrets required."""

import hashlib
import io
import re
import secrets
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app import backup as b
from app.config import ROOT, Settings
from app.privacy_cleanup import Event
from app.privacy_maintenance import Manifest, encode


def random_db() -> str:
    return b.PREFIX + uuid4().hex


def sample() -> tuple[bytes, b.Header, bytes]:
    data = b"PGDMP" + bytes(range(256)) + b"\x00\r\n\x1a\xffsynthetic-content"
    header = b.Header(
        source=random_db(),
        installation=uuid4(),
        batch=uuid4(),
        size=len(data),
        digest=hashlib.sha256(data).hexdigest(),
        inventory=b.Inventory(
            revision=b.REVISION,
            structure="a" * 64,
            counts=dict.fromkeys(b.TABLES, 0),
            sequences=dict.fromkeys(b.SEQUENCES, (1, False)),
        ),
    )
    return data, header, AESGCM.generate_key(bit_length=256)


def test_inventory_matches_this_release():
    names = {"alembic_version"}
    sequences = set()
    for path in (ROOT / "backend/migrations/versions").glob("*.py"):
        upgrade = path.read_text(encoding="utf-8").split("def downgrade")[0]
        for table, body in re.findall(r"CREATE TABLE (\w+) \((.*?)\n\s*\);?", upgrade, re.S):
            names.add(table)
            for column in re.findall(r"(\w+) bigint GENERATED ALWAYS AS IDENTITY", body):
                sequences.add(f"{table}_{column}_seq")
    assert names == b.TABLES
    assert sequences == b.SEQUENCES


@pytest.mark.parametrize(
    "database",
    [
        "postgres",
        "skillpath_test",
        "skillpath_prod",
        "skillpath_demo_v01",
        "skillpath_dev",
        b.PREFIX + "0" * 32,
        random_db() + "_old",
        random_db() + "\n",
        random_db() + ";",
        "postgres://localhost/foo",
    ],
)
def test_refuse_database_before_connect_or_dump(database: str, tmp_path: Path):
    settings = Settings("test", database, 55434, tmp_path, "http://127.0.0.1")
    with patch.object(Settings, "engine") as engine, patch.object(b.subprocess, "Popen") as popen:
        with pytest.raises(b.Refused), b.admin(settings):
            pytest.fail("不应进入连接上下文")
        with pytest.raises(b.Refused):
            b._dump(database, "synthetic")
        engine.assert_not_called()
        popen.assert_not_called()


@pytest.mark.parametrize("environment,port", [("prod", 55434), ("demo", 55432), ("test", 55433)])
def test_maintenance_rejects_wrong_cluster(environment, port, tmp_path):
    with (
        patch.object(Settings, "engine") as engine,
        pytest.raises(b.Refused),
        b.fresh(Settings(environment, "postgres", port, tmp_path, "http://127.0.0.1")),
    ):
        pytest.fail("不应新建数据库")
    engine.assert_not_called()


def test_cli_never_echoes_arbitrary_arguments(capsys):
    with patch.object(b, "cluster") as cluster:
        for args in (
            ["restore", "--installation", "private-marker"],
            ["restore", "--source", random_db(), "--installation", str(uuid4()), "--isolated"],
            ["backup", "--source", random_db(), "--installation", str(uuid4())],
            [
                "restore",
                "--source",
                random_db(),
                "--installation",
                str(uuid4()),
                "--target",
                "private-marker",
            ],
        ):
            with pytest.raises(b.Refused) as failure:
                b.main(args)
            assert "private-marker" not in str(failure.value)
        cluster.assert_not_called()
    captured = capsys.readouterr()
    assert not captured.out and not captured.err


def test_binary_roundtrip_random_nonce_and_source_binding():
    data, h, key = sample()
    a, batch = b.seal(data, h, key), b.seal(data, h, key)
    assert a != batch and a.startswith(b.MAGIC)
    assert all(value not in a for value in (data, key, h.source.encode(), b"synthetic-content"))
    restored, plain = b.unseal(a, key, h.source, h.installation, h.batch)
    assert restored == h
    assert hashlib.sha256(plain).hexdigest() == h.digest
    for bad in (a[:-1], a + b"x", a[1:], a[:20], a[:-1] + bytes([a[-1] ^ 1])):
        with pytest.raises(b.Refused):
            b.unseal(bad, key, h.source, h.installation, h.batch)
    for secret, source, installation, archive in (
        (key[:16], h.source, h.installation, h.batch),
        (secrets.token_bytes(32), h.source, h.installation, h.batch),
        (key, random_db(), h.installation, h.batch),
        (key, h.source, uuid4(), h.batch),
        (key, h.source, h.installation, uuid4()),
    ):
        with pytest.raises(b.Refused):
            b.unseal(a, secret, source, installation, archive)


def test_valid_authentication_alone_does_not_replace_structure_checks():
    data, h, key = sample()
    for change in (
        {"size": h.size - 1},
        {"digest": "0" * 64},
        {"inventory": h.inventory.model_copy(update={"revision": "other"})},
        {"inventory": h.inventory.model_copy(update={"counts": {"users": 1}})},
        {"inventory": h.inventory.model_copy(update={"sequences": {}})},
    ):
        bad = b.seal(data, h.model_copy(update=change), key)
        with pytest.raises(b.Refused):
            b.unseal(bad, key, h.source, h.installation, h.batch)


def test_dump_cap_terminates_pipe_before_a_full_materialization(monkeypatch):
    monkeypatch.setattr(b, "MAX_DUMP", 64)
    p = MagicMock()
    p.__enter__.return_value = p
    p.stdout = io.BytesIO(b"PGDMP" + bytes(1000))
    p.poll.return_value = None
    with (
        patch.object(b.subprocess, "Popen", return_value=p) as start,
        pytest.raises(b.Refused, match="上限"),
    ):
        b._dump(random_db(), "snapshot")
    assert p.stdout.tell() == 65
    p.kill.assert_called_once()
    cmd = start.call_args.args[0]
    assert cmd[: len(b.COMPOSE) + 4] == [*b.COMPOSE, "exec", "-T", "db", "pg_dump"]
    assert {"-Fc", "--no-owner", "--no-acl", "-w"}.issubset(cmd)
    assert start.call_args.kwargs["stderr"] == b.subprocess.DEVNULL
    data, h, key = sample()
    with pytest.raises(b.Refused, match="上限"):
        b.seal(data, h, key)


def test_private_storage_is_separate_and_never_replaces_a_batch(tmp_path: Path):
    source = random_db()
    for store in (
        b.Store(tmp_path, tmp_path),
        b.Store(tmp_path / "archives", tmp_path),
        b.Store(tmp_path, tmp_path / "keys"),
        b.Store(ROOT / "untrusted", tmp_path),
    ):
        with pytest.raises(b.Refused):
            store.locations(source)
    path = tmp_path / "batch"
    b._write(path, b"first")
    with pytest.raises(FileExistsError):
        b._write(path, b"replacement")
    assert b._read(path, 5) == b"first"
    with pytest.raises(b.Refused):
        b._read(path, 4)


def test_latest_requires_signed_source_installation_and_external_receipt(tmp_path: Path):
    source = random_db()
    store = b.Store(tmp_path / "archive", tmp_path / "control")
    folder = store.protected / source / "privacy"
    for path in (store.archives, store.protected, store.protected / source, folder):
        path.mkdir(mode=0o700)
    msg = Manifest(database=source, installation=uuid4(), events=[])
    key = secrets.token_bytes(32)
    signed = encode(msg, key)
    digest = hashlib.sha256(signed).hexdigest()
    b._write(folder / "integrity.key", key)
    with pytest.raises((b.Refused, OSError)):
        store.latest(source, msg.installation, digest)
    path = folder / "decisions.signed"
    b._write(path, signed)
    assert store.latest(source, msg.installation, digest) == msg
    with pytest.raises(b.Refused):
        store.latest(source, msg.installation, "0" * 64)
    with pytest.raises(ValueError):
        store.latest(source, uuid4(), digest)
    tampered = signed[:-1] + bytes([signed[-1] ^ 1])
    other = encode(msg.model_copy(update={"database": random_db()}), key)
    for packet in (tampered, other):
        path.write_bytes(packet)
        with pytest.raises(ValueError):
            store.latest(source, msg.installation, hashlib.sha256(packet).hexdigest())


def test_preexisting_local_history_must_be_an_exact_ordered_prefix():
    subject = uuid4()
    events = [
        Event(
            subject=subject,
            event_id=uuid4(),
            action=action,
            kind=None,
            object_id=None,
            effective_at=datetime.now(UTC),
        )
        for action in ("close", "reverse")
    ]
    db = MagicMock()
    with patch.object(b, "decisions", return_value=events):
        for incomplete in (events[:1], events[::-1], events[1:]):
            manifest = Manifest(database=random_db(), installation=uuid4(), events=incomplete)
            with pytest.raises(b.Refused, match="非连续"):
                b._replay(db, manifest)
        db.execute.assert_not_called()


@pytest.mark.parametrize("states", [[True], [False, False]])
def test_restore_refuses_other_clients_or_runtime_connect(states):
    db = MagicMock()
    db.scalar.side_effect = states
    with pytest.raises(b.Refused):
        b.quiet(db, sealed=True)


def test_directory_list_must_match_source_version_data_and_owners():
    _, header, _ = sample()
    rows = [
        f"; dbname: {header.source}",
        "; Format: CUSTOM",
        "; Dumped from database version: 17.12",
        "; Dumped by pg_dump version: 17.12",
    ]
    for kind, expected in (
        ("TABLE", b.TABLES),
        ("TABLE DATA", b.TABLES),
        ("SEQUENCE", b.SEQUENCES),
        ("SEQUENCE SET", b.SEQUENCES),
    ):
        for item in sorted(expected):
            rows.append(f"{len(rows)}; 0 0 {kind} public {item} postgres")
    toc = "\n".join(rows)
    b._toc(toc.encode(), header)
    for incomplete in (
        toc.replace(header.source, random_db()),
        toc.replace("17.12", "16.4"),
        toc.replace("CUSTOM", "PLAIN"),
        toc.replace(" public users postgres", " public users other"),
        "\n".join(rows[:-1]),
        toc + "\n" + rows[6],
        toc + "\n1; 0 0 TABLE outside unknown postgres",
    ):
        with pytest.raises(b.Refused):
            b._toc(incomplete.encode(), header)
