"""Exercise the same HTTP API used by the new UI against an isolated SQLite file."""

import io
import json
import sys
import tempfile
import threading
import time
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'design'))

from demo_data import SHANGHAI
from demo_server import DemoApp, DemoServer
from learning_catalog import CATALOG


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
            self.assertEqual(response.status, expected, f'{method} {path}')
            contents = response.read()
            return json.loads(contents) if response.headers.get_content_type() == 'application/json' else contents

    def state(self):
        return self.request('GET', '/api/state')

    def topic(self, key):
        return next(row for row in self.state()['topics'] if row['id'] == key)

    def answer(self, quiz, options, expected=200):
        answers = dict(zip((row['id'] for row in quiz['questions']), options))
        return self.request('POST', f"/api/quizzes/{quiz['id']}/submit", {'answers': answers}, expected)

    def export(self):
        job = self.request('POST', '/api/exports', {}, 202)
        self.assertEqual(job['status'], 'pending')
        for _ in range(60):
            job = self.request('GET', '/api/exports/' + job['id'])
            if job['status'] == 'ready':
                return job
            time.sleep(0.05)
        self.fail('asynchronous export did not complete')

    def learning_report(self, month=None):
        suffix = f'?month={month}' if month else ''
        return self.request('GET', '/api/learning/report' + suffix)

    def learning_probe(self, skill_id='K10.range-stop'):
        return self.request('POST', '/api/learning/probes', {'skill_id': skill_id}, 201)

    def learning_answer(self, probe, option_id, expected=200):
        url = f"/api/learning/probes/{probe['id']}/submit"
        return self.request('POST', url, {'option_id': option_id}, expected)

    def learning_skill(self, report, skill_id='K10.range-stop'):
        return next(row for row in report['subskills'] if row['id'] == skill_id)

    def learning_item(self, probe):
        family = CATALOG[probe['skill_id']]['families'][probe['family']]
        return next(item for item in family if item['variant'] == probe['variant'])

    def pass_learning_probe(self, probe):
        self.now += timedelta(seconds=15)
        return self.learning_answer(probe, self.learning_item(probe)['answer'])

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

    def test_learning_report_keeps_legacy_quizzes_and_engagement_out_of_pilot_evidence(self):
        before = self.learning_report()
        self.assertEqual({row['id'] for row in before['subskills']}, {
            'K09.for-items', 'K10.range-stop', 'K10.range-index',
        })
        self.assertEqual(before['coverage']['pilot_subskills'], 3)
        self.assertEqual(before['coverage']['observed_subskills'], 0)

        for _ in range(2):
            quiz = self.request('POST', '/api/quizzes', {'topic_id': 'K10'}, 201)
            self.answer(quiz, [1, 0, 2])
            self.now += timedelta(days=1)
        self.assertEqual(self.topic('K10')['core_state'], 'mastered')
        self.request('POST', '/api/journals', {'text': '复习了 range', 'minutes': 45, 'topic_ids': ['K10']})
        after = self.learning_report()
        self.assertEqual(after['coverage'], before['coverage'])
        self.assertTrue(all(not row['observations'] for row in after['subskills']))

    def test_issued_learning_probe_exposes_no_answer_and_is_not_yet_evidence(self):
        probe = self.learning_probe()
        self.assertEqual(probe['skill_id'], 'K10.range-stop')
        self.assertEqual(len({option['id'] for option in probe['options']}), len(probe['options']))
        self.assertTrue(all(set(option) == {'id', 'text'} for option in probe['options']))
        self.assertTrue({'answer', 'correct_option', 'correct_option_id', 'feedback'}.isdisjoint(probe))

        after = self.learning_report()
        self.assertEqual(after['coverage']['observation_count'], 0)
        self.assertEqual(self.learning_skill(after)['observations'], [])

    def test_learning_hint_is_recorded_server_side_and_retry_does_not_duplicate(self):
        probe = self.learning_probe()
        hint = self.request('POST', f"/api/learning/probes/{probe['id']}/help", {})
        self.assertTrue(hint['help_used'])
        self.assertTrue(hint['hint']['text'])
        self.now += timedelta(seconds=12)
        expected = self.learning_item(probe)['answer']
        result = self.learning_answer(probe, expected)
        observation = result['observation']
        self.assertTrue(observation['correct'])
        self.assertTrue(observation['help_used'])
        self.assertEqual(observation['signal'], 'assisted')
        self.assertEqual(result['report']['coverage']['observation_count'], 1)
        self.assertEqual(result['report']['coverage']['independent_count'], 0)
        self.assertEqual(self.topic('K10')['core_state'], 'unassessed')

        self.now += timedelta(minutes=31)
        retry = self.learning_answer(probe, expected)
        self.assertEqual(retry['observation'], observation)
        self.assertEqual(retry['report']['coverage']['observation_count'], 1)
        alternate = next(option['id'] for option in probe['options'] if option['id'] != expected)
        self.learning_answer(probe, alternate, expected=409)

    def test_learning_repeat_after_fresh_practice_items_are_used_stays_practice(self):
        skill = 'K10.range-stop'
        families = CATALOG[skill]['families']
        fresh_count = sum(len(families[key]) for key in ('diagnostic', 'confirmation', 'disambiguation'))
        seen = set()
        for _ in range(fresh_count):
            probe = self.learning_probe(skill)
            seen.add(probe['variant'])
            self.request('POST', f"/api/learning/probes/{probe['id']}/help", {})
            self.pass_learning_probe(probe)
        self.assertEqual(len(seen), fresh_count)

        repeated = self.learning_probe(skill)
        self.assertIn(repeated['variant'], seen)
        report = self.pass_learning_probe(repeated)
        self.assertEqual(report['observation']['signal'], 'repeated')
        self.assertFalse(report['observation']['first_seen'])
        self.assertEqual(report['report']['coverage']['independent_count'], 0)

    def test_learning_boundary_error_recommends_contrastive_probe(self):
        initial = self.learning_probe()
        self.assertEqual(initial['family'], 'diagnostic')
        wrong = next(option['id'] for option in self.learning_item(initial)['options']
                     if option.get('pattern_id') == 'stop_included')
        self.now += timedelta(seconds=15)
        result = self.learning_answer(initial, wrong)
        self.assertFalse(result['observation']['correct'])
        self.assertEqual(result['observation']['pattern_id'], 'stop_included')
        skill = self.learning_skill(result['report'])
        hypotheses = {candidate['id']: candidate for candidate in skill['patterns']}
        self.assertEqual(hypotheses['stop_included']['count'], 1)
        self.assertEqual(hypotheses['stop_included']['status'], 'suspected')
        self.assertEqual(skill['next_probe']['family'], 'disambiguation')

        followup = self.learning_probe()
        self.assertEqual(followup['family'], 'disambiguation')
        self.assertNotEqual(followup['variant'], initial['variant'])
        second = self.pass_learning_probe(followup)
        skill = self.learning_skill(second['report'])
        self.assertEqual(skill['status'], 'conflicting_evidence')
        by_id = {row['id']: row for row in skill['observations']}
        self.assertFalse(by_id[result['observation']['id']]['correct'])
        self.assertTrue(by_id[second['observation']['id']]['correct'])

    def test_learning_retention_requires_elapsed_time_and_a_new_variant(self):
        self.now = self.now.replace(hour=23, minute=55)
        issued = []
        for _ in range(2):
            probe = self.learning_probe()
            issued.append(probe)
            self.pass_learning_probe(probe)
        self.assertEqual(len({probe['family'] for probe in issued}), 2)
        last_practice = self.now

        self.now += timedelta(minutes=15)
        next_probe = self.learning_skill(self.learning_report())['next_probe']
        if next_probe['family'] == 'retention':
            self.assertGreater(datetime.fromisoformat(next_probe['available_at']), self.now)

        self.now = last_practice + timedelta(hours=24, seconds=1)
        delayed = self.learning_probe()
        self.assertEqual(delayed['family'], 'retention')
        self.assertNotIn(delayed['variant'], {probe['variant'] for probe in issued})
        result = self.pass_learning_probe(delayed)
        self.assertTrue(result['observation']['first_seen'])
        self.assertEqual(result['observation']['signal'], 'independent')
        self.assertTrue(result['observation']['retention_eligible'])
        self.assertGreaterEqual(result['observation']['delay_hours'], 24)
        self.assertEqual(result['report']['coverage']['independent_count'], 3)

        transfer = self.learning_probe()
        self.assertEqual(transfer['family'], 'transfer')
        wrong = next(option['id'] for option in transfer['options'] if option['id'] != self.learning_item(transfer)['answer'])
        self.now += timedelta(seconds=15)
        skill = self.learning_skill(self.learning_answer(transfer, wrong)['report'])
        self.assertEqual(skill['dimensions']['retention']['status'], 'supported')
        self.assertEqual(skill['dimensions']['retention']['basis_ids'], [result['observation']['id']])
        self.assertEqual(skill['dimensions']['transfer']['status'], 'needs_practice')
        self.assertEqual(skill['status'], 'transfer_gap')

    def test_learning_retention_checks_exposures_after_a_probe_is_issued(self):
        for _ in range(2):
            self.pass_learning_probe(self.learning_probe())
        self.now += timedelta(days=1)
        delayed = self.learning_probe()
        self.assertEqual(delayed['family'], 'retention')

        self.now += timedelta(seconds=1)
        self.request('POST', '/api/quizzes', {'topic_id': 'K10'}, 201)
        disturbed = self.pass_learning_probe(delayed)
        self.assertTrue(disturbed['observation']['correct'])
        self.assertFalse(disturbed['observation']['retention_eligible'])
        self.assertEqual(self.learning_skill(disturbed['report'])['dimensions']['retention']['status'], 'limited')

    def test_learning_report_scopes_coverage_to_month_and_keeps_historical_cutoff(self):
        self.now = self.now.replace(day=30, hour=23, minute=50)
        first = self.learning_probe('K09.for-items')
        self.now += timedelta(seconds=15)
        self.learning_answer(first, self.learning_item(first)['answer'])
        november = self.learning_report('2026-11')
        self.assertEqual(november['coverage']['observed_subskills'], 1)
        self.assertEqual(november['coverage']['independent_count'], 1)
        self.assertEqual(self.topic('K09')['core_state'], 'mastered')  # Seeded legacy mastery, unchanged by the pilot.

        self.now += timedelta(minutes=20)
        second = self.learning_probe('K10.range-index')
        self.now += timedelta(seconds=15)
        self.learning_answer(second, self.learning_item(second)['answer'])
        december = self.learning_report()
        self.assertEqual(december['month'], '2026-12')
        self.assertEqual(december['coverage']['observed_subskills'], 1)
        self.assertEqual(len(self.learning_skill(december, 'K09.for-items')['observations']), 1)
        historical = self.learning_report('2026-11')
        self.assertEqual(self.learning_skill(historical, 'K10.range-index')['observations'], [])
        self.assertEqual(historical['coverage'], november['coverage'])
        self.assertEqual(datetime.fromisoformat(historical['evidence_cutoff_at']).date().isoformat(), '2026-11-30')

    def test_learning_comparison_requires_a_later_comparable_attempt_and_links_both_results(self):
        initial = self.learning_probe()
        wrong = next(option['id'] for option in self.learning_item(initial)['options']
                     if option.get('pattern_id') == 'stop_included')
        self.now += timedelta(seconds=15)
        before = self.learning_answer(initial, wrong)['observation']
        for _ in range(2):
            result = self.pass_learning_probe(self.learning_probe())
            self.assertEqual(self.learning_skill(result['report'])['before_after']['status'], 'no_comparable_pair')

        self.now += timedelta(days=1)
        comparable = self.learning_probe()
        self.assertEqual(comparable['family'], initial['family'])
        self.assertNotEqual(comparable['variant'], initial['variant'])
        result = self.pass_learning_probe(comparable)
        pair = self.learning_skill(result['report'])['before_after']
        self.assertEqual(pair['status'], 'improved')
        self.assertEqual(pair['basis_ids'], [before['id'], result['observation']['id']])
        self.assertFalse(pair['before']['correct'])
        self.assertTrue(pair['after']['correct'])

    def test_learning_observations_are_exported_and_purged_with_account(self):
        pending = self.learning_probe('K09.for-items')
        completed = self.pass_learning_probe(self.learning_probe())['observation']
        job = self.export()
        with ZipFile(io.BytesIO(self.request('GET', job['download_url']))) as archive:
            document = json.loads(archive.read('skillpath.json'))
            self.assertEqual([row['id'] for row in document['learning_observations']], [completed['id']])
            exposure = next(row for row in document['learning_probe_exposures'] if row['id'] == pending['id'])
            self.assertTrue({'answer', 'item', 'hints', 'options', 'correct_option'}.isdisjoint(exposure))

        self.request('POST', '/api/account/deletion', {})
        self.now += timedelta(days=7)
        self.request('GET', '/api/learning/report', expected=410)
        self.request('GET', job['download_url'], expected=410)
        with closing(self.server.app.connection()) as db:
            profile = json.loads(db.execute('SELECT body FROM profile WHERE id = 1').fetchone()[0])
        self.assertNotIn('learning_pilot', profile)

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
        self.assertEqual(self.request('DELETE', path)['account']['status'], 'active')
        job = self.export()
        self.request('POST', path, {})
        self.now += timedelta(days=7)
        self.request('DELETE', path, expected=410)
        state = self.state()
        self.assertEqual(state['account']['status'], 'deleted')
        self.assertFalse(state['account']['ai_consent'])
        self.assertEqual(state['logs'], [])
        self.assertEqual(state['tasks'], [])
        self.assertEqual(state['plan']['history'], [])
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
        self.request('POST', publish_path, {}, 409)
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


if __name__ == '__main__':
    unittest.main(verbosity=2)
