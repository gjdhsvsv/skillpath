"""Small, deterministic lifecycle rules for the local SkillPath profile."""

import hashlib
import json
import secrets
from datetime import date, datetime, time, timedelta

from demo_data import SHANGHAI, tracked_topics
from knowledge_tracking import (
    monthly_measures, observed_activity, reported_quiz_batches, sample_record,
)
from reference_rules import monthly_rate

CONSENT_SCOPES = ('plan', 'journal')
EXPORT_RETENTION = timedelta(hours=24)
EXPORT_FAILURE = '导出生成失败，可以重新申请。'
SEAL_TIME = time(0, 5, tzinfo=SHANGHAI)


def consent_preferences(account):
    recorded = account.get('consents')
    recorded = recorded if isinstance(recorded, dict) else {}
    return {scope: recorded.get(scope) is True for scope in CONSENT_SCOPES}


def account_view(account):
    preferences = consent_preferences(account)
    previous = account.get('consents')
    ambiguous = (not isinstance(previous, dict) and account.get('ai_consent', False) is not False
                 or isinstance(previous, dict) and any(type(previous.get(k)) is not bool for k in CONSENT_SCOPES))
    return {**account, 'consents': preferences, 'ai_consent': all(preferences.values()),
            **({'confirm_scopes': True} if ambiguous else {})}


def export_deadline(job):
    return datetime.fromisoformat(job['requested_at']) + EXPORT_RETENTION


def public_export(job):
    result = {key: job[key] for key in ('id', 'status', 'requested_at', 'ready_at', 'error') if key in job}
    result['expires_at'] = export_deadline(job).isoformat()
    if job['status'] == 'ready':
        result['download_url'] = f"/api/exports/{job['id']}/download"
    return result


def maintain_exports(exports, now, db, *, account_id=1, read_only=False):
    for export_id, job in list(exports.items()):
        if export_deadline(job) <= now:
            if not read_only:
                db.execute('DELETE FROM archives WHERE account_id = ? AND id = ?', (account_id, export_id))
            del exports[export_id]
    ready = [key for key, job in exports.items() if job['status'] == 'ready']
    if ready:
        stored = {row[0] for row in db.execute('SELECT id FROM archives WHERE account_id = ?', (account_id,))}
        for key in ready:
            if key not in stored:
                exports[key].update(status='failed', error=EXPORT_FAILURE)


def next_month_start(month):
    first = date.fromisoformat(month + '-01')
    return (first + timedelta(days=32)).replace(day=1)


def next_maintenance(data, now):
    deadlines = [export_deadline(job) if job['status'] != 'pending' else now
                 for job in data['exports'].values()]
    if data['account']['deletion_due_at']:
        deadlines.append(datetime.fromisoformat(data['account']['deletion_due_at']))
    history = data.get('report_history', {})
    first_open_month = min((row['date'][:7] for name in ('tasks', 'evidence', 'logs') for row in data[name]
                            if row['date'][:7] not in history), default=None)
    if first_open_month:
        deadlines.append(datetime.combine(next_month_start(first_open_month), SEAL_TIME))
    return min(deadlines).isoformat() if deadlines else None


def report_history(data):
    records = data.get('report_history', {})
    return [records[month] for month in sorted(records, reverse=True)]


def seal_reports(data, now):
    history = data.get('report_history', {})
    pilot_topics = tracked_topics(data)
    months = {row['date'][:7] for name in ('tasks', 'evidence', 'logs') for row in data[name]}
    for month in sorted(months - history.keys()):
        next_month = next_month_start(month)
        seal_at = datetime.combine(next_month, SEAL_TIME)
        if now < seal_at:
            continue
        cutoff = datetime.combine(next_month, time.min, tzinfo=SHANGHAI)
        tasks = [row for row in data['tasks'] if row['date'].startswith(month)]
        activity, measured = observed_activity(data, now)
        journals = [row for row in data['logs'] if row['date'].startswith(month)]
        completed = sum(
            row.get('completed_on_time', False) and bool(row.get('completed_at'))
            and datetime.fromisoformat(row['completed_at']) < cutoff for row in tasks
        )
        observed = monthly_measures(activity, measured, pilot_topics, month, before=cutoff, sealed=True)
        observed['journal_count'] = sum(not sample_record(row) for row in journals)
        history[month] = {
            'month': month, 'version': 2, 'as_of': (next_month - timedelta(days=1)).isoformat(),
            'sealed_at': seal_at.isoformat(), 'recorded_at': now.isoformat(), 'journal_data_changed': False,
            'committed': len(tasks), 'completed_on_time': completed,
            'completion_rate': monthly_rate(len(tasks), completed),
            'quiz_batches': reported_quiz_batches(data, now, month=month, before=cutoff),
            'journal_count': len(journals), 'observed': observed,
        }
    if history:
        data['report_history'] = history


def affected_journal_exports(data, ids):
    return [
        key for key, job in data['exports'].items()
        if ids and job['status'] == 'ready'
        and ('journal_ids' not in job or ids.intersection(job['journal_ids']))
    ]


def remove_journal_records(data, journal_ids, export_ids):
    """Apply the profile changes shared by live deletion and recovery."""
    ids = set(journal_ids)
    removed = [row for row in data['logs'] if row['id'] in ids]
    data['logs'] = [row for row in data['logs'] if row['id'] not in ids]
    history = data.get('report_history', {})
    for row in removed:
        month = row['date'][:7]
        if month in history:
            history[month]['journal_data_changed'] = True
    removed_exports = [data['exports'].pop(key, None) for key in export_ids]
    if removed or any(item is not None for item in removed_exports):
        data['revision'] += 1
    return len(removed)


def journal_delete_preview(data, rows, scope, now):
    ids = {row['id'] for row in rows}
    packages = affected_journal_exports(data, ids)
    current_month = now.date().isoformat()[:7]
    sealed_months = sorted({row['date'][:7] for row in rows}.intersection(data.get('report_history', {})))
    impact = {
        'matched_count': len(rows), 'journal_ids': sorted(ids),
        'difficulty_tag_count': sum(len(row['confirmed_topic_ids']) for row in rows),
        'affected_topic_ids': sorted({topic for row in rows for topic in row['confirmed_topic_ids']}),
        'affected_exports': len(packages),
        'live_month_count': sum(row['date'].startswith(current_month) for row in rows),
        'sealed_months': sealed_months, 'quiz_evidence_unchanged': True,
    }
    # The token is a compare-and-swap value, not an authorization credential.
    # Scope includes request bounds even when two selections happen to match.
    watched = [scope, sorted(rows, key=lambda row: row['id']), impact, sorted(packages)]
    payload = json.dumps(watched, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
    impact['preview_token'] = hashlib.sha256(payload).hexdigest()
    return impact, packages


def same_preview(candidate, issued):
    return isinstance(candidate, str) and candidate.isascii() and secrets.compare_digest(candidate, issued)
