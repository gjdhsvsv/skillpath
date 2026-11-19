"""Run the design prototype locally with Python 3.10+ and SQLite."""

import argparse
import csv
import io
import json
import mimetypes
import sqlite3
import threading
import traceback
from contextlib import closing
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from demo_data import HERE, SHANGHAI, seed
from demo_workflows import (
    ApiError, check_availability, create_quiz, current_report, expire_account,
    invalid, make_preview, not_found, parse_day, publish, revert_plan,
    state_view, submit_quiz, text_value, topic_list, update_journal, update_task,
)
from learning_evidence import export_pilot, issue_probe, learning_report, probe_help, submit_probe

UI = (HERE.parent / 'ui').resolve()
ALLOWED_ASSETS = {'.css', '.js', '.json', '.html', '.png', '.jpg', '.svg', '.woff2', '.ico'}
EXPORT_RETENTION = timedelta(hours=24)


def json_text(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def build_archive(data, now):
    public_quizzes = []
    for quiz in data['quizzes'].values():
        item = {key: value for key, value in quiz.items() if key != 'questions'}
        item['questions'] = [
            {key: value for key, value in question.items() if key != 'answer' or 'result' in quiz}
            for question in quiz['questions']
        ]
        public_quizzes.append(item)
    sections = {
        'account': data['account'], 'goals': data['goal'], 'availability': data['availability'],
        'journals': data['logs'], 'quiz_evidence': data['evidence'], 'quizzes': public_quizzes,
        'plan_versions': data['history'], 'current_tasks': data['tasks'],
        'reports': [current_report(data, now)],
        **export_pilot(data),
    }
    content = io.BytesIO()
    with ZipFile(content, 'w', ZIP_DEFLATED) as archive:
        archive.writestr('skillpath.json', json.dumps(sections, ensure_ascii=False, indent=2))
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
    def __init__(self, path, clock=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.clock = clock or (lambda: datetime.now(SHANGHAI))
        with closing(self.connection()) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS profile (id INTEGER PRIMARY KEY, body TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS archives (id TEXT PRIMARY KEY, content BLOB NOT NULL)')
            db.execute('INSERT OR IGNORE INTO profile VALUES (1, ?)', (json_text(seed(self.clock())),))

    def connection(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.execute('PRAGMA secure_delete = ON')
        return db

    def run(self, operation):
        now = self.clock()
        with closing(self.connection()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            previous = db.execute('SELECT body FROM profile WHERE id = 1').fetchone()[0]
            data = json.loads(previous)
            account = data['account']
            deadline = account['deletion_due_at']
            if deadline and datetime.fromisoformat(deadline) <= now:
                expire_account(data)
                db.execute('DELETE FROM archives')
                db.execute('UPDATE profile SET body = ? WHERE id = 1', (json_text(data),))
                db.commit()
                db.execute('BEGIN IMMEDIATE')
            result = operation(data, now, db)
            updated = json_text(data)
            if updated != previous:
                db.execute('UPDATE profile SET body = ? WHERE id = 1', (updated,))
            return result

    def tick(self):
        def export_worker(data, now, db):
            exports = data['exports']
            for export_id, job in list(exports.items()):
                timestamp = datetime.fromisoformat(job['requested_at'])
                if now - timestamp >= EXPORT_RETENTION:
                    db.execute('DELETE FROM archives WHERE id = ?', (export_id,))
                    del exports[export_id]
                elif job['status'] == 'pending':
                    content = build_archive(data, now)
                    db.execute('INSERT INTO archives VALUES (?, ?)', (export_id, content))
                    job['status'] = 'ready'
        self.run(export_worker)

    def route(self, method, parts, params, body):
        def handle(data, now, db):
            if (method, parts) == ('GET', ('state',)):
                return state_view(data, now)
            if data['account']['status'] == 'deleted':
                raise ApiError(410, 'account_deleted', '此演示账户已注销。')

            def find_journal(key):
                matches = [row for row in data['logs'] if row['id'] == key]
                if not matches:
                    raise not_found('学习日志不存在。')
                return matches[0]

            def remove_journals(ids):
                data['logs'] = [row for row in data['logs'] if row['id'] not in ids]
                exports = len(data['exports']) if ids else 0
                # Existing server-side ZIPs may hold copies of deleted journals.
                if ids:
                    db.execute('DELETE FROM archives')
                    data['exports'].clear()
                    data['revision'] += 1
                return {**state_view(data, now), 'deleted_count': len(ids), 'invalidated_exports': exports}

            match (method, parts):
                case ('GET', ('learning', 'report')):
                    months = params.get('month', [None])
                    if len(months) != 1:
                        raise invalid('每次只能查询一个月份。')
                    return learning_report(data, now, months[0])
                case ('POST', ('learning', 'probes')):
                    return issue_probe(data, body, now), 201
                case ('POST', ('learning', 'probes', probe_id, 'help')):
                    return probe_help(data, probe_id, now)
                case ('POST', ('learning', 'probes', probe_id, 'submit')):
                    observation = submit_probe(data, probe_id, body, now)
                    return {'observation': observation, 'report': learning_report(data, now)}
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
                    row['confirmed_topic_ids'] = confirmed
                    data['revision'] += 1
                case ('DELETE', ('journals', journal_id)):
                    return remove_journals({find_journal(journal_id)['id']})
                case ('DELETE', ('journals',)):
                    start = parse_day(params.get('start', [''])[0])
                    end = parse_day(params.get('end', [''])[0])
                    if end < start:
                        raise invalid('区间结束日期早于开始日期。')
                    return remove_journals({row['id'] for row in data['logs'] if start.isoformat() <= row['date'] <= end.isoformat()})
                case ('PATCH', ('account', 'consent')):
                    enabled = body.get('enabled')
                    if type(enabled) is not bool:
                        raise invalid('模型授权须为布尔值。')
                    data['account']['ai_consent'] = enabled
                case ('POST', ('account', 'deletion')):
                    if not data['account']['deletion_due_at']:
                        data['account'].update(status='pending_deletion', deletion_due_at=(now + timedelta(days=7)).isoformat())
                case ('DELETE', ('account', 'deletion')):
                    data['account'].update(status='active', deletion_due_at=None)
                case ('POST', ('exports',)):
                    key = uuid4().hex
                    data['exports'][key] = {'id': key, 'status': 'pending', 'requested_at': now.isoformat()}
                    return data['exports'][key], 202
                case ('GET', ('exports', export_id)):
                    job = data['exports'].get(export_id)
                    if job is None:
                        raise not_found('导出任务不存在、已过期或因删日志而失效。')
                    if job['status'] == 'ready':
                        return {**job, 'download_url': f'/api/exports/{export_id}/download'}
                    return job
                case ('GET', ('exports', export_id, 'download')):
                    row = db.execute('SELECT content FROM archives WHERE id = ?', (export_id,)).fetchone()
                    if row is None:
                        raise not_found('导出文件暂不可用。')
                    return row[0], 200
                case ('POST', ('quizzes',)):
                    return create_quiz(data, body, now), 201
                case ('POST', ('quizzes', quiz_id, 'submit')):
                    quiz = data['quizzes'].get(quiz_id)
                    if quiz is None:
                        raise not_found('测验不存在。')
                    result = submit_quiz(data, quiz, body.get('answers'), now)
                    return {**result, 'state': state_view(data, now)}
                case ('PATCH', ('tasks', task_id)):
                    task = next((row for row in data['tasks'] if row['id'] == task_id), None)
                    if task is None:
                        raise not_found('任务不存在。')
                    update_task(data, task, body.get('action'), now)
                case ('POST', ('plans', 'preview')):
                    preview = make_preview(data, body, now)
                    return {key: value for key, value in preview.items() if key != 'revision'}, 201
                case ('POST', ('plans', 'revert')):
                    revert_plan(data, now)
                case ('POST', ('plans', candidate_id, 'publish')):
                    draft = data['drafts'].get(candidate_id)
                    if draft is None:
                        raise not_found('活动候选不存在，请重新预览。')
                    publish(data, draft, now)
                case _:
                    raise not_found('接口不存在。')
            return state_view(data, now)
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

    def send_json(self, status, data):
        self.reply(status, json_text(data).encode(), 'application/json; charset=utf-8')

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
            host = self.headers.get('Host')
            port = self.server.server_port
            allowed = {f'127.0.0.1:{port}', f'localhost:{port}'}
            origin = self.headers.get('Origin')
            if host not in allowed or (origin and origin != f'http://{host}'):
                raise ApiError(403, 'forbidden_origin', '请从本机演示地址访问。')
            route = urlsplit(self.path)
            path = unquote(route.path)
            if path.startswith('/api/'):
                body = self.body() if self.command in {'POST', 'PUT', 'PATCH', 'DELETE'} else {}
                result = self.server.app.route(self.command, tuple(path[5:].split('/')), parse_qs(route.query, keep_blank_values=True), body)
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
        except Exception:
            traceback.print_exc()
            self.send_json(500, {'error': {'code': 'server_error', 'message': '演示服务处理失败。'}})

    do_GET = do_HEAD = do_POST = do_PATCH = do_PUT = do_DELETE = dispatch


class DemoServer(ThreadingHTTPServer):
    def __init__(self, address, app):
        self.app = app
        super().__init__(address, DemoHandler)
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
        self.worker_stop.set()
        self.worker.join(timeout=2)
        super().server_close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--db', type=Path, default=Path.home() / '.skillpath-demo' / 'skillpath.sqlite3')
    args = parser.parse_args()
    with DemoServer(('127.0.0.1', args.port), DemoApp(args.db)) as server:
        print(f'SkillPath: http://127.0.0.1:{server.server_port}/', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
