"""Compare pre-feedback and current evidence on an offline SQLite backup, read only.
Print no account names, log text, question IDs or answers. Never modifies a plan.
"""
import argparse
from datetime import datetime
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'design'))
from demo_data import SHANGHAI, tracked_topics
from demo_workflows import plan_context
from knowledge_tracking import FOUNDATION_TOPICS, knowledge_projection


def differences(data, now):
    if data.get('profile_mode') != 'learner':
        return {'skipped': 'demo'}
    rows = {}
    for row in data['evidence']:
        rows.setdefault(row['topic_id'], []).append(row)
    changed = {}
    for key in sorted(FOUNDATION_TOPICS):
        def measure(new):
            view, _ = knowledge_projection(rows.get(key, []), now, pilot_topics=tracked_topics(data), learner=new)
            return {k: view.get(k) for k in ('core_state', 'score', 'questions', 'next_review_at')}
        old, new = measure(False), measure(True)
        if old != new:
            changed[key] = {'before': old, 'after': new}
    start = now.date().isoformat()
    end = max([start] + [task['date'] for task in data['tasks']])
    context, fixed, _ = plan_context(data, start, end, now)
    protected = {row['id'] for row in fixed}
    affected = []
    for task in data['tasks']:
        if task['date'] < start or task['status'] not in ('planned', 'in_progress'):
            continue
        key = task['topic_id']
        impact = (set(context['knowledge'][key]['prerequisites']) | {key}) & changed.keys()
        if impact:
            affected.append({'day': task['date'], 'topic': key, 'type': task['type'],
                             'depends_on_changes': sorted(impact), 'protected': task['id'] in protected})
    return {'changes': changed, 'future': affected, 'unchanged_seals': len(data.get('report_history', {}))}


def inspect_backup(path, now):
    db = sqlite3.connect(path.resolve().as_uri() + '?mode=ro&immutable=1', uri=True)
    try:
        return [differences(json.loads(body), now) for body, in db.execute('SELECT body FROM profile ORDER BY id')]
    finally:
        db.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('backup', type=Path, help='Standalone consistent SQLite snapshot, never a live WAL database')
    args = parser.parse_args()
    if not args.backup.is_file() or Path(str(args.backup) + '-wal').exists():
        parser.error('Use an offline snapshot created with the SQLite backup API')
    now = datetime.now(SHANGHAI)
    print(json.dumps({'at': now.isoformat(), 'preview_only': True, 'profiles': inspect_backup(args.backup, now)},
                     ensure_ascii=False, indent=2))
