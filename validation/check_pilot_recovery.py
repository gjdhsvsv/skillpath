"""Exercise multi-account recovery with actual HTTP deletes and a pre-delete SQLite backup."""

import argparse
import hashlib
import io
import json
import sqlite3
import sys
from contextlib import closing, contextmanager
from copy import copy
from datetime import datetime, timedelta
from http.cookiejar import CookieJar
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'design'))
from demo_server import DemoApp, DemoHandler, DemoServer
from pilot_recovery import backup_database, initialize_ledger, restore_database


PASSWORD = 'synthetic-recovery-passphrase'
JOURNAL_PRIVATE = '合成待删日志与停止边界'
JOURNAL_RETAINED = '合成保留日志'
JOURNAL_OTHER = '合成待到期档案日志'


class Client:
    def __init__(self, base):
        self.base = base
        self.cookies = CookieJar()
        self.opener = build_opener(HTTPCookieProcessor(self.cookies))

    def copy_session(self):
        copied = Client(self.base)
        for cookie in self.cookies:
            copied.cookies.set_cookie(copy(cookie))
        assert list(copied.cookies), 'No active session cookie to copy'
        return copied

    def request(self, method, path, body=None, *, status=200, binary=False):
        payload = json.dumps(body).encode('utf-8') if body is not None else None
        request = Request(self.base + '/api/' + path, data=payload, method=method,
                          headers={'Content-Type': 'application/json'})
        try:
            response = self.opener.open(request, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            content = response.read()
            if response.code != status:
                raise AssertionError(f'{method} {path} expected {status}, got {response.code}')
        if binary:
            return content
        return json.loads(content) if content else None

    def login(self, username, *, status=200):
        return self.request('POST', 'session', {'username': username, 'password': PASSWORD}, status=status)

    def journal(self, text, *, confirmed=False):
        state = self.request('POST', 'journals', {'text': text, 'topic_ids': ['K10']})
        key = next(row['id'] for row in state['logs'] if row['text'] == text)
        if confirmed:
            self.request('PATCH', f'journals/{key}/tags', {'topic_ids': ['K10']})
        return key

    def ready_export(self, app):
        key = self.request('POST', 'exports', {}, status=202)['id']
        app.tick()
        assert self.request('GET', f'exports/{key}')['status'] == 'ready'
        return key

    def export_journal_ids(self, key):
        archive_bytes = self.request('GET', f'exports/{key}/download', binary=True)
        with ZipFile(io.BytesIO(archive_bytes)) as archive:
            document = json.loads(archive.read('skillpath.json'))
        return {row['id'] for row in document['journals']}


@contextmanager
def serve(app):
    with DemoServer(('127.0.0.1', 0), app) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_address[1]}'
        finally:
            server.shutdown()
            thread.join(timeout=5)


def prior_month(state):
    return next(row for row in state['report_history'] if row['month'] == '2026-11')


def check_unpublished(backup, destination, log, expected_error):
    try:
        restore_database(backup, destination, log)
    except expected_error:
        assert not destination.exists()
    else:
        raise AssertionError('Restore published a database with an invalid deletion ledger')


def run_exercise(directory):
    directory.mkdir(parents=True, exist_ok=True)
    live, backup = directory / 'live.sqlite', directory / 'backup-before-erasure.sqlite'
    restored = directory / 'restored.sqlite'
    deletion_log = directory / 'independent-ledger' / 'deletions.jsonl'
    due = datetime.fromisoformat('2026-12-01T00:10:00+08:00')
    clock = [due - timedelta(days=7)]
    app = DemoApp(live, clock=lambda: clock[0], multi_pilot=True, deletion_log=deletion_log)
    keep_account = app.invite('recovery-keep', PASSWORD)
    expire_account = app.invite('recovery-expire', PASSWORD)

    with serve(app) as base:
        keeper, expiring = Client(base), Client(base)
        expiring.login('recovery-expire')
        expiring.request('POST', 'account/deletion', {})
        clock[0] = due - timedelta(minutes=13)
        keeper.login('recovery-keep')
        expiring.login('recovery-expire')

        retained = keeper.journal(JOURNAL_RETAINED)
        safe_export = keeper.ready_export(app)
        private = keeper.journal(JOURNAL_PRIVATE, confirmed=True)
        affected_export = keeper.ready_export(app)
        expiring_journal = expiring.journal(JOURNAL_OTHER)
        expiring_export = expiring.ready_export(app)
        assert private in keeper.export_journal_ids(affected_export)
        assert private not in keeper.export_journal_ids(safe_export)
        assert expiring_journal in expiring.export_journal_ids(expiring_export)

        clock[0] = due - timedelta(minutes=4)
        app.tick()
        before = keeper.request('GET', 'state')
        assert prior_month(before)['journal_data_changed'] is False
        assert next(row for row in before['logs'] if row['id'] == private)['confirmed_topic_ids'] == ['K10']

        backup_database(live, backup)
        before_digest = hashlib.sha256(backup.read_bytes()).digest()
        pre_backup_session = keeper.copy_session()

        clock[0] = due - timedelta(minutes=3)
        preview = keeper.request('POST', f'journals/{private}/delete-preview', {})
        removed = keeper.request('DELETE', f'journals/{private}', {'preview_token': preview['preview_token']})
        assert removed['deleted_count'] == 1 and removed['invalidated_exports'] == 1
        keeper.request('GET', f'exports/{affected_export}/download', status=404)
        keeper.request('DELETE', 'session')
        pre_backup_session.request('GET', 'state', status=401)

        clock[0] = due
        expiring.request('GET', 'state', status=401)
        app.tick()

    # The old copy still has both archives and the expiring session was still within its TTL.
    with closing(sqlite3.connect(backup)) as db:
        assert db.execute('SELECT COUNT(*) FROM archives WHERE id IN (?, ?)',
                          (affected_export, expiring_export)).fetchone() == (2,)
        expired_profile = db.execute('SELECT body FROM profile WHERE id = ?', (expire_account,)).fetchone()
        assert JOURNAL_OTHER in expired_profile[0]
        expiry = db.execute('SELECT MAX(expires_at) FROM pilot_sessions WHERE account_id = ?',
                            (expire_account,)).fetchone()[0]
        assert datetime.fromisoformat(expiry) > clock[0]

    ledger_text = deletion_log.read_text(encoding='ascii')
    records = [json.loads(line) for line in ledger_text.splitlines()]
    assert [row['kind'] for row in records[1:]] == ['journals', 'account']
    assert records[1]['journal_ids'] == [private] and records[1]['export_ids'] == [affected_export]
    decoded_ledger = json.dumps(records, ensure_ascii=False)
    assert all(token not in decoded_ledger for token in (PASSWORD, 'recovery-keep', 'recovery-expire',
                                                          JOURNAL_PRIVATE, JOURNAL_RETAINED, JOURNAL_OTHER))

    recovered_start = perf_counter()
    applied = restore_database(backup, restored, deletion_log)
    restore_ms = round((perf_counter() - recovered_start) * 1000, 2)
    assert applied == {'records': 2, 'accounts_removed': 1, 'journals_removed': 1, 'exports_invalidated': 1}

    with closing(sqlite3.connect(restored)) as db:
        for table, field in (('pilot_accounts', 'id'), ('profile', 'id'),
                             ('pilot_sessions', 'account_id'), ('archives', 'account_id')):
            assert db.execute(f'SELECT COUNT(*) FROM {table} WHERE {field} = ?', (expire_account,)).fetchone() == (0,)
        assert db.execute('SELECT id FROM archives WHERE account_id = ?', (keep_account,)).fetchall() == [(safe_export,)]

    restored_app = DemoApp(restored, clock=lambda: clock[0], multi_pilot=True, deletion_log=deletion_log)
    with serve(restored_app) as base:
        keeper.base = expiring.base = pre_backup_session.base = base
        pre_backup_session.request('GET', 'state', status=401)
        keeper.login('recovery-keep')
        after = keeper.request('GET', 'state')
        logs = {row['id'] for row in after['logs']}
        assert retained in logs and private not in logs
        tracking = next(topic for topic in after['topics'] if topic['id'] == 'K10')
        assert private not in {point['id'] for point in tracking['evidence_timeline']}
        expected_month = {**prior_month(before), 'journal_data_changed': True}
        assert prior_month(after) == expected_month, (prior_month(after), expected_month)
        keeper.request('GET', f'exports/{affected_export}/download', status=404)
        assert retained in keeper.export_journal_ids(safe_export)
        keeper.request('GET', f'exports/{expiring_export}/download', status=404)
        expiring.request('GET', 'state', status=401)
        expiring.request('GET', f'exports/{expiring_export}/download', status=401)
        expiring.login('recovery-expire', status=401)
        recovery_and_access_ms = round((perf_counter() - recovered_start) * 1000, 2)

    repeated = restore_database(restored, directory / 'replayed-again.sqlite', deletion_log)
    assert repeated == {'records': 2, 'accounts_removed': 0, 'journals_removed': 0, 'exports_invalidated': 0}

    wrong_ledger = directory / 'other-pilot.jsonl'
    initialize_ledger(wrong_ledger, '0' * 32)
    corrupt_ledger = directory / 'partial-ledger.jsonl'
    corrupt_ledger.write_bytes(deletion_log.read_bytes()[:-1])
    absent_db = directory / 'should-not-publish.sqlite'
    check_unpublished(backup, absent_db, wrong_ledger, ValueError)
    check_unpublished(backup, absent_db, corrupt_ledger, ValueError)
    check_unpublished(backup, absent_db, directory / 'missing-ledger.jsonl', FileNotFoundError)
    stale_wal = absent_db.with_name(absent_db.name + '-wal')
    stale_wal.write_bytes(b'previous database sidecar')
    check_unpublished(backup, absent_db, deletion_log, FileExistsError)
    assert stale_wal.read_bytes() == b'previous database sidecar'
    assert hashlib.sha256(backup.read_bytes()).digest() == before_digest

    return {
        'origin': 'synthetic accounts on local HTTP and SQLite',
        'applied_deletions': applied,
        'database_recovery_ms': restore_ms,
        'recovery_and_http_verification_ms': recovery_and_access_ms,
        'verification': ['affected journal and reference removed', 'affected archive unavailable',
                         'expired account, session, profile and archives erased', 'other account remains usable',
                         'revoked pre-backup cookie rejected, fresh login works',
                         'month snapshot preserved with deletion marker', 'idempotent duplicate replay',
                         'missing, wrong and partial ledgers do not publish a replacement',
                         'a stale SQLite sidecar blocks publication'],
    }


def check_restored_account_identity(directory):
    directory.mkdir()
    live, backup, restored = (directory / f'{name}.sqlite' for name in ('live', 'backup', 'restored'))
    log = directory / 'deletions.jsonl'
    clock = [datetime.fromisoformat('2026-12-01T00:10:00+08:00')]
    options = {'clock': lambda: clock[0], 'multi_pilot': True, 'deletion_log': log}
    app = DemoApp(live, **options)
    app.invite('before-backup', PASSWORD)
    backup_database(live, backup)
    erased_id = app.invite('later-erased', PASSWORD)
    with serve(app) as base:
        client = Client(base)
        client.login('later-erased')
        client.request('POST', 'account/deletion', {})
        clock[0] += timedelta(days=7)
        app.tick()
        client.login('later-erased', status=401)

    replayed = restore_database(backup, restored, log)
    assert replayed['records'] == 1 and replayed['accounts_removed'] == 0
    app = DemoApp(restored, **options)
    invited_id = app.invite('new-after-restore', PASSWORD)
    with serve(app) as base:
        client = Client(base)
        client.login('new-after-restore')
        saved = client.journal('合成恢复后新档案日志')

    restarted = DemoApp(restored, **options)
    with serve(restarted) as base:
        client.base = base
        state = client.request('GET', 'state')
        assert saved in {row['id'] for row in state['logs']}
    assert invited_id > erased_id
    return 'post-restore invitation uses a new ID and its session and data survive restart'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--json', help='write the timing and pass summary to an unused path')
    args = parser.parse_args()
    with TemporaryDirectory(prefix='skillpath-recovery-check-') as folder:
        with patch.object(DemoHandler, 'log_message'):
            result = run_exercise(Path(folder))
            result['verification'].append(check_restored_account_identity(Path(folder) / 'identity'))
    summary = json.dumps(result, ensure_ascii=False, indent=2)
    if args.json:
        with Path(args.json).open('x', encoding='utf-8') as output:
            output.write(summary + '\n')
    print(summary)


if __name__ == '__main__':
    main()
