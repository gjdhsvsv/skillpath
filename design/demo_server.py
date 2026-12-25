"""Run the design prototype locally with Python 3.10+ and SQLite."""

import argparse
import csv
import hmac
import io
import json
import mimetypes
import secrets
import sqlite3
import threading
import traceback
from collections import deque
from contextlib import closing, contextmanager, nullcontext
from datetime import datetime, timedelta
from getpass import getpass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from time import perf_counter, monotonic
from urllib.parse import parse_qs, unquote, urlsplit
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from demo_data import HERE, SHANGHAI, TOPICS, admission_view, formal_profile, seed
from demo_lifecycle import (
    CONSENT_SCOPES, EXPORT_FAILURE, account_view, consent_preferences, journal_delete_preview,
    maintain_exports, next_maintenance, public_export, remove_journal_records, report_history,
    same_preview, seal_reports,
)
from coach import coach_route
from demo_workflows import (
    ApiError, check_availability, create_quiz, current_report, expire_account,
    history_page, invalid, make_preview, not_found, parse_day, publish, revert_plan,
    quiz_view, state_view, submit_quiz, text_value, topic_list, update_journal, update_task,
)
from pilot_auth import (
    check_credentials, init_auth, invite as invite_account, read_cookie, revoke_session, session_cookie,
    session_owner, start_session, validate_public_origin,
)
from pilot_questions import public_question
from quiz_storage import GradedPapers

UI = (HERE.parent / 'ui').resolve()
ALLOWED_ASSETS = {'.css', '.js', '.json', '.html', '.png', '.jpg', '.svg', '.woff2', '.ico'}


def json_text(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def build_archive(data, now):
    public_quizzes = []
    for quiz in data['quizzes'].values():
        item = {key: value for key, value in quiz.items() if key != 'questions'}
        if 'form_id' in quiz:
            item['questions'] = [public_question(question) for question in quiz['questions']]
        elif 'result' in quiz:
            item['questions'] = quiz['questions']
        else:
            presentation = {'id', 'text', 'options', 'concept'}
            item['questions'] = [{key: value for key, value in question.items() if key in presentation}
                                 for question in quiz['questions']]
        public_quizzes.append(item)
    sections = {
        'profile_context': {'profile_mode': data.get('profile_mode', 'demo'), 'admission': admission_view(data, now)},
        **({'skill_state': data.get('skill_state', {}), 'remediations': data.get('remediations', {}),
            'issued_fingerprints': data.get('issued_fingerprints', {}), 'attempts': data.get('attempts', {})}
           if data.get('profile_mode') == 'coach' else {}),
        'account': account_view(data['account']), 'goals': data['goal'], 'availability': data['availability'],
        'journals': data['logs'], 'quiz_evidence': data['evidence'], 'quizzes': public_quizzes,
        'plan_versions': data['history'], 'current_tasks': data['tasks'],
        'reports': [current_report(data, now), *report_history(data)],
    }
    content = io.BytesIO()
    with ZipFile(content, 'w', ZIP_DEFLATED, compresslevel=3) as archive:
        archive.writestr('skillpath.json', json_text(sections))
        for name, rows in sections.items():
            if isinstance(rows, dict):
                rows = [rows]
            fields = list(dict.fromkeys(key for row in rows for key in row)) or ['id']
            output = io.StringIO(newline='')
            writer = csv.DictWriter(output, fieldnames=fields)
            writer.writeheader()
            for row in rows:
                safe = {}
                for key, value in row.items():
                    if isinstance(value, (dict, list)):
                        value = json_text(value)
                    if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')):
                        value = "'" + value
                    safe[key] = value
                writer.writerow(safe)
            archive.writestr(f'{name}.csv', output.getvalue().encode('utf-8-sig'))
    return content.getvalue()


class DemoApp:
    def __init__(self, path, clock=None, *, phase3_poc=False, multi_pilot=False, deletion_log=None,
                 learner=False, admitted=False, coach=False):
        if (learner and (phase3_poc or multi_pilot)) or (admitted and not learner):
            raise ValueError('Pilot admission is only for a new learner profile. Pick one seed mode.')
        if coach and (phase3_poc or admitted):
            raise ValueError('Coach mode starts a clean learner profile; pick one seed mode.')
        self.coach = coach
        self._run_cache = {}
        self._run_times = {}
        self._run_result = None
        self._run_rate_limited = False
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.clock = clock or (lambda: datetime.now(SHANGHAI))
        self.multi_pilot = multi_pilot
        self.deletion_log = Path(deletion_log) if deletion_log is not None else None
        if self.multi_pilot != bool(self.deletion_log):
            raise ValueError('Multi-account mode requires an independent deletion log')
        if self.deletion_log and self.deletion_log.resolve() == self.path.resolve():
            raise ValueError('The SQLite database and deletion log need separate paths')
        self._metrics = {name: deque(maxlen=10_000) for name in ('read', 'write', 'write_queue', 'read_wait', 'write_wait')}
        # Keep JSON projections and SQLite transactions from competing across
        # all HTTP threads. Client latency and admission wait include this queue.
        self._profile_slot = threading.Lock()
        self._profile_db = None
        self._graded = GradedPapers()
        self._writer = threading.Lock()
        self._rights_pending = False
        self._rights_blocked = False
        # Confirmation is short-lived. A restart requires a fresh preview.
        self._journal_preview_key = secrets.token_bytes(32) if multi_pilot else None
        self._metrics_lock = threading.Lock()
        with closing(self.connection()) as db, db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            existing_pilot = 'pilot_meta' in tables
            if (existing_pilot and not self.multi_pilot) or ('profile' in tables and self.multi_pilot and not existing_pilot):
                raise ValueError('Use a separate SQLite path for the single-profile and multi-account entry points')
            if self.multi_pilot:
                db.execute('PRAGMA journal_mode = WAL')
                db.execute('BEGIN IMMEDIATE')
                init_auth(db)
                self._graded.create(db)
            db.execute('CREATE TABLE IF NOT EXISTS profile (id INTEGER PRIMARY KEY, body TEXT NOT NULL)')
            if self.multi_pilot:
                db.execute("""CREATE TABLE IF NOT EXISTS archives (
                    id TEXT NOT NULL, content BLOB NOT NULL,
                    account_id INTEGER NOT NULL REFERENCES pilot_accounts(id) ON DELETE CASCADE,
                    PRIMARY KEY (account_id, id)
                )""")
            else:
                db.execute("""CREATE TABLE IF NOT EXISTS archives (
                    id TEXT PRIMARY KEY, content BLOB NOT NULL, account_id INTEGER NOT NULL DEFAULT 1
                )""")
                if 'account_id' not in {row[1] for row in db.execute('PRAGMA table_info(archives)')}:
                    db.execute('ALTER TABLE archives ADD COLUMN account_id INTEGER NOT NULL DEFAULT 1')
            if self.multi_pilot:
                from pilot_recovery import initialize_ledger, replay_deletions
                if 'maintenance_at' not in {row[1] for row in db.execute('PRAGMA table_info(profile)')}:
                    db.execute('ALTER TABLE profile ADD COLUMN maintenance_at TEXT')
                db.execute('CREATE INDEX IF NOT EXISTS profile_maintenance ON profile(maintenance_at)')
                db.execute("""CREATE TABLE IF NOT EXISTS pilot_meta (
                    id INTEGER PRIMARY KEY CHECK(id=1), recovery_id TEXT NOT NULL
                )""")
                if not existing_pilot:
                    recovery_id = uuid4().hex
                    initialize_ledger(self.deletion_log, recovery_id)
                    db.execute('INSERT INTO pilot_meta VALUES (1,?)', (recovery_id,))
                self.recovery_id = db.execute('SELECT recovery_id FROM pilot_meta WHERE id = 1').fetchone()[0]
                replay_deletions(db, self.deletion_log, live=True)
                now = self.now()
                for account_id, body in db.execute('SELECT id,body FROM profile').fetchall():
                    db.execute('UPDATE profile SET maintenance_at = ? WHERE id = ?',
                               (next_maintenance(json.loads(body), now), account_id))
            else:
                saved = db.execute('SELECT body FROM profile WHERE id=1').fetchone()
                if not saved:
                    if coach:
                        from coach import coach_seed
                        initial = coach_seed(self.now())
                    else:
                        initial = seed(self.now(), phase3_poc=phase3_poc, learner=learner, admitted=admitted)
                    db.execute('INSERT INTO profile VALUES (1, ?)', (json_text(initial),))
                elif coach and json.loads(saved[0]).get('profile_mode') != 'coach':
                    raise ValueError('This file is not a coach profile. Choose a new --db path.')
                elif learner or phase3_poc:
                    current = json.loads(saved[0])
                    if learner != (current.get('profile_mode') == 'learner') or (
                            phase3_poc and not formal_profile(current)):
                        raise ValueError('This file has a different profile mode. Choose a new --db path.')
                    if admitted and not (admission_view(current, self.now()) or {}).get('active'):
                        raise ValueError('Cannot grant or renew access on an existing file. Choose a new --db path.')

    def now(self):
        return self.clock().astimezone(SHANGHAI)

    def connection(self, *, shared=False):
        db = sqlite3.connect(self.path, timeout=5, check_same_thread=not shared)
        db.execute('PRAGMA foreign_keys = ON')
        db.execute('PRAGMA secure_delete = ON')
        return db

    def attach_profile_connection(self):
        # Only the serialized multi-account route may borrow this connection.
        # Keep WAL open between HTTP requests instead of checkpointing on every close.
        if self.multi_pilot:
            with self._profile_slot:
                if self._profile_db is not None:
                    raise RuntimeError('This application already has a running server')
                self._profile_db = self.connection(shared=True)

    def close_profile_connection(self):
        with self._profile_slot:
            if self._profile_db is not None:
                self._profile_db.close()
                self._profile_db = None
                self._graded.forget()

    def invite(self, username, password, *, phase3_poc=False, admitted=False, coach=False):
        if not self.multi_pilot:
            raise ValueError('Invitations require multi-account mode')
        if phase3_poc and admitted:
            raise ValueError('An invitation cannot combine demo data with learner admission')
        if coach and phase3_poc:
            raise ValueError('Coach invitations start without demo data')
        with self.write_turn(), closing(self.connection()) as db, db:
            account_id = invite_account(db, username, password)
            now = self.now()
            assignment = uuid4().hex
            db.execute('INSERT INTO pilot_assignment VALUES (?, ?)', (account_id, assignment))
            self.record_right(db, account_id, 'reserve', now, assignment=assignment)
            if coach:
                from coach import coach_seed
                data = coach_seed(now)
            else:
                data = seed(now, phase3_poc=phase3_poc, learner=not phase3_poc, admitted=admitted)
            data['account']['name'] = username
            db.execute('INSERT INTO profile(id,body,maintenance_at) VALUES (?,?,?)',
                       (account_id, json_text(data), next_maintenance(data, now)))
        return account_id

    def lock_metrics(self, *, reset=False):
        with self._metrics_lock:
            metrics = {kind: list(values) for kind, values in self._metrics.items()}
            if reset:
                for values in self._metrics.values():
                    values.clear()
        return metrics

    @contextmanager
    def write_turn(self, *, read_only=False, measure=False):
        if read_only or not self.multi_pilot:
            self.ensure_rights_ready()
            yield
            return
        started = perf_counter()
        with self._writer:
            self.ensure_rights_ready()
            if measure:
                waited = (perf_counter() - started) * 1000
                with self._metrics_lock:
                    self._metrics['write_queue'].append(waited)
            try:
                yield
            except BaseException:
                if self._rights_pending:
                    # The external operation may already be durable. A fresh
                    # startup reconciles it before any further data access.
                    self._rights_blocked = True
                raise
            finally:
                self._rights_pending = False

    def ensure_rights_ready(self):
        if self._rights_blocked:
            raise ApiError(503, 'recovery_required', '账户操作需重启核对，暂不开放。')

    def record_right(self, db, owner, kind, now, **fields):
        from pilot_recovery import record_right
        self._rights_pending = True
        try:
            record_right(db, self.deletion_log, owner, kind, now, **fields)
        except (OSError, ValueError) as error:
            raise ApiError(503, 'recovery_required', '账户变更未能确认，请先核对恢复记录。') from error

    def save_profile(self, db, account_id, data, serialized, now):
        if self.multi_pilot:
            db.execute('UPDATE profile SET body = ?, maintenance_at = ? WHERE id = ?',
                       (serialized, next_maintenance(data, now), account_id))
        else:
            db.execute('UPDATE profile SET body = ? WHERE id = ?', (serialized, account_id))

    def begin(self, db, *, read_only=False, measure=False):
        started = perf_counter()
        try:
            db.execute('BEGIN' if read_only else 'BEGIN IMMEDIATE')
        finally:
            if measure:
                elapsed = (perf_counter() - started) * 1000
                with self._metrics_lock:
                    self._metrics['read' if read_only else 'write'].append(elapsed)

    def session(self, method, token, body):
        self.ensure_rights_ready()
        if not self.multi_pilot:
            return {'required': False, 'authenticated': True}, None
        signed_out = {'required': True, 'authenticated': False}
        with closing(self.connection()) as db, db:
            now = self.now()
            if method == 'GET':
                self.begin(db, read_only=True)
                owner = session_owner(db, token, now)
                if owner and not self.expired(db, owner[0], now):
                    return {'required': True, 'authenticated': True, 'username': owner[1]}, None
                return signed_out, None
            if method == 'DELETE':
                revoke_session(db, token)
                return signed_out, session_cookie(None)
            if method == 'POST':
                username = body.get('username')
                account_id, digest = check_credentials(db, username, body.get('password'))
                # Verify the credential row again under the same write lock as session creation.
                self.begin(db)
                current = db.execute('SELECT password_hash FROM pilot_accounts WHERE id = ?', (account_id,)).fetchone()
                if current != (digest,) or self.expired(db, account_id, now):
                    raise ApiError(401, 'invalid_credentials', '账户名或口令无效。')
                revoke_session(db, token)
                new_token = start_session(db, account_id, now)
                return {'required': True, 'authenticated': True, 'username': username}, session_cookie(new_token)
        raise not_found('接口不存在。')

    @staticmethod
    def expired(db, account_id, now):
        row = db.execute('SELECT body FROM profile WHERE id = ?', (account_id,)).fetchone()
        if row is None:
            return True
        deadline = json.loads(row[0])['account']['deletion_due_at']
        return bool(deadline and datetime.fromisoformat(deadline) <= now)

    def run(self, operation, *, account_id=None):
        """Run trusted local maintenance or the original single-profile operation."""
        if self.multi_pilot and account_id is None:
            raise ValueError('An account ID is required for local multi-account maintenance')
        return self._run(lambda data, now, db, owner: operation(data, now, db), account_id=account_id or 1)

    def _run(self, operation, *, account_id=None, token=None, read_only=False):
        client = account_id is None
        sign_in_required = ApiError(401, 'sign_in_required', '请重新登录受邀账户。')
        # Maintenance and sign-in use independent connections. The inner context
        # commits or rolls back before any connection is returned for reuse.
        handle = (nullcontext(self._profile_db) if client and self._profile_db is not None
                  else closing(self.connection()))
        with handle as db, self.write_turn(read_only=read_only, measure=client), db:
            self.begin(db, read_only=read_only, measure=client)
            now = self.now()
            if client:
                owner = session_owner(db, token, now)
                if owner is None:
                    raise sign_in_required
                account_id = owner[0]
            columns = 'body, maintenance_at' if self.multi_pilot else 'body, NULL'
            result = db.execute(f'SELECT {columns} FROM profile WHERE id = ?', (account_id,)).fetchone()
            if result is None:
                if client:
                    raise sign_in_required
                return None
            previous, scheduled = result
            maintenance_due = scheduled is not None and scheduled <= now.isoformat()
            maintained = previous
            data = json.loads(previous)
            account = data['account']
            deadline = account['deletion_due_at']
            if deadline and datetime.fromisoformat(deadline) <= now:
                if self.multi_pilot:
                    if not read_only:
                        from pilot_recovery import erase_account
                        self.record_right(db, account_id, 'account', now,
                                          request_id=account['deletion_request_id'])
                        erase_account(db, account_id)
                        db.commit()
                        self._rights_pending = False
                        self._graded.forget(account_id)
                    if client:
                        raise sign_in_required
                    return None
                expire_account(data)
                db.execute('DELETE FROM archives WHERE account_id = ?', (account_id,))
                maintained = json_text(data)
            elif account['status'] != 'deleted' and (
                    not self.multi_pilot or data['exports'] or maintenance_due):
                old_jobs = json_text(data['exports'])
                maintain_exports(data['exports'], now, db, account_id=account_id, read_only=read_only)
                old_months = len(data.get('report_history', {}))
                if not self.multi_pilot or maintenance_due:
                    seal_reports(data, now)
                if not read_only and (len(data.get('report_history', {})) != old_months
                                      or old_jobs != json_text(data['exports'])):
                    maintained = json_text(data)
            # Seals, expiry and recovery use evidence rows and leave the paper
            # references untouched. Expand only for actual application operations.
            links = self._graded.expand(db, account_id, data, cache=client) if self.multi_pilot else {}
            if read_only:
                return operation(data, now, db, account_id)
            if maintained != previous:
                self.save_profile(db, account_id, data, maintained, now)
                db.execute('SAVEPOINT request')
            try:
                response = operation(data, now, db, account_id)
            except ApiError:
                if maintained != previous:
                    # Expiry and sealing still apply when the request itself is rejected.
                    db.execute('ROLLBACK TO request')
                    db.execute('RELEASE request')
                    db.commit()
                raise
            updated = (self._graded.compact(db, account_id, data, links, json_text)
                       if self.multi_pilot else json_text(data))
            if updated != maintained or (self.multi_pilot and maintenance_due and maintained == previous):
                self.save_profile(db, account_id, data, updated, now)
            return response

    def tick(self):
        def export_worker(data, now, db, account_id):
            for export_id, job in data['exports'].items():
                if job['status'] != 'pending':
                    continue
                try:
                    content = build_archive(data, now)
                except Exception:
                    traceback.print_exc()
                    job.update(status='failed', error=EXPORT_FAILURE)
                else:
                    db.execute('INSERT OR REPLACE INTO archives(id,content,account_id) VALUES (?,?,?)',
                               (export_id, content, account_id))
                    job.update(status='ready', ready_at=now.isoformat(), journal_ids=[row['id'] for row in data['logs']])
        if not self.multi_pilot:
            self._run(export_worker, account_id=1)
            return
        cutoff = self.now().isoformat()
        with closing(self.connection()) as db:
            accounts = [row[0] for row in db.execute('SELECT id FROM profile WHERE maintenance_at <= ?', (cutoff,))]
            if db.execute('SELECT 1 FROM pilot_sessions WHERE expires_at <= ? LIMIT 1', (cutoff,)).fetchone():
                with self.write_turn(), db:
                    db.execute('DELETE FROM pilot_sessions WHERE expires_at <= ?', (cutoff,))
        for account_id in accounts:
            # The local archive includes CSV, ZIP compression and report projection. Do that
            # from a private read snapshot without blocking the SQLite writer queue.
            snapshot = self._run(lambda data, now, *_: (data, now), account_id=account_id, read_only=True)
            pending, content = set(), None
            if snapshot:
                source, captured = snapshot
                pending = {key for key, job in source['exports'].items() if job['status'] == 'pending'}
                if pending:
                    try:
                        content = build_archive(source, captured)
                    except Exception:
                        traceback.print_exc()

            def publish_archives(data, now, db, owner):
                # A deletion or edit during compression invalidates this snapshot. Leave
                # pending jobs for a fresh read. Never materialize a removed owner's data.
                if not pending or data['logs'] != source['logs'] or data['account'] != source['account']:
                    return
                for key in pending:
                    job = data['exports'].get(key)
                    if not job or job['status'] != 'pending':
                        continue
                    if content is None:
                        job.update(status='failed', error=EXPORT_FAILURE)
                        continue
                    db.execute('INSERT INTO archives(id,content,account_id) VALUES (?,?,?)', (key, content, owner))
                    job.update(status='ready', ready_at=now.isoformat(), captured_at=captured.isoformat(),
                               journal_ids=[row['id'] for row in source['logs']])

            self._run(publish_archives, account_id=account_id)

    def _peek_profile(self, account_id):
        with closing(self.connection()) as db:
            row = db.execute('SELECT body FROM profile WHERE id = ?', (account_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def _coach_account(self, token):
        if not self.multi_pilot:
            data = self._peek_profile(1)
            return 1 if data and data.get('profile_mode') == 'coach' else None
        with closing(self.connection()) as db:
            owner = session_owner(db, token, self.now())
            if owner is None:
                return None
        data = self._peek_profile(owner[0])
        return owner[0] if data and data.get('profile_mode') == 'coach' else None

    def _precompute_runs(self, method, parts, body, token):
        """Run the sandbox outside the SQLite write transaction for coach requests."""
        from coach import answers_digest
        is_run = method == 'POST' and len(parts) == 3 and parts[0] == 'quizzes' and parts[2] == 'run'
        is_submit = method == 'POST' and len(parts) == 3 and parts[0] == 'quizzes' and parts[2] == 'submit'
        if not (is_run or is_submit):
            return
        account_id = self._coach_account(token)
        if account_id is None:
            return
        data = self._peek_profile(account_id)
        quiz = data['quizzes'].get(parts[1])
        if not quiz or 'result' in quiz or quiz.get('practice') or quiz.get('retest'):
            return
        if is_run:
            item = next((q for q in quiz['questions'] if q['id'] == body.get('question_id')), None)
            if item is None or item['kind'] == 'predict_output':
                return
            now_mono = monotonic()
            last = self._run_times.get(account_id)
            if last is not None and now_mono - last < 5.0:
                self._run_result = None
                self._run_rate_limited = True
                return
            self._run_rate_limited = False
            self._run_times[account_id] = now_mono
            import sandbox
            code = body.get('code')
            if isinstance(code, str) and len(code) <= 20000:
                self._run_result = (account_id, parts[1], item['id'], sandbox.run_item(item, code))
            return
        answers = body.get('answers') or {}
        if not isinstance(answers, dict):
            return
        import sandbox
        results = {}
        for item in quiz['questions']:
            if item['kind'] == 'predict_output':
                continue
            code = answers.get(item['id'])
            if isinstance(code, str) and len(code) <= 20000:
                results[item['id']] = sandbox.run_item(item, code)
        self._run_cache[(account_id, parts[1], answers_digest(answers))] = results

    def _take_run_results(self, account_id, quiz_id, answers):
        from coach import answers_digest
        return self._run_cache.pop((account_id, quiz_id, answers_digest(answers)), {}) or {}

    def route(self, method, parts, params, body, *, session_token=None):
        self._precompute_runs(method, parts, body, session_token)

        def requested_state(data, now):
            mode = params.get('view')
            return state_view(data, now, home=mode == ['home'], screen=mode == ['screen'])

        def with_state(data, now, extra=None, *, nested=False):
            def render():
                view = requested_state(data, now)
                return {**extra, 'state': view} if nested else {**view, **(extra or {})}
            # The per-request snapshot is private to this transaction. Render it after commit.
            return render if self.multi_pilot else render()

        def handle(data, now, db, account_id=1):
            if (method, parts) == ('GET', ('state',)):
                return requested_state(data, now)
            if data['account']['status'] == 'deleted':
                raise ApiError(410, 'account_deleted', '此演示账户已注销。')
            if data.get('profile_mode') == 'coach':
                handled = coach_route(method, parts, params, body, data, now, account_id,
                                      self, session_token, with_state, requested_state)
                if handled is not None:
                    return handled
            if method == 'GET' and len(parts) == 3 and parts[0] == 'topics' and parts[2] == 'history':
                return history_page(data, parts[1], now, params, account_id)

            def find_journal(key):
                matches = [row for row in data['logs'] if row['id'] == key]
                if not matches:
                    raise not_found('学习日志不存在。')
                return matches[0]

            def by_range(start, end):
                first, last = parse_day(start).isoformat(), parse_day(end).isoformat()
                if first > last:
                    raise invalid('区间结束日期早于开始日期。')
                return [row for row in data['logs'] if first <= row['date'] <= last], ('range', first, last)

            def journal_impact(rows, scope, *, confirming=False):
                supplied = body.get('preview_token')
                if self.multi_pilot and confirming and (
                        not isinstance(supplied, str) or not supplied.strip()
                        or len(supplied) > 160 or not supplied.isascii()):
                    raise invalid('请先预览日志删除影响，再确认删除。')
                impact, packages = journal_delete_preview(data, rows, scope, now)
                if self.multi_pilot:
                    expiry = (supplied.partition('~')[0] if confirming else
                              (now + timedelta(minutes=10)).isoformat())
                    # The impact fingerprint already binds both scope and matching rows.
                    message = json_text([account_id, session_token, expiry, impact['preview_token']])
                    signature = hmac.digest(self._journal_preview_key, message.encode(), 'sha256').hex()
                    impact.update(preview_token=expiry + '~' + signature, preview_expires_at=expiry)
                if confirming and 'preview_token' in body and (
                        not same_preview(supplied, impact['preview_token']) or
                        self.multi_pilot and now >= datetime.fromisoformat(impact['preview_expires_at'])):
                    raise ApiError(409, 'delete_preview_stale', '预览已失效或删除影响已变化，请重新预览。')
                return impact, packages

            def remove_journals(rows, scope):
                impact, packages = journal_impact(rows, scope, confirming=True)
                ids = set(impact['journal_ids'])
                if ids:
                    if self.multi_pilot:
                        self.record_right(db, account_id, 'journals', now, journal_ids=ids, export_ids=packages)
                    remove_journal_records(data, ids, packages)
                    db.executemany('DELETE FROM archives WHERE account_id = ? AND id = ?',
                                   [(account_id, export_id) for export_id in packages])
                return with_state(data, now, {
                    'deleted_count': len(ids), 'invalidated_exports': len(packages),
                    'affected_topic_ids': impact['affected_topic_ids'], 'sealed_months': impact['sealed_months'],
                })

            match (method, parts):
                case ('PUT', ('availability',)):
                    data['availability'] = check_availability(body)
                    data['profile_version'] += 1
                    data['revision'] += 1
                case ('PUT', ('goals',)):
                    due = body.get('due')
                    scope = topic_list(body.get('scope', []))
                    stage = text_value(body.get('stage', ''), '阶段目标', 120)
                    final = text_value(body.get('final', ''), '最终目标', 240)
                    if stage and (not scope or not due):
                        raise invalid('阶段目标须设置知识点与截止日期。')
                    data['goal'] = {'stage': stage, 'final': final, 'due': parse_day(due).isoformat() if due else None, 'scope': scope}
                    data['profile_version'] += 1
                    data['revision'] += 1
                case ('POST', ('journals',)):
                    update_journal(data, body, now)
                case ('PATCH', ('journals', journal_id)):
                    row = find_journal(journal_id)
                    confirmed = list(row['confirmed_topic_ids'])
                    update_journal(data, body, now, row)
                    if confirmed != row['confirmed_topic_ids']:
                        data['revision'] += 1
                case ('PATCH', ('journals', journal_id, 'tags')):
                    row = find_journal(journal_id)
                    confirmed = topic_list(body.get('topic_ids'))
                    if any(topic not in row['topic_ids'] for topic in confirmed):
                        raise invalid('确认的困难须是该日志的关联知识点。')
                    previous = row.get('confirmed_at', {})
                    row['confirmed_at'] = {
                        topic: previous[topic] if topic in previous else now.isoformat()
                        for topic in confirmed
                    }
                    row['confirmed_topic_ids'] = confirmed
                    data['revision'] += 1
                case ('POST', ('journals', 'delete-preview')):
                    rows, scope = by_range(body.get('start'), body.get('end'))
                    return journal_impact(rows, scope)[0]
                case ('POST', ('journals', journal_id, 'delete-preview')):
                    return journal_impact([find_journal(journal_id)], ('journal', journal_id))[0]
                case ('DELETE', ('journals', journal_id)):
                    if not self.multi_pilot and 'preview_token' in body:
                        rows = [row for row in data['logs'] if row['id'] == journal_id]
                    else:
                        rows = [find_journal(journal_id)]
                    return remove_journals(rows, ('journal', journal_id))
                case ('DELETE', ('journals',)):
                    return remove_journals(*by_range(params.get('start', [''])[0], params.get('end', [''])[0]))
                case ('PATCH', ('account', 'consent')):
                    enabled = body.get('enabled')
                    if type(enabled) is not bool:
                        raise invalid('模型授权须为布尔值。')
                    scope = body.get('scope')
                    if 'scope' in body and scope not in CONSENT_SCOPES:
                        raise invalid('请指定计划生成或日志分析的模型授权。')
                    preferences = consent_preferences(data['account'])
                    for purpose in CONSENT_SCOPES if scope is None else (scope,):
                        preferences[purpose] = enabled
                    if self.multi_pilot and preferences != consent_preferences(data['account']):
                        self.record_right(db, account_id, 'consent', now, consents=preferences)
                    data['account'].update(consents=preferences, ai_consent=all(preferences.values()))
                case ('POST', ('account', 'deletion')):
                    if not data['account']['deletion_due_at']:
                        due = (now + timedelta(days=7)).isoformat()
                        if self.multi_pilot:
                            request_id = uuid4().hex
                            self.record_right(db, account_id, 'request', now, request_id=request_id, due=due)
                            data['account']['deletion_request_id'] = request_id
                        data['account'].update(status='pending_deletion', deletion_due_at=due)
                case ('DELETE', ('account', 'deletion')):
                    if self.multi_pilot and data['account']['deletion_due_at']:
                        request_id = data['account']['deletion_request_id']
                        # Legacy clients may cancel a first request without an ID. After a
                        # cancellation, a delayed retry must never cancel a subsequent request.
                        fallback = None if data['account'].get('prior_cancellation') else request_id
                        if body.get('request_id', fallback) != request_id:
                            raise ApiError(409, 'deletion_request_changed', '注销申请已改变，请刷新后核对。')
                        self.record_right(db, account_id, 'cancel', now, request_id=request_id)
                        data['account'].update(deletion_request_id=None, prior_cancellation=True)
                    data['account'].update(status='active', deletion_due_at=None)
                case ('POST', ('exports',)):
                    key = uuid4().hex
                    data['exports'][key] = {'id': key, 'status': 'pending', 'requested_at': now.isoformat()}
                    return public_export(data['exports'][key]), 202
                case ('GET', ('exports', export_id)):
                    job = data['exports'].get(export_id)
                    if job is None:
                        raise not_found('导出任务不存在、已过期或因删日志而失效。')
                    return public_export(job)
                case ('GET', ('exports', export_id, 'download')):
                    job = data['exports'].get(export_id)
                    if job is None or job['status'] != 'ready':
                        raise not_found('导出文件暂不可用。')
                    row = db.execute('SELECT content FROM archives WHERE account_id = ? AND id = ?', (account_id, export_id)).fetchone()
                    if row is None:
                        raise not_found('导出文件暂不可用。')
                    return row[0], 200
                case ('POST', ('quizzes',)):
                    if data.get('profile_mode') == 'coach':
                        from coach import create_coach_quiz
                        result = create_coach_quiz(data, body, now)
                        return result if isinstance(result, tuple) else (result, 201)
                    return create_quiz(data, body, now), 201
                case ('GET', ('quizzes', quiz_id)):
                    if data.get('profile_mode') == 'coach':
                        from coach import coach_quiz_view
                        return coach_quiz_view(data['quizzes'].get(quiz_id), now)
                    return quiz_view(data['quizzes'].get(quiz_id), now)
                case ('POST', ('quizzes', quiz_id, 'submit')):
                    quiz = data['quizzes'].get(quiz_id)
                    if quiz is None:
                        raise not_found('测验不存在。')
                    if data.get('profile_mode') == 'coach':
                        from coach import submit_coach_quiz, submit_practice
                        if quiz.get('practice'):
                            result = submit_practice(data, quiz, body.get('answers') or {}, now)
                        else:
                            precomputed = self._take_run_results(account_id, quiz_id, body.get('answers') or {})
                            result = submit_coach_quiz(data, quiz, body.get('answers') or {}, now,
                                                       body.get('confidence'), precomputed=precomputed)
                        return with_state(data, now, result, nested=True)
                    result = submit_quiz(data, quiz, body.get('answers'), now, body.get('confidence'))
                    return with_state(data, now, result, nested=True)
                case ('PATCH', ('tasks', task_id)):
                    task = next((row for row in data['tasks'] if row['id'] == task_id), None)
                    if task is None:
                        raise not_found('任务不存在。')
                    update_task(data, task, body.get('action'), now)
                case ('POST', ('plans', 'preview')):
                    preview = make_preview(data, body, now)
                    internal = {'revision', 'base_plan_version', 'profile_version'}
                    return {key: value for key, value in preview.items() if key not in internal}, 201
                case ('POST', ('plans', 'revert')):
                    revert_plan(data, now)
                case ('POST', ('plans', candidate_id, 'publish')):
                    draft = data['drafts'].get(candidate_id)
                    if draft is None:
                        raise not_found('活动候选不存在，请重新预览。')
                    publish(data, draft, now)
                case _:
                    raise not_found('接口不存在。')
            return with_state(data, now)
        if self.multi_pilot:
            read_only = method in {'GET', 'HEAD'}
            started = perf_counter()
            with self._profile_slot:
                elapsed = (perf_counter() - started) * 1000
                with self._metrics_lock:
                    self._metrics['read_wait' if read_only else 'write_wait'].append(elapsed)
                response = self._run(handle, token=session_token, read_only=read_only)
                return response() if callable(response) else response
        return self.run(handle)


class DemoHandler(BaseHTTPRequestHandler):
    def reply(self, status, payload, kind, headers=None):
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(payload)

    def send_json(self, status, data, headers=None):
        self.reply(status, json_text(data).encode(), 'application/json; charset=utf-8', headers)

    def body(self):
        try:
            size = int(self.headers.get('Content-Length', 0))
        except ValueError:
            raise invalid('请求体长度无效。') from None
        if size == 0:
            return {}
        if not 0 < size <= 128_000:
            raise ApiError(413, 'request_too_large', '请求内容过大。')
        if self.headers.get_content_type() != 'application/json':
            raise ApiError(415, 'unsupported_media_type', '请提交 application/json。')
        try:
            result = json.loads(self.rfile.read(size))
        except (ValueError, UnicodeError):
            raise invalid('JSON 请求体无效。') from None
        if not isinstance(result, dict):
            raise invalid('JSON 请求体须为对象。')
        return result

    def serve_static(self, path):
        rel = path.removeprefix('/ui/').lstrip('/') if path.startswith('/ui/') else path.lstrip('/')
        target = (UI / (rel or 'index.html')).resolve()
        if not target.is_relative_to(UI) or target.suffix.lower() not in ALLOWED_ASSETS or not target.is_file():
            raise not_found('页面或文件不存在。')
        kind = mimetypes.guess_type(target)[0] or 'application/octet-stream'
        if target.suffix == '.js':
            kind = 'text/javascript'
        if kind.startswith('text/') or kind == 'application/json':
            kind += '; charset=utf-8'
        self.reply(200, target.read_bytes(), kind)

    def dispatch(self):
        try:
            # Trust only the configured origin and original headers. A same-host proxy
            # terminates TLS and preserves Host and Origin. Forwarded fields are ignored.
            hosts = self.headers.get_all('Host', [])
            origins = self.headers.get_all('Origin', [])
            origin = self.server.origins.get(hosts[0]) if len(hosts) == 1 else None
            write = self.command not in {'GET', 'HEAD'}
            if (not origin or (origins and origins != [origin])
                    or (self.server.public_origin and write and not origins)):
                # Discard the proxy's bounded request body without parsing it. On
                # Windows an early close with unread bytes can discard the 403.
                size = self.headers.get('Content-Length', '0')
                if write and size.isascii() and size.isdigit() and len(size) <= 6 and 0 < int(size) <= 128_000:
                    self.connection.settimeout(1)
                    try:
                        self.rfile.read(int(size))
                    except TimeoutError:
                        pass
                raise ApiError(403, 'forbidden_origin', '请从配置的访问地址打开页面。')
            route = urlsplit(self.path)
            path = unquote(route.path)
            if path.startswith('/api/'):
                body = self.body() if self.command in {'POST', 'PUT', 'PATCH', 'DELETE'} else {}
                token = read_cookie(self.headers.get('Cookie'))
                if path == '/api/session':
                    data, cookie = self.server.app.session(self.command, token, body)
                    if cookie and self.server.public_origin:
                        cookie += '; Secure'
                    self.send_json(200, data, {'Set-Cookie': cookie} if cookie else None)
                    return
                result = self.server.app.route(self.command, tuple(path[5:].split('/')), parse_qs(route.query),
                                               body, session_token=token)
                data, status = result if isinstance(result, tuple) else (result, 200)
                if isinstance(data, bytes):
                    self.reply(status, data, 'application/zip', {'Content-Disposition': 'attachment; filename="skillpath-data.zip"'})
                else:
                    self.send_json(status, data)
            elif self.command in {'GET', 'HEAD'}:
                self.serve_static(path)
            else:
                raise not_found('接口不存在。')
        except ApiError as error:
            self.send_json(error.status, {'error': {'code': error.code, 'message': str(error)}})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except sqlite3.OperationalError as error:
            code = getattr(error, 'sqlite_errorcode', 0) & 0xff
            busy = getattr(sqlite3, 'SQLITE_BUSY', 5)
            locked = getattr(sqlite3, 'SQLITE_LOCKED', 6)
            if code in {busy, locked} or str(error) in {'database is locked', 'database table is locked'}:
                self.send_json(503, {'error': {'code': 'storage_busy', 'message': '存储暂时繁忙，请稍后重试。'}})
            else:
                traceback.print_exc()
                self.send_json(500, {'error': {'code': 'server_error', 'message': '演示服务处理失败。'}})
        except Exception:
            traceback.print_exc()
            self.send_json(500, {'error': {'code': 'server_error', 'message': '演示服务处理失败。'}})

    do_GET = do_HEAD = do_POST = do_PATCH = do_PUT = do_DELETE = dispatch


class DemoServer(ThreadingHTTPServer):
    request_queue_size = 64

    def __init__(self, address, app, *, public_origin=None):
        if address[0] != '127.0.0.1':
            raise ValueError('DemoServer binds to 127.0.0.1 only')
        if public_origin is not None and not app.multi_pilot:
            raise ValueError('Public origin requires invited multi-account mode')
        self.public_origin = validate_public_origin(public_origin) if public_origin is not None else None
        self.app = app
        self._connection_owner = None
        super().__init__(address, DemoHandler)
        if self.public_origin:
            self.origins = {urlsplit(self.public_origin).netloc: self.public_origin}
        else:
            self.origins = {f'{host}:{self.server_port}': f'http://{host}:{self.server_port}'
                            for host in ('127.0.0.1', 'localhost')}
        app.attach_profile_connection()
        self._connection_owner = app
        self.worker_stop = threading.Event()
        self.worker = threading.Thread(target=self.run_worker, daemon=True)
        self.worker.start()

    def run_worker(self):
        while not self.worker_stop.wait(0.4):
            try:
                self.app.tick()
            except Exception:
                traceback.print_exc()

    def server_close(self):
        if self._connection_owner is not None:
            self.worker_stop.set()
            self.worker.join(timeout=2)
            self._connection_owner.close_profile_connection()
            self._connection_owner = None
        super().server_close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--open-browser', action='store_true', help='open the local UI after the server binds')
    parser.add_argument('--db', type=Path, default=Path.home() / '.skillpath-demo' / 'skillpath.sqlite3')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--phase3-poc', action='store_true', help='synthetic K10/K09 demo, including sample history')
    mode.add_argument('--learner', action='store_true', help='empty single learner profile, no sample evidence')
    mode.add_argument('--coach', action='store_true', help='SkillPath 2.0 coach mode: sub-skills, generated items, sandbox, BKT/FSRS')
    parser.add_argument('--admit-pilot', action='store_true',
                        help='operator confirms prerequisites for K09/K10 access on a new learner or invitation')
    parser.add_argument('--multi-pilot', action='store_true', help='require invited sessions and separate profile rows')
    parser.add_argument('--public-origin', metavar='https://host[:port]',
                        help='accept only this browser origin behind a same-host HTTPS proxy (multi-pilot only)')
    parser.add_argument('--deletion-log', type=Path, help='independent deletion ledger for multi-account mode')
    parser.add_argument('--invite', metavar='USERNAME', help='provision an invited account locally and exit')
    args = parser.parse_args()
    if args.multi_pilot != bool(args.deletion_log) or (args.invite and not args.multi_pilot):
        parser.error('multi-account mode requires --multi-pilot and --deletion-log; --invite is local to that mode')
    if args.learner and args.multi_pilot:
        parser.error('Use --learner only in single mode. Invitations already start without sample data.')
    if args.public_origin is not None:
        if not args.multi_pilot or args.invite:
            parser.error('--public-origin is only for serving --multi-pilot behind a same-host HTTPS proxy')
        try:
            validate_public_origin(args.public_origin)
        except ValueError as error:
            parser.error(f'Invalid --public-origin. {error}')
    if args.admit_pilot and (args.phase3_poc or not (args.invite or args.learner)):
        parser.error('--admit-pilot requires a learner profile or a non-demo invitation')
    if args.coach and args.learner:
        parser.error('--coach already starts a clean learner profile; drop --learner')
    if args.coach and args.admit_pilot:
        parser.error('--coach does not use --admit-pilot')
    try:
        app = DemoApp(args.db, phase3_poc=args.phase3_poc, multi_pilot=args.multi_pilot,
                      deletion_log=args.deletion_log, learner=args.learner, admitted=args.learner and args.admit_pilot,
                      coach=args.coach)
        if args.invite:
            password = getpass('Invitation password: ')
            if getpass('Confirm password: ') != password:
                parser.error('the passwords differ')
            app.invite(args.invite, password, phase3_poc=args.phase3_poc, admitted=args.admit_pilot, coach=args.coach)
            print(f'Invited local account {args.invite}.')
            return
    except (ApiError, ValueError, OSError) as error:
        parser.exit(2, f'{error}\n')
    try:
        bound_server = DemoServer(('127.0.0.1', args.port), app, public_origin=args.public_origin)
    except OSError as error:
        parser.exit(2, f'Cannot start the local service on port {args.port}. Try --port 8766. {error}\n')
    with bound_server as server:
        url = (server.public_origin or f'http://127.0.0.1:{server.server_port}') + '/'
        print(f'SkillPath: {url}', flush=True)
        if args.open_browser:
            import webbrowser
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
