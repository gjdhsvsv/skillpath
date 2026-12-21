"""Replay fixture events through the unchanged SkillPath 7adeccd domain functions."""

import sys
from hashlib import sha256
from functools import cache
from importlib import import_module
from io import BytesIO
from pathlib import Path
from subprocess import PIPE, run
from tempfile import TemporaryDirectory
from zipfile import ZipFile


BASELINE = '7adeccd6f8a496d59fed65cf20b36961857e12cb'
ROOT = Path(__file__).resolve().parents[2]
MODULE_NAMES = ('demo_data', 'reference_rules', 'knowledge_tracking', 'demo_lifecycle', 'demo_workflows')
LEGACY_SIGNALS = {
    'range_stop_included': 'includes-stop',
    'range_start_ignored': 'ignores-start',
    'range_direction_ignored': 'ignores-direction',
    'for_iterates_indices': 'index-as-value',
    'for_empty_runs_once': 'empty-runs-once',
}


@cache
def baseline_modules():
    files = [f'design/{name}.py' for name in MODULE_NAMES]
    files += ['design/curriculum.json', 'design/resources.json']
    bundled = Path(__file__).with_name('baseline-7adeccd.zip')
    if bundled.exists():
        # The classroom distribution carries only these seven original source files.
        archive = bundled.read_bytes()
        if sha256(archive).hexdigest() != '4c3dc783a2a435ec278592e99902e217b5716ffaa9182e6b359a3d4790493587':
            raise ValueError('Unexpected frozen source archive. Use the verified release or a full checkout.')
    else:
        archive = run(['git', 'archive', '--format=zip', BASELINE, *files], cwd=ROOT, check=True, stdout=PIPE).stdout
    with TemporaryDirectory(prefix='skillpath-legacy-') as folder, ZipFile(BytesIO(archive)) as source:
        source.extractall(folder, members=files)
        path = str(Path(folder) / 'design')
        previous = {name: sys.modules.pop(name) for name in MODULE_NAMES if name in sys.modules}
        sys.path.insert(0, path)
        try:
            modules = {name: import_module(name) for name in MODULE_NAMES}
        finally:
            sys.path.remove(path)
            for name in MODULE_NAMES:
                sys.modules.pop(name, None)
            sys.modules.update(previous)
    return modules


def task_row(key, topic, kind, now):
    return {'id': key, 'topic_id': topic, 'date': now.date().isoformat(),
            'start': '00:00', 'end': '23:59', 'type': kind, 'status': 'planned'}


def issue(data, workflows, key, topic, entry, now):
    body = {'topic_id': topic}
    if entry == 'immediate':
        task = task_row(f'{key}/task', topic, 'quiz', now)
        data['tasks'].append(task)
        body.update(mode='daily', task_id=task['id'])
    elif entry == 'review':
        body.update(mode='daily', review=True)
    elif entry != 'practice':
        raise ValueError(f'{key}: unknown legacy quiz entry {entry}')
    issued = workflows.create_quiz(data, body, now)
    quiz = data['quizzes'].pop(issued['id'])
    # Stable fixture aliases replace random IDs before a later event can refer to them.
    quiz['id'] = key
    data['quizzes'][key] = quiz


def submit(data, workflows, quiz_id, grading, now):
    quiz = data['quizzes'][quiz_id]
    answers = {}
    for row, value in zip(quiz['questions'], grading, strict=True):
        wrong = [index for index in range(len(row['options'])) if index != row['answer']]
        signal = LEGACY_SIGNALS.get(value, value)
        matches = [int(index) for index, option in row['signals'].items() if option['id'] == signal]
        fallback = next((index for index in wrong if str(index) not in row['signals']), wrong[0])
        answers[row['id']] = row['answer'] if value is True else (matches[0] if matches else fallback)
    workflows.submit_quiz(data, quiz, answers, now)


def snapshot(data, workflows, knowledge, topic, event, now):
    live = workflows.current_report(data, now)
    learning = live['learning']
    topic_report = next(row for row in learning['topics'] if row['topic_id'] == topic)
    mastery, _ = knowledge.knowledge_projection([row for row in data['evidence'] if row['topic_id'] == topic], now)
    evidence = {row['id']: row for row in data['evidence'] if not knowledge.sample_record(row)}
    quiz_fields = ('measurement', 'measurement_reason', 'elapsed_hours', 'anchor_id', 'anchor_at',
                   'anchor_kind', 'correct', 'total', 'date')
    quizzes = {
        key: {
            'bank_version': quiz['bank_version'],
            'question_ids': [row['id'] for row in quiz['questions']],
            'evidence_anchor': quiz['evidence_anchor'],
            **{field: evidence[key][field] for field in quiz_fields if field in evidence.get(key, {})},
            **({'results': quiz['result']['results']} if 'result' in quiz else {}),
        }
        for key, quiz in data['quizzes'].items()
    }
    observed = {
        'month': live['month'],
        'report_bank_version': learning['bank_version'],
        'report_quiz_batches': live['quiz_batches'],
        'mastery': {**{field: mastery[field] for field in ('state', 'score', 'days', 'questions')},
                    'correct': sum(row['correct'] for row in mastery['evidence'])},
        'performance': learning['performance'],
        'trend': topic_report['trend'],
        'concept_errors': {
            row['concept_id']: {
                'attempts': row['attempts'],
                'errors': row['errors'],
                'basis_ids': row['basis_ids'],
                'signals': {signal['id']: {'count': signal['count'], 'basis_ids': signal['basis_ids']}
                            for signal in row['signals']},
            }
            for row in topic_report['concept_errors']
        },
        'review': mastery['review'],
        'latest_exposure': knowledge.latest_exposure(data, topic, now),
        'quizzes': quizzes,
    }
    if 'seal' in event:
        sealed = data.get('report_history', {}).get(event['seal'])
        observed['sealed'] = {
            'month': sealed['month'], 'sealed_at': sealed['sealed_at'], 'quiz_batches': sealed['quiz_batches'],
            'observed': sealed['observed']['performance'],
        } if sealed else None
    return observed


def run_legacy(topic, events):
    """Return original-code projections at fixture checkpoints with in-memory profile data."""
    modules = baseline_modules()
    demo_data = modules['demo_data']
    workflows = modules['demo_workflows']
    knowledge = modules['knowledge_tracking']
    lifecycle = modules['demo_lifecycle']
    start = knowledge.instant(events[0]['at'])
    data = demo_data.seed(start)
    # Scenarios begin with a clean profile. Only the explicit sample event imports seed evidence.
    data.update(evidence=[], tasks=[], logs=[], history=[])
    checkpoints = {}
    for event in events:
        key = event['id']
        now = knowledge.instant(event['at'])
        kind = event['type']
        lifecycle.seal_reports(data, now)
        if kind == 'study':
            # The synthetic history supplies completed learning, independent of plan/prerequisite setup.
            task = task_row(key, topic, 'study', now)
            workflows.task_completed(task, now)
            data['tasks'].append(task)
        elif kind == 'issue':
            issue(data, workflows, key, topic, event['entry'], now)
        elif kind == 'submit':
            submit(data, workflows, event['quiz'], event['answers'], now)
        elif kind == 'research' and event.get('legacy_practice'):
            issue(data, workflows, key, topic, 'practice', now)
            submit(data, workflows, key, event['answers'], now)
        elif kind == 'sample':
            data['evidence'].extend(demo_data.seed(now)['evidence'])
        elif kind == 'check':
            checkpoints[key] = snapshot(data, workflows, knowledge, topic, event, now)
        elif kind not in {'research', 'offline'}:
            raise ValueError(f'{key}: unknown fixture event {kind}')
    return checkpoints
