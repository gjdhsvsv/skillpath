"""SQLite backup and deletion replay for the local multi-account pilot."""

import argparse
import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from demo_lifecycle import affected_journal_exports, remove_journal_records


_LEDGER_LOCK = Lock()
_UUID = re.compile(r'[0-9a-f]{32}')
_JOURNAL_ID = re.compile(r'(?:[0-9a-f]{32}|sample-log-[0-9]+)')


def _encode(record):
    return (json.dumps(record, ensure_ascii=True, separators=(',', ':')) + '\n').encode('ascii')


def _sync(stream):
    stream.flush()
    os.fsync(stream.fileno())


def _sync_directory(path):
    if os.name == 'posix':
        descriptor = os.open(path, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def initialize_ledger(path, recovery_id):
    """Create a ledger once, before the pilot database has accepted accounts."""
    if not _UUID.fullmatch(recovery_id):
        raise ValueError('Invalid recovery ID')
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0)
    with _LEDGER_LOCK:
        descriptor = os.open(path, flags, 0o600)
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(_encode({'version': 1, 'recovery_id': recovery_id}))
            _sync(stream)
        _sync_directory(path.parent)


def _validate_record(record):
    required = {'kind', 'account_id', 'at', 'journal_ids', 'export_ids'}
    if not isinstance(record, dict) or set(record) != required:
        raise ValueError('Invalid deletion record fields')
    account_id = record['account_id']
    if type(account_id) is not int or not 0 < account_id < 2**63:
        raise ValueError('Invalid deletion account ID')
    at = record['at']
    if not isinstance(at, str) or datetime.fromisoformat(at).utcoffset() is None:
        raise ValueError('Invalid deletion timestamp')
    for name, pattern in (('journal_ids', _JOURNAL_ID), ('export_ids', _UUID)):
        values = record[name]
        if not isinstance(values, list) or any(not isinstance(value, str) or not pattern.fullmatch(value)
                                                for value in values):
            raise ValueError('Invalid deletion object IDs')
    if record['kind'] == 'journals' and record['journal_ids']:
        return
    if record['kind'] == 'account' and not record['journal_ids'] and not record['export_ids']:
        return
    raise ValueError('Invalid deletion kind or scope')


def record_deletion(path, *, account_id, kind, now, journal_ids=(), export_ids=(), recovery_id=None):
    """Sync an authorized erasure intent before committing the SQLite write."""
    record = {'kind': kind, 'account_id': account_id, 'at': now.isoformat(),
              'journal_ids': sorted(set(journal_ids)), 'export_ids': sorted(set(export_ids))}
    _validate_record(record)
    with _LEDGER_LOCK, Path(path).open('r+b') as stream:
        if recovery_id is not None:
            _read_header(stream, recovery_id)
        stream.seek(-1, os.SEEK_END)
        if stream.read(1) != b'\n':
            raise ValueError('Deletion ledger has an incomplete record')
        stream.write(_encode(record))
        _sync(stream)


def _recovery_id(db):
    row = db.execute('SELECT recovery_id FROM pilot_meta WHERE id = 1').fetchone()
    if row is None or not isinstance(row[0], str) or not _UUID.fullmatch(row[0]):
        raise ValueError('Database has no valid pilot recovery ID')
    return row[0]


def _read_header(stream, recovery_id):
    header = stream.readline()
    if not header.endswith(b'\n') or json.loads(header) != {'version': 1, 'recovery_id': recovery_id}:
        raise ValueError('Deletion ledger belongs to a different pilot database')


def _read_deletions(path, recovery_id):
    with _LEDGER_LOCK, Path(path).open('rb') as stream:
        _read_header(stream, recovery_id)
        records = []
        for line in stream:
            if not line.endswith(b'\n'):
                raise ValueError('Deletion ledger has an incomplete record')
            record = json.loads(line)
            _validate_record(record)
            records.append(record)
    return records


def erase_account(db, account_id):
    db.execute('DELETE FROM archives WHERE account_id = ?', (account_id,))
    db.execute('DELETE FROM pilot_sessions WHERE account_id = ?', (account_id,))
    db.execute('DELETE FROM profile WHERE id = ?', (account_id,))
    return db.execute('DELETE FROM pilot_accounts WHERE id = ?', (account_id,)).rowcount


def _reserve_account_ids(db, records):
    highwater = max((record['account_id'] for record in records), default=0)
    if not highwater:
        return
    row = db.execute("SELECT seq FROM sqlite_sequence WHERE name = 'pilot_accounts'").fetchone()
    if row is None:
        db.execute("INSERT INTO sqlite_sequence(name, seq) VALUES ('pilot_accounts', ?)", (highwater,))
    elif row[0] < highwater:
        db.execute("UPDATE sqlite_sequence SET seq = ? WHERE name = 'pilot_accounts'", (highwater,))


def replay_deletions(db, path):
    """Replay the independent ledger in the caller's write transaction."""
    records = _read_deletions(path, _recovery_id(db))
    # A deleted account may have been created after this backup. Its ID stays reserved.
    _reserve_account_ids(db, records)
    applied = {'records': len(records), 'accounts_removed': 0, 'journals_removed': 0, 'exports_invalidated': 0}
    for record in records:
        account_id = record['account_id']
        if record['kind'] == 'account':
            applied['accounts_removed'] += erase_account(db, account_id)
            continue

        row = db.execute('SELECT body FROM profile WHERE id = ?', (account_id,)).fetchone()
        if row is None:
            continue
        data = json.loads(row[0])
        ids = set(record['journal_ids'])
        export_ids = set(record['export_ids']).union(affected_journal_exports(data, ids))
        previous_exports = len(data['exports'])
        removed = remove_journal_records(data, ids, export_ids)
        invalidated = previous_exports - len(data['exports'])
        if removed or invalidated:
            body = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
            db.execute('UPDATE profile SET body = ? WHERE id = ?', (body, account_id))
        db.executemany('DELETE FROM archives WHERE account_id = ? AND id = ?',
                       [(account_id, key) for key in sorted(export_ids)])
        applied['journals_removed'] += removed
        applied['exports_invalidated'] += invalidated
    return applied


def _new_database(source, destination, *, deletion_log=None):
    source, destination = Path(source), Path(destination)
    for suffix in ('', '-wal', '-shm', '-journal'):
        candidate = destination.with_name(destination.name + suffix)
        if candidate.exists() or candidate.is_symlink():
            raise FileExistsError(candidate)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='.skillpath-recovery-', dir=destination.parent) as directory:
        staged = Path(directory) / 'staged.sqlite'
        uri = source.resolve().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True)) as origin, closing(sqlite3.connect(staged)) as copy:
            origin.backup(copy)
            copy.execute('PRAGMA journal_mode = DELETE')
            copy.execute('PRAGMA foreign_keys = ON')
            copy.execute('PRAGMA secure_delete = ON')
            _recovery_id(copy)
            applied = None
            if deletion_log is not None:
                with copy:
                    copy.execute('BEGIN IMMEDIATE')
                    applied = replay_deletions(copy, deletion_log)
                    # Session revocations since the backup cannot be reconstructed from account data.
                    copy.execute('DELETE FROM pilot_sessions')
            if copy.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                raise ValueError('SQLite integrity check failed')
            if copy.execute('PRAGMA foreign_key_check').fetchone() is not None:
                raise ValueError('SQLite foreign key check failed')
        # Publish only the completed database and fail if another file claimed the target.
        os.link(staged, destination)
        _sync_directory(destination.parent)
    return applied


def backup_database(source, destination):
    """Write a consistent SQLite backup to an unused destination."""
    _new_database(source, destination)


def restore_database(backup, destination, deletion_log):
    """Restore offline to a new path, applying all known erasures before publication."""
    if deletion_log is None:
        raise ValueError('Restore requires the latest independent deletion ledger')
    return _new_database(backup, destination, deletion_log=deletion_log)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    backup = commands.add_parser('backup')
    backup.add_argument('source')
    backup.add_argument('destination')
    restore = commands.add_parser('restore')
    restore.add_argument('backup')
    restore.add_argument('destination')
    restore.add_argument('--deletion-log', required=True)
    args = parser.parse_args()
    if args.action == 'backup':
        backup_database(args.source, args.destination)
        print('SQLite backup complete.')
    else:
        print(json.dumps(restore_database(args.backup, args.destination, args.deletion_log)))


if __name__ == '__main__':
    main()
