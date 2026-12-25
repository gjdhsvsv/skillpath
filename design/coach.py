"""Coach mode (SkillPath 2.0): sub-skills, generated items, BKT/FSRS, remediation.

This module is wired into demo_workflows/demo_server for profiles whose
`profile_mode` is "coach". Legacy demo/learner/multi-pilot behaviour is untouched.
"""

import hashlib
import json
import os
from datetime import datetime, timedelta
from uuid import uuid4

import item_generators
import mastery_model
import remediation as remediation_mod
import sandbox
from demo_data import HERE, SHANGHAI, TOPICS
from pilot_questions import ERROR_LABELS

SKILLS_PATH = HERE / 'skills.json'


def load_skills():
    raw = json.loads(SKILLS_PATH.read_text(encoding='utf-8'))['skills']
    return raw


SKILLS = load_skills()
TOPIC_SKILLS = {}
for _sid, _row in SKILLS.items():
    TOPIC_SKILLS.setdefault(_row['topic'], []).append(_sid)
for _ids in TOPIC_SKILLS.values():
    _ids.sort()


def skill(skill_id):
    return SKILLS[skill_id]


def answers_digest(answers):
    return hashlib.sha256(json.dumps(answers, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def coach_route(method, parts, params, body, data, now, account_id, app, session_token, with_state, requested_state):
    """Handle coach-only endpoints. Return None when the caller should continue."""
    from demo_workflows import ApiError, not_found
    if (method, parts) == ('POST', ('quizzes',)) and len(parts) == 1:
        pass
    if method == 'POST' and len(parts) == 3 and parts[0] == 'quizzes' and parts[2] == 'run':
        if getattr(app, '_run_rate_limited', False):
            raise ApiError(429, 'rate_limited', '运行代码过于频繁，请稍后再试。')
        result = app._run_result
        if result is None or result[1] != parts[1]:
            raise ApiError(503, 'sandbox_unavailable', '代码沙箱暂不可用。')
        _, quiz_id, question_id, run = result
        return {'question_id': question_id, 'status': run.status,
                'tests': [{'input': t['input'], 'expected': t['expected'], 'actual': t['actual'],
                           'passed': t['passed']} for t in run.tests if not t['hidden']],
                'duration_ms': run.duration_ms, 'detail': run.detail or None}
    if method == 'GET' and len(parts) == 2 and parts[0] == 'skills':
        return skill_detail(data, parts[1], now)
    if method == 'GET' and len(parts) == 2 and parts[0] == 'remediations':
        remediation = data.get('remediations', {}).get(parts[1])
        if remediation is None:
            raise not_found('矫正记录不存在。')
        return remediation_mod.remediation_view(remediation)
    if method == 'POST' and len(parts) == 3 and parts[0] == 'remediations' and parts[2] == 'start':
        return start_remediation(data, parts[1], now), 201
    if method == 'POST' and len(parts) == 3 and parts[0] == 'remediations' and parts[2] == 'retest':
        precomputed = app._take_run_results(account_id, data['remediations'].get(parts[1], {}).get('retest_quiz_id') or '', body.get('answers') or {})
        return with_state(data, now, submit_retest(data, parts[1], body.get('answers') or {}, now,
                                                   precomputed=precomputed), nested=True)
    return None


def skill_name(skill_id):
    return SKILLS.get(skill_id, {}).get('name', skill_id)


def skills_for_topic(topic_id):
    return [sid for sid in TOPIC_SKILLS.get(topic_id, []) if SKILLS[sid].get('template')]


def skill_state(data):
    return data.setdefault('skill_state', {})


def issued(data):
    return data.setdefault('issued_fingerprints', {})


def coach_seed(now):
    """A clean coach profile with two paired study/quiz tasks (K10 first)."""
    today = now.date().isoformat()
    tomorrow = (now.date() + timedelta(days=1)).isoformat()
    goal = {
        'stage': '掌握循环与边界条件', 'final': '用 Python 完成独立的小型数据处理任务',
        'due': (now.date() + timedelta(days=21)).isoformat(), 'scope': ['K09', 'K10'],
    }

    def task(key, topic, day, start, end, kind, reason):
        return {
            'id': key, 'topic_id': topic, 'type': kind, 'date': day, 'start': start, 'end': end,
            'status': 'planned', 'locked': False, 'reason': reason, 'conditional': False,
            'depends_on_task_ids': [], 'resource_id': TOPICS[topic]['resource_id'] if kind in {'study', 'review'} else None,
            'why': reason,
        }

    tasks = [
        task('coach-k10-study', 'K10', today, '19:00', '19:25', 'study', '阶段目标涉及范围与边界。'),
        task('coach-k10-quiz', 'K10', today, '19:25', '19:35', 'quiz', '学习后当天完成正式即时测验。'),
        task('coach-k09-study', 'K09', today, '19:35', '20:00', 'study', '阶段目标涉及循环。'),
        task('coach-k09-quiz', 'K09', today, '20:00', '20:10', 'quiz', '学习后当天完成正式即时测验。'),
    ]
    for study, quiz in ((tasks[0], tasks[1]), (tasks[2], tasks[3])):
        for row in (study, quiz):
            row['pair_id'] = study['id']
            row['formal_required'] = True
        quiz['depends_on_task_ids'] = [study['id']]
    return {
        'profile_mode': 'coach', 'formal_plan': True, 'phase3_topics': ['K09', 'K10'],
        'account': {'name': 'SkillPath 学习者', 'ai_consent': False, 'status': 'active',
                    'deletion_due_at': None},
        'goal': goal, 'profile_version': 1, 'revision': 1,
        'availability': {'weekly': {str(n): [['19:00', '20:30']] for n in range(1, 8)}, 'exceptions': {}},
        'evidence': [], 'quizzes': {}, 'drafts': {}, 'exports': {},
        'tasks': tasks,
        'history': [{'version': 1, 'base_version': 0, 'published_at': now.isoformat(),
                     'explanation': '教练模式初始计划：K10 与 K09 各一组学习与正式即时测验。',
                     'tasks': [dict(row) for row in tasks], 'backlog': []}],
        'logs': [],
        'skill_state': {}, 'issued_fingerprints': {}, 'remediations': {}, 'attempts': {},
    }


# ---------------------------------------------------------------------------
# helpers shared with demo_workflows
# ---------------------------------------------------------------------------
def _instant(value):
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=SHANGHAI)


def _now(now):
    return now if now.tzinfo else now.replace(tzinfo=SHANGHAI)


def last_exposure(data, topic_id, now, *, exclude_id=None):
    """Latest observed same-topic contact: completed study, issued quiz or graded feedback."""
    now = _now(now)
    events = []
    for task in data['tasks']:
        if task['topic_id'] == topic_id and task['type'] in {'study', 'review'} and task.get('completed_at'):
            at = _instant(task['completed_at'])
            if at <= now:
                events.append({'at': at, 'kind': 'learning'})
    for quiz in data['quizzes'].values():
        if quiz['topic_id'] != topic_id or quiz['id'] == exclude_id:
            continue
        issued_at = _instant(quiz['created_at'])
        if issued_at <= now:
            events.append({'at': issued_at, 'kind': 'quiz_issued'})
        if 'result' in quiz:
            submitted = _instant(quiz.get('submitted_at', quiz['created_at']))
            if submitted <= now:
                events.append({'at': submitted, 'kind': 'quiz_feedback'})
    kinds = {'learning': 0, 'quiz_issued': 1, 'quiz_feedback': 2}
    return max(events, key=lambda row: (row['at'], kinds[row['kind']]), default=None)


def open_quiz_for(data, topic_id, now, *, formal=True):
    for quiz in data['quizzes'].values():
        if quiz['topic_id'] != topic_id or 'result' in quiz:
            continue
        if formal and not quiz.get('formal'):
            continue
        if _now(now) <= _instant(quiz['created_at']) + timedelta(minutes=30):
            return quiz
    return None


def _today_tasks(data, topic_id, now, kind):
    today = now.date().isoformat()
    return [t for t in data['tasks'] if t['topic_id'] == topic_id and t['type'] == kind
            and t['date'] == today and t['status'] in {'planned', 'in_progress'}]


def _study_done(data, task):
    if not task.get('depends_on_task_ids'):
        return True
    done = {t['id'] for t in data['tasks'] if t['type'] == 'study' and t['status'] == 'completed'}
    return set(task['depends_on_task_ids']).issubset(done)


def _formal_immediate_today(data, topic_id, now):
    today = now.date().isoformat()
    return any(row['topic_id'] == topic_id and row.get('formal') and row.get('measurement') == 'immediate'
               and row['date'] == today for row in data['evidence'])


def _has_formal_immediate(data, topic_id):
    return any(row['topic_id'] == topic_id and row.get('formal') and row.get('measurement') == 'immediate'
               for row in data['evidence'])


def _next_review_due(data, topic_id, now):
    states = skill_state(data)
    dues = []
    for sid in skills_for_topic(topic_id):
        entry = states.get(sid)
        if entry and entry.get('attempts'):
            due = mastery_model.next_review_at(entry, now)
            if due:
                dues.append(due)
    if not dues:
        return None
    return min(dues)


def coach_eligibility_topic(data, topic_id, now):
    """Read-only eligibility for one topic in coach mode."""
    if topic_id not in TOPICS or not skills_for_topic(topic_id):
        return None
    now = _now(now)
    pending = open_quiz_for(data, topic_id, now, formal=True)
    if pending:
        return {'action': 'resume', 'reason': '请继续作答，原截止时间不变。', 'task_id': pending.get('task_id'),
                'quiz_id': pending['id'], 'expires_at': (_instant(pending['created_at']) + timedelta(minutes=30)).isoformat(),
                'remaining': 0, 'earliest_at': None}
    today = now.date().isoformat()
    quiz_tasks = _today_tasks(data, topic_id, now, 'quiz')
    review_tasks = _today_tasks(data, topic_id, now, 'review')
    if quiz_tasks and not _formal_immediate_today(data, topic_id, now):
        task = quiz_tasks[0]
        if not _study_done(data, task):
            return {'action': 'study', 'reason': '请先完成今天的关联学习。', 'task_id': task.get('pair_id') or task['id'],
                    'quiz_id': None, 'expires_at': None, 'remaining': 0, 'earliest_at': None}
        anchor = last_exposure(data, topic_id, now)
        if anchor and anchor['kind'] != 'learning':
            return {'action': 'study', 'reason': '学习后有同主题接触，请重新学习并确认后再领即时卷。',
                    'task_id': task.get('pair_id') or task['id'], 'quiz_id': None, 'expires_at': None,
                    'remaining': 0, 'earliest_at': None}
        return {'action': 'immediate', 'reason': '已完成关联学习，可领正式即时卷。', 'task_id': task['id'],
                'quiz_id': None, 'expires_at': None, 'remaining': 0, 'earliest_at': None}
    if _has_formal_immediate(data, topic_id) or review_tasks:
        due = _next_review_due(data, topic_id, now)
        anchor = last_exposure(data, topic_id, now)
        earliest = None
        if due and anchor:
            earliest = max(due, anchor['at'] + timedelta(hours=24))
        elif due:
            earliest = due
        task_id = review_tasks[0]['id'] if review_tasks else None
        if earliest is None:
            return {'action': 'blocked', 'reason': '尚无复习安排。', 'task_id': task_id, 'quiz_id': None,
                    'expires_at': None, 'remaining': 0, 'earliest_at': None}
        if earliest > now:
            reason = '复习尚未到期。' if due and due > now else '距最近一次同主题站内接触不足 24 小时。'
            return {'action': 'wait', 'reason': reason, 'task_id': task_id, 'quiz_id': None,
                    'expires_at': None, 'remaining': 0, 'earliest_at': earliest.isoformat()}
        return {'action': 'review', 'reason': '复习已到期，距上次接触已满 24 小时。', 'task_id': task_id,
                'quiz_id': None, 'expires_at': None, 'remaining': 0, 'earliest_at': earliest.isoformat()}
    return None


def coach_eligibility(data, now):
    result = {}
    for topic_id in TOPICS:
        gate = coach_eligibility_topic(data, topic_id, now)
        if gate:
            result[topic_id] = gate
    return result


# ---------------------------------------------------------------------------
# issuing quizzes
# ---------------------------------------------------------------------------
def _pick_skills(data, topic_id, requested, count, *, review=False):
    available = skills_for_topic(topic_id)
    if requested:
        chosen = [sid for sid in requested if sid in SKILLS and SKILLS[sid].get('template')]
    else:
        states = skill_state(data)
        if review:
            attempted = [sid for sid in available if states.get(sid, {}).get('attempts')]
            due = sorted(attempted, key=lambda sid: (
                states[sid]['p_learned'], states[sid].get('last_attempt_at') or '', sid))
            chosen = due + [sid for sid in available if sid not in due]
        else:
            chosen = sorted(available, key=lambda sid: (
                states.get(sid, {}).get('p_learned', 0.0),
                0 if states.get(sid, {}).get('attempts') else 1, sid))
    return chosen[:max(1, count)]


def _generate_questions(data, topic_id, skill_ids, scaffold, count, now, formal=False):
    questions = []
    states = skill_state(data)
    seen = issued(data)
    for index in range(count):
        sid = skill_ids[index % len(skill_ids)]
        meta = SKILLS[sid]
        entry = states.get(sid)
        level = scaffold or ('L3' if formal else mastery_model.scaffold_for(entry))
        seed = (uuid4().int + index) & 0xFFFFFFFF
        item = item_generators.next_unseen(meta['template'], seed, seen, scaffold=level,
                                           difficulty=meta['difficulty'], skill_id=sid)
        item['id'] = f"{item['id']}-{index + 1}"
        questions.append(item)
        seen[item['fingerprint']] = {'template_id': meta['template'], 'seed': item['seed'],
                                     'skill_id': sid, 'at': now.isoformat()}
    return questions


def _public_question(item):
    public = item_generators.public_item(item)
    public['skill_id'] = item.get('skill_id')
    public['kind'] = item['kind']
    return public


def coach_quiz_view(quiz, now):
    if quiz is None:
        from demo_workflows import not_found
        raise not_found('测验不存在。')
    now = _now(now)
    expires = _instant(quiz['created_at']) + timedelta(minutes=30)
    if 'result' not in quiz and now > expires:
        from demo_workflows import ApiError
        raise ApiError(410, 'quiz_expired', '原卷已过期，请重新领卷或另做练习。')
    return {
        'id': quiz['id'], 'topic_id': quiz['topic_id'], 'skill_ids': quiz.get('skill_ids', []),
        'mode': quiz.get('mode', 'daily'), 'formal': quiz.get('formal', False),
        'scaffold': quiz.get('scaffold'), 'task_id': quiz.get('task_id'),
        'review_requested': quiz.get('review_requested', False),
        'expires_at': expires.isoformat(), 'created_at': quiz['created_at'],
        'questions': [_public_question(item) for item in quiz['questions']],
        **({'result': quiz['result']} if 'result' in quiz else {}),
    }


def create_coach_quiz(data, body, now):
    from demo_workflows import ApiError, invalid
    now = _now(now)
    topic_id = body.get('topic_id')
    if not isinstance(topic_id, str) or topic_id not in TOPICS:
        raise invalid('请选择有效的知识点。')
    if not skills_for_topic(topic_id):
        raise invalid('该知识点暂未接入教练模式题库，仅有学习材料。')
    mode = body.get('mode', 'daily')
    if mode not in ('self', 'daily', 'stage'):
        raise invalid('测验模式无效。')
    formal = body.get('formal', False)
    review = body.get('review', False)
    if type(formal) is not bool or type(review) is not bool:
        raise invalid('测验来源无效。')
    task_id = body.get('task_id')
    scaffold = body.get('scaffold')
    if scaffold is not None and scaffold not in ('L0', 'L1', 'L2', 'L3', 'L4'):
        raise invalid('脚手架级别无效。')
    count = body.get('count', 3)
    if type(count) is not int or not 1 <= count <= 6:
        raise invalid('题数须为 1 到 6 的整数。')
    requested = body.get('skill_ids')
    if requested is not None and (not isinstance(requested, list) or
                                  any(not isinstance(s, str) or s not in SKILLS for s in requested)):
        raise invalid('子技能 ID 无效。')
    request_id = body.get('request_id')
    if request_id is not None:
        if not isinstance(request_id, str) or not request_id.strip() or len(request_id) > 128:
            raise invalid('发卷请求编号须为 1 至 128 个字符。')
        arguments = [topic_id, mode, task_id, review, formal, scaffold, count, requested]
        previous = data.setdefault('quiz_requests', {}).get(request_id)
        if previous:
            if previous['arguments'] != arguments:
                raise ApiError(409, 'request_id_conflict', '这个请求编号已用于另一项测验，请刷新后重试。')
            return coach_quiz_view(data['quizzes'][previous['quiz_id']], now), 200

    if formal:
        gate = coach_eligibility_topic(data, topic_id, now)
        if gate and gate['action'] == 'resume':
            pending = data['quizzes'][gate['quiz_id']]
            return coach_quiz_view(pending, now), 200
        if not gate:
            raise ApiError(409, 'formal_immediate_required', '请先完成关联学习并领取今日正式测验。')
        if review:
            if gate['action'] == 'wait':
                raise ApiError(409, 'review_interval_too_short', gate['reason'] + '最早可于 ' + gate['earliest_at'] + ' 复测。')
            if gate['action'] != 'review':
                raise ApiError(409, 'formal_immediate_required', '请先完成正式即时测验。')
        elif gate['action'] != 'immediate':
            raise ApiError(409, 'formal_study_required', gate['reason'])
        task_id = task_id or gate.get('task_id')
        if task_id is None and not review:
            raise invalid('请从计划中的测验任务或复习入口领卷。')
    if task_id is not None and not any(t['id'] == task_id for t in data['tasks']):
        raise ApiError(409, 'conflict', '测验任务当前不可用。')

    skill_ids = _pick_skills(data, topic_id, requested, count, review=review)
    questions = _generate_questions(data, topic_id, skill_ids, scaffold, count, now, formal=formal)
    effective = scaffold or ('L3' if formal else mastery_model.scaffold_for(skill_state(data).get(skill_ids[0])))
    quiz_id = uuid4().hex
    quiz = {
        'id': quiz_id, 'topic_id': topic_id, 'skill_ids': skill_ids, 'mode': mode,
        'created_at': now.isoformat(), 'task_id': task_id, 'review_requested': review,
        'formal': bool(formal), 'scaffold': effective, 'questions': questions,
        'coach': True,
    }
    data['quizzes'][quiz_id] = quiz
    data['revision'] += 1
    if request_id is not None:
        data.setdefault('quiz_requests', {})[request_id] = {'quiz_id': quiz_id, 'arguments': arguments}
    return coach_quiz_view(quiz, now)


# ---------------------------------------------------------------------------
# running and submitting
# ---------------------------------------------------------------------------
def run_coach_code(data, quiz_id, question_id, code, now):
    from demo_workflows import not_found, invalid
    quiz = data['quizzes'].get(quiz_id)
    if quiz is None:
        raise not_found('测验不存在。')
    item = next((q for q in quiz['questions'] if q['id'] == question_id), None)
    if item is None:
        raise not_found('题目不存在。')
    if item['kind'] == 'predict_output':
        raise invalid('该题不需要运行代码。')
    if os.environ.get('SKILLPATH_SANDBOX', '').lower() == 'off':
        from demo_workflows import ApiError
        raise ApiError(503, 'sandbox_unavailable', '代码沙箱已关闭，可提交短答或降级判分。')
    run = sandbox.run_item(item, code)
    return {'question_id': question_id, 'status': run.status,
            'tests': [{'input': t['input'], 'expected': t['expected'], 'actual': t['actual'],
                       'passed': t['passed']} for t in run.tests if not t['hidden']],
            'duration_ms': run.duration_ms, 'detail': run.detail or None}


def _weight_for(item, formal):
    if item['scaffold'] in ('L0', 'L1'):
        return mastery_model.W_EVIDENCE['scaffold']
    if formal and item['scaffold'] in ('L3', 'L4'):
        return mastery_model.W_EVIDENCE['formal_independent']
    return mastery_model.W_EVIDENCE['practice']


def _grade_item(item, answer, precomputed):
    if item['kind'] == 'predict_output':
        graded = item_generators.grade_short(item, answer)
        graded['status'] = 'pass' if graded['correct'] else 'wrong_answer'
        graded['tests'] = []
        graded['explanation'] = None if graded['correct'] else (
            f'期望 {item["answer"]!r}。' + remediation_mod.note_for(graded.get('error_tag') or ''))
        return graded, None
    if os.environ.get('SKILLPATH_SANDBOX', '').lower() == 'off':
        # Degrade: ask for the predicted output in text form is not available; mark blocked.
        return ({'id': item['id'], 'version': item['version'], 'rubric_version': item['rubric_version'],
                 'first_response': answer, 'correct': False, 'error_tag': 'blocked', 'needs_review': True,
                 'status': 'blocked', 'tests': [], 'explanation': '代码沙箱已关闭，本题暂不能自动判分。',
                 'concept': item['concept']}, None)
    run = precomputed.get(item['id'])
    if run is None:
        run = sandbox.run_item(item, answer if isinstance(answer, str) else '')
    graded = sandbox.grade_code(item, run)
    graded['first_response'] = answer
    return graded, run


def submit_coach_quiz(data, quiz, answers, now, confidence=None, precomputed=None):
    from demo_workflows import ApiError, invalid
    now = _now(now)
    precomputed = precomputed or {}
    if not isinstance(answers, dict):
        raise invalid('请提交该批次题目的作答。')
    expected = {item['id'] for item in quiz['questions']}
    if set(answers) - expected:
        raise invalid('请提交该批次题目的作答。')
    if confidence is not None and confidence not in ('low', 'medium', 'high'):
        raise invalid('信心请选择低、中或高。')
    if 'result' in quiz:
        if quiz['answers'] != answers or (confidence is not None and quiz.get('confidence') != confidence):
            raise ApiError(409, 'conflict', '该批次已经提交。若要重新练习，请开始新测验。')
        return quiz['result']
    expires = _instant(quiz['created_at']) + timedelta(minutes=30)
    if now > expires:
        raise ApiError(409, 'quiz_expired', '该测验已超过 30 分钟。')
    graded = []
    for item in quiz['questions']:
        answer = answers.get(item['id'])
        if item['kind'] != 'predict_output':
            if answer is not None and not isinstance(answer, str):
                raise invalid('代码答案须为文本。')
            if isinstance(answer, str) and len(answer) > 20000:
                raise invalid('代码答案过长。')
        result, run = _grade_item(item, answer, precomputed)
        graded.append((item, result, run))
    correct = sum(1 for _, row, _ in graded if row['correct'])
    total = len(graded)
    day = now.date().isoformat()
    topic = quiz['topic_id']
    formal = bool(quiz.get('formal'))
    review = bool(quiz.get('review_requested')) or (quiz.get('task_id') and next(
        (t['type'] == 'review' for t in data['tasks'] if t['id'] == quiz.get('task_id')), False))
    anchor = last_exposure(data, topic, now, exclude_id=quiz['id'])
    gap = None
    if anchor:
        gap = (_instant(quiz['created_at']) - anchor['at']).total_seconds() / 3600
    if formal and review and gap is not None and gap >= 24:
        measurement, reason = 'delayed', 'review_after_minimum_delay'
    elif formal and not review and anchor and anchor['kind'] == 'learning' and anchor['at'].date() == _instant(quiz['created_at']).date():
        measurement, reason = 'immediate', 'linked_quiz_after_same_day_study'
    else:
        measurement, reason = 'practice', 'no_verified_learning_or_review_link'
    if not formal:
        measurement, reason = 'practice', 'not_formal'
    if anchor is None:
        measurement, reason = 'practice', 'no_prior_observed_exposure'
    elif anchor and gap is not None and gap < 0:
        measurement, reason = 'practice', 'intervening_exposure'

    states = skill_state(data)
    formal_independent = formal and measurement in ('immediate', 'delayed')
    per_skill = {}
    for item, result, run in graded:
        sid = item.get('skill_id')
        if not sid:
            continue
        bucket = per_skill.setdefault(sid, {'correct': True, 'scaffold': item['scaffold'], 'error_tag': None})
        if not result['correct']:
            bucket['correct'] = False
            bucket['error_tag'] = bucket['error_tag'] or result.get('error_tag')
    for sid, outcome in per_skill.items():
        meta = SKILLS.get(sid, {})
        mastery_model.update_skill(
            states, sid, outcome['correct'], scaffold=outcome['scaffold'],
            weight=_weight_for({'scaffold': outcome['scaffold']}, formal_independent),
            at=now, error_tag=outcome['error_tag'], difficulty=meta.get('difficulty', 2.0),
            formal_independent=formal_independent, evidence_day=day)

    remediation_id = None
    if formal_independent and correct < total:
        first_error = next((row for _, row, _ in graded if not row['correct'] and row.get('error_tag')), None)
        if first_error:
            sid = next(item['skill_id'] for item, row, _ in graded if row is first_error)
            opened = remediation_mod.open_remediation(data, error_tag=first_error['error_tag'], skill_id=sid,
                                                       quiz_id=quiz['id'], now=now,
                                                       difficulty=SKILLS.get(sid, {}).get('difficulty', 2.0))
            remediation_id = opened['id']

    if measurement in ('immediate', 'delayed') and quiz.get('task_id'):
        task = next((t for t in data['tasks'] if t['id'] == quiz['task_id']), None)
        if task and task['status'] in ('planned', 'in_progress'):
            task['status'] = 'completed'
            task['completed_at'] = now.isoformat()
            task['completed_on_time'] = now <= datetime.fromisoformat(f"{task['date']}T{task['end']}").replace(tzinfo=now.tzinfo)

    items_out = []
    for item, result, run in graded:
        entry = {
            'id': result['id'], 'correct': result['correct'], 'error_tag': result.get('error_tag'),
            'status': result.get('status'), 'tests': result.get('tests', []),
            'explanation': result.get('explanation'), 'expected': item.get('answer'),
            'first_response': result.get('first_response'),
            'next_action': None, 'skill_id': item.get('skill_id'),
        }
        if not result['correct'] and result.get('error_tag'):
            entry['next_action'] = {'kind': 'practice_error', 'practice_error': result['error_tag'], 'count': 1}
        items_out.append(entry)

    quiz['answers'] = answers
    if confidence is not None:
        quiz['confidence'] = confidence
    result_payload = {
        'correct': correct, 'total': total, 'results': items_out,
        'measurement': measurement, 'measurement_reason': reason,
        'formal': formal_independent, 'remediation_id': remediation_id,
        **({'confidence': confidence} if confidence is not None else {}),
    }
    quiz['result'] = result_payload
    quiz['submitted_at'] = now.isoformat()
    data['evidence'].append({
        'id': quiz['id'], 'date': day, 'submitted_at': now.isoformat(), 'topic_id': topic,
        'skill_ids': list(per_skill), 'correct': correct, 'total': total,
        'planned_review': bool(review), 'mode': quiz.get('mode', 'daily'),
        'measurement': measurement, 'measurement_reason': reason,
        'formal': formal_independent, 'formal_requested': formal,
        'items': [{'id': row['id'], 'correct': row['correct'], 'error_tag': row.get('error_tag'),
                   'concept': next(q['concept'] for q in quiz['questions'] if q['id'] == row['id']),
                   'skill_id': next(q.get('skill_id') for q in quiz['questions'] if q['id'] == row['id'])}
                  for row in items_out],
        'task_id': quiz.get('task_id'),
        **({'remediation_id': remediation_id} if remediation_id else {}),
    })
    data['revision'] += 1
    return result_payload


# ---------------------------------------------------------------------------
# remediation endpoints
# ---------------------------------------------------------------------------
def _new_item_for(data, skill_id, scaffold, now):
    meta = SKILLS[skill_id]
    seen = issued(data)
    seed = uuid4().int & 0xFFFFFFFF
    item = item_generators.next_unseen(meta['template'], seed, seen, scaffold=scaffold,
                                       difficulty=meta['difficulty'], skill_id=skill_id)
    seen[item['fingerprint']] = {'template_id': meta['template'], 'seed': item['seed'],
                                 'skill_id': skill_id, 'at': now.isoformat()}
    return item


def start_remediation(data, remediation_id, now):
    from demo_workflows import not_found, conflict
    now = _now(now)
    remediation = data.get('remediations', {}).get(remediation_id)
    if remediation is None:
        raise not_found('矫正记录不存在。')
    if remediation['status'] != 'open':
        raise conflict('该矫正已结束。')
    if remediation['practice_quiz_ids']:
        quiz = data['quizzes'][remediation['practice_quiz_ids'][-1]]
        return {'id': remediation_id, 'explanation': remediation['explanation'],
                'practice_quiz': coach_quiz_view(quiz, now)}
    items = [_new_item_for(data, remediation['skill_id'], 'L1', now) for _ in range(2)]
    quiz_id = uuid4().hex
    quiz = {'id': quiz_id, 'topic_id': SKILLS[remediation['skill_id']]['topic'],
            'skill_ids': [remediation['skill_id']], 'mode': 'self', 'created_at': now.isoformat(),
            'task_id': None, 'review_requested': False, 'formal': False, 'scaffold': 'L1',
            'questions': items, 'coach': True, 'remediation_id': remediation_id, 'practice': True}
    data['quizzes'][quiz_id] = quiz
    remediation['practice_quiz_ids'].append(quiz_id)
    data['revision'] += 1
    return {'id': remediation_id, 'explanation': remediation['explanation'],
            'practice_quiz': coach_quiz_view(quiz, now)}


def submit_practice(data, quiz, answers, now):
    """Grade a remediation practice quiz: updates model (practice weight), not formal counts."""
    from demo_workflows import ApiError, invalid
    now = _now(now)
    if 'result' in quiz:
        if quiz['answers'] != answers:
            raise ApiError(409, 'conflict', '该练习已经提交。')
        return quiz['result']
    graded = [item_generators.grade_short(item, answers.get(item['id'])) for item in quiz['questions']]
    correct = sum(1 for row in graded if row['correct'])
    states = skill_state(data)
    for item, row in zip(quiz['questions'], graded):
        mastery_model.update_skill(states, item['skill_id'], row['correct'], scaffold=item['scaffold'],
                                   weight=mastery_model.W_EVIDENCE['practice'], at=now,
                                   error_tag=row.get('error_tag'), formal_independent=False,
                                   evidence_day=now.date().isoformat())
    quiz['answers'] = answers
    result = {'correct': correct, 'total': len(graded), 'measurement': 'practice',
              'measurement_reason': 'targeted_practice', 'formal': False,
              'results': [{'id': row['id'], 'correct': row['correct'], 'error_tag': row.get('error_tag'),
                           'first_response': row.get('first_response'), 'expected': item['answer'],
                           'explanation': None if row['correct'] else remediation_mod.note_for(row.get('error_tag') or ''),
                           'status': 'pass' if row['correct'] else 'wrong_answer', 'tests': [],
                           'next_action': None} for item, row in zip(quiz['questions'], graded)]}
    quiz['result'] = result
    quiz['submitted_at'] = now.isoformat()
    data['revision'] += 1
    return result


def submit_retest(data, remediation_id, answers, now, precomputed=None):
    """POST /remediations/{id}/retest.

    Without answers: create (or return) the current round's retest quiz.
    With answers: grade the existing retest quiz and advance the state machine.
    """
    from demo_workflows import not_found, conflict, invalid
    now = _now(now)
    remediation = data.get('remediations', {}).get(remediation_id)
    if remediation is None:
        raise not_found('矫正记录不存在。')
    if remediation['status'] != 'open':
        raise conflict('该矫正已结束。')
    quiz = None
    if remediation['retest_quiz_id']:
        quiz = data['quizzes'].get(remediation['retest_quiz_id'])
    if quiz is None:
        item = _new_item_for(data, remediation['skill_id'], 'L3', now)
        quiz_id = uuid4().hex
        quiz = {'id': quiz_id, 'topic_id': SKILLS[remediation['skill_id']]['topic'],
                'skill_ids': [remediation['skill_id']], 'mode': 'self', 'created_at': now.isoformat(),
                'task_id': None, 'review_requested': False, 'formal': False, 'scaffold': 'L3',
                'questions': [item], 'coach': True, 'remediation_id': remediation_id, 'retest': True}
        data['quizzes'][quiz_id] = quiz
        remediation['retest_quiz_id'] = quiz_id
        data['revision'] += 1
    if not answers:
        return {'remediation_id': remediation_id, 'status': remediation['status'],
                'round': remediation['round'], 'retest_quiz': coach_quiz_view(quiz, now),
                'remediation_resolved': None, 'result': None}
    result = submit_coach_quiz(data, quiz, answers, now, precomputed=precomputed)
    passed = result['correct'] == result['total']
    remediation_mod.submit_retest(data, remediation, passed, now)
    data['revision'] += 1
    return {'remediation_id': remediation_id, 'remediation_resolved': passed,
            'status': remediation['status'], 'round': remediation['round'],
            'result': result}


def skill_detail(data, skill_id, now):
    from demo_workflows import not_found
    if skill_id not in SKILLS:
        raise not_found('子技能不存在。')
    entry = skill_state(data).get(skill_id)
    view = mastery_model.skill_view(entry, now, skill_id=skill_id, difficulty=SKILLS[skill_id]['difficulty'])
    view.update(topic_id=SKILLS[skill_id]['topic'], name=SKILLS[skill_id]['name'],
                error_history=[{'error_tag': tag, 'count': count} for tag, count in view['error_counts'].items()],
                timeline=[])
    return view


# ---------------------------------------------------------------------------
# state / report extensions
# ---------------------------------------------------------------------------
def _coach_initial(initial):
    initial.update(skill_state={}, issued_fingerprints={}, remediations={}, attempts={}, quiz_requests={})
    return initial


def _aggregate_topic_state(skill_views):
    states = [row['state'] for row in skill_views if row.get('attempts')]
    if not states:
        return 'unassessed'
    if 'weakened' in states:
        return 'weakened'
    if all(row['state'] == 'mastered' for row in skill_views if row.get('attempts')):
        return 'mastered'
    return 'learning'


def extend_state(view, data, now):
    """Add coach fields to the state produced by demo_workflows.state_view."""
    states = skill_state(data)
    by_topic = {}
    for sid, meta in SKILLS.items():
        entry = states.get(sid)
        sv = mastery_model.skill_view(entry, now, skill_id=sid, difficulty=meta['difficulty'])
        sv['name'] = meta['name']
        by_topic.setdefault(meta['topic'], []).append(sv)
    for topic in view['topics']:
        rows = by_topic.get(topic['id'], [])
        topic['skills'] = rows
        if rows and any(row.get('attempts') for row in rows):
            topic['mastery_state'] = _aggregate_topic_state(rows)
            topic['core_state'] = topic['mastery_state']
        dues = [row['next_review_at'] for row in rows if row.get('next_review_at')]
        if dues:
            topic['next_review_at'] = min(dues)
            topic['review'] = {'state': 'due' if min(dues) <= now.isoformat() else 'scheduled',
                               'next_review_at': min(dues)}
        topic['evidence_rule'] = 'coach-bkt-fsrs-v1'
    view['quiz_eligibility'] = coach_eligibility(data, now)
    for task in view['tasks']:
        task.setdefault('why', task.get('reason'))
    if 'report' in view:
        extend_report(view['report'], data, now)
    return view


def extend_report(report, data, now):
    states = skill_state(data)
    rows = []
    for sid, meta in SKILLS.items():
        if not meta.get('template'):
            continue
        entry = states.get(sid)
        sv = mastery_model.skill_view(entry, now, skill_id=sid, difficulty=meta['difficulty'])
        sv['name'] = meta['name']
        sv['topic_id'] = meta['topic']
        sv['retention'] = mastery_model.retention_view(entry, now)
        rows.append(sv)
    report['skills'] = rows
    report['remediations'] = [remediation_mod.remediation_view(row) for row in data.get('remediations', {}).values()]
    report['coach'] = True
    report['uncalibrated'] = True
