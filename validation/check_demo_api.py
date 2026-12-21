"""Exercise the same HTTP API used by the new UI against an isolated SQLite file."""

import io
import json
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'design'))

from demo_data import SHANGHAI
from demo_server import DemoApp, DemoServer


class DemoApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / 'test.sqlite3'
        self.now = datetime(2026, 11, 19, 18, 30, tzinfo=SHANGHAI)
        self.server = DemoServer(('127.0.0.1', 0), DemoApp(self.db, lambda: self.now))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f'http://127.0.0.1:{self.server.server_port}'
        self.addCleanup(self.close_server)

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def request(self, method, path, body=None, expected=200):
        raw = json.dumps(body).encode() if body is not None else None
        request = Request(self.base + path, method=method, data=raw, headers={'Content-Type': 'application/json'})
        try:
            response = urlopen(request, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            if expected is not None:
                self.assertEqual(response.status, expected, f'{method} {path}')
            contents = response.read()
            result = json.loads(contents) if response.headers.get_content_type() == 'application/json' else contents
            return (response.status, result) if expected is None else result

    def concurrent_posts(self, path, bodies):
        # Synchronize the HTTP handlers before they enter the real SQLite
        # transaction so the writers contend even when one would be very fast.
        arrived = threading.Barrier(len(bodies))
        original = self.server.app.run

        def simultaneous(operation):
            if operation.__name__ == 'handle':
                arrived.wait(timeout=4)
            return original(operation)

        with patch.object(self.server.app, 'run', new=simultaneous), ThreadPoolExecutor(max_workers=len(bodies)) as pool:
            futures = [pool.submit(self.request, 'POST', path, body, None) for body in bodies]
            return [future.result() for future in futures]

    def state(self):
        return self.request('GET', '/api/state')

    def topic(self, key):
        return next(row for row in self.state()['topics'] if row['id'] == key)

    def answer(self, quiz, options, expected=200, confidence=None):
        answers = dict(zip((row['id'] for row in quiz['questions']), options))
        body = {'answers': answers}
        if confidence is not None:
            body['confidence'] = confidence
        return self.request('POST', f"/api/quizzes/{quiz['id']}/submit", body, expected)

    def quiz(self, **options):
        return self.request('POST', '/api/quizzes', {'topic_id': 'K10', **options}, 201)

    def topic_report(self, key='K10'):
        return next(row for row in self.state()['report']['learning']['topics'] if row['topic_id'] == key)

    def export(self):
        job = self.request('POST', '/api/exports', {}, 202)
        self.assertEqual(job['status'], 'pending')
        for _ in range(60):
            job = self.request('GET', '/api/exports/' + job['id'])
            if job['status'] == 'ready':
                return job
            time.sleep(0.05)
        self.fail('asynchronous export did not complete')

    def stop_background_worker(self):
        self.server.worker_stop.set()
        self.server.worker.join(timeout=2)

    def journal(self, text, topics=None):
        state = self.request('POST', '/api/journals', {'text': text, 'topic_ids': topics or []})
        return state['logs'][0]

    def test_same_origin_ui_and_five_states(self):
        self.assertIn(b'SkillPath', self.request('GET', '/'))
        state = self.state()
        self.assertEqual(len(state['topics']), 24)
        self.assertEqual({row['state'] for row in state['topics']}, {'unassessed', 'learning', 'mastered', 'weakened', 'due'})
        self.assertEqual(self.topic('K03')['core_state'], 'mastered')
        self.assertEqual(self.topic('K04')['score'], 66.7)
        self.assertFalse(state['account']['ai_consent'])
        self.request('GET', '/design/demo_server.py', expected=404)

    def test_quiz_evidence_idempotency_and_calendar_boundaries(self):
        quiz = self.request('POST', '/api/quizzes', {'topic_id': 'K10'}, 201)
        self.assertEqual(len(quiz['questions']), 3)
        self.assertTrue(all('answer' not in row for row in quiz['questions']))
        result = self.answer(quiz, [1, 0, 2])
        self.assertEqual(result['correct'], 3)
        self.assertEqual(self.topic('K10')['state'], 'learning')
        self.assertEqual(self.topic('K10')['score'], 100)
        self.assertEqual(self.answer(quiz, [1, 0, 2])['state']['report'], result['state']['report'])
        self.answer(quiz, [0, 0, 2], expected=409)
        second = self.request('POST', '/api/quizzes', {'topic_id': 'K10'}, 201)
        self.answer(second, [1, 0, 0])
        self.assertEqual(self.topic('K10')['days'], 1)
        self.assertEqual(self.topic('K10')['score'], 66.7)
        self.now += timedelta(days=1)
        third = self.request('POST', '/api/quizzes', {'topic_id': 'K10'}, 201)
        self.answer(third, [1, 0, 2])
        topic = self.topic('K10')
        self.assertEqual(topic['core_state'], 'mastered')
        self.assertEqual(topic['questions'], 6)
        self.assertEqual(topic['score'], 83.3)

    def test_quiz_expiry_keeps_previous_result_but_refuses_a_first_submission(self):
        first = self.request('POST', '/api/quizzes', {'topic_id': 'K10'}, 201)
        pending = self.request('POST', '/api/quizzes', {'topic_id': 'K10'}, 201)
        self.assertEqual(datetime.fromisoformat(pending['expires_at']), self.now + timedelta(minutes=30))
        result = self.answer(first, [1, 0, 2])
        self.now += timedelta(minutes=31)
        error = self.answer(pending, [1, 0, 2], expected=409)
        self.assertEqual(error['error']['code'], 'quiz_expired')
        self.assertEqual(self.answer(first, [1, 0, 2])['correct'], result['correct'])
        self.assertEqual(self.topic('K10')['questions'], 3)

    def test_concurrent_identical_quiz_submissions_append_one_attempt(self):
        quiz = self.quiz(mode='daily', task_id='sample-task-3')
        path = f"/api/quizzes/{quiz['id']}/submit"
        answers = dict(zip((row['id'] for row in quiz['questions']), [1, 0, 2]))
        before = self.state()['report']['quiz_batches']
        replies = self.concurrent_posts(path, [{'answers': answers, 'confidence': 'high'}] * 5)
        self.assertEqual([status for status, _ in replies], [200] * 5)
        first = replies[0][1]
        self.assertEqual(first['correct'], 3)
        for _, retry in replies[1:]:
            self.assertEqual(retry, first)
        saved = self.state()
        self.assertEqual(saved['report']['quiz_batches'], before + 1)
        events = [event for event in self.topic('K10')['evidence_timeline'] if event['id'] == quiz['id']]
        self.assertEqual(len(events), 1)
        completed = next(row for row in saved['tasks'] if row['id'] == 'sample-task-3')
        self.assertEqual(completed['status'], 'completed')

    def test_concurrent_competing_quiz_submissions_do_not_overwrite_winner(self):
        quiz = self.quiz()
        path = f"/api/quizzes/{quiz['id']}/submit"
        keys = [row['id'] for row in quiz['questions']]
        before = self.state()['report']['quiz_batches']
        bodies = [{'answers': dict(zip(keys, options))} for options in ([1, 0, 2], [0, 1, 0])]
        replies = self.concurrent_posts(path, bodies)
        self.assertEqual(sorted(status for status, _ in replies), [200, 409])
        winner = next(index for index, (status, _) in enumerate(replies) if status == 200)
        won = replies[winner][1]
        self.assertEqual(won['correct'], 3 if winner == 0 else 0)
        self.assertEqual(self.request('POST', path, bodies[winner]), won)
        self.assertEqual(self.state()['report']['quiz_batches'], before + 1)
        counts = self.topic_report()['trend']
        self.assertEqual((counts[-1]['batch_id'], counts[-1]['score']), (quiz['id'], 100 if winner == 0 else 0))

    def test_independent_review_clock_preserves_legacy_mastery_and_seed_boundaries(self):
        initial = self.topic('K10')
        self.assertEqual(initial['mastery_state'], 'unassessed')
        self.assertEqual(initial['review'], {'state': 'unscheduled', 'next_review_at': None})
        self.assertEqual(self.topic('K04')['review']['state'], 'scheduled')
        seeded = self.state()['report']['learning']
        self.assertTrue(all(observation['batches'] == 0 and observation['rate'] is None
                            for observation in seeded['performance'].values()))
        self.assertFalse(seeded['risk_ranking'])
        self.assertTrue(all(not topic['trend'] for topic in seeded['topics']))
        self.assertEqual(self.topic('K04')['evidence_timeline'][0]['source'], 'sample')
        self.answer(self.quiz(), [1, 0, 2])
        self.now += timedelta(hours=6)
        weak = self.topic('K04')
        self.assertEqual((weak['state'], weak['mastery_state'], weak['score']), ('weakened', 'weakened', 66.7))
        self.assertEqual(weak['review']['state'], 'due')
        learning = self.topic('K10')
        self.assertEqual((learning['state'], learning['mastery_state'], learning['score']), ('learning', 'learning', 100))
        self.assertEqual(learning['review']['state'], 'due')
        early = self.answer(self.quiz(mode='daily', review=True), [1, 0, 2])
        self.assertEqual(early['measurement'], 'practice')
        self.assertEqual(early['state']['report']['learning']['performance']['delayed']['batches'], 0)

    def test_immediate_measurement_requires_completed_same_topic_study_before_issue(self):
        task = '/api/tasks/sample-task-1'
        self.request('PATCH', task, {'action': 'complete'})
        self.now += timedelta(minutes=1)
        immediate = self.answer(self.quiz(mode='daily', task_id='sample-task-3'), [1, 0, 2])
        self.assertEqual(immediate['measurement'], 'immediate')
        self.assertEqual(self.answer(self.quiz(), [1, 0, 2])['measurement'], 'practice')
        report = self.state()['report']['learning']['performance']
        self.assertEqual(report['immediate']['batches'], 1)
        self.assertEqual(report['practice']['batches'], 1)
        observed = [event for event in self.topic('K10')['evidence_timeline'] if event['source'] == 'observed']
        self.assertEqual([event['kind'] for event in observed], ['learning', 'quiz', 'quiz'])
        self.assertEqual(observed[0]['id'], 'sample-task-1')
        self.assertEqual([event['measurement'] for event in observed[1:]], ['immediate', 'practice'])

    def test_submit_after_study_or_pending_review_exposure_does_not_move_the_measurement_start(self):
        opened = self.quiz(mode='daily', task_id='sample-task-3')
        self.now += timedelta(minutes=1)
        self.request('PATCH', '/api/tasks/sample-task-1', {'action': 'complete'})
        self.assertEqual(self.answer(opened, [1, 0, 2])['measurement'], 'practice')
        self.now += timedelta(days=1)
        opened = self.quiz(mode='daily', review=True)
        self.quiz()
        self.assertEqual(self.answer(opened, [1, 0, 2])['measurement'], 'practice')
        self.assertEqual(self.topic_report()['retention']['eligible_count'], 0)

    def test_explicit_task_remains_valid_across_midnight_within_quiz_window(self):
        self.now = self.now.replace(hour=23, minute=55)
        opened = self.quiz(mode='daily', task_id='sample-task-3')
        self.now += timedelta(minutes=10)
        result = self.answer(opened, [1, 0, 2])
        self.assertEqual(result['correct'], 3)
        activity = next(row for row in result['state']['tasks'] if row['id'] == 'sample-task-3')
        self.assertEqual(activity['status'], 'completed')
        self.assertFalse(activity['completed_on_time'])

    def test_ambiguous_legacy_match_can_complete_task_without_advancing_review(self):
        self.answer(self.quiz(), [1, 0, 2])
        self.now += timedelta(days=1)
        due_date = self.now.date().isoformat()

        def add_same_topic_tasks(data, now, db):
            source = next(row for row in data['tasks'] if row['id'] == 'sample-task-3')
            data['tasks'].extend([
                {**source, 'id': 'alternate-review', 'date': due_date, 'type': 'review', 'start': '18:00', 'end': '18:12'},
                {**source, 'id': 'alternate-quiz', 'date': due_date},
            ])

        self.server.app.run(add_same_topic_tasks)
        result = self.answer(self.quiz(mode='daily'), [1, 0, 2])
        self.assertEqual(result['measurement'], 'practice')
        self.assertEqual(self.topic('K10')['review'], {'state': 'due', 'next_review_at': due_date})
        processed = next(row for row in result['state']['tasks'] if row['id'] == 'alternate-review')
        self.assertEqual(processed['status'], 'completed')

    def test_delayed_reviews_train_only_mixed_actual_gaps_and_keep_estimate_out_of_mastery(self):
        self.answer(self.quiz(), [1, 0, 2])
        ids = []
        for gap, options in ((1, [1, 0, 2]), (3, [0, 1, 0]), (2, [1, 0, 2])):
            self.now += timedelta(days=gap)
            attempt = self.quiz(mode='daily', review=True)
            answer = self.answer(attempt, options)
            self.assertEqual(answer['measurement'], 'delayed')
            ids.append(attempt['id'])
            if len(ids) < 3:
                self.assertEqual(self.topic_report()['retention']['status'], 'insufficient')
        report = self.state()['report']['learning']
        retention = self.topic_report()['retention']
        ranking = report['risk_ranking']
        self.assertEqual(retention['status'], 'estimated')
        self.assertEqual(retention['eligible_count'], 3)
        self.assertEqual(retention['basis_ids'], ids)
        self.assertGreater(retention['probability'], 0)
        self.assertLess(retention['probability'], 100)
        self.assertEqual(retention['gap_days'], 3)
        self.assertEqual(ranking[0]['topic_id'], 'K10')
        self.assertEqual(ranking[0]['anchor_id'], ids[-1])
        self.assertEqual(report['performance']['delayed']['basis_ids'], ids)
        grade = self.topic('K10')['mastery_state']
        self.now += timedelta(hours=12)
        later = self.topic_report()['retention']
        self.assertLess(later['probability'], retention['probability'])
        self.quiz()
        self.assertEqual(self.topic_report()['retention'], later)
        self.assertEqual(self.topic('K10')['mastery_state'], grade)

    def test_month_boundary_retains_past_anchor_and_trend_window_without_counting_old_batches(self):
        self.now = datetime(2026, 11, 30, 19, 0, tzinfo=SHANGHAI)
        first = self.quiz()
        self.answer(first, [1, 0, 2])
        self.now += timedelta(days=1)
        later = self.quiz(mode='daily', review=True)
        result = self.answer(later, [0, 1, 2])
        self.assertEqual(result['measurement'], 'delayed')
        self.assertEqual(result['state']['report']['learning']['performance']['practice']['batches'], 0)
        trend = self.topic_report()['trend']
        self.assertEqual(trend, [{'date': '2026-12-01', 'score': 66.7, 'questions': 6, 'days': 2,
                                  'mastery_state': 'learning', 'batch_id': later['id']}])

    def test_report_preserves_concept_signals_and_pairs_confidence_and_difficulty(self):
        created = self.request('POST', '/api/journals', {'text': 'range 的停止值很难。', 'topic_ids': ['K10']})
        log_id = created['logs'][0]['id']
        self.request('PATCH', f'/api/journals/{log_id}/tags', {'topic_ids': ['K10']})
        self.now += timedelta(minutes=1)
        first = self.quiz()
        first_result = self.answer(first, [0, 1, 0], confidence='high')
        retry = self.answer(first, [0, 1, 0])
        self.assertEqual(retry['confidence'], first_result['confidence'])
        self.answer(first, [0, 1, 0], expected=409, confidence='low')
        second = self.quiz()
        self.answer(second, [1, 0, 2], confidence='low')
        self.now += timedelta(days=1)
        third = self.quiz()
        self.answer(third, [0, 1, 0])
        report = self.topic_report()
        stop = next(row for row in report['concept_errors'] if row['concept_id'] == 'range-stop')
        self.assertEqual((stop['attempts'], stop['errors']), (3, 2))
        self.assertEqual(stop['signals'][0]['basis_ids'], [first['id'], third['id']])
        self.assertEqual([point['score'] for point in report['trend']], [100, 50])
        self.assertEqual([point['batch_id'] for point in report['trend']], [second['id'], third['id']])
        self.assertEqual(report['difficulty']['pairings'], [{'log_id': log_id, 'batch_id': first['id']}])
        self.assertEqual(report['difficulty']['performance']['rate'], 0)
        self.assertEqual(report['confidence']['high_on_incorrect_ids'], [first['id']])
        self.assertEqual(report['confidence']['low_on_correct_ids'], [second['id']])
        self.request('DELETE', f'/api/journals/{log_id}')
        self.assertEqual(self.topic_report()['difficulty']['log_count'], 0)
        self.assertEqual(self.topic_report()['trend'], report['trend'])

    def test_journal_delete_revokes_tags_updates_live_report_and_invalidates_exports(self):
        before = self.state()
        state = self.request('POST', '/api/journals', {'text': '=SUM(1,2)', 'minutes': 25, 'topic_ids': ['K10']})
        journal = state['logs'][0]
        path = '/api/journals/' + journal['id']
        confirmed = self.request('PATCH', path + '/tags', {'topic_ids': ['K10']})
        self.assertEqual(confirmed['logs'][0]['confirmed_topic_ids'], ['K10'])
        job = self.export()
        with ZipFile(io.BytesIO(self.request('GET', job['download_url']))) as archive:
            document = json.loads(archive.read('skillpath.json'))
            self.assertEqual(document['journals'][-1]['text'], '=SUM(1,2)')
            self.assertIn("'=SUM(1,2)", archive.read('journals.csv').decode('utf-8-sig'))
            self.assertTrue({'quiz_evidence', 'plan_versions', 'reports', 'goals', 'availability'} <= document.keys())
        state = self.request('DELETE', path)
        self.assertEqual(state['deleted_count'], 1)
        self.assertEqual(state['invalidated_exports'], 1)
        self.assertEqual(state['report']['journal_count'], before['report']['journal_count'])
        self.assertEqual(state['topics'], before['topics'])
        self.request('GET', job['download_url'], expected=404)
        empty = self.request('DELETE', '/api/journals?start=2026-11-01&end=2026-11-30')
        self.assertEqual(empty['logs'], [])
        self.assertEqual(empty['deleted_count'], len(before['logs']))

    def test_delete_preview_is_bound_to_selection_and_rejects_stale_journal(self):
        selected = self.journal('本次循环的难点。', ['K10'])
        path = '/api/journals/' + selected['id']
        self.request('PATCH', path + '/tags', {'topic_ids': ['K10']})
        original = self.request('POST', path + '/delete-preview', {})
        self.assertEqual(original['matched_count'], 1)
        self.assertEqual(original['difficulty_tag_count'], 1)
        self.assertEqual(original['affected_topic_ids'], ['K10'])
        self.assertTrue(original['quiz_evidence_unchanged'])
        self.assertEqual(original['live_month_count'], 1)
        unaffected = self.journal('另一条无关记录。')
        self.assertEqual(self.request('POST', path + '/delete-preview', {}), original)
        self.request('PATCH', path, {'text': '更正已经记录的难点。'})
        stale = self.request('DELETE', path, {'preview_token': original['preview_token']}, 409)
        self.assertEqual(stale['error']['code'], 'delete_preview_stale')
        replacement = self.request('POST', path + '/delete-preview', {})
        self.assertEqual(replacement['difficulty_tag_count'], 0)
        old_evidence = self.topic('K10')['evidence']
        deleted = self.request('DELETE', path, {'preview_token': replacement['preview_token']})
        self.assertEqual(deleted['deleted_count'], 1)
        self.assertIn(unaffected['id'], [row['id'] for row in deleted['logs']])
        self.assertEqual(self.topic('K10')['evidence'], old_evidence)

    def test_range_preview_rejects_changed_membership_or_different_bounds(self):
        today = self.now.date().isoformat()
        body = {'start': today, 'end': today}
        range_path = f'/api/journals?start={today}&end={today}'
        first = self.journal('第一条。')
        preview = self.request('POST', '/api/journals/delete-preview', body)
        self.assertEqual(preview['journal_ids'], [first['id']])
        second = self.journal('第二条。')
        self.request('DELETE', range_path, {'preview_token': preview['preview_token']}, 409)
        renewed = self.request('POST', '/api/journals/delete-preview', body)
        self.assertEqual(set(renewed['journal_ids']), {first['id'], second['id']})
        broader = f'/api/journals?start={today}&end=2026-11-20'
        self.request('DELETE', broader, {'preview_token': renewed['preview_token']}, 409)
        removed = self.request('DELETE', range_path, {'preview_token': renewed['preview_token']})
        self.assertEqual(removed['deleted_count'], 2)

    def test_delete_invalidates_affected_ready_archives_and_keeps_pending_after_restart(self):
        unaffected = self.export()
        journal = self.journal('这个内容应从受影响的旧导出中消失。')
        path = '/api/journals/' + journal['id']
        before_ready = self.request('POST', path + '/delete-preview', {})
        relevant = self.export()
        old = self.export()

        def remove_old_archive_lineage(data, now, db):
            del data['exports'][old['id']]['journal_ids']

        self.server.app.run(remove_old_archive_lineage)
        self.stop_background_worker()
        pending = self.request('POST', '/api/exports', {}, 202)
        self.request('DELETE', path, {'preview_token': before_ready['preview_token']}, 409)
        preview = self.request('POST', path + '/delete-preview', {})
        self.assertEqual(preview['affected_exports'], 2)
        current = self.request('DELETE', path, {'preview_token': preview['preview_token']})
        self.assertEqual(current['invalidated_exports'], 2)
        exports = {row['id']: row['status'] for row in current['exports']}
        self.assertEqual(exports, {unaffected['id']: 'ready', pending['id']: 'pending'})
        for job in (relevant, old):
            self.request('GET', job['download_url'], expected=404)
        self.assertIsInstance(self.request('GET', unaffected['download_url']), bytes)
        reopened = DemoApp(self.db, lambda: self.now)
        reopened.tick()
        resumed = self.request('GET', '/api/exports/' + pending['id'])
        self.assertEqual(resumed['status'], 'ready')
        self.assertNotIn('journal_ids', resumed)
        with ZipFile(io.BytesIO(self.request('GET', resumed['download_url']))) as archive:
            document = json.loads(archive.read('skillpath.json'))
            self.assertNotIn(journal['id'], [row['id'] for row in document['journals']])

    def test_export_expiry_is_checked_at_download_without_worker(self):
        job = self.export()
        self.stop_background_worker()
        self.now = datetime.fromisoformat(job['expires_at']) - timedelta(microseconds=1)
        self.assertIsInstance(self.request('GET', job['download_url']), bytes)
        self.now += timedelta(microseconds=1)
        self.request('GET', job['download_url'], expected=404)
        self.request('GET', '/api/exports/' + job['id'], expected=404)
        self.assertEqual(self.state()['exports'], [])
        with closing(self.server.app.connection()) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM archives').fetchone()[0], 0)

    def test_export_failure_is_terminal_and_replacement_can_succeed(self):
        self.stop_background_worker()
        pending = self.request('POST', '/api/exports', {}, 202)
        with patch('demo_server.build_archive', side_effect=OSError('test package failure')), patch('demo_server.traceback.print_exc'):
            self.server.app.tick()
        first = self.request('GET', '/api/exports/' + pending['id'])
        self.assertEqual(first['status'], 'failed')
        self.assertTrue(first['error'])
        self.assertNotIn('download_url', first)
        reopened = DemoApp(self.db, lambda: self.now)
        reopened.tick()
        self.assertEqual(self.request('GET', '/api/exports/' + pending['id']), first)
        replacement = self.request('POST', '/api/exports', {}, 202)
        reopened.tick()
        self.assertEqual(self.request('GET', '/api/exports/' + replacement['id'])['status'], 'ready')

    def test_sealed_month_keeps_numbers_and_releases_no_deleted_journal_trace(self):
        self.now = datetime(2026, 11, 30, 23, 59, 59, tzinfo=SHANGHAI)
        journal = self.journal('封账以后删除的私密文字。', ['K10'])
        path = '/api/journals/' + journal['id']
        self.request('PATCH', path + '/tags', {'topic_ids': ['K10']})
        self.answer(self.quiz(), [1, 0, 2], confidence='high')
        live = self.state()['report']
        self.stop_background_worker()
        self.now = datetime(2026, 12, 1, 0, 4, 59, 999999, tzinfo=SHANGHAI)
        self.assertEqual(self.state()['report_history'], [])
        self.now += timedelta(microseconds=1)
        reopened = DemoApp(self.db, lambda: self.now)
        reopened.tick()
        snapshot = self.state()['report_history'][0]
        self.assertEqual(snapshot['as_of'], '2026-11-30')
        self.assertEqual(datetime.fromisoformat(snapshot['sealed_at']), self.now)
        self.assertEqual(snapshot['version'], 2)
        self.assertNotIn('basis_ids', json.dumps(snapshot['observed']))
        self.assertEqual(snapshot['journal_count'], live['journal_count'])
        self.assertEqual(snapshot['quiz_batches'], live['quiz_batches'])
        self.assertEqual(snapshot['observed']['journal_count'], 1)
        self.assertEqual(snapshot['observed']['performance']['practice'], {'batches': 1, 'correct': 3, 'questions': 3, 'rate': 100})
        self.assertEqual(snapshot['observed']['performance']['immediate']['rate'], None)
        self.assertFalse(snapshot['journal_data_changed'])
        self.assertNotIn(journal['id'], json.dumps(snapshot))
        preview = self.request('POST', path + '/delete-preview', {})
        self.assertEqual(preview['live_month_count'], 0)
        self.assertEqual(preview['sealed_months'], ['2026-11'])
        removed = self.request('DELETE', path, {'preview_token': preview['preview_token']})
        self.assertEqual(removed['report_history'], [{**snapshot, 'journal_data_changed': True}])
        self.assertFalse(any(event['id'] == journal['id'] for event in self.topic('K10')['evidence_timeline']))
        pending = self.request('POST', '/api/exports', {}, 202)
        reopened.tick()
        ready = self.request('GET', '/api/exports/' + pending['id'])
        with ZipFile(io.BytesIO(self.request('GET', ready['download_url']))) as archive:
            raw = archive.read('skillpath.json').decode()
            self.assertNotIn(journal['id'], raw)
            self.assertNotIn(journal['text'], raw)
            records = json.loads(raw)['reports']
            self.assertIn({**snapshot, 'journal_data_changed': True}, records)

    def test_purpose_specific_consent_preserves_legacy_boolean_contract(self):
        self.assertEqual(self.state()['account']['consents'], {'plan': False, 'journal': False})
        endpoint = '/api/account/consent'
        enabled = self.request('PATCH', endpoint, {'scope': 'plan', 'enabled': True})['account']
        self.assertEqual(enabled['consents'], {'plan': True, 'journal': False})
        self.assertFalse(enabled['ai_consent'])
        both = self.request('PATCH', endpoint, {'enabled': True})['account']
        self.assertEqual(both['consents'], {'plan': True, 'journal': True})
        self.assertTrue(both['ai_consent'])
        disabled = self.request('PATCH', endpoint, {'scope': 'journal', 'enabled': False})['account']
        self.assertEqual(disabled, enabled)
        self.request('PATCH', endpoint, {'scope': 'report', 'enabled': True}, 400)
        reopened = DemoApp(self.db, lambda: self.now).route('GET', ('state',), {}, {})
        self.assertEqual(reopened['account'], disabled)

    def test_account_cooling_off_cancel_persist_and_purge(self):
        state = self.request('PATCH', '/api/account/consent', {'enabled': True})
        self.assertTrue(state['account']['ai_consent'])
        reopened = DemoApp(self.db, lambda: self.now).route('GET', ('state',), {}, {})
        self.assertEqual(reopened['account'], state['account'])
        path = '/api/account/deletion'
        pending = self.request('POST', path, {})
        self.assertEqual(pending['account']['status'], 'pending_deletion')
        due = pending['account']['deletion_due_at']
        self.assertEqual(datetime.fromisoformat(due), self.now + timedelta(days=7))
        self.assertEqual(self.request('POST', path, {})['account']['deletion_due_at'], due)
        self.now = datetime.fromisoformat(due) - timedelta(microseconds=1)
        self.assertEqual(self.state()['account']['status'], 'pending_deletion')
        self.journal('冷静期内学习继续。')
        self.assertEqual(self.request('DELETE', path)['account']['status'], 'active')
        job = self.export()
        self.request('POST', path, {})
        self.stop_background_worker()
        self.now += timedelta(days=7)
        self.request('DELETE', path, expected=410)
        state = self.state()
        self.assertEqual(state['account']['status'], 'deleted')
        self.assertFalse(state['account']['ai_consent'])
        self.assertEqual(state['logs'], [])
        self.assertEqual(state['tasks'], [])
        self.assertEqual(state['plan']['history'], [])
        self.assertEqual(state['report_history'], [])
        self.assertTrue(all(row['score'] is None for row in state['topics']))
        self.request('GET', job['download_url'], expected=410)
        with closing(self.server.app.connection()) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM archives').fetchone()[0], 0)

    def test_plan_validation_stale_edits_protection_and_append_only_revert(self):
        state = self.state()
        task = state['tasks'][0]
        task_path = '/api/tasks/' + task['id']
        self.request('PATCH', task_path, {'action': 'lock'})
        schedule = '/api/plans/preview'
        draft = self.request('POST', schedule, {'horizon': 'week'}, 201)
        publish_path = f"/api/plans/{draft['id']}/publish"
        availability = state['availability']
        availability['exceptions']['2026-11-20'] = []
        self.request('PUT', '/api/availability', availability)
        stale = self.request('POST', publish_path, {}, 409)
        self.assertIn('目标或空闲时间', stale['error']['message'])
        draft = self.request('POST', schedule, {'horizon': 'week'}, 201)
        self.assertTrue(draft['tasks'])
        self.assertFalse(any(row['date'] == '2026-11-20' for row in draft['tasks']))
        published = self.request('POST', f"/api/plans/{draft['id']}/publish", {})
        self.assertEqual(published['plan']['version'], 2)
        self.assertTrue(next(row for row in published['tasks'] if row['id'] == task['id'])['locked'])
        self.request('POST', f"/api/plans/{draft['id']}/publish", {}, 409)
        self.request('PUT', '/api/availability', {'weekly': availability['weekly'], 'exceptions': {}})
        reverted = self.request('POST', '/api/plans/revert', {})
        self.assertEqual([row['version'] for row in reverted['plan']['history']], [3, 2, 1])
        self.assertTrue(any(row['id'] == task['id'] and row['locked'] for row in reverted['tasks']))
        self.assertEqual(reverted['topics'], state['topics'])

    def test_concurrent_plan_confirmations_append_once_and_preserve_protected_tasks(self):
        self.request('PATCH', '/api/tasks/sample-task-1', {'action': 'lock'})
        seeded = self.request('PATCH', '/api/tasks/sample-task-2', {'action': 'start'})
        protected_ids = {'sample-task-1', 'sample-task-2'}
        retained = {task['id']: task for task in seeded['tasks'] if task['id'] in protected_ids}
        preview = self.request('POST', '/api/plans/preview', {'horizon': 'week'}, 201)
        path = f"/api/plans/{preview['id']}/publish"
        self.assertTrue(preview['tasks'])
        self.assertTrue(preview['replaced_task_ids'])
        self.assertFalse(set(preview['replaced_task_ids']) & protected_ids)
        replies = self.concurrent_posts(path, [{}, {}])
        self.assertEqual(sorted(status for status, _ in replies), [200, 409])
        other = next(reply for status, reply in replies if status == 409)
        self.assertIn('已发布计划的版本', other['error']['message'])
        final = self.state()
        self.assertEqual([row['version'] for row in final['plan']['history']], [2, 1])
        active = {task['id']: task for task in final['tasks']}
        for key, protected in retained.items():
            self.assertEqual(active[key], protected)
        self.assertTrue({task['id'] for task in preview['tasks']} <= active.keys())
        self.assertFalse(set(preview['replaced_task_ids']) & active.keys())

    def test_clock_change_invalidates_preview_when_replacement_scope_changes(self):
        initial = self.state()
        availability = initial['availability']
        availability['exceptions']['2026-11-19'] = [['20:00', '21:00']]
        self.request('PUT', '/api/availability', availability)
        preview = self.request('POST', '/api/plans/preview', {'horizon': 'day'}, 201)
        self.assertIn('sample-task-1', preview['replaced_task_ids'])
        self.assertTrue(preview['tasks'])
        self.assertTrue(all(task['start'] >= '20:00' for task in preview['tasks']))
        self.now = self.now.replace(hour=19, minute=1)
        denied = self.request('POST', f"/api/plans/{preview['id']}/publish", {}, 409)
        self.assertIn('可替换任务的范围', denied['error']['message'])
        self.assertEqual(self.state()['plan']['version'], initial['plan']['version'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
