"""BKT mastery posterior and FSRS-lite stability for SkillPath 2.0 coach mode."""

from datetime import timedelta

P_MASTERY = 0.85
P_INIT = 0.0
T_LEARN = 0.15
G_GUESS = {'L0': 0.30, 'L1': 0.30, 'L2': 0.20, 'L3': 0.05, 'L4': 0.05}
S_SLIP = {'L0': 0.05, 'L1': 0.08, 'L2': 0.10, 'L3': 0.12, 'L4': 0.15}
W_EVIDENCE = {'formal_independent': 1.0, 'practice': 0.6, 'hinted': 0.4, 'scaffold': 0.3}
S_INIT = 1.0
S_MIN = 0.5
S_SUCCESS_FACTOR = 0.5
S_FAIL_FACTOR = 0.4
MIN_REVIEW_DELAY = timedelta(hours=24)
PREDICTION_HORIZON = timedelta(days=3)


def instant(value):
    from datetime import datetime
    if isinstance(value, datetime):
        from demo_data import SHANGHAI
        return value if value.tzinfo else value.replace(tzinfo=SHANGHAI)
    from knowledge_tracking import instant as parse
    return parse(value)


def new_state(difficulty=2.0, scaffold='L1'):
    return {
        'p_learned': P_INIT, 'stability': S_INIT, 'difficulty': float(difficulty),
        'last_attempt_at': None, 'evidence_days': [], 'independent_success_at': None,
        'independent_failure_at': None, 'ever_mastered': False, 'scaffold': scaffold,
        'attempts': 0, 'last_error_tag': None, 'error_counts': {}, 'migrated': False,
    }


def bkt_update(p, correct, *, scaffold, weight):
    p_pred = p + (1 - p) * T_LEARN
    g = G_GUESS.get(scaffold, 0.2)
    s = S_SLIP.get(scaffold, 0.1)
    if correct:
        p_obs = p_pred * (1 - s) / (p_pred * (1 - s) + (1 - p_pred) * g)
    else:
        p_obs = p_pred * s / (p_pred * s + (1 - p_pred) * (1 - g))
    return max(0.0, min(1.0, (1 - weight) * p_pred + weight * p_obs))


def predicted_recall(stability, elapsed_days):
    return (1 + elapsed_days / (9 * stability)) ** -1


def fsrs_update(stability, correct, elapsed_days):
    r = predicted_recall(stability, max(0.0, elapsed_days))
    if correct:
        return stability * (1 + S_SUCCESS_FACTOR * (1 - r))
    return max(S_MIN, S_FAIL_FACTOR * stability)


def _days_between(later, earlier):
    return (later - earlier).total_seconds() / 86400


def next_review_at(entry, now):
    """Later of the FSRS due date and 24 hours after the last observed attempt."""
    if not entry.get('attempts') or not entry.get('last_attempt_at'):
        return None
    last = instant(entry['last_attempt_at'])
    due = last + timedelta(days=entry['stability'])
    return max(due, last + MIN_REVIEW_DELAY)


def state_of(entry, now):
    if not entry or not entry.get('attempts'):
        return 'unassessed'
    success = entry.get('independent_success_at')
    failure = entry.get('independent_failure_at')
    days = entry.get('evidence_days') or []
    mastered = (entry.get('p_learned', 0) >= P_MASTERY and success
                and instant(success).date().isoformat() in days[-2:]
                and not (failure and instant(failure) > instant(success)))
    if mastered:
        return 'mastered'
    if entry.get('ever_mastered'):
        return 'weakened'
    return 'learning'


def update_skill(skill_state, skill_id, correct, *, scaffold, weight, at, error_tag=None,
                 difficulty=2.0, formal_independent=False, evidence_day=None):
    """Update one skill entry in place and return the new state string."""
    entry = skill_state.get(skill_id)
    if entry is None:
        entry = new_state(difficulty, scaffold)
        skill_state[skill_id] = entry
    at_dt = instant(at)
    at_iso = at_dt.isoformat()
    elapsed = _days_between(at_dt, instant(entry['last_attempt_at'])) if entry.get('last_attempt_at') else 0.0
    entry['p_learned'] = bkt_update(entry['p_learned'], correct, scaffold=scaffold, weight=weight)
    entry['stability'] = fsrs_update(entry['stability'], correct, max(0.0, elapsed))
    entry['attempts'] += 1
    entry['last_attempt_at'] = at_iso
    day = evidence_day or at_dt.date().isoformat()
    if day not in entry['evidence_days']:
        entry['evidence_days'].append(day)
        entry['evidence_days'].sort()
    entry['scaffold'] = scaffold
    if formal_independent:
        if correct:
            entry['independent_success_at'] = at_iso
        else:
            entry['independent_failure_at'] = at_iso
    if not correct:
        entry['last_error_tag'] = error_tag
        if error_tag:
            entry['error_counts'][error_tag] = entry['error_counts'].get(error_tag, 0) + 1
            if formal_independent:
                entry['difficulty'] = min(5.0, entry['difficulty'] + 0.5)
    state = state_of(entry, at_dt)
    if state == 'mastered':
        entry['ever_mastered'] = True
    return state


def scaffold_for(entry):
    """Next scaffold level for a skill based on current state."""
    if not entry or not entry.get('attempts'):
        return 'L1'
    p = entry.get('p_learned', 0)
    current = entry.get('scaffold', 'L1')
    last_failed = entry.get('independent_failure_at') and (
        not entry.get('independent_success_at')
        or instant(entry['independent_failure_at']) > instant(entry['independent_success_at']))
    if current in ('L0', 'L1', 'L2') and p >= 0.5:
        return 'L3'
    if current == 'L3' and last_failed:
        return 'L2'
    return current


def skill_view(entry, now, *, skill_id=None, difficulty=None):
    if entry is None:
        entry = new_state(difficulty or 2.0)
    now_dt = instant(now) if isinstance(now, str) else now
    state = state_of(entry, now_dt)
    last = entry.get('last_attempt_at')
    elapsed = max(0.0, _days_between(now_dt, instant(last))) if last else 0.0
    due = next_review_at(entry, now_dt)
    return {
        'id': skill_id, 'p': round(entry['p_learned'], 4), 'stability': round(entry['stability'], 3),
        'difficulty': entry['difficulty'], 'state': state, 'scaffold': entry.get('scaffold', 'L1'),
        'attempts': entry.get('attempts', 0), 'last_attempt_at': last,
        'evidence_days': list(entry.get('evidence_days', [])),
        'independent_success_at': entry.get('independent_success_at'),
        'next_review_at': due.isoformat() if due else None,
        'predicted_recall': round(predicted_recall(entry['stability'], elapsed), 3) if last else None,
        'last_error_tag': entry.get('last_error_tag'),
        'error_counts': dict(entry.get('error_counts', {})),
        'ever_mastered': bool(entry.get('ever_mastered')),
        'uncalibrated': True,
    }


def retention_view(entry, now):
    """FSRS-based recall probability for the report (coach profiles)."""
    if not entry or not entry.get('attempts') or not entry.get('last_attempt_at'):
        return {'status': 'insufficient', 'probability': None, 'half_life_days': None,
                'gap_days': None, 'reason': '尚无该子技能的作答记录。'}
    now_dt = instant(now) if isinstance(now, str) else now
    elapsed = max(0.0, _days_between(now_dt + PREDICTION_HORIZON, instant(entry['last_attempt_at'])))
    return {'status': 'estimated', 'probability': round(100 * predicted_recall(entry['stability'], elapsed), 1),
            'half_life_days': round(entry['stability'] * 9, 2), 'gap_days': round(elapsed, 2),
            'predicted_at': (now_dt + PREDICTION_HORIZON).isoformat(),
            'reason': 'FSRS-lite 未校准估计，仅作展示，不作为解锁依据。'}
