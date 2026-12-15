"""SQLite backup, deletion replay and ordered account rights for the invited pilot.

Keep the latest rights/<recovery_id>.json under independent operator control.
SKILLPATH_RIGHTS_DIR can relocate this directory away from the deletion log.
Never restore that directory from the same old snapshot as the database.
"""

import argparse
import hashlib
import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from uuid import uuid4

from demo_lifecycle import affected_journal_exports, consent_preferences, remove_journal_records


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
            stream.write(_encode({'version': 2, 'recovery_id': recovery_id}))
            _sync(stream)
        _sync_directory(path.parent)
        _write_manifest(path, recovery_id, [], create=True)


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


def _recovery_id(db):
    row = db.execute('SELECT recovery_id FROM pilot_meta WHERE id = 1').fetchone()
    if row is None or not isinstance(row[0], str) or not _UUID.fullmatch(row[0]):
        raise ValueError('Database has no valid pilot recovery ID')
    return row[0]


def _read_header(stream, recovery_id):
    header = stream.readline()
    if not header.endswith(b'\n') or json.loads(header) not in (
            {'version': 1, 'recovery_id': recovery_id}, {'version': 2, 'recovery_id': recovery_id}):
        raise ValueError('Deletion ledger belongs to a different pilot database')
    return json.loads(header)['version']


def _read_deletions(path, recovery_id):
    with Path(path).open('rb') as stream:
        version = _read_header(stream, recovery_id)
        records = []
        for line in stream:
            if not line.endswith(b'\n'):
                raise ValueError('Deletion ledger has an incomplete record')
            record = json.loads(line)
            _validate_record(record)
            records.append(record)
    return version, records


def rights_manifest(path, recovery_id):
    """The confirmation record is selected by database identity, not by a supplied filename."""
    directory = Path(os.environ.get('SKILLPATH_RIGHTS_DIR') or Path(path).parent / 'rights')
    return directory / (recovery_id + '.json')


def _digest(value):
    return hashlib.sha256(_encode(value)).hexdigest()


def _write_manifest(path, recovery_id, events, *, create=False):
    # Small pilot only. Rewrite the cumulative journal by atomic replacement.
    destination = rights_manifest(path, recovery_id)
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = {'recovery_id': recovery_id, 'sequence': len(events), 'events': events}
    with TemporaryDirectory(prefix='.rights-', dir=destination.parent) as folder:
        staged = Path(folder) / 'manifest'
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0)
        with os.fdopen(os.open(staged, flags, 0o600), 'wb') as stream:
            stream.write(_encode({**payload, 'digest': _digest(payload)}))
            _sync(stream)
        if create:
            os.link(staged, destination)
        else:
            os.replace(staged, destination)
        _sync_directory(destination.parent)


def _event(events, owner, kind, **fields):
    events.append({'sequence': len(events) + 1, 'operation_id': uuid4().hex,
                   'account_id': owner, 'kind': kind, **fields})


def _migrate_live(db, path, recovery_id, records):
    """Only the authoritative pre-upgrade live database can establish the initial state."""
    events = []
    for record in records:
        _event(events, record['account_id'], 'erasure', fingerprint=_digest(record))
    for owner, body in db.execute('SELECT id,body FROM profile'):
        account = json.loads(body)['account']
        due = account.get('deletion_due_at')
        _event(events, owner, 'baseline', request_id=uuid4().hex if due else None,
               due=due, consents=consent_preferences(account))
    _write_manifest(path, recovery_id, events, create=True)


def _read_rights(db, path, *, live=False):
    recovery_id = _recovery_id(db)
    version, records = _read_deletions(path, recovery_id)
    db.execute('''CREATE TABLE IF NOT EXISTS rights_checkpoint (
        id INTEGER PRIMARY KEY CHECK(id=1), sequence INTEGER NOT NULL, digest TEXT NOT NULL
    )''')
    cursor = db.execute('SELECT sequence,digest FROM rights_checkpoint WHERE id=1').fetchone()
    manifest = rights_manifest(path, recovery_id)
    if not manifest.exists():
        if not (live and version == 1 and cursor is None):
            raise ValueError('Missing account rights manifest. Verify the latest independent copy.')
        _migrate_live(db, path, recovery_id, records)
    data = json.loads(manifest.read_bytes())
    if not isinstance(data, dict) or not isinstance(data.get('events'), list):
        raise ValueError('Invalid account rights manifest')
    events = data['events']
    digest = data.pop('digest', None)
    if (data.get('recovery_id') != recovery_id or data.get('sequence') != len(events)
            or _digest(data) != digest):
        raise ValueError('Invalid account rights sequence or checksum')
    if cursor is None and version == 2 and events:
        raise ValueError('Account rights checkpoint missing from database')
    if cursor and (cursor[0] > len(events) or cursor[1] != _digest(events[:cursor[0]])):
        raise ValueError('Account rights history is older than or inconsistent with the database')
    if [e['fingerprint'] for e in events if e['kind'] == 'erasure'] != [_digest(row) for row in records]:
        raise ValueError('Deletion log and confirmed account rights do not match')
    return records, events, cursor


def _checkpoint(db, events):
    db.execute('INSERT OR REPLACE INTO rights_checkpoint VALUES(1,?,?)', (len(events), _digest(events)))


def record_right(db, path, owner, kind, now, *, journal_ids=(), export_ids=(), **fields):
    """Durable intent precedes the caller's transaction. No implicit rebase after a crash."""
    with _LEDGER_LOCK:
        _, events, cursor = _read_rights(db, path)
        if not cursor or cursor[0] != len(events):
            raise ValueError('Unapplied account changes require a verified restart')
        if kind == 'reserve' and any(e['account_id'] == owner for e in events):
            raise ValueError('Account number already reserved')
        record = None
        if kind in ('account', 'journals'):
            record = {'kind': kind, 'account_id': owner, 'at': now.isoformat(),
                      'journal_ids': sorted(set(journal_ids)), 'export_ids': sorted(set(export_ids))}
            _validate_record(record)
            _event(events, owner, 'erasure', fingerprint=_digest(record), at=now.isoformat(), **fields)
        else:
            _event(events, owner, kind, at=now.isoformat(), **fields)
        _project_rights(events)
        if record is not None:
            with Path(path).open('ab') as stream:
                stream.write(_encode(record))
                _sync(stream)
        _write_manifest(path, _recovery_id(db), events)
        _checkpoint(db, events)


def _project_rights(events):
    seen, states = set(), {}
    for sequence, event in enumerate(events, 1):
        kind, owner, op = event['kind'], event['account_id'], event['operation_id']
        if (event['sequence'] != sequence or not _UUID.fullmatch(op) or op in seen
                or type(owner) is not int or not 0 < owner < 2**63):
            raise ValueError('Invalid account operation order')
        seen.add(op)
        if kind == 'reserve':
            continue
        if kind == 'erasure':
            state = states.get(owner, {})
            if 'request_id' in event and (not event['request_id']
                    or state.get('deletion_request_id') != event['request_id']
                    or datetime.fromisoformat(event['at']) < datetime.fromisoformat(state['deletion_due_at'])):
                raise ValueError('Cannot clear an unconfirmed deletion request')
            continue
        state = states.setdefault(owner, {})
        if kind in ('request', 'baseline'):
            request, due = event['request_id'], event['due']
            if kind == 'request' and (state.get('deletion_request_id') or not due or
                    datetime.fromisoformat(due) != datetime.fromisoformat(event['at']) + timedelta(days=7)):
                raise ValueError('Invalid account deletion request')
            if bool(request) != bool(due) or (request and not _UUID.fullmatch(request)):
                raise ValueError('Invalid account deletion identity')
            state.update(status='pending_deletion' if due else 'active', deletion_due_at=due,
                         deletion_request_id=request)
        elif kind == 'cancel':
            if event['request_id'] != state.get('deletion_request_id') or not event['request_id']:
                raise ValueError('Cancellation does not identify the current request')
            state.update(status='active', deletion_due_at=None, deletion_request_id=None, prior_cancellation=True)
        elif kind != 'consent':
            raise ValueError('Unknown account operation')
        if kind in ('consent', 'baseline'):
            flags = event['consents']
            if set(flags) != {'plan', 'journal'} or any(type(v) is not bool for v in flags.values()):
                raise ValueError('Unverified account consent')
            state.update(consents=flags, ai_consent=all(flags.values()))
    return states


def erase_account(db, account_id):
    db.execute('DELETE FROM archives WHERE account_id = ?', (account_id,))
    db.execute('DELETE FROM pilot_sessions WHERE account_id = ?', (account_id,))
    db.execute('DELETE FROM profile WHERE id = ?', (account_id,))
    return db.execute('DELETE FROM pilot_accounts WHERE id = ?', (account_id,)).rowcount


def _verify_assignments(db, path, events, cursor, live):
    """Keep an invitation's identity stable even when two backups are restored out of order."""
    db.execute("""CREATE TABLE IF NOT EXISTS pilot_assignment (
        account_id INTEGER PRIMARY KEY REFERENCES pilot_accounts(id) ON DELETE CASCADE,
        assignment TEXT NOT NULL UNIQUE
    )""")
    # Before assignment IDs existed the per-registration random value was the only
    # stable discriminator between two database branches. Keep only a scoped digest
    # for those invitations. No names, credentials or raw values enter the journal.
    def legacy_identity(owner):
        nonce = db.execute('SELECT hex(salt) FROM pilot_accounts WHERE id=?', (owner,)).fetchone()[0]
        if not _UUID.fullmatch(nonce.lower()):
            raise ValueError('Unverified legacy registration')
        return _digest(['legacy-registration-v1', _recovery_id(db), owner, nonce])[:32]

    legacy = set()
    known = {}
    for event in events:
        if event['kind'] != 'reserve':
            continue
        owner, key = event['account_id'], event.get('assignment')
        if owner in known or not isinstance(key, str) or not _UUID.fullmatch(key) or key in known.values():
            raise ValueError('Inconsistent account assignment history')
        known[owner] = key
        if event.get('legacy_binding') is True:
            legacy.add(owner)
    before = len(events)
    current = db.execute("""SELECT a.id, s.assignment FROM pilot_accounts a
                            LEFT JOIN pilot_assignment s ON s.account_id=a.id""").fetchall()
    if set(i for i, _ in current) != {r[0] for r in db.execute('SELECT id FROM profile')}:
        raise ValueError('Incomplete account snapshot')
    for owner, key in current:
        if owner in known:
            if key is None and owner in legacy and legacy_identity(owner) == known[owner]:
                db.execute('INSERT INTO pilot_assignment VALUES (?, ?)', (owner, known[owner]))
            elif key != known[owner]:
                raise ValueError('Account assignment differs from the verified record')
        elif key or not live or known or (cursor and cursor[0] != before):
            # Only bootstrap an intact, pre-upgrade authoritative live database.
            # Never infer ownership for an old, unbound backup or a partial registry.
            raise ValueError('Account assignments require a verified live migration')
        else:
            assignment = legacy_identity(owner)
            db.execute('INSERT INTO pilot_assignment VALUES (?, ?)', (owner, assignment))
            _event(events, owner, 'reserve', assignment=assignment, legacy_binding=True)
    if len(events) > before:
        _write_manifest(path, _recovery_id(db), events)


def _reserve_account_ids(db, records):
    highwater = max((record['account_id'] for record in records), default=0)
    if not highwater:
        return
    row = db.execute("SELECT seq FROM sqlite_sequence WHERE name = 'pilot_accounts'").fetchone()
    if row is None:
        db.execute("INSERT INTO sqlite_sequence(name, seq) VALUES ('pilot_accounts', ?)", (highwater,))
    elif row[0] < highwater:
        db.execute("UPDATE sqlite_sequence SET seq = ? WHERE name = 'pilot_accounts'", (highwater,))


def replay_deletions(db, path, *, live=False):
    """Replay the independent ledger in the caller's write transaction."""
    with _LEDGER_LOCK:
        records, events, cursor = _read_rights(db, path, live=live)
        states = _project_rights(events)
        _verify_assignments(db, path, events, cursor, live)
    if cursor and cursor[0] < len(events):
        # An interrupted rights change (or a restored snapshot) is never a
        # basis for preserving an old session. Normal restarts keep sessions.
        db.execute('DELETE FROM pilot_sessions')
    # A deleted account may have been created after this backup. Its ID stays reserved.
    _reserve_account_ids(db, events)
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
    for owner, state in states.items():
        row = db.execute('SELECT body FROM profile WHERE id=?', (owner,)).fetchone()
        if row is not None:
            data = json.loads(row[0])
            data['account'].update(state)
            db.execute('UPDATE profile SET body = ? WHERE id = ?', (
                json.dumps(data, ensure_ascii=False, separators=(',', ':')), owner))
    _checkpoint(db, events)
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
