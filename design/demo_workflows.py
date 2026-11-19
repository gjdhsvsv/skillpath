"""Rules and projections for the single-profile SkillPath design demonstration."""

import copy
import re
from datetime import date, datetime, timedelta
from uuid import uuid4

from demo_data import QUESTIONS, RESOURCES, TOPICS
from reference_rules import mastery, minute, monthly_rate, plan_window, validate_candidate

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


def historical_projection(rows, now):
    if not rows:
        return {**mastery([]), 'core_state': 'unassessed', 'evidence': [], 'next_review_at': None}
    rows = sorted(rows, key=lambda row: row['submitted_at'])
    ever_mastered = False
    latest_per_date = {}
    review_day = None
    interval_index = 0
    intervals = [1, 3, 7, 14]
    tracked_review_dates = {parse_day(rows[0]['date'])}
    for row in rows:
        day = parse_day(row['date'])
        latest_per_date[row['date']] = row
        recent = [latest_per_date[key] for key in sorted(latest_per_date)[-3:]]
        result = mastery(recent, ever_mastered)
        if review_day is None or row['correct'] < 2:
            interval_index = 0
            review_day = day + timedelta(days=1)
        elif row['planned_review'] and day not in tracked_review_dates:
            interval_index = min(interval_index + 1, len(intervals) - 1)
            review_day = day + timedelta(days=intervals[interval_index])
            tracked_review_dates.add(day)
        ever_mastered = ever_mastered or result['core_state'] == 'mastered'
    projected = mastery(recent, ever_mastered, now.date(), review_day)
    projected['next_review_at'] = review_day.isoformat()
    projected['evidence'] = [
        {key: row[key] for key in ('date', 'correct', 'total')}
        for row in reversed(recent)
    ]
    return projected


def topic_projection(data, now):
    evidence = {topic_id: [] for topic_id in TOPICS}
    for row in data['evidence']:
        evidence[row['topic_id']].append(row)
    return [
        {**topic, **historical_projection(evidence[topic_id], now)}
        for topic_id, topic in TOPICS.items()
    ]


def task_clock(task, field, now):
    return datetime.fromisoformat(f"{task['date']}T{task[field]}").replace(tzinfo=now.tzinfo)


def task_view(task, now):
    if task['status'] in {'planned', 'in_progress'} and now >= task_clock(task, 'end', now):
        return {**task, 'status': 'overdue', 'core_status': task['status']}
    return task


def task_completed(task, now):
    task.update(status='completed', completed_at=now.isoformat(), completed_on_time=now <= task_clock(task, 'end', now))


def current_report(data, now, topics=None):
    today = now.date().isoformat()
    month = today[:7]
    topics = topic_projection(data, now) if topics is None else topics
    # History preserves tasks seen in plans, including completed/skipped work.
    # Future work replaced before its scheduled day does not count twice.
    committed = [task for task in data['tasks'] if task['date'].startswith(month) and task['date'] <= today]
    on_time = sum(task.get('completed_on_time', False) for task in committed)
    return {
        'month': month, 'as_of': today, 'committed': len(committed), 'completed_on_time': on_time,
        'completion_rate': monthly_rate(len(committed), on_time),
        'quiz_batches': sum(row['date'].startswith(month) for row in data['evidence']),
        'journal_count': sum(row['date'].startswith(month) for row in data['logs']),
        'strong_topics': [row['id'] for row in topics if row['core_state'] == 'mastered'],
        'weak_topics': [row['id'] for row in topics if row['core_state'] == 'weakened'],
    }


def state_view(data, now):
    topics = topic_projection(data, now)
    active_plan = data['history'][-1] if data['history'] else {'version': 0, 'backlog': [], 'explanation': ''}
    return {
        'today': now.date().isoformat(), 'topics': topics,
        'tasks': [task_view(row, now) for row in data['tasks']],
        'logs': list(reversed(data['logs'])), 'account': data['account'], 'goal': data['goal'],
        'availability': data['availability'], 'report': current_report(data, now, topics),
        'plan': {
            **{key: active_plan[key] for key in ('version', 'explanation', 'backlog')},
            'history': [
                {key: row[key] for key in ('version', 'explanation', 'published_at')}
                for row in reversed(data['history'])
            ],
        },
        'exports': [
            {
                'id': job['id'], 'status': job['status'],
                **({'download_url': f"/api/exports/{job['id']}/download"} if job['status'] == 'ready' else {}),
            }
            for job in data['exports'].values()
        ],
        'quiz_topics': list(QUESTIONS) if data['account']['status'] != 'deleted' else [],
    }


def expire_account(data):
    initial = {
        'account': {'name': '', 'ai_consent': False, 'status': 'deleted', 'deletion_due_at': None},
        'goal': {'stage': '', 'final': '', 'scope': [], 'due': None},
        'availability': {'weekly': {}, 'exceptions': {}},
        'evidence': [], 'quizzes': {}, 'drafts': {}, 'exports': {}, 'tasks': [], 'history': [], 'logs': [],
    }
    data.clear()
    data.update(initial)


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
    if current is None:
        data['logs'].append(row)


def create_quiz(data, body, now):
    topic_id = body.get('topic_id')
    mode = body.get('mode', 'self')
    if not isinstance(topic_id, str) or topic_id not in QUESTIONS:
        raise invalid('演示题库暂未覆盖该知识点。')
    if mode not in ('self', 'daily', 'stage'):
        raise invalid('测验模式无效。')
    if mode == 'stage' and topic_id not in data['goal']['scope']:
        raise invalid('请选择阶段目标范围内的知识点。')
    quiz_id = uuid4().hex
    questions = [
        {'id': f'{topic_id}-{index}', 'text': prompt, 'options': options, 'answer': option}
        for index, (prompt, options, option) in enumerate(QUESTIONS[topic_id], 1)
    ]
    data['quizzes'][quiz_id] = {
        'id': quiz_id, 'topic_id': topic_id, 'mode': mode, 'created_at': now.isoformat(), 'questions': questions,
    }
    return {
        'id': quiz_id, 'topic_id': topic_id, 'expires_at': (now + QUIZ_VALIDITY).isoformat(),
        'questions': [{key: row[key] for key in ('id', 'text', 'options')} for row in questions],
    }


def submit_quiz(data, quiz, answers, now):
    expected = {row['id'] for row in quiz['questions']}
    if not isinstance(answers, dict) or set(answers) != expected:
        raise invalid('请作答本批次的全部题目。')
    results = []
    for row in quiz['questions']:
        selected = answers[row['id']]
        if type(selected) is not int or not 0 <= selected < len(row['options']):
            raise invalid('作答选项无效。')
        option = row['answer']
        results.append({'id': row['id'], 'selected': selected, 'correct_option': option, 'correct': option == selected})
    if 'result' in quiz:
        if quiz['answers'] != answers:
            raise conflict('该批次已经提交。若要重新练习，请开始新测验。')
        return quiz['result']
    if now > datetime.fromisoformat(quiz['created_at']) + QUIZ_VALIDITY:
        raise ApiError(409, 'quiz_expired', '该测验已超过 30 分钟。请重新开始。')
    correct = sum(row['correct'] for row in results)
    day = now.date().isoformat()
    topic = quiz['topic_id']
    scheduled_task = None
    if quiz['mode'] in {'daily', 'stage'}:
        eligible = [
            task for task in data['tasks']
            if task['topic_id'] == topic and task['date'] == day
            and task['type'] in {'quiz', 'stage', 'review'} and task['status'] in {'planned', 'in_progress'}
        ]
        scheduled_task = min(eligible, key=lambda t: (t['status'] != 'in_progress', t['start']), default=None)
    if scheduled_task:
        task_completed(scheduled_task, now)
    data['evidence'].append({
        'id': quiz['id'], 'date': day, 'submitted_at': now.isoformat(), 'topic_id': topic,
        'correct': correct, 'total': len(results), 'planned_review': bool(scheduled_task and scheduled_task['type'] == 'review'),
        'mode': quiz['mode'],
    })
    quiz['answers'] = answers
    quiz['result'] = {'correct': correct, 'total': len(results), 'results': results}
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
        task['status'] = 'skipped'
    elif action in ('start', 'complete'):
        if action == 'complete' and status == 'completed':
            return
        if status not in {'planned', 'in_progress'} or task['date'] > now.date().isoformat():
            raise conflict('该任务现在不可执行。')
        required = TOPICS[task['topic_id']]['prerequisites']
        mastered = {row['id'] for row in topic_projection(data, now) if row['core_state'] == 'mastered'}
        if task['type'] == 'study' and set(required) - mastered:
            raise conflict('学习任务的前置知识点尚未满足掌握条件。')
        if action == 'complete':
            if task['type'] in {'quiz', 'stage'}:
                raise conflict('请完成测验提交，系统才会记录该任务。')
            task_completed(task, now)
        else:
            task['status'] = 'in_progress'
    else:
        raise invalid('任务操作无效。')
    data['revision'] += 1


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
    protected = [
        row for row in data['tasks']
        if row['status'] != 'planned' or row['locked'] or now >= task_clock(row, 'start', now)
        or not start <= row['date'] <= end
    ]
    projections = {row['id']: row for row in topic_projection(data, now)}
    protected_intervals = [row for row in protected if now < task_clock(row, 'end', now)]
    context = {
        'start': start, 'end': end, 'availability': slots, 'knowledge': TOPICS, 'resources': RESOURCES,
        'mastered': [key for key, row in projections.items() if row['core_state'] == 'mastered'],
        'protected_tasks': [candidate_row(row) for row in protected_intervals],
        'base_plan_version': data['history'][-1]['version'], 'profile_version': data['profile_version'],
        'stage_goal': {'knowledge_ids': data['goal']['scope'], 'deadline': data['goal']['due'] or '9999-12-31'},
    }
    return context, protected, projections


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
    selected = []
    backlog = []
    scheduled = {key: [] for key in context['availability']}
    for row in protected:
        if row['date'] in scheduled and now < task_clock(row, 'end', now):
            scheduled[row['date']].append((minute(row['start']), minute(row['end'])))

    def place(topic, kind, length, reason, latest):
        for day, slots in context['availability'].items():
            if day > latest:
                break
            for first, last in slots:
                lower, upper = minute(first), minute(last)
                bounds = sorted((a, b) for a, b in scheduled[day] if lower <= a < b <= upper)
                if sum(b - a for a, b in bounds) + length > (upper - lower) * 4 // 5:
                    continue
                begin = max(lower, now.hour * 60 + now.minute + 1) if day == now.date().isoformat() else lower
                for a, b in bounds:
                    if begin + length <= a:
                        break
                    begin = max(begin, b)
                if begin + length <= upper:
                    task = {
                        'id': uuid4().hex, 'topic_id': topic, 'type': kind, 'date': day,
                        'start': format_time(begin), 'end': format_time(begin + length), 'status': 'planned',
                        'locked': False, 'reason': reason, 'conditional': False, 'depends_on_task_ids': [],
                        'resource_id': TOPICS[topic]['resource_id'] if kind in {'study', 'review'} else None,
                    }
                    selected.append(task)
                    scheduled[day].append((begin, begin + length))
                    return task
        return None

    due = [
        key for key, row in projections.items()
        if row['core_state'] == 'weakened' or (row['next_review_at'] and row['next_review_at'] <= start)
    ]
    difficult = {topic for log in data['logs'] for topic in log['confirmed_topic_ids']}
    mastered = set(context['mastered'])
    requests = list(dict.fromkeys(due + [key for key in TOPICS if key in difficult] + requested))
    for topic in requests:
        row = projections[topic]
        extra = list(set(row['prerequisites']) - mastered)
        existing = any(
            task['topic_id'] == topic and start <= task['date'] <= end and task['status'] in {'planned', 'in_progress'}
            and now < task_clock(task, 'end', now)
            for task in protected
        )
        if existing:
            continue
        kind = 'review' if topic in due or topic in mastered else 'study'
        if kind == 'study' and extra:
            backlog.append({'knowledge_id': topic, 'reason': '待掌握前置知识点 ' + '、'.join(sorted(extra))})
            continue
        reason = '掌握度变弱或达到复习日。' if topic in due else '学习日志已确认该困难。' if topic in difficult else '当前阶段目标涉及该知识点。'
        latest = context['stage_goal']['deadline'] if topic in context['stage_goal']['knowledge_ids'] and kind == 'study' else end
        if not place(topic, kind, 12 if kind == 'review' else row['minutes'], reason, latest):
            backlog.append({'knowledge_id': topic, 'reason': '窗口内没有符合截止日、可用时段和 80% 负荷上限的区间。'})

    explanation = '按证据复习、已确认困难和阶段目标生成。仅替换所选窗口内未来未开始且未锁定的任务。'
    protected_ids = {row['id'] for row in protected}
    replaced = [row['id'] for row in data['tasks'] if row['id'] not in protected_ids]
    draft = {
        'id': uuid4().hex, 'revision': data['revision'], 'start': start, 'end': end, 'tasks': selected,
        'replaced_task_ids': replaced,
        'backlog': backlog, 'explanation': explanation,
    }
    validate_preview(draft, data, now)
    data['drafts'] = {draft['id']: draft}
    return draft


def validate_preview(draft, data, now):
    context, protected, _ = plan_context(data, draft['start'], draft['end'], now)
    if any(now >= task_clock(task, 'start', now) for task in draft['tasks']):
        raise conflict('候选任务的开始时间已过，请重新生成。')
    protected_ids = {row['task_id'] for row in context['protected_tasks']}
    candidate = {
        'base_plan_version': context['base_plan_version'], 'profile_version': context['profile_version'],
        'tasks': [candidate_row(row) for row in protected if row['id'] in protected_ids]
        + [candidate_row(row) for row in draft['tasks']],
    }
    issues = validate_candidate(candidate, context)
    if issues:
        raise conflict('计划无法发布。请检查空闲时间、目标和锁定任务。' + ' / '.join(issues))
    return protected


def publish(data, draft, now):
    if draft['revision'] != data['revision']:
        raise conflict('资料、任务或证据已有更新，请重新预览。')
    protected = validate_preview(draft, data, now)
    plan_version = data['history'][-1]['version']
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
    _, protected, _ = plan_context(data, today, until, now)
    protected_ids = {task['id'] for task in protected}
    restored = [
        copy.deepcopy(task) for task in previous['tasks']
        if task['status'] == 'planned' and now < task_clock(task, 'start', now) and task['id'] not in protected_ids
    ]
    draft = {
        'start': today, 'end': until, 'tasks': restored, 'revision': data['revision'],
        'backlog': previous['backlog'], 'explanation': f"参考 v{previous['version']} 还原未来任务。现有已执行和锁定任务继续保留。",
    }
    publish(data, draft, now)
