"""Rules and projections for the single-profile SkillPath design demonstration."""

import copy
import re
from datetime import date, datetime, timedelta
from uuid import uuid4

from demo_data import (
    QUESTION_BANK_VERSION, QUESTION_CONCEPTS, QUESTION_DISTRACTORS, QUESTIONS, RESOURCES, TOPICS,
    admission_view, formal_profile, formal_task, pair_tasks, tracked_topics,
)
from demo_lifecycle import account_view, public_export, report_history
from knowledge_tracking import (
    FOUNDATION_RULE, FOUNDATION_TOPICS, foundation_topic,
    MIN_REVIEW_DELAY, apply_quiz_eligibility, classify_quiz, evidence_timeline, formal_batch, in_projection,
    instant, knowledge_projection, knowledge_report, latest_exposure, reported_quiz_batches, sample_record,
)
from pilot_questions import (
    FORMS, PILOT_TOPICS, PRACTICE, VERSION, form, grade, practice_form, public_question, valid_response,
)
from reference_rules import minute, monthly_rate, plan_window, validate_candidate

QUIZ_VALIDITY = timedelta(minutes=30)


class ApiError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code


def invalid(message):
    return ApiError(400, 'invalid_input', message)


def conflict(message):
    return ApiError(409, 'conflict', message)


def not_found(message):
    return ApiError(404, 'not_found', message)


def parse_day(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise invalid('请使用 YYYY-MM-DD 日期。')
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise invalid('日期无效。') from None


def text_value(value, label, limit, required=False):
    if not isinstance(value, str) or len(value.strip()) > limit or (required and not value.strip()):
        raise invalid(f'{label}须为最多 {limit} 字符的文本。')
    return value.strip()


def topic_list(value):
    if not isinstance(value, list) or len(value) > len(TOPICS):
        raise invalid('知识点必须是有效 ID 列表。')
    if any(not isinstance(item, str) or item not in TOPICS for item in value):
        raise invalid('知识点 ID 无效。')
    return list(dict.fromkeys(value))


def checked_slots(slots):
    if not isinstance(slots, list) or len(slots) > 24:
        raise invalid('每个日期最多可设置 24 个区间。')
    cleaned = []
    for row in slots:
        if not isinstance(row, list) or len(row) != 2:
            raise invalid('每个空闲区间须给出开始和结束时间。')
        if not all(isinstance(t, str) and re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', t) for t in row):
            raise invalid('请使用 HH:MM 时间。')
        if row[1] <= row[0]:
            raise invalid('区间结束时间须晚于开始时间。')
        cleaned.append(row)
    cleaned.sort()
    if any(first[1] > next_[0] for first, next_ in zip(cleaned, cleaned[1:])):
        raise invalid('空闲区间不能重叠。')
    return cleaned


def check_availability(body):
    weekly, exceptions = body.get('weekly'), body.get('exceptions', {})
    if not isinstance(weekly, dict) or not isinstance(exceptions, dict) or len(exceptions) > 366:
        raise invalid('请提供每周区间和日期例外。')
    if set(weekly) - set('1234567'):
        raise invalid('每周区间以 1（周一）到 7（周日）索引。')
    return {
        'weekly': {str(n): checked_slots(weekly.get(str(n), [])) for n in range(1, 8)},
        'exceptions': {parse_day(day).isoformat(): checked_slots(slots) for day, slots in exceptions.items()},
    }


def topic_projection(data, now, *, timeline=True, shared_projections=None):
    evidence = {topic_id: [] for topic_id in TOPICS}
    for row in data['evidence']:
        evidence[row['topic_id']].append(row)
    pilot_topics = tracked_topics(data)
    learner = data.get('profile_mode') == 'learner'
    views = []
    for topic_id, topic in TOPICS.items():
        rows = evidence[topic_id]
        projected, scores = knowledge_projection(rows, now, pilot_topics=pilot_topics, learner=learner)
        if shared_projections is not None and not any(sample_record(row) and in_projection(row, pilot_topics, learner=learner)
                                                      for row in rows):
            shared_projections[topic_id] = projected, scores
        view = {**topic, **projected}
        if foundation_topic(data, topic_id):
            view.update(evidence_rule=FOUNDATION_RULE, evidence_kind='fixed')
        if timeline:
            view['evidence_timeline'] = evidence_timeline(data, topic_id, rows, scores, now)
        views.append(view)
    return views


def task_clock(task, field, now):
    return datetime.fromisoformat(f"{task['date']}T{task[field]}").replace(tzinfo=now.tzinfo)


def task_view(task, now):
    if task['status'] in {'planned', 'in_progress'} and now >= task_clock(task, 'end', now):
        return {**task, 'status': 'overdue', 'core_status': task['status']}
    return task


def task_completed(task, now):
    task.update(status='completed', completed_at=now.isoformat(), completed_on_time=now <= task_clock(task, 'end', now))


def current_report(data, now, topics=None, *, shared_projections=None, eligibility=None):
    today = now.date().isoformat()
    month = today[:7]
    if topics is None:
        shared_projections = {}
        topics = topic_projection(data, now, timeline=False, shared_projections=shared_projections)
    # History preserves tasks seen in plans, including completed/skipped work.
    # Future work replaced before its scheduled day does not count twice.
    committed = [task for task in data['tasks'] if task['date'].startswith(month) and task['date'] <= today]
    on_time = sum(task.get('completed_on_time', False) for task in committed)
    learning = knowledge_report(data, now, shared_projections=shared_projections)
    apply_quiz_eligibility(learning, eligibility if eligibility is not None else quiz_eligibility(data, now))
    # Participation matches the visible quiz timeline, including practice. It is
    # independent of the narrower evidence admitted to the mastery calculation.
    observed_topics = {
        row['topic_id'] for row in data['evidence']
        if row['date'].startswith(month) and row.get('valid', True)
        and not sample_record(row) and instant(row['submitted_at']) <= now
    }
    return {
        'month': month, 'as_of': today, 'committed': len(committed), 'completed_on_time': on_time,
        'completion_rate': monthly_rate(len(committed), on_time),
        'quiz_batches': reported_quiz_batches(data, now),
        'observed_topics_count': len(observed_topics),
        'journal_count': sum(row['date'].startswith(month) for row in data['logs']),
        'strong_topics': [row['id'] for row in topics if row['core_state'] == 'mastered'],
        'weak_topics': [row['id'] for row in topics if row['core_state'] == 'weakened'],
        'learning': learning,
    }


def state_view(data, now, *, home=False, screen=False):
    shared_projections = None if home else {}
    topics = topic_projection(data, now, timeline=not (home or screen), shared_projections=shared_projections)
    if home:
        for topic in topics:
            topic.pop('evidence', None)  # First answers belong to the report and scoped history.
    active_plan = data['history'][-1] if data['history'] else {'version': 0, 'backlog': [], 'explanation': ''}
    eligible = quiz_eligibility(data, now)
    view = {
        'view': 'home' if home else 'screen' if screen else 'full',
        'revision': data.get('revision', 0), 'server_now': now.isoformat(),
        'profile_mode': data.get('profile_mode', 'demo'), 'admission': admission_view(data, now),
        'today': now.date().isoformat(), 'topics': topics,
        'tasks': [task_view(row, now) for row in data['tasks']],
        'account': account_view(data['account']), 'goal': data['goal'], 'availability': data['availability'],
        'plan': {
            **{key: active_plan[key] for key in ('version', 'explanation', 'backlog')},
            'history': [
                {key: row[key] for key in ('version', 'explanation', 'published_at')}
                for row in reversed(data['history'])
            ],
        },
        'quiz_eligibility': eligible,
        'quiz_topics': list(QUESTIONS) if data['account']['status'] != 'deleted' else [],
    }
    if not home:
        view.update(logs=list(reversed(data['logs'])), report_history=report_history(data),
                    exports=[public_export(job) for job in data['exports'].values()],
                    report=current_report(data, now, topics, shared_projections=shared_projections, eligibility=eligible))
    if data.get('profile_mode') == 'coach':
        from coach import extend_state
        extend_state(view, data, now)
    return view


def history_page(data, topic_id, now, params, account_id):
    """Return newest events first. Do not stitch pages across revisions, owners or dates."""
    import hashlib

    if topic_id not in TOPICS:
        raise not_found('知识点不存在。')
    limit = params.get('limit', ['20'])[0]
    offset = params.get('offset', ['0'])[0]
    if not all(re.fullmatch(r'[0-9]{1,8}', number) for number in (limit, offset)) or not 1 <= int(limit) <= 50:
        raise invalid('每页 1 至 50 条，起始位置须为非负整数。')
    rows = [r for r in data['evidence'] if r['topic_id'] == topic_id]
    _, scores = knowledge_projection(rows, now, pilot_topics=tracked_topics(data),
                                     learner=data.get('profile_mode') == 'learner')
    events = evidence_timeline(data, topic_id, rows, scores, now)[::-1]
    identity = (account_id, topic_id, now.date(), data.get('revision'), events)
    snapshot = hashlib.sha256(repr(identity).encode()).hexdigest()
    token = params.get('snapshot', [None])[0]
    start, size = int(offset), int(limit)
    if (start or token) and token != snapshot:
        raise conflict('记录已更新，请从第一页重新读取。')
    return {'topic_id': topic_id, 'snapshot': snapshot, 'total': len(events), 'items': events[start:start + size],
            'next_offset': start + size if start + size < len(events) else None}


def expire_account(data):
    initial = {
        'account': {'name': '', 'ai_consent': False, 'status': 'deleted', 'deletion_due_at': None},
        'goal': {'stage': '', 'final': '', 'scope': [], 'due': None},
        'availability': {'weekly': {}, 'exceptions': {}},
        'evidence': [], 'quizzes': {}, 'drafts': {}, 'exports': {}, 'tasks': [], 'history': [], 'logs': [],
    }
    data.clear()
    data.update(initial)
    data.update(skill_state={}, issued_fingerprints={}, remediations={}, attempts={}, quiz_requests={})


def update_journal(data, body, now, current=None):
    row = current if current is not None else {
        'id': uuid4().hex, 'date': now.date().isoformat(), 'text': '',
        'minutes': 0, 'topic_ids': [], 'confirmed_topic_ids': [],
    }
    text = text_value(body.get('text', row['text']), '日志', 2000, required=True)
    minutes = body.get('minutes', row['minutes'])
    if type(minutes) is not int or not 0 <= minutes <= 1440:
        raise invalid('时长须为 0 到 1440 的整数分钟。')
    topics = topic_list(body.get('topic_ids', row['topic_ids']))
    # Editing source text invalidates old confirmations. Users can confirm
    # again against the updated content.
    confirmed = [topic for topic in row['confirmed_topic_ids'] if topic in topics and text == row['text']]
    row.update(text=text, minutes=minutes, topic_ids=topics, confirmed_topic_ids=confirmed)
    if 'confirmed_at' in row:
        row['confirmed_at'] = {topic: instant for topic, instant in row['confirmed_at'].items() if topic in confirmed}
    if current is None:
        data['logs'].append(row)


def linked_tasks(data, topic, now):
    return [task for task in data['tasks'] if task['topic_id'] == topic and task['date'] == now.date().isoformat()
            and task['type'] in {'quiz', 'stage', 'review'} and task['status'] in {'planned', 'in_progress'}]


def fixed_questions(topic_id):
    questions = []
    for index, (prompt, options, answer) in enumerate(QUESTIONS[topic_id], 1):
        concept_id, label = QUESTION_CONCEPTS[topic_id][index - 1]
        signals = {str(position): {'id': signal_id, 'label': name}
                   for position, (signal_id, name) in QUESTION_DISTRACTORS.get((topic_id, index), {}).items()}
        questions.append({'id': f'{topic_id}-{index}', 'text': prompt, 'options': options, 'answer': answer,
                          'concept': {'id': concept_id, 'label': label}, 'signals': signals})
    return questions


def expires(quiz):
    return instant(quiz['created_at']) + QUIZ_VALIDITY


def seen_questions(data, questions):
    ids = {question['id'] for question in questions}
    return any(item['id'] in ids for quiz in data['quizzes'].values() for item in quiz['questions'])


def eligibility_for(data, topic, now, *, task=None):
    """Read-only. Fixed learner papers may repeat, while each pilot form is single-use."""
    fixed = foundation_topic(data, topic)
    quizzes = [q for q in data['quizzes'].values() if q['topic_id'] == topic
               and (q.get('foundation_stage') if fixed else q.get('formal'))]
    tasks = [t for t in data['tasks'] if t['topic_id'] == topic and (fixed or formal_task(data, t))]
    rows = [r for r in data['evidence'] if r['topic_id'] == topic]
    if not (tasks or quizzes or task or topic in tracked_topics(data) or (fixed and rows)):
        return None

    def decision(action, reason, *, task_id=None, earliest=None, quiz=None, remaining=1):
        return {
            'action': action, 'reason': reason, 'task_id': task_id, 'remaining': 0 if fixed else remaining,
            **({'kind': 'fixed'} if fixed else {}),
            'earliest_at': earliest.isoformat() if earliest else None,
            'quiz_id': quiz['id'] if quiz else None, 'expires_at': expires(quiz).isoformat() if quiz else None,
        }

    for quiz in quizzes:
        if 'result' not in quiz and now <= expires(quiz):
            reason = '请继续作答，原截止时间不变。'
            if latest_exposure(data, topic, now, exclude_id=quiz['id']) != quiz.get('evidence_anchor'):
                reason = '领卷后有同主题接触，继续提交将记为练习。'
            return decision('resume', reason, task_id=quiz.get('task_id'), quiz=quiz, remaining=0)

    projected, scores = knowledge_projection(rows, now, pilot_topics=() if fixed else (topic,), learner=fixed)
    immediate_done = any(r['measurement'] == 'immediate' for r, _ in scores)
    cohort = 'D' if immediate_done else 'I'
    if not fixed and seen_questions(data, FORMS[f'{topic}-{cohort}']):
        return decision('exhausted', '该阶段题组已发过，暂无新题，可另做练习。', remaining=0)

    today = now.date().isoformat()
    scheduled = [t for t in tasks if t['date'] == today and t['status'] in ('planned', 'in_progress')]
    anchor = latest_exposure(data, topic, now)
    if immediate_done:
        due = datetime.fromisoformat(projected['next_review_at']).replace(tzinfo=now.tzinfo)
        earliest = max(due, instant(anchor['at']) + MIN_REVIEW_DELAY)
        review = next((t for t in data['tasks'] if t['type'] == 'review' and t['topic_id'] == topic
                       and t['date'] == today and t['status'] in ('planned', 'in_progress')), None)
        task_id = review['id'] if review else None
        if earliest > now:
            reason = '复习尚未到期。' if due > now else '距最近一次同主题站内接触不足 24 小时。'
            return decision('wait', reason, task_id=task_id, earliest=earliest)
        reason = '已到期，可进行同题基础复习。' if fixed else '复习已到期，距上次接触已满 24 小时。'
        return decision('review', reason, task_id=task_id, earliest=earliest)

    quiz_task = task or next((t for t in scheduled if t['type'] in ('quiz', 'stage')), None)
    if not quiz_task or quiz_task['type'] == 'review':
        return decision('blocked', '请在计划中安排同一天的学习和即时测验。')
    studies = [t for t in data['tasks'] if t['topic_id'] == topic and t['type'] == 'study'
               and t['status'] != 'skipped' and t['date'] == today]
    if quiz_task.get('pair_id'):
        studies = [t for t in studies if t.get('pair_id') == quiz_task['pair_id']]
    if quiz_task.get('depends_on_task_ids'):
        studies = [t for t in studies if t['id'] in quiz_task['depends_on_task_ids']]
    if not studies:
        return decision('blocked', '缺少今日关联学习任务，请重新排程。')
    study = max(studies, key=lambda t: t.get('completed_at') or '')
    if not study_ready(data, quiz_task, now):
        study = next((t for t in studies if t['status'] != 'completed'), None)
        if study is None:
            return decision('blocked', '关联学习记录不完整，请重新排程。')
    if study['status'] != 'completed' or not study.get('completed_at'):
        return decision('study', '请先完成今天的关联学习。', task_id=study['id'])
    if (not anchor or anchor.get('kind') != 'learning' or anchor.get('activity') != 'study'
            or anchor.get('task_id', anchor['id']) != study['id'] or instant(anchor['at']).date() != now.date()):
        return decision('study', '学习后有同主题接触，请重新学习并确认后再领即时卷。', task_id=study['id'])
    reason = '已完成关联学习，可进行固定题即时测验。' if fixed else '已完成关联学习，可领正式即时卷。'
    return decision('immediate', reason, task_id=quiz_task['id'])


def quiz_eligibility(data, now):
    topics = PILOT_TOPICS + FOUNDATION_TOPICS if data.get('profile_mode') == 'learner' else PILOT_TOPICS
    return {topic: state for topic in topics if (state := eligibility_for(data, topic, now))}


def quiz_view(quiz, now):
    if quiz is None:
        raise not_found('测验不存在。')
    if 'result' not in quiz and now > expires(quiz):
        raise ApiError(410, 'quiz_expired', '原卷已过期，已发题仍算已见。请查看当前资格或另做练习。')
    return {
        'expires_at': expires(quiz).isoformat(), 'mode': quiz.get('mode', 'self'), 'task_id': quiz.get('task_id'),
        'questions': [public_question(row) for row in quiz['questions']],
        **{key: quiz[key] for key in ('id', 'topic_id', 'review_requested', 'form_id', 'foundation_stage',
                                      'form_version', 'formal', 'seen_before', 'hinted', 'eligibility_reason', 'result')
           if key in quiz},
    }


def issue_form(data, quiz, task, now):
    topic = quiz['topic_id']
    review = quiz['review_requested'] or (task is not None and task['type'] == 'review')
    if not review and not task:
        raise invalid('请从计划测验或到期复习入口打开正式题组。')
    gate = eligibility_for(data, topic, now, task=task)
    if not gate:
        raise ApiError(409, 'formal_immediate_required', '请先完成正式即时测验。')
    action = gate['action']
    if action == 'resume':
        pending = data['quizzes'][gate['quiz_id']]
        if review != pending['form_id'].startswith(f'{topic}-D@'):
            raise conflict('该知识点已有不同阶段的未交卷，请先继续作答。')
        if task and pending.get('task_id') and task['id'] != pending['task_id']:
            raise conflict('请从原测验任务继续作答。')
        return pending
    if action == 'exhausted':
        raise ApiError(409, 'formal_items_seen', gate['reason'])
    if review:
        if action == 'wait':
            raise ApiError(409, 'review_interval_too_short', gate['reason'] + '最早可于 ' + gate['earliest_at'] + ' 复测。')
        if action != 'review':
            raise ApiError(409, 'formal_immediate_required', '请先完成正式即时测验。')
        if not task and gate['task_id']:
            quiz.update(task_id=gate['task_id'], review_requested=False)
        reason = 'review_after_minimum_delay'
    else:
        if action != 'immediate':
            raise ApiError(409, 'formal_study_required', gate['reason'])
        reason = 'linked_quiz_after_same_day_study'
    form_id, questions = form(topic, 'D' if review else 'I')
    quiz.update(form_id=form_id, questions=questions, formal=True, seen_before=False, hinted=False,
                eligibility_reason=reason)
    return quiz


def protected_quiz_task(data, task):
    if not task or task['topic_id'] not in PILOT_TOPICS:
        return False
    if formal_task(data, task) or (task['type'] == 'review' and task['topic_id'] in tracked_topics(data)):
        return True
    # An ordinary legacy client can explicitly opt a single task into the pilot.
    return any(q.get('formal') and q.get('task_id') == task['id'] for q in data['quizzes'].values())


def issue_foundation(data, quiz, task, now):
    """Freeze a plan link at issuance. A free exercise never acquires a task on submission."""
    topic = quiz['topic_id']
    if not task and not quiz['review_requested']:
        quiz['questions'] = fixed_questions(topic)
        return quiz
    review = quiz['review_requested'] or task['type'] == 'review'
    stage = 'review' if review else 'immediate'
    gate = eligibility_for(data, topic, now, task=task)
    if gate and gate['action'] == 'resume':
        pending = data['quizzes'][gate['quiz_id']]
        if pending['foundation_stage'] != stage or (task and task['id'] != pending.get('task_id')):
            raise conflict('请先继续原卷。')
        return pending
    if review and gate and gate['action'] == 'wait':
        raise ApiError(409, 'review_interval_too_short', gate['reason'] + '最早可于 ' + gate['earliest_at'] + ' 复习。')
    if review and (not gate or gate['action'] != 'review'):
        raise ApiError(409, 'foundation_immediate_required', '请先完成关联学习和即时测验。')
    if not review and gate['action'] != 'immediate':
        raise ApiError(409, 'study_required', gate['reason'])
    if not task and gate['task_id']:
        quiz.update(task_id=gate['task_id'], review_requested=False)
    quiz.update(questions=fixed_questions(topic), foundation_stage=stage)
    return quiz


def study_ready(data, task, issued_at):
    """Check the study prerequisites at issue, including when grading an older snapshot."""
    if task['type'] != 'quiz' or not task.get('depends_on_task_ids'):
        return True
    completed = {study['id'] for study in data['tasks']
                 if study['type'] == 'study' and study['topic_id'] == task['topic_id']
                 and study['status'] == 'completed' and study.get('completed_at')
                 and instant(study['completed_at']) <= issued_at}
    return completed.issuperset(task['depends_on_task_ids'])


def create_quiz(data, body, now):
    topic_id = body.get('topic_id')
    mode = body.get('mode', 'self')
    if not isinstance(topic_id, str) or topic_id not in QUESTIONS:
        raise invalid('演示题库暂未覆盖该知识点。')
    if mode not in ('self', 'daily', 'stage'):
        raise invalid('测验模式无效。')
    task_id = body.get('task_id')
    review = body.get('review', False)
    formal = body.get('formal', False)
    practice_error = body.get('practice_error')
    if (type(review) is not bool or type(formal) is not bool
            or (task_id is not None and (not isinstance(task_id, str) or not task_id))):
        raise invalid('测验来源无效。')
    request_id = body.get('request_id')
    if request_id is not None:
        if not isinstance(request_id, str) or not request_id.strip() or len(request_id) > 128:
            raise invalid('发卷请求编号须为 1 至 128 个字符。')
        arguments = [topic_id, mode, task_id, review, formal, practice_error]
        previous = data.get('quiz_requests', {}).get(request_id)
        if previous:
            if previous['arguments'] != arguments:
                raise ApiError(409, 'request_id_conflict', '这个请求编号已用于另一项测验，请刷新后重试。')
            return quiz_view(data['quizzes'][previous['quiz_id']], now)
    if mode == 'stage' and topic_id not in data['goal']['scope']:
        raise invalid('请选择阶段目标范围内的知识点。')
    if review and task_id is not None:
        raise invalid('请选择任务入口或到期复习入口之一。')
    if formal and topic_id not in PILOT_TOPICS:
        raise invalid('该知识点暂未接入正式换题测验。')
    if practice_error is not None and (
            review or formal or task_id is not None or mode != 'self'
            or not isinstance(practice_error, str) or practice_error not in PRACTICE.get(topic_id, {})):
        raise invalid('练习错因或入口无效。')

    fixed = foundation_topic(data, topic_id)
    tasks = linked_tasks(data, topic_id, now)
    task = next((row for row in tasks if row['id'] == task_id), None)
    if fixed and not task_id and not review and mode in ('daily', 'stage') and tasks:
        if len(tasks) != 1:
            raise conflict('请从计划中选择具体的测验任务。')
        task, task_id = tasks[0], tasks[0]['id']
    if task_id is not None and task is None:
        # A live paper can span midnight. Match only its original task.
        if (formal or fixed) and any(q.get('task_id') == task_id and (q.get('formal') or q.get('foundation_stage'))
                                    and 'result' not in q and q['topic_id'] == topic_id and now <= expires(q)
                                    for q in data['quizzes'].values()):
            task = next((t for t in data['tasks'] if t['id'] == task_id and t['topic_id'] == topic_id), None)
        if task is None:
            raise conflict('该测验任务当前不可用。')
    if not formal and (protected_quiz_task(data, task)
                       or (review and topic_id in PILOT_TOPICS and eligibility_for(data, topic_id, now))):
        raise ApiError(409, 'formal_task_required', '请从正式测验入口领卷，或另选自由自测进行练习。')
    if not formal and not review and (task or mode in ('daily', 'stage')):
        candidates = [task] if task else [t for t in tasks if not protected_quiz_task(data, t)]
        if candidates and not any(study_ready(data, t, now) for t in candidates):
            raise ApiError(409, 'study_required', '请先完成关联学习再领计划测验，或选择自由自测。')
    if review and not formal and not fixed:
        projected, _ = knowledge_projection([row for row in data['evidence'] if row['topic_id'] == topic_id],
                                            now, pilot_topics=tracked_topics(data))
        if projected['review']['state'] != 'due':
            raise conflict('这个知识点目前没有到期的复习。')

    quiz_id = uuid4().hex
    quiz = {
        'id': quiz_id, 'topic_id': topic_id, 'mode': mode, 'created_at': now.isoformat(),
        'task_id': task_id, 'review_requested': review, 'bank_version': QUESTION_BANK_VERSION,
        'evidence_anchor': latest_exposure(data, topic_id, now),
    }
    if formal:
        quiz = issue_form(data, quiz, task, now)
    elif fixed:
        quiz = issue_foundation(data, quiz, task, now)
    elif practice_error is not None:
        form_id, questions = practice_form(topic_id, practice_error)
        quiz.update(form_id=form_id, questions=questions, formal=False, hinted=False,
                    seen_before=seen_questions(data, questions), eligibility_reason='targeted_practice')
    else:
        quiz['questions'] = fixed_questions(topic_id)
    if quiz['id'] == quiz_id:
        if 'form_id' in quiz:
            quiz.update(form_version=VERSION, bank_version=quiz['form_id'])
        data['quizzes'][quiz_id] = quiz
        if formal or task is not None or quiz.get('foundation_stage'):
            data['revision'] += 1
    if request_id is not None:
        data.setdefault('quiz_requests', {})[request_id] = {'quiz_id': quiz['id'], 'arguments': arguments}
    return quiz_view(quiz, now)


def validate_answers(quiz, answers):
    typed = 'form_id' in quiz
    questions = quiz['questions']
    expected = {row['id'] for row in questions}
    if not isinstance(answers, dict) or set(answers) - expected or (not typed and set(answers) != expected):
        raise invalid('请提交该批次题目的作答。' if typed else '请作答本批次的全部题目。')
    for row in questions:
        selected = answers.get(row['id'])
        if typed:
            if not valid_response(selected, row['answer_kind']):
                raise invalid('填空须提交不超过 400 字的原文、整数或有序整数列表。')
        elif type(selected) is not int or not 0 <= selected < len(row['options']):
            raise invalid('作答选项无效。')
    return {row['id']: copy.deepcopy(answers.get(row['id'])) for row in questions} if typed else answers


def mark_answers(quiz, answers):
    if 'form_id' in quiz:
        from pilot_questions import UnsupportedRubric
        try:
            return [grade(row, answers[row['id']]) for row in quiz['questions']]
        except UnsupportedRubric:
            raise ApiError(409, 'rubric_unavailable', '该卷的评分规则暂不可用，请保留原卷并联系记录员。') from None
    results = []
    for row in quiz['questions']:
        selected = answers[row['id']]
        option = row['answer']
        result = {'id': row['id'], 'selected': selected, 'correct_option': option, 'correct': option == selected}
        if row.get('concept'):
            result['concept'] = row['concept']
        signal = row.get('signals', {}).get(str(selected))
        if signal and not result['correct']:
            result['signal'] = signal
        results.append(result)
    return results


def submit_quiz(data, quiz, answers, now, confidence=None):
    answers = validate_answers(quiz, answers)
    if confidence is not None and confidence not in ('low', 'medium', 'high'):
        raise invalid('信心请选择低、中或高。')
    if 'result' in quiz:
        if quiz['answers'] != answers or (confidence is not None and quiz.get('confidence') != confidence):
            raise conflict('该批次已经提交。若要重新练习，请开始新测验。')
        return quiz['result']
    if now > expires(quiz):
        message = '该测验已超过 30 分钟。'
        raise ApiError(409, 'quiz_expired', message + ('该阶段暂无新题，可另做练习。' if quiz.get('formal') else '请重新开始。'))

    results = mark_answers(quiz, answers)
    correct = sum(row['correct'] for row in results)
    day = now.date().isoformat()
    topic = quiz['topic_id']
    issued_at = instant(quiz['created_at'])
    scheduled_task, link_type, link_source = None, None, None
    if quiz.get('review_requested'):
        link_type, link_source = 'review', 'due_review'
    elif quiz.get('task_id'):
        scheduled_task = next((task for task in linked_tasks(data, topic, issued_at) if task['id'] == quiz['task_id']), None)
        if scheduled_task is None:
            raise conflict('测验任务已变更，请从计划重新打开。')
        if not study_ready(data, scheduled_task, issued_at):
            raise ApiError(409, 'study_required', '领卷时尚未完成关联学习，请完成学习后重新领卷。')
        link_type, link_source = scheduled_task['type'], 'explicit_task'
        if not quiz.get('formal') and protected_quiz_task(data, scheduled_task):
            # Also protect plans with an outstanding fixed paper from an old version.
            scheduled_task, link_type, link_source = None, None, None
    elif quiz['mode'] in {'daily', 'stage'} and 'formal' not in quiz and not foundation_topic(data, topic):
        eligible = [t for t in linked_tasks(data, topic, now)
                    if not protected_quiz_task(data, t) and study_ready(data, t, issued_at)]
        scheduled_task = min(eligible, key=lambda t: (t['status'] != 'in_progress', t['start']), default=None)
        if len(eligible) == 1:
            link_type, link_source = scheduled_task['type'], 'unambiguous_task'

    measurement = classify_quiz(data, quiz, link_type, now)
    if foundation_topic(data, topic):
        measurement.update(evidence_rule=FOUNDATION_RULE, issued_at=quiz['created_at'])
        if measurement['measurement'] == 'practice':
            scheduled_task = None
    pilot = {}
    if 'formal' in quiz:
        formal = quiz['formal'] and measurement['measurement'] in {'immediate', 'delayed'}
        if quiz['formal'] is False:
            measurement = {**measurement, 'measurement': 'practice', 'measurement_reason': quiz['eligibility_reason']}
        if formal:
            topics = data.setdefault('phase3_topics', [])
            if topic not in topics:
                topics.append(topic)
        else:
            scheduled_task = None
        pilot = {
            'formal': formal, 'issued_at': quiz['created_at'],
            **{key: quiz[key] for key in ('form_id', 'form_version', 'seen_before', 'hinted') if key in quiz},
        }

    if scheduled_task:
        task_completed(scheduled_task, now)
    observation = {'task_id': scheduled_task['id']} if scheduled_task else {}
    if confidence is not None:
        observation['confidence'] = confidence
        quiz['confidence'] = confidence
    data['evidence'].append({
        'id': quiz['id'], 'date': day, 'submitted_at': now.isoformat(), 'topic_id': topic,
        'correct': correct, 'total': len(results),
        'planned_review': link_type == 'review',
        'mode': quiz['mode'], 'measurement_link': link_source, 'bank_version': quiz.get('bank_version'),
        **measurement, **observation, **pilot, **({'items': results} if 'form_id' in quiz else {}),
    })
    quiz['answers'] = answers
    quiz['result'] = {'correct': correct, 'total': len(results), 'results': results, 'measurement': measurement['measurement'],
                      **({'confidence': confidence} if confidence is not None else {}),
                      **({'measurement_reason': measurement['measurement_reason']} if foundation_topic(data, topic) else {}),
                      **({'measurement_reason': measurement['measurement_reason'], **pilot} if pilot else {})}
    data['revision'] += 1
    return quiz['result']


def update_task(data, task, action, now):
    status = task['status']
    if action in ('lock', 'unlock'):
        if status != 'planned' or now >= task_clock(task, 'start', now):
            raise conflict('只能锁定或解锁还未开始的未来任务。')
        task['locked'] = action == 'lock'
    elif action == 'skip':
        if status != 'planned':
            raise conflict('只能跳过未开始的任务。')
        if task['id'] in open_quiz_tasks(data, now):
            raise conflict('该任务已有未交试卷，请先提交原卷。')
        task['status'] = 'skipped'
    elif action == 'restudy':
        if (task['type'] != 'study' or status != 'completed' or task['date'] != now.date().isoformat()
                or not (formal_task(data, task) or foundation_topic(data, task['topic_id']))):
            raise conflict('只能重新确认今天已完成的关联学习任务。')
        gate = eligibility_for(data, task['topic_id'], now)
        if not gate or gate['action'] != 'study' or gate['task_id'] != task['id']:
            raise conflict('当前无需重新确认学习，请按测验资格提示继续。')
        check_study_prerequisites(data, task, now)
        task.setdefault('restudy_events', []).append({
            'id': uuid4().hex, 'at': now.isoformat(),
            'quiz_count': len(data['quizzes']), 'evidence_count': len(data['evidence']),
        })
    elif action in ('start', 'complete'):
        if action == 'complete' and status == 'completed':
            return
        if status not in {'planned', 'in_progress'} or task['date'] > now.date().isoformat():
            raise conflict('该任务现在不可执行。')
        if task['type'] == 'study':
            check_study_prerequisites(data, task, now)
        if action == 'complete':
            if (task['type'] in {'quiz', 'stage'} or task['id'] in open_quiz_tasks(data, now)
                    or (task['type'] == 'review' and (protected_quiz_task(data, task)
                                                      or foundation_topic(data, task['topic_id'])))):
                raise conflict('请完成测验提交，系统才会记录该任务。')
            task_completed(task, now)
            if task['type'] == 'study' and (formal_task(data, task) or foundation_topic(data, task['topic_id'])):
                task['study_position'] = {'quiz_count': len(data['quizzes']), 'evidence_count': len(data['evidence'])}
        else:
            task['status'] = 'in_progress'
    else:
        raise invalid('任务操作无效。')
    data['revision'] += 1


def planning_topics(data, now):
    # The validator and the task action consume the same topic-specific permission.
    # Do not add anyone to the mastered set or modify the shared curriculum.
    knowledge = TOPICS.copy()
    admission = admission_view(data, now)
    if admission and admission['active']:
        for key in {'K09', 'K10'}.intersection(admission['topics']):
            required = [pre for pre in TOPICS[key]['prerequisites'] if pre not in admission['prerequisites']]
            knowledge[key] = {**TOPICS[key], 'prerequisites': required}
    elif formal_profile(data) and data.get('profile_mode') != 'learner':
        # Expired demo permissions must not silently fall back to synthetic prerequisites.
        data = {**data, 'evidence': [row for row in data['evidence'] if not sample_record(row)]}
    projections = {row['id']: row for row in topic_projection(data, now, timeline=False)}
    return knowledge, projections


def check_study_prerequisites(data, task, now):
    knowledge, projections = planning_topics(data, now)
    missing = [key for key in knowledge[task['topic_id']]['prerequisites']
               if projections[key]['core_state'] != 'mastered']
    if missing:
        raise conflict('请先补学 ' + '、'.join(missing) + '。在学习计划中重新排程可从可学的先修知识开始。')


def open_quiz_tasks(data, now):
    return {quiz['task_id'] for quiz in data['quizzes'].values()
            if quiz.get('task_id') and 'result' not in quiz and now <= expires(quiz)}


def pair_key(data, task):
    if task.get('pair_id'):
        return task['pair_id']
    if task['type'] in {'study', 'quiz'} and formal_task(data, task):
        return task['date'], task['topic_id']  # legacy PoC, one pair per topic per day
    return None


def plan_groups(data, tasks):
    groups = {}
    for task in tasks:
        key = pair_key(data, task) or task['id']
        groups.setdefault(key, []).append(task)
    return groups.values()


def valid_pair(data, group):
    if not pair_key(data, group[0]):
        return len(group) == 1
    if len(group) != 2:
        return False
    study, quiz = sorted(group, key=lambda row: row['start'])
    return (study['type'] == 'study' and quiz['type'] == 'quiz'
            and study['topic_id'] == quiz['topic_id'] and study['date'] == quiz['date']
            and study['end'] <= quiz['start']
            and minute(study['end']) - minute(study['start']) == TOPICS[study['topic_id']]['minutes']
            and minute(quiz['end']) - minute(quiz['start']) == 10
            and (not quiz.get('pair_id') or quiz['depends_on_task_ids'] == [study['id']]))


def candidate_row(task):
    row = {
        key: task[key]
        for key in ('type', 'date', 'start', 'end', 'resource_id', 'conditional', 'depends_on_task_ids', 'reason')
    }
    return {**row, 'task_id': task['id'], 'knowledge_id': task['topic_id']}


def format_time(value):
    return f'{value // 60:02d}:{value % 60:02d}'


def plan_context(data, start, end, now):
    availability = data['availability']
    slots = {}
    day = parse_day(start)
    until = parse_day(end)
    while day <= until:
        key = day.isoformat()
        slots[key] = availability['exceptions'].get(key, availability['weekly'].get(str(day.isoweekday()), []))
        day += timedelta(days=1)
    issued = open_quiz_tasks(data, now)
    fixed = {
        row['id'] for row in data['tasks']
        if row['status'] != 'planned' or row['locked'] or now >= task_clock(row, 'start', now)
        or row['id'] in issued or not start <= row['date'] <= end
    }
    fixed_pairs = {pair_key(data, row) for row in data['tasks'] if row['id'] in fixed} - {None}
    protected = [row for row in data['tasks'] if row['id'] in fixed or pair_key(data, row) in fixed_pairs]
    knowledge, projections = planning_topics(data, now)
    # Earlier work in the same slot still consumes part of its 80% budget.
    # Completed work outside a newly edited slot remains in history only.
    protected_intervals = [
        row for row in protected if row['date'] in slots and (
            now < task_clock(row, 'end', now)
            or any(first <= row['start'] < row['end'] <= last for first, last in slots[row['date']])
        )
    ]
    context = {
        'start': start, 'end': end, 'availability': slots, 'knowledge': knowledge, 'resources': RESOURCES,
        'mastered': [key for key, row in projections.items() if row['core_state'] == 'mastered'],
        'protected_tasks': [candidate_row(row) for row in protected_intervals],
        'base_plan_version': data['history'][-1]['version'], 'profile_version': data['profile_version'],
        'stage_goal': {'knowledge_ids': data['goal']['scope'], 'deadline': data['goal']['due'] or '9999-12-31'},
    }
    return context, protected, projections


def replaceable_task_ids(tasks, protected):
    preserved = {row['id'] for row in protected}
    return [row['id'] for row in tasks if row['id'] not in preserved]


def protected_quizzes(data, protected, start, end, now):
    issued = open_quiz_tasks(data, now)
    retained = []
    for row in protected:
        if row['id'] in issued:
            reason = '已发卷，保留原卷与原截止时间'
        elif (start <= row['date'] <= end and row['type'] == 'quiz'
              and row['status'] in {'planned', 'in_progress'} and pair_key(data, row)):
            reason = '已开始、已学习或已锁定，保留配对测验'
        else:
            continue
        retained.append({key: row[key] for key in ('id', 'topic_id', 'date', 'start', 'end')} | {'reason': reason})
    return retained


def prerequisite_order(requested, knowledge, mastered):
    """List unmet prerequisites bottom-up even when the goal names just K10."""
    seen, ordered = set(), []

    def visit(topic):
        if topic in seen:
            return
        seen.add(topic)
        for prior in knowledge[topic]['prerequisites']:
            if prior not in mastered:
                visit(prior)
        ordered.append(topic)

    for topic in requested:
        visit(topic)
    return ordered


def make_preview(data, body, now):
    horizon = body.get('horizon', 'week')
    if horizon not in ('day', 'week', 'month'):
        raise invalid('排程范围须为日、周或月。')
    start = parse_day(body.get('start', now.date().isoformat()))
    if start < now.date() or start > now.date() + timedelta(days=366):
        raise invalid('排程开始日期须在今天起一年内。')
    start, end = plan_window(start.isoformat(), horizon)
    requested = topic_list(body.get('topic_ids', data['goal']['scope']))
    context, protected, projections = plan_context(data, start, end, now)
    admission = admission_view(data, now)
    pilot = formal_profile(data)
    selected = []
    backlog = []
    scheduled = {key: [] for key in context['availability']}
    for row in context['protected_tasks']:
        scheduled[row['date']].append((minute(row['start']), minute(row['end'])))

    def place(topic, kind, length, reason, latest, *, paired=False, formal=False, earliest=None):
        if paired:
            length += 10
        for day, slots in context['availability'].items():
            if day > latest:
                break
            if earliest and day < earliest.date().isoformat():
                continue
            for first, last in slots:
                lower, upper = minute(first), minute(last)
                bounds = sorted((a, b) for a, b in scheduled[day] if lower <= a < b <= upper)
                if sum(b - a for a, b in bounds) + length > (upper - lower) * 4 // 5:
                    continue
                begin = max(lower, now.hour * 60 + now.minute + 1) if day == now.date().isoformat() else lower
                if earliest and day == earliest.date().isoformat():
                    round_up = int(bool(earliest.second or earliest.microsecond))
                    begin = max(begin, earliest.hour * 60 + earliest.minute + round_up)
                for a, b in bounds:
                    if begin + length <= a:
                        break
                    begin = max(begin, b)
                if begin + length <= upper:
                    task = {
                        'id': uuid4().hex, 'topic_id': topic, 'type': kind, 'date': day,
                        'start': format_time(begin), 'end': format_time(begin + length), 'status': 'planned',
                        'locked': False, 'reason': reason, 'why': reason, 'conditional': False, 'depends_on_task_ids': [],
                        'resource_id': TOPICS[topic]['resource_id'] if kind in {'study', 'review'} else None,
                    }
                    if (kind == 'study' and admission and admission['active'] and topic in admission['topics']
                            and set(TOPICS[topic]['prerequisites']) - mastered
                            and task_clock(task, 'end', now) >= datetime.fromisoformat(admission['expires_at'])):
                        continue
                    selected.append(task)
                    if paired:
                        split = format_time(begin + length - 10)
                        quiz = {**task, 'type': 'quiz', 'id': uuid4().hex, 'start': split, 'resource_id': None,
                                'reason': '学习后当天完成正式即时测验。' if formal else '检查本次先修补学。'}
                        task['end'] = split
                        pair_tasks(task, quiz, formal=formal)
                        selected.append(quiz)
                    elif formal:
                        task['formal_required'] = True
                    scheduled[day].append((begin, begin + length))
                    return task
        return None

    due = [
        key for key, row in projections.items()
        if row['core_state'] == 'weakened' or (row['next_review_at'] and row['next_review_at'] <= start)
    ]
    difficult = {topic for log in data['logs'] for topic in log['confirmed_topic_ids']}
    mastered = set(context['mastered'])
    priorities = due + [key for key in TOPICS if key in difficult]
    focus = prerequisite_order(requested, context['knowledge'], mastered) if pilot else requested
    requests = list(dict.fromkeys(focus + priorities if pilot else priorities + focus))
    retained = protected_quizzes(data, protected, start, end, now)
    pending = {row['topic_id'] for row in protected if pair_key(data, row)
               and row['date'] >= now.date().isoformat() and row['status'] in {'planned', 'in_progress'}}
    pending.update(row['topic_id'] for row in retained)
    immediate = {row['topic_id'] for row in data['evidence'] if formal_batch(row)
                 and row['measurement'] == 'immediate' and row.get('valid', True) and instant(row['submitted_at']) <= now}
    replaced = replaceable_task_ids(data['tasks'], protected)
    omitted = {row['topic_id'] for row in data['tasks'] if row['id'] in replaced
               and pair_key(data, row) and row['topic_id'] not in requests}
    backlog.extend({'knowledge_id': topic, 'reason': '本轮未选择此知识点，学习与测验一并待排。'}
                   for topic in sorted(omitted))
    for topic in requests:
        row = projections[topic]
        extra = set(context['knowledge'][topic]['prerequisites']) - mastered
        formal = pilot and topic in PILOT_TOPICS
        needs_pair = formal and topic not in immediate
        existing = any(
            task['topic_id'] == topic and start <= task['date'] <= end and task['status'] in {'planned', 'in_progress'}
            and now < task_clock(task, 'end', now)
            for task in protected
        )
        if existing or topic in pending:
            continue
        earliest = None
        if formal or (foundation_topic(data, topic) and row['next_review_at']):
            gate = eligibility_for(data, topic, now)
            if gate and gate['action'] in {'exhausted', 'resume'}:
                if gate['action'] == 'exhausted' and (needs_pair or topic in due):
                    backlog.append({'knowledge_id': topic, 'reason': gate['reason']})
                continue
            if not needs_pair:
                if not gate or not gate.get('earliest_at'):
                    continue
                earliest = instant(gate['earliest_at'])
                if earliest.date().isoformat() > end:
                    continue
        kind = 'study' if needs_pair else 'review' if earliest or topic in due or topic in mastered else 'study'
        if kind == 'study' and extra:
            backlog.append({'knowledge_id': topic, 'reason': '待掌握前置知识点 ' + '、'.join(sorted(extra))})
            continue
        paired = needs_pair or (pilot and kind == 'study' and topic in QUESTIONS)
        reason = ('学习后衔接同日正式即时测验。' if needs_pair else
                  '复习到期且距上次接触满 24 小时后进行同题基础复习。' if earliest and not formal else
                  '复习到期且距上次接触满 24 小时后换题复测。' if earliest else
                  '掌握度变弱或达到复习日。' if topic in due else
                  '补学目标所需的先修知识。' if topic in focus and topic not in requested else
                  '学习日志已确认该困难。' if topic in difficult else '当前阶段目标涉及该知识点。')
        latest = context['stage_goal']['deadline'] if topic in context['stage_goal']['knowledge_ids'] and kind == 'study' else end
        if not place(topic, kind, 12 if kind == 'review' else row['minutes'], reason, latest,
                     paired=paired, formal=formal, earliest=earliest):
            gap = f"学习 {row['minutes']} 分钟和测验 10 分钟须同日成组安排。" if paired else ''
            if earliest:
                gap = f'最早可于 {earliest:%m-%d %H:%M:%S} 复测。'
            backlog.append({'knowledge_id': topic, 'reason': gap + '没有符合截止日、准入期限及 80% 负荷上限的可用区间。'})

    explanation = '按证据复习、已确认困难和阶段目标生成。仅替换所选窗口内未来未开始且未锁定的任务。'
    if retained:
        explanation += '保留测验：' + '；'.join(row['topic_id'] + ' ' + row['reason'] for row in retained) + '。'
    draft = {
        'id': uuid4().hex, 'revision': data['revision'], 'start': start, 'end': end, 'tasks': selected,
        'base_plan_version': context['base_plan_version'], 'profile_version': context['profile_version'],
        'replaced_task_ids': replaced,
        'backlog': backlog, 'explanation': explanation, 'protected_quizzes': retained,
    }
    validate_preview(draft, data, now, (context, protected, projections))
    data['drafts'] = {draft['id']: draft}
    return draft


def review_slot_valid(data, task, now):
    if task['type'] != 'review' or not (task.get('formal_required') or foundation_topic(data, task['topic_id'])):
        return True
    gate = eligibility_for(data, task['topic_id'], now)
    return bool(gate and gate.get('earliest_at') and task_clock(task, 'start', now) >= instant(gate['earliest_at']))


def validate_preview(draft, data, now, prepared=None):
    context, protected, _ = prepared or plan_context(data, draft['start'], draft['end'], now)
    if draft.get('base_plan_version') != context['base_plan_version']:
        raise conflict('已发布计划的版本已更新，请重新预览。')
    if draft.get('profile_version') != context['profile_version']:
        raise conflict('目标或空闲时间的版本已更新，请重新预览。')
    if draft['revision'] != data['revision']:
        raise conflict('任务或学习证据已有更新，请重新预览。')
    if any(now >= task_clock(task, 'start', now) for task in draft['tasks']):
        raise conflict('候选任务的开始时间已过，请重新生成。')
    if set(draft['replaced_task_ids']) != set(replaceable_task_ids(data['tasks'], protected)):
        raise conflict('可替换任务的范围已变化，请重新预览。')
    if not all(valid_pair(data, group) for group in plan_groups(data, draft['tasks'])):
        raise conflict('学习和即时测验须同日成组安排，请重新预览。')
    if not prepared and not all(review_slot_valid(data, row, now) for row in draft['tasks']):
        raise conflict('复测资格或最早可测时间已变化，请重新预览。')
    protected_ids = {row['task_id'] for row in context['protected_tasks']}
    candidate = {
        'base_plan_version': draft['base_plan_version'], 'profile_version': draft['profile_version'],
        'tasks': [candidate_row(row) for row in protected if row['id'] in protected_ids]
        + [candidate_row(row) for row in draft['tasks']],
    }
    issues = validate_candidate(candidate, context)
    if issues:
        raise conflict('计划无法发布。请检查空闲时间、目标和锁定任务。' + ' / '.join(issues))
    return protected


def publish(data, draft, now):
    protected = validate_preview(draft, data, now)
    plan_version = draft['base_plan_version']
    data['tasks'] = sorted(protected + copy.deepcopy(draft['tasks']), key=lambda row: (row['date'], row['start'], row['id']))
    data['history'].append({
        'version': plan_version + 1, 'base_version': plan_version, 'published_at': now.isoformat(),
        'explanation': draft['explanation'], 'tasks': copy.deepcopy(data['tasks']), 'backlog': draft['backlog'],
    })
    data['revision'] += 1


def revert_plan(data, now):
    if len(data['history']) < 2:
        raise conflict('当前计划没有可还原的上一版本。')
    previous = data['history'][-2]
    today = now.date().isoformat()
    dates = [row['date'] for row in previous['tasks'] + data['tasks'] if row['date'] >= today]
    if not dates:
        raise conflict('上一版本没有可还原的未来任务。')
    until = max(dates)
    context, protected, _ = plan_context(data, today, until, now)
    protected_ids = {task['id'] for task in protected}
    retained = protected_quizzes(data, protected, today, until, now)
    held = {row['topic_id'] for row in protected if pair_key(data, row) and row['date'] >= today}
    held.update(row['topic_id'] for row in retained)
    held_reviews = {row['topic_id'] for row in protected if row['type'] == 'review' and row['date'] >= today}
    restored, backlog = [], copy.deepcopy(previous['backlog'])
    for group in plan_groups(data, previous['tasks']):
        topic = group[0]['topic_id']
        paired = pair_key(data, group[0]) is not None
        if (paired and topic in held) or any(row['id'] in protected_ids for row in group):
            continue
        if not any(row['status'] == 'planned' and now < task_clock(row, 'start', now) for row in group):
            continue
        if group[0]['type'] == 'review' and topic in held_reviews:
            continue
        if not review_slot_valid(data, group[0], now):
            backlog.append({'knowledge_id': topic, 'reason': '原复测时段不再符合复测条件，请重新排程。'})
            continue
        if paired:
            # A protected pair may have moved into the previous pair's time.
            # Never bring back an orphaned quiz or displace an issued paper.
            candidate = {
                'base_plan_version': context['base_plan_version'], 'profile_version': context['profile_version'],
                'tasks': context['protected_tasks'] + [candidate_row(row) for row in restored + group],
            }
            if (not valid_pair(data, group)
                    or any(row['status'] != 'planned' or now >= task_clock(row, 'start', now) for row in group)
                    or validate_candidate(candidate, context)):
                backlog.append({'knowledge_id': topic, 'reason': '原时段或先修条件已变化，学习和测验整组待排。'})
                continue
        restored.extend(copy.deepcopy(group))
    explanation = f"参考 v{previous['version']} 还原未来任务。现有已执行和锁定任务继续保留。"
    if retained:
        explanation += '保留测验：' + '、'.join(row['topic_id'] for row in retained) + '。'
    draft = {
        'start': today, 'end': until, 'tasks': restored, 'revision': data['revision'],
        'base_plan_version': context['base_plan_version'], 'profile_version': context['profile_version'],
        'replaced_task_ids': replaceable_task_ids(data['tasks'], protected),
        'backlog': backlog, 'explanation': explanation,
    }
    publish(data, draft, now)
