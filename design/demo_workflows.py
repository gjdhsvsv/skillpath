"""Rules and projections for the single-profile SkillPath design demonstration."""

import copy
import re
from datetime import date, datetime, timedelta
from uuid import uuid4

from demo_data import QUESTION_BANK_VERSION, QUESTION_CONCEPTS, QUESTION_DISTRACTORS, QUESTIONS, RESOURCES, TOPICS
from demo_lifecycle import account_view, public_export, report_history
from knowledge_tracking import (
    classify_quiz, evidence_timeline, in_projection, knowledge_projection, knowledge_report, latest_exposure,
    reported_quiz_batches, sample_record,
)
from pilot_questions import PILOT_TOPICS, PRACTICE, VERSION, form, grade, practice_form, public_question, valid_response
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
    pilot_topics = data.get('phase3_topics', ())
    views = []
    for topic_id, topic in TOPICS.items():
        rows = evidence[topic_id]
        projected, scores = knowledge_projection(rows, now, pilot_topics=pilot_topics)
        if shared_projections is not None and not any(sample_record(row) and in_projection(row, pilot_topics)
                                                      for row in rows):
            shared_projections[topic_id] = projected, scores
        view = {**topic, **projected}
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


def current_report(data, now, topics=None, *, shared_projections=None):
    today = now.date().isoformat()
    month = today[:7]
    if topics is None:
        shared_projections = {}
        topics = topic_projection(data, now, timeline=False, shared_projections=shared_projections)
    # History preserves tasks seen in plans, including completed/skipped work.
    # Future work replaced before its scheduled day does not count twice.
    committed = [task for task in data['tasks'] if task['date'].startswith(month) and task['date'] <= today]
    on_time = sum(task.get('completed_on_time', False) for task in committed)
    return {
        'month': month, 'as_of': today, 'committed': len(committed), 'completed_on_time': on_time,
        'completion_rate': monthly_rate(len(committed), on_time),
        'quiz_batches': reported_quiz_batches(data, now),
        'journal_count': sum(row['date'].startswith(month) for row in data['logs']),
        'strong_topics': [row['id'] for row in topics if row['core_state'] == 'mastered'],
        'weak_topics': [row['id'] for row in topics if row['core_state'] == 'weakened'],
        'learning': knowledge_report(data, now, shared_projections=shared_projections),
    }


def state_view(data, now):
    shared_projections = {}
    topics = topic_projection(data, now, shared_projections=shared_projections)
    active_plan = data['history'][-1] if data['history'] else {'version': 0, 'backlog': [], 'explanation': ''}
    return {
        'today': now.date().isoformat(), 'topics': topics,
        'tasks': [task_view(row, now) for row in data['tasks']],
        'logs': list(reversed(data['logs'])), 'account': account_view(data['account']), 'goal': data['goal'],
        'availability': data['availability'], 'report': current_report(data, now, topics, shared_projections=shared_projections),
        'report_history': report_history(data),
        'plan': {
            **{key: active_plan[key] for key in ('version', 'explanation', 'backlog')},
            'history': [
                {key: row[key] for key in ('version', 'explanation', 'published_at')}
                for row in reversed(data['history'])
            ],
        },
        'exports': [public_export(job) for job in data['exports'].values()],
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


def seen_questions(data, questions):
    issued = {row['id'] for snapshot in data['quizzes'].values() for row in snapshot['questions']}
    return any(row['id'] in issued for row in questions)


def select_form(data, quiz, link_type, now):
    topic = quiz['topic_id']
    planned = classify_quiz(data, quiz, link_type, now)
    pending = planned['measurement']
    if link_type in {'quiz', 'stage'} and pending != 'immediate':
        raise ApiError(409, 'formal_study_required', '请先完成今天的同主题学习，再从计划打开正式测验。')
    if link_type not in {'quiz', 'stage', 'review'}:
        raise invalid('请从计划测验或到期复习入口打开正式题组。')
    cohort = 'D' if link_type == 'review' else 'I'
    form_id, questions = form(topic, cohort)
    seen_before = seen_questions(data, questions)
    if seen_before:
        return {'form_id': form_id, 'seen_before': True, 'formal': False,
                'eligibility_reason': 'formal_items_seen', 'questions': questions}
    if cohort == 'D' and topic not in data.get('phase3_topics', ()):
        reason = 'formal_immediate_required'
    elif pending == 'practice':
        reason = planned['measurement_reason']
    else:
        return {'form_id': form_id, 'seen_before': False, 'formal': True,
                'eligibility_reason': planned['measurement_reason'], 'questions': questions}
    # An early opening is still an exposure, but does not reveal the reserved form.
    return {'seen_before': None, 'formal': False, 'eligibility_reason': reason,
            'questions': fixed_questions(topic)}


def create_quiz(data, body, now):
    topic_id = body.get('topic_id')
    mode = body.get('mode', 'self')
    if not isinstance(topic_id, str) or topic_id not in QUESTIONS:
        raise invalid('演示题库暂未覆盖该知识点。')
    if mode not in ('self', 'daily', 'stage'):
        raise invalid('测验模式无效。')
    if mode == 'stage' and topic_id not in data['goal']['scope']:
        raise invalid('请选择阶段目标范围内的知识点。')
    task_id = body.get('task_id')
    review = body.get('review', False)
    formal = body.get('formal', False)
    practice_error = body.get('practice_error')
    if (type(review) is not bool or type(formal) is not bool
            or (task_id is not None and (not isinstance(task_id, str) or not task_id))):
        raise invalid('测验来源无效。')
    if review and task_id is not None:
        raise invalid('请选择任务入口或到期复习入口之一。')
    if formal and topic_id not in PILOT_TOPICS:
        raise invalid('该知识点暂未接入正式换题测验。')
    if practice_error is not None and (
            review or formal or task_id is not None or mode != 'self'
            or not isinstance(practice_error, str) or practice_error not in PRACTICE.get(topic_id, {})):
        raise invalid('练习错因或入口无效。')

    tasks = linked_tasks(data, topic_id, now)
    task = next((row for row in tasks if row['id'] == task_id), None)
    if task_id is not None and task is None:
        raise conflict('该测验任务当前不可用。')
    if review or (formal and task and task['type'] == 'review'):
        projected, _ = knowledge_projection([row for row in data['evidence'] if row['topic_id'] == topic_id],
                                            now, pilot_topics=data.get('phase3_topics', ()))
        if projected['review']['state'] != 'due':
            raise conflict('这个知识点目前没有到期的复习。')

    quiz_id = uuid4().hex
    quiz = {
        'id': quiz_id, 'topic_id': topic_id, 'mode': mode, 'created_at': now.isoformat(),
        'task_id': task_id, 'review_requested': review, 'bank_version': QUESTION_BANK_VERSION,
        'evidence_anchor': latest_exposure(data, topic_id, now),
    }
    if formal:
        linked = 'review' if review else task['type'] if task else None
        quiz.update(select_form(data, quiz, linked, now), hinted=False)
    elif practice_error is not None:
        form_id, questions = practice_form(topic_id, practice_error)
        quiz.update(form_id=form_id, questions=questions, formal=False, hinted=False,
                    seen_before=seen_questions(data, questions), eligibility_reason='targeted_practice')
    else:
        quiz['questions'] = fixed_questions(topic_id)
    if 'form_id' in quiz:
        quiz.update(form_version=VERSION, bank_version=quiz['form_id'])
    data['quizzes'][quiz_id] = quiz
    return {
        'id': quiz_id, 'topic_id': topic_id, 'expires_at': (now + QUIZ_VALIDITY).isoformat(),
        'questions': [public_question(row) for row in quiz['questions']],
        **{key: quiz[key] for key in ('form_id', 'form_version', 'formal', 'seen_before', 'hinted', 'eligibility_reason')
           if key in quiz},
    }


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
                raise invalid('填空须提交整数、有序整数列表或原始文字。')
        elif type(selected) is not int or not 0 <= selected < len(row['options']):
            raise invalid('作答选项无效。')
    return {row['id']: answers.get(row['id']) for row in questions} if typed else answers


def mark_answers(quiz, answers):
    if 'form_id' in quiz:
        return [grade(row, answers[row['id']]) for row in quiz['questions']]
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
    if now > datetime.fromisoformat(quiz['created_at']) + QUIZ_VALIDITY:
        raise ApiError(409, 'quiz_expired', '该测验已超过 30 分钟。请重新开始。')

    results = mark_answers(quiz, answers)
    correct = sum(row['correct'] for row in results)
    day = now.date().isoformat()
    topic = quiz['topic_id']
    scheduled_task, link_type, link_source = None, None, None
    if quiz.get('review_requested'):
        link_type, link_source = 'review', 'due_review'
    elif quiz.get('task_id'):
        issued_at = datetime.fromisoformat(quiz['created_at'])
        scheduled_task = next((task for task in linked_tasks(data, topic, issued_at) if task['id'] == quiz['task_id']), None)
        if scheduled_task is None:
            raise conflict('测验任务已变更，请从计划重新打开。')
        link_type, link_source = scheduled_task['type'], 'explicit_task'
    elif quiz['mode'] in {'daily', 'stage'} and 'formal' not in quiz:
        eligible = linked_tasks(data, topic, now)
        scheduled_task = min(eligible, key=lambda t: (t['status'] != 'in_progress', t['start']), default=None)
        if len(eligible) == 1:
            link_type, link_source = scheduled_task['type'], 'unambiguous_task'

    measurement = classify_quiz(data, quiz, link_type, now)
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
        task['status'] = 'skipped'
    elif action in ('start', 'complete'):
        if action == 'complete' and status == 'completed':
            return
        if status not in {'planned', 'in_progress'} or task['date'] > now.date().isoformat():
            raise conflict('该任务现在不可执行。')
        required = TOPICS[task['topic_id']]['prerequisites']
        mastered = {row['id'] for row in topic_projection(data, now, timeline=False) if row['core_state'] == 'mastered'}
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
    projections = {row['id']: row for row in topic_projection(data, now, timeline=False)}
    protected_intervals = [row for row in protected if now < task_clock(row, 'end', now)]
    context = {
        'start': start, 'end': end, 'availability': slots, 'knowledge': TOPICS, 'resources': RESOURCES,
        'mastered': [key for key, row in projections.items() if row['core_state'] == 'mastered'],
        'protected_tasks': [candidate_row(row) for row in protected_intervals],
        'base_plan_version': data['history'][-1]['version'], 'profile_version': data['profile_version'],
        'stage_goal': {'knowledge_ids': data['goal']['scope'], 'deadline': data['goal']['due'] or '9999-12-31'},
    }
    return context, protected, projections


def replaceable_task_ids(tasks, protected):
    preserved = {row['id'] for row in protected}
    return [row['id'] for row in tasks if row['id'] not in preserved]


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
    draft = {
        'id': uuid4().hex, 'revision': data['revision'], 'start': start, 'end': end, 'tasks': selected,
        'base_plan_version': context['base_plan_version'], 'profile_version': context['profile_version'],
        'replaced_task_ids': replaceable_task_ids(data['tasks'], protected),
        'backlog': backlog, 'explanation': explanation,
    }
    validate_preview(draft, data, now, (context, protected, projections))
    data['drafts'] = {draft['id']: draft}
    return draft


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
    restored = [
        copy.deepcopy(task) for task in previous['tasks']
        if task['status'] == 'planned' and now < task_clock(task, 'start', now) and task['id'] not in protected_ids
    ]
    draft = {
        'start': today, 'end': until, 'tasks': restored, 'revision': data['revision'],
        'base_plan_version': context['base_plan_version'], 'profile_version': context['profile_version'],
        'replaced_task_ids': replaceable_task_ids(data['tasks'], protected),
        'backlog': previous['backlog'], 'explanation': f"参考 v{previous['version']} 还原未来任务。现有已执行和锁定任务继续保留。",
    }
    publish(data, draft, now)
