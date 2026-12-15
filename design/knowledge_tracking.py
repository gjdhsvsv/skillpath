"""Derive knowledge views and report only traceable observations of learning."""

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from itertools import islice
from math import log, log1p

from demo_data import QUESTION_BANK_VERSION, QUESTIONS, SHANGHAI, TOPICS, tracked_topics
from pilot_questions import PRACTICE, practice_form
from reference_rules import MASTERY_WINDOW_DAYS, REVIEW_INTERVAL_DAYS, REVIEW_MIN_CORRECT, mastery, monthly_rate

REPORT_VERSION = 'knowledge-tracking-2'
FORMAL_COHORTS = ('immediate', 'delayed')
FORMAL_TRACE_FIELDS = ('form_id', 'form_version', 'issued_at', 'seen_before', 'hinted', 'items')
MEASUREMENT_TRACE_FIELDS = ('measurement_reason', 'elapsed_hours', 'anchor_id', 'anchor_at')
MIN_REVIEW_DELAY = timedelta(hours=24)
FOUNDATION_TOPICS = tuple(f'K{n:02d}' for n in range(1, 9))
FOUNDATION_RULE = 'fixed-foundation-v1'
PREDICTION_HORIZON = timedelta(days=3)
DIFFICULTY_OUTCOME_WINDOW = timedelta(days=7)
RETENTION_MIN_OBSERVATIONS = 3
RETENTION_MIN_INTERVALS = 2
HALF_LIFE_BOUNDS = (0.25, 365)
HALF_LIFE_GRID = 240


def instant(value):
    parsed = datetime.fromisoformat(value)
    return (parsed if parsed.tzinfo else parsed.replace(tzinfo=SHANGHAI)).astimezone(SHANGHAI)


def sample_record(row):
    return row.get('mode') == 'sample' or row.get('source') == 'sample' or row['id'].startswith('sample-')


def valid_batches(rows, now):
    return sorted(
        (row for row in rows if row.get('valid', True) and instant(row['submitted_at']) <= now),
        key=lambda row: instant(row['submitted_at']),
    )


def formal_batch(row):
    return (row.get('formal') is True and row.get('measurement') in FORMAL_COHORTS
            and not sample_record(row))


def foundation_topic(data, topic):
    return data.get('profile_mode') == 'learner' and topic in FOUNDATION_TOPICS


def in_projection(row, pilot_topics, *, learner=False):
    if row.get('topic_id') in pilot_topics:
        return formal_batch(row)
    if learner:
        if sample_record(row) or row.get('formal') is False:
            return False
        if row['topic_id'] in FOUNDATION_TOPICS:
            linked = row.get('task_id') and row.get('measurement_link') in ('explicit_task', 'unambiguous_task')
            if row.get('measurement') == 'immediate':
                return bool(linked and row.get('anchor_kind') == 'learning'
                            and row.get('measurement_reason') == 'linked_quiz_after_same_day_study')
            return bool(row.get('measurement') == 'delayed' and row.get('planned_review')
                        and (linked or row.get('measurement_link') == 'due_review')
                        and row.get('measurement_reason') == 'review_after_minimum_delay'
                        and row.get('anchor_at') and isinstance(row.get('elapsed_hours'), (float, int))
                        and timedelta(hours=row['elapsed_hours']) >= MIN_REVIEW_DELAY)
    return row.get('formal') is not False


def projection_steps(ordered, pilot_topics, *, learner=False):
    """Yield each admitted batch and its next review date. Replay old records without updating them."""
    clocks = {}
    for row in ordered:
        if not in_projection(row, pilot_topics, learner=learner):
            continue
        topic = row['topic_id']
        day = date.fromisoformat(row['date'])
        due, index, tracked, last = clocks.get(topic, (None, 0, {day}, None))
        if learner and topic in FOUNDATION_TOPICS:
            if row['measurement'] == 'immediate':
                if due is not None:  # Repeating immediate tests cannot stand in for a review.
                    continue
            else:
                # Legacy fixed papers have an anchor and elapsed hours, but no issued_at field.
                issued = (instant(row['issued_at']) if row.get('issued_at') else
                          instant(row['anchor_at']) + timedelta(hours=row['elapsed_hours']))
                if (due is None or issued.date() < due or issued < instant(last) + MIN_REVIEW_DELAY
                        or issued < instant(row['anchor_at']) + MIN_REVIEW_DELAY or issued > instant(row['submitted_at'])):
                    continue
        if due is None or row['correct'] < REVIEW_MIN_CORRECT:
            index = 0
            due = day + timedelta(days=REVIEW_INTERVAL_DAYS[0])
        elif row['planned_review'] and day not in tracked:
            index = min(index + 1, len(REVIEW_INTERVAL_DAYS) - 1)
            due = day + timedelta(days=REVIEW_INTERVAL_DAYS[index])
            tracked.add(day)
        clocks[topic] = due, index, tracked, row['submitted_at']
        yield row, due


def observed_activity(data, now):
    """Separate visible activity from evidence used for mastery and monthly closure."""
    pilot_topics = tracked_topics(data)
    activity = [row for row in valid_batches(data['evidence'], now) if not sample_record(row)]
    if data.get('profile_mode') == 'learner':
        return activity, [row for row, _ in projection_steps(activity, pilot_topics, learner=True)]
    return activity, [row for row in activity if in_projection(row, pilot_topics)]


def observed_batches(data, now, *, month=None, before=None):
    """Use the same observed batches for the live and closed learning reports."""
    _, rows = observed_activity(data, now)
    return [row for row in rows if (month is None or row['date'].startswith(month))
            and (before is None or instant(row['submitted_at']) < before)]


def reported_quiz_batches(data, now, *, month=None, before=None):
    """Learners use measured evidence. Demo profiles retain their historical counting convention."""
    month = month or now.strftime('%Y-%m')
    if data.get('profile_mode') == 'learner':
        return len(observed_batches(data, now, month=month, before=before))
    pilot_topics = tracked_topics(data)
    return sum(row['date'].startswith(month) and in_projection(row, pilot_topics)
               and (before is None or instant(row['submitted_at']) < before)
               and (row['topic_id'] not in pilot_topics
                    or (row.get('valid', True) and instant(row['submitted_at']) <= now))
               for row in data['evidence'])


def knowledge_projection(rows, now, *, pilot_topics=(), learner=False):
    ever_mastered = False
    latest_per_date = {}
    review_day = None
    scores = []
    recent = []
    for row, review_day in projection_steps(valid_batches(rows, now), pilot_topics, learner=learner):
        latest_per_date[row['date']] = row
        recent = [latest_per_date[key] for key in sorted(latest_per_date)[-MASTERY_WINDOW_DAYS:]]
        result = mastery(recent, ever_mastered)
        ever_mastered |= result['core_state'] == 'mastered'
        scores.append((row, result))

    projected = mastery(recent, ever_mastered, now.date(), review_day)
    core = projected.get('core_state', 'unassessed')
    next_date = review_day.isoformat() if review_day else None
    review_state = 'unscheduled' if review_day is None else 'due' if review_day <= now.date() else 'scheduled'
    view = {
        **projected, 'core_state': core, 'mastery_state': core, 'next_review_at': next_date,
        'review': {'state': review_state, 'next_review_at': next_date},
        'evidence': [{key: row[key] for key in ('date', 'correct', 'total')} for row in reversed(recent)],
    }
    if recent and recent[0].get('topic_id') in pilot_topics:
        view['evidence'] = [batch_trace(row) for row in reversed(recent)]
        view['formal_evidence'] = performance(recent)
    elif learner and recent and recent[0]['topic_id'] in FOUNDATION_TOPICS:
        view['evidence'] = [batch_trace(row) for row in reversed(recent)]
        view['foundation_evidence'] = performance(recent)
    return view, scores


def learning_events(data, topic_id, now):
    events = []
    auto_completed = {row.get('task_id') for row in data['evidence'] if row.get('task_id')}
    for task in data['tasks']:
        if (task['topic_id'] != topic_id or task['type'] not in {'study', 'review'} or not task.get('completed_at')
                or task['id'] in auto_completed):
            continue
        performed = instant(task['completed_at'])
        if performed <= now:
            source = 'sample' if task.get('source') == 'sample' else 'observed'
            events.append({'id': task['id'], 'kind': 'learning', 'activity': task['type'], 'source': source,
                           'date': performed.date().isoformat(), 'at': performed.isoformat(), 'task_id': task['id']})
            for event in task.get('restudy_events', []):
                at = instant(event['at'])
                if performed <= at <= now:
                    events.append({'id': event['id'], 'kind': 'learning', 'activity': 'study', 'source': source,
                                   'date': at.date().isoformat(), 'at': at.isoformat(), 'task_id': task['id'],
                                   'restudy': True})
    return events


def difficulty_events(data, topic_id, now):
    events = []
    for log_row in data['logs']:
        if topic_id not in log_row['confirmed_topic_ids']:
            continue
        confirmed = log_row.get('confirmed_at', {}).get(topic_id)
        recorded = instant(confirmed if confirmed else log_row['date'])
        if recorded <= now:
            events.append({'id': log_row['id'], 'kind': 'difficulty', 'date': recorded.date().isoformat(),
                           'at': recorded.isoformat(), 'exact_time': bool(confirmed),
                           'source': 'sample' if sample_record(log_row) else 'observed'})
    return events


def evidence_timeline(data, topic_id, rows, scored_rows, now):
    timeline = learning_events(data, topic_id, now) + difficulty_events(data, topic_id, now)
    projections = {row['id']: result for row, result in scored_rows}
    topic_rows = valid_batches(rows, now)
    pilot = topic_id in tracked_topics(data)
    for row in topic_rows:
        result = projections.get(row['id'])
        synthetic = sample_record(row)
        timeline.append({
            'id': row['id'], 'kind': 'quiz', 'date': row['date'], 'at': row['submitted_at'],
            'source': 'sample' if synthetic else 'observed', 'correct': row['correct'], 'total': row['total'],
            'measurement': None if synthetic else row.get('measurement', 'practice'),
            'score': result['score'] if result else None, 'mastery_state': result['core_state'] if result else None, **(
                {'task_id': row['task_id']} if row.get('task_id') else {}
            ),
            **{key: row[key] for key in (*MEASUREMENT_TRACE_FIELDS, 'bank_version', 'confidence')
               if not synthetic and row.get(key) is not None},
            **({'formal': formal_batch(row), **formal_trace(row)} if pilot or 'formal' in row else {}),
        })
    return sorted(timeline, key=lambda row: instant(row['at']))


def latest_exposure(data, topic_id, now, *, exclude_id=None, include_issued=True):
    """Include observable quiz presentation, feedback and completed activity."""
    events = [row for row in learning_events(data, topic_id, now) if row['source'] == 'observed']
    evidence, quizzes = data['evidence'], data.get('quizzes', {}).values()
    study = max((row for row in reversed(events) if row['activity'] == 'study'),
                key=lambda row: instant(row['at']), default=None)
    if study:
        # Issuance and submission are append-only and may share a timestamp.
        # A paper issued before study can still deliver feedback afterwards.
        # Older profiles without a position retain their timestamp-based ordering.
        task = next(task for task in data['tasks'] if task['id'] == study['task_id'])
        marker = task.get('study_position', {})
        if study.get('restudy'):
            marker = next(event for event in task['restudy_events'] if event['id'] == study['id'])
        evidence = evidence[marker.get('evidence_count', 0):]
        quizzes = islice(quizzes, marker.get('quiz_count', 0), None)
    scored = [row for row in evidence if row['topic_id'] == topic_id and row['id'] != exclude_id
              and not sample_record(row) and row.get('valid', True) and instant(row['submitted_at']) <= now]
    events.extend({'id': row['id'], 'kind': 'quiz_feedback', 'at': row['submitted_at']} for row in scored)
    if include_issued:
        events.extend({'id': row['id'], 'kind': 'quiz_issued', 'at': row['created_at']}
                      for row in quizzes if row['topic_id'] == topic_id and row['id'] != exclude_id
                      and instant(row['created_at']) <= now)
    # A successful grade can coincide with issue time in fixtures. Prefer the
    # more informative observation without using a random ID as chronology.
    kinds = {'learning': 0, 'quiz_issued': 1, 'quiz_feedback': 2}
    return max(reversed(events), key=lambda row: (instant(row['at']), kinds[row['kind']]), default=None)


def classify_quiz(data, quiz, link_type, now):
    issued = instant(quiz['created_at'])
    result = {'measurement': 'practice', 'measurement_reason': 'no_verified_learning_or_review_link'}
    if 'evidence_anchor' not in quiz:
        return result
    previous = quiz['evidence_anchor']
    latest = latest_exposure(data, quiz['topic_id'], now, exclude_id=quiz['id'])
    if previous != latest:
        return {**result, 'measurement_reason': 'intervening_exposure'}
    if previous is None:
        return {**result, 'measurement_reason': 'no_prior_observed_exposure'}
    anchor = instant(previous['at'])
    result.update(anchor_id=previous['id'], anchor_at=previous['at'], anchor_kind=previous['kind'])
    gap = issued - anchor
    if gap < timedelta(0):
        return {**result, 'measurement_reason': 'intervening_exposure'}
    if foundation_topic(data, quiz['topic_id']) and link_type and not quiz.get('foundation_stage'):
        # A pre-upgrade open paper may have been issued on practice evidence alone.
        prior = [r for r in data['evidence'] if r['topic_id'] == quiz['topic_id']]
        projected, _ = knowledge_projection(prior, issued, learner=True)
        if link_type == 'review' and projected['review']['state'] != 'due':
            return {**result, 'measurement_reason': 'no_due_foundation_review'}
        if link_type in {'quiz', 'stage'} and projected['next_review_at']:
            return {**result, 'measurement_reason': 'foundation_immediate_already_recorded'}
    if link_type == 'review':
        if gap >= MIN_REVIEW_DELAY:
            return {**result, 'measurement': 'delayed', 'measurement_reason': 'review_after_minimum_delay',
                    'elapsed_hours': gap.total_seconds() / 3600}
        return {**result, 'measurement_reason': 'review_interval_too_short', 'elapsed_hours': gap.total_seconds() / 3600}
    # Eligibility is anchored to issue, even if a still-valid attempt crosses
    # midnight. Submission enforces expiry and assigns the reporting date.
    if (link_type in {'quiz', 'stage'} and previous.get('activity') == 'study'
            and anchor.date() == issued.date()):
        return {**result, 'measurement': 'immediate', 'measurement_reason': 'linked_quiz_after_same_day_study'}
    return result


def performance(rows):
    questions = sum(row['total'] for row in rows)
    correct = sum(row['correct'] for row in rows)
    return {'batches': len(rows), 'correct': correct, 'questions': questions,
            'rate': monthly_rate(questions, correct), 'basis_ids': [row['id'] for row in rows]}


def cohort_performance(rows, cohorts=('immediate', 'practice', 'delayed')):
    return {name: performance([row for row in rows if row.get('measurement', 'practice') == name])
            for name in cohorts}


def monthly_measures(activity, rows, pilot_topics, month, *, before=None, sealed=False):
    """Keep the same independent evidence groups in the browser, archive and ZIP."""
    def included(row):
        return row['date'].startswith(month) and (before is None or instant(row['submitted_at']) < before)

    eligible = [row for row in rows if included(row)]
    fixed = [row for row in eligible if row['topic_id'] not in pilot_topics]
    measured_ids = {row['id'] for row in eligible if row.get('measurement') in FORMAL_COHORTS}
    practice = [row for row in activity if included(row) and row['id'] not in measured_ids]
    measures = {
        'performance': cohort_performance(eligible),  # prior API, not the headline metric
        'fixed_performance': cohort_performance(fixed, FORMAL_COHORTS),
        'practice_activity': performance(practice),
    }
    if pilot_topics:
        formal = [row for row in eligible if row['topic_id'] in pilot_topics]
        measures['formal_performance'] = cohort_performance(formal, FORMAL_COHORTS)
    if sealed:
        for name, group in measures.items():
            for value in ([group] if name == 'practice_activity' else group.values()):
                value.pop('basis_ids')
    return measures


def formal_trace(row):
    return {field: row[field] for field in FORMAL_TRACE_FIELDS if field in row}


def batch_trace(row):
    return {**{field: row[field] for field in ('id', 'date', 'submitted_at', 'measurement', 'correct', 'total')},
            **{field: row[field] for field in (*MEASUREMENT_TRACE_FIELDS, 'anchor_kind') if field in row},
            **formal_trace(row)}


def omitted_answer(item):
    """Neither an explicit empty sequence nor an integer zero is a blank."""
    if item.get('error_tag') == 'no_response':
        return True
    if 'first_response' not in item:
        return False  # Fixed-choice papers store selected option indices.
    raw = item['first_response']
    return raw is None or (isinstance(raw, str) and not raw.strip())


def unresolved_answer(item):
    return item.get('needs_review') or item.get('error_tag') == 'unclassified'


def formal_recommendation(delayed, window=()):
    if not delayed:
        # The live view supplies the same eligibility decision used for issuing a quiz.
        return {'kind': 'wait_for_review', 'basis': None}
    latest = delayed[-1]
    errors = [item for item in latest['items'] if not item['correct']]
    if not errors:
        # The mastery window is newest first and can span a month boundary.
        # A perfect latest batch alone does not establish mastery or a future task.
        prior = next((batch for batch in window if batch['id'] != latest['id']
                      and batch['correct'] < batch['total']), None)
        return {'kind': 'consolidate', 'basis': latest['id'],
                'review_basis': prior['id'] if prior else None}
    practices = PRACTICE.get(latest['topic_id'], {})
    answered = [item for item in errors if not omitted_answer(item)]
    counts = Counter(item['error_tag'] for item in answered
                     if not unresolved_answer(item) and item.get('error_tag') in practices)
    detail = {'basis': latest['id'], 'form': latest['form_id'], 'errors': errors,
              'omitted_count': len(errors) - len(answered), 'error_counts': dict(counts)}
    if not counts:
        return {'kind': 'review_answers', **detail}
    # On a tie, use the first explicitly matched response in question order.
    target, count = counts.most_common(1)[0]
    return {'kind': 'practice_error', **detail, 'practice_error': target, 'error_count': count}


def apply_quiz_eligibility(learning, eligibility):
    """Prioritize an open paper and only suggest a new one when it can be issued."""
    actions = {'review': 'start_review', 'resume': 'resume', 'exhausted': 'exhausted',
               'study': 'study', 'immediate': 'immediate', 'blocked': 'blocked'}
    for topic in learning['topics']:
        if 'recommendation' not in topic:
            continue
        gate = eligibility.get(topic['topic_id'], {})
        action = gate.get('action')
        if action == 'resume':
            topic['recommendation'] = {'kind': 'resume', 'basis': None}
        elif topic['delayed_evidence'] == 'missing':
            topic['recommendation']['kind'] = actions.get(action, 'wait_for_review')
        elif (topic['recommendation']['kind'] == 'consolidate' and gate.get('remaining')
              and (action == 'review' or (action in ('immediate', 'study') and gate.get('task_id')))):
            topic['recommendation']['kind'] = actions[action]


def targeted_practice(activity, topic_id, recommendation):
    """Show progress on the suggested exercise without rewriting its formal basis."""
    if recommendation['kind'] != 'practice_error':
        return performance([])
    form_id, _ = practice_form(topic_id, recommendation['practice_error'])
    matched = []
    # Stable submission order distinguishes two events with the same timestamp.
    for row in reversed(activity):
        if row['id'] == recommendation['basis']:
            break
        if (row['topic_id'] == topic_id and row.get('measurement') == 'practice'
                and row.get('measurement_reason') == 'targeted_practice' and row.get('form_id') == form_id):
            matched.append(row)
    return performance(matched[::-1])


def concept_errors(data, rows):
    concepts = {}
    for row in rows:
        quiz = data['quizzes'].get(row['id'], {})
        for item in row.get('items', quiz.get('result', {}).get('results', [])):
            if 'concept' not in item:
                continue
            concept = item['concept']
            key = concept['id']
            counts = {'attempts': 0, 'errors': 0, 'omitted': 0, 'needs_review': 0}
            stats = concepts.setdefault(key, {**concept, **counts, 'basis_ids': [], 'trend': {}, 'signals': {}})
            if row['id'] not in stats['basis_ids']:
                stats['basis_ids'].append(row['id'])
            point = stats['trend'].setdefault(row['date'], {'date': row['date'], **counts})
            omitted = omitted_answer(item)
            wrong = not omitted and not item['correct']
            unresolved = wrong and unresolved_answer(item)
            for bucket in (stats, point):
                bucket['attempts'] += not omitted
                bucket['omitted'] += omitted
                bucket['errors'] += wrong
                bucket['needs_review'] += unresolved
            # Legacy papers may contain no_response/unclassified signals.
            signal = item.get('signal')
            if wrong and not unresolved and signal and signal['id'] not in ('no_response', 'unclassified'):
                observed = stats['signals'].setdefault(signal['id'], {**signal, 'count': 0, 'basis_ids': []})
                observed['count'] += 1
                observed['basis_ids'].append(row['id'])
    return sorted(
        ({**stats, 'concept_id': stats['id'], 'trend': list(stats['trend'].values()),
          'signals': list(stats['signals'].values())} for stats in concepts.values()),
        key=lambda stats: (-stats['errors'], stats['id']),
    )


def difficulty_comparison(data, topic_id, month, rows, now):
    difficulty = [event for event in difficulty_events(data, topic_id, now)
                  if event['source'] == 'observed' and event['date'].startswith(month)]
    pairings = []
    paired = {}
    for event in difficulty:
        registered = instant(event['at'])
        following = next((row for row in rows if timedelta(0) < instant(row['submitted_at']) - registered <= DIFFICULTY_OUTCOME_WINDOW
                          and (event['exact_time'] or row['date'] > event['date'])), None)
        if following:
            pairings.append({'log_id': event['id'], 'batch_id': following['id']})
            paired[following['id']] = following
    return {'log_count': len(difficulty), 'log_ids': [event['id'] for event in difficulty],
            'pairings': pairings, 'performance': performance(list(paired.values()))}


def confidence_comparison(rows):
    observations = [row for row in rows if row.get('confidence')]
    high = [row for row in observations if row['confidence'] == 'high']
    low = [row for row in observations if row['confidence'] == 'low']
    high_failed = [row['id'] for row in high if row['correct'] < REVIEW_MIN_CORRECT]
    low_passed = [row['id'] for row in low if row['correct'] >= REVIEW_MIN_CORRECT]
    return {'paired_count': len(observations), 'high_count': len(high), 'low_count': len(low),
            'high_on_incorrect': len(high_failed), 'low_on_correct': len(low_passed),
            'high_on_incorrect_ids': high_failed, 'low_on_correct_ids': low_passed,
            'basis_ids': [row['id'] for row in observations]}


def retention_estimate(rows, latest, now):
    hours_per_day = timedelta(days=1).total_seconds() / 3600
    minimum_gap_hours = MIN_REVIEW_DELAY.total_seconds() / 3600
    eligible = [row for row in rows if row.get('bank_version') == QUESTION_BANK_VERSION
                and row.get('measurement') == 'delayed' and row.get('elapsed_hours', 0) >= minimum_gap_hours]
    observations = [(row['elapsed_hours'] / hours_per_day, row['correct'] >= REVIEW_MIN_CORRECT) for row in eligible]
    intervals = len({int(gap) for gap, _ in observations})
    passes = sum(passed for _, passed in observations)
    projected = {
        'status': 'insufficient', 'probability': None, 'half_life_days': None, 'gap_days': None,
        'predicted_at': (now + PREDICTION_HORIZON).isoformat(), 'eligible_count': len(eligible),
        'interval_count': intervals, 'pass_count': passes, 'basis_ids': [row['id'] for row in eligible],
    }
    if len(eligible) < RETENTION_MIN_OBSERVATIONS:
        return {**projected, 'reason': f'至少需要 {RETENTION_MIN_OBSERVATIONS} 次符合间隔要求的复习测验。'}
    if intervals < RETENTION_MIN_INTERVALS or not 0 < passes < len(eligible):
        return {**projected, 'reason': '估计需要至少两个不同的整天间隔区间，且观察中同时有合格和未合格。'}

    def likelihood(half_life):
        return sum((-gap / half_life * log(2)) if passed else log1p(-2 ** (-gap / half_life))
                   for gap, passed in observations)

    low, high = HALF_LIFE_BOUNDS
    values = (low * (high / low) ** (step / HALF_LIFE_GRID) for step in range(HALF_LIFE_GRID + 1))
    half_life = max(values, key=likelihood)
    elapsed = now + PREDICTION_HORIZON - instant(latest['at'])
    gap_days = elapsed.total_seconds() / 86400
    return {**projected, 'status': 'estimated', 'reason': '基于本人的合格与不合格延迟复习拟合。',
            'probability': round(100 * 2 ** (-gap_days / half_life), 1), 'half_life_days': round(half_life, 2),
            'gap_days': round(gap_days, 2), 'anchor_id': latest['id'], 'anchor_at': latest['at'], 'anchor_kind': latest['kind']}


def knowledge_report(data, now, *, shared_projections=None):
    month = now.date().isoformat()[:7]
    pilot_topics = tracked_topics(data)
    activity, rows = observed_activity(data, now)
    all_by_topic = defaultdict(list)
    for row in rows:
        all_by_topic[row['topic_id']].append(row)
    topics = []
    risk = []
    for topic_id in TOPICS:
        all_rows = all_by_topic[topic_id]
        observed = [row for row in all_rows if row['date'].startswith(month)]
        projection = (shared_projections or {}).get(topic_id)
        if projection is None:
            projection = knowledge_projection(all_rows, now, pilot_topics=pilot_topics)
        projected, projections = projection
        daily = {}
        for row, result in projections:
            if row['date'].startswith(month):
                daily[row['date']] = {'date': row['date'], 'score': result['score'], 'questions': result['questions'],
                                      'days': result['days'], 'mastery_state': result['core_state'], 'batch_id': row['id']}
        pilot = topic_id in pilot_topics
        latest = latest_exposure(data, topic_id, now, include_issued=False) if all_rows and not pilot else None
        retention = retention_estimate([] if pilot else all_rows, latest, now)
        if pilot:
            retention['reason'] = '单人概念验证记录正式保持证据，尚未校准保持预测。'
        if topic_id not in QUESTIONS and retention['status'] == 'insufficient':
            retention['reason'] = '演示题库暂未覆盖此知识点。'
        if retention['status'] == 'estimated':
            risk.append({'topic_id': topic_id, 'risk': round(100 - retention['probability'], 1),
                         **{key: retention[key] for key in ('probability', 'predicted_at', 'gap_days', 'half_life_days',
                                                           'basis_ids', 'anchor_id', 'anchor_at', 'anchor_kind')}})
        topic = {
            'topic_id': topic_id, 'bank_covered': topic_id in QUESTIONS, 'trend': list(daily.values()),
            'concept_errors': concept_errors(data, observed),
            'difficulty': difficulty_comparison(data, topic_id, month, observed, now),
            'confidence': confidence_comparison(observed), 'retention': retention,
        }
        if pilot:
            delayed = [row for row in all_rows if row['measurement'] == 'delayed']
            recommendation = formal_recommendation(delayed, projected['evidence'])
            if delayed and not delayed[-1]['date'].startswith(month):
                recommendation['batch'] = batch_trace(delayed[-1])
            topic.update(formal_performance=cohort_performance(observed, FORMAL_COHORTS),
                         formal_batches=[batch_trace(row) for row in observed],
                         window_batches=projected['evidence'],
                         delayed_evidence='observed' if delayed else 'missing',
                         targeted_practice=targeted_practice(activity, topic_id, recommendation),
                         recommendation=recommendation)
        topics.append(topic)
    report = {
        'version': REPORT_VERSION, 'period_start': month + '-01', 'cutoff_at': now.isoformat(),
        'prediction_horizon_days': PREDICTION_HORIZON.days,
        'bank_version': QUESTION_BANK_VERSION, 'bank_coverage': len(QUESTIONS),
        'bank_note': '演示题库每个覆盖点只有一组固定题。熟悉题目可能影响表现，预测尚未经过独立题组校准。',
        **monthly_measures(activity, rows, pilot_topics, month),
        'topics': topics, 'risk_ranking': sorted(risk, key=lambda row: (-row['risk'], row['topic_id'])),
    }
    if pilot_topics:
        report['bank_note'] = 'K09、K10 试点采用正式即时与换题复测。固定题复习可能受熟悉度影响。'
    return report
