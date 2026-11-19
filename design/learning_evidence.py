"""Evidence and adaptive practice for the opt-in three-subskill learning pilot."""

from calendar import monthrange
from datetime import date, datetime, timedelta
from uuid import uuid4

from demo_workflows import ApiError, conflict, invalid, not_found
from learning_catalog import CATALOG, FAMILIES, VERSION

OBSERVATION_RULE_VERSION = '1.0.0'
BASELINES = ('diagnostic', 'confirmation', 'disambiguation')
PROBE_VALIDITY = timedelta(minutes=30)
RETENTION_DELAY = timedelta(hours=24)
PAIR_DELAY = timedelta(hours=24)

STATUS_LABELS = {
    'no_evidence': '尚无探测证据', 'limited_evidence': '独立证据不足',
    'initial_evidence': '初步证据', 'needs_practice': '建议针对练习',
    'conflicting_evidence': '证据不一致', 'initial_supported': '已见初步掌握证据',
    'retention_gap': '延时复测待巩固', 'transfer_gap': '应用迁移待巩固',
    'retention_and_transfer': '已观察到延时与应用表现',
}
DIMENSION_LABELS = {
    'not_observed': '未观察', 'limited': '证据有限', 'pending': '等待延时复测',
    'supported': '有独立支持', 'mixed': '表现不一致', 'needs_practice': '本次未通过',
}


def pilot_data(data):
    return data.get('learning_pilot', {'probes': {}, 'observations': []})


def checked_skill(value):
    if not isinstance(value, str) or value not in CATALOG:
        raise invalid('请选择试点范围内的子技能。')
    return value


def ordered(rows):
    return sorted(rows, key=lambda row: row['submitted_at'])


def local_month(month, now):
    selected = month if month is not None else now.date().isoformat()[:7]
    try:
        first = date.fromisoformat(selected + '-01')
        if first.isoformat()[:7] != selected or first > now.date():
            raise ValueError
    except (TypeError, ValueError):
        raise invalid('请选择有效的 YYYY-MM 月份，月份不能晚于当前月。') from None
    days = monthrange(first.year, first.month)[1]
    return first, min(now.date(), first.replace(day=days))


def dimension(status, reason, basis):
    return {'status': status, 'label': DIMENSION_LABELS[status], 'reason': reason,
            'count': len(basis), 'basis_ids': [row['id'] for row in basis]}


def independent_dimension(rows):
    sample = [row for row in rows if row['family'] in BASELINES]
    latest = {}
    for row in sample:
        if row['signal'] == 'independent':
            latest[row['family']] = row
    basis = list(latest.values())
    if not basis:
        return dimension('limited', '已有练习，仍需使用无提示、未见过的题独立确认。', sample) if sample else dimension('not_observed', '需先完成诊断。', []), latest
    correct = sum(row['correct'] for row in basis)
    if 0 < correct < len(basis):
        view = dimension('mixed', '不同题族的最新独立结果有通过也有未通过，需再区分具体规则。', basis)
    elif correct >= 2:
        view = dimension('supported', '至少两个不同题族的最新独立结果均通过。', basis)
    elif correct == 1:
        view = dimension('limited', '已有一次独立通过，需另一类任务确认。', basis)
    else:
        view = dimension('needs_practice', '当前用于判断的初始独立题均未通过。', basis)
    return view, latest


def later_dimension(rows, family, wait=False):
    samples = [row for row in rows if row['family'] == family]
    eligible = [row for row in samples if row['signal'] == 'independent' and (family != 'retention' or row['retention_eligible'])]
    if not eligible:
        if samples:
            return dimension('limited', '已有作答记录，需无提示、未见过且符合条件的探测。', samples)
        if wait:
            return dimension('pending', '需与最近一次可观察的练习或测验间隔至少 24 小时。', [])
        return dimension('not_observed', '尚未得到这一维度的独立探测。', [])
    did_pass = {row['correct'] for row in eligible}
    if len(did_pass) > 1:
        return dimension('mixed', '同一维度的不同独立题出现不同结果。', eligible)
    if True in did_pass:
        label = '在满足时间间隔的同类新题中独立通过。' if family == 'retention' else '在用途或表示不同的试点任务中独立通过。'
        return dimension('supported', label, eligible)
    return dimension('needs_practice', '这一维度的独立题未通过。', eligible)


def exposures(data, skill_id, cutoff, exclude_probe=None):
    stamps = []
    for probe in pilot_data(data)['probes'].values():
        if probe['skill_id'] == skill_id and probe['id'] != exclude_probe:
            stamps.extend(probe[key] for key in ('issued_at', 'help_at', 'submitted_at') if probe.get(key))
    topic = CATALOG[skill_id]['topic_id']
    # Real legacy quiz exposures can affect a delay without ever forming a
    # pilot observation. The preloaded synthetic evidence has no issued quiz.
    for quiz in data['quizzes'].values():
        if quiz['topic_id'] == topic:
            stamps.append(quiz['created_at'])
    stamps.extend(row['submitted_at'] for row in data['evidence'] if row['topic_id'] == topic and row.get('mode') != 'sample')
    times = [datetime.fromisoformat(stamp) for stamp in stamps]
    return [stamp for stamp in times if stamp <= cutoff]


def fresh_items(data, skill_id, family, cutoff):
    exposed = {
        row['item']['variant'] for row in pilot_data(data)['probes'].values()
        if row['skill_id'] == skill_id and datetime.fromisoformat(row['issued_at']) <= cutoff
    }
    return [row for row in CATALOG[skill_id]['families'][family] if row['variant'] not in exposed]


def pending_probe(data, skill_id, cutoff):
    for probe in reversed(pilot_data(data)['probes'].values()):
        if probe['skill_id'] == skill_id and datetime.fromisoformat(probe['issued_at']) <= cutoff <= datetime.fromisoformat(probe['expires_at']):
            submitted = probe.get('submitted_at')
            if submitted is None or datetime.fromisoformat(submitted) > cutoff:
                return probe
    return None


def choose_next(data, skill_id, now, latest, independent, retention, transfer):
    def recommendation(family, reason, available=None):
        return {'skill_id': skill_id, 'family': family, 'kind': family, 'reason': reason,
                'available_at': available.isoformat() if available else None}

    def fresh(family):
        return bool(fresh_items(data, skill_id, family, now))

    pending = pending_probe(data, skill_id, now)
    if pending:
        return {**recommendation(pending['family'], '可继续完成已经开始的探测。'), 'resume_pending': True}

    if independent['status'] != 'supported':
        stop_signal = any(row['pattern_id'] == 'stop_included' and not row['correct'] for row in latest.values())
        if stop_signal and 'disambiguation' not in latest and fresh('disambiguation'):
            return recommendation('disambiguation', '前一题出现纳入终点的选项，安排两组步长相同的范围对照以辨别原因。')
        missing = [family for family in BASELINES if family not in latest and fresh(family)]
        if missing:
            reasons = {
                'mixed': '已有作答给出不同结果，安排对照题区分具体条件。',
                'needs_practice': '已观察到一次或多次未通过，换一种读法检查同一规则。',
                'limited': '独立证据仍不足，用另一题确认这次观察。',
            }
            return recommendation(missing[0], reasons.get(independent['status'], '先做一题，观察当前如何应用核心规则。'))
        for family in BASELINES:
            if fresh(family):
                return recommendation(family, '换一个同题族的新变体再次核查，保留前后两次的依据。')
        return recommendation('diagnostic', '试点的独立初始题已用尽，可以重复练习。重复作答只增加练习记录。')

    if retention['status'] != 'supported' and fresh('retention'):
        most_recent = max(exposures(data, skill_id, now), default=now)
        due_at = most_recent + RETENTION_DELAY
        reason = '在最近一次可观察接触至少 24 小时后，换用同类新题检查能否独立作答。'
        return recommendation('retention', reason, due_at if due_at > now else None)
    if transfer['status'] != 'supported' and fresh('transfer'):
        return recommendation('transfer', '将规则用在用途或表示不同的情境，观察能否迁移。')
    for family in BASELINES:
        if fresh(family):
            return recommendation(family, '可以在同一题族的新变体中观察前后表现。配对报告要求作答至少相隔 24 小时。')
    if fresh('transfer'):
        return recommendation('transfer', '可以用另一个情境补充迁移表现，报告会保留不同结果。')
    return recommendation(None, '适用于当前阶段的新题已用尽。现有依据仍可查看。')


def pattern_summary(skill, rows):
    patterns = []
    for code, label in skill['patterns'].items():
        basis = [row for row in rows if row['pattern_id'] == code and row['signal'] == 'independent' and row['family'] in BASELINES]
        if basis:
            repeated_across_families = len({row['family'] for row in basis}) >= 2
            reason = '不同初始题族都观察到了这一类选项。' if repeated_across_families else '已观察到此选项，仍需不同题族的相同模式确认。'
            patterns.append({'id': code, 'label': label, 'count': len(basis),
                             'status': 'corroborated' if repeated_across_families else 'suspected',
                             'reason': reason, 'basis_ids': [row['id'] for row in basis]})
    return patterns


def before_after(rows, period_start):
    independent = [row for row in rows if row['signal'] == 'independent' and row['family'] in BASELINES]
    for after in reversed(independent):
        later_time = datetime.fromisoformat(after['submitted_at'])
        if later_time.date() < period_start:
            break
        before = next((row for row in independent if row['family'] == after['family']
                       and row['version'] == after['version'] and row['criterion'] == after['criterion']
                       and row['observation_rule_version'] == after['observation_rule_version']
                       and row['variant'] != after['variant']
                       and later_time - datetime.fromisoformat(row['submitted_at']) >= PAIR_DELAY), None)
        if before:
            result = 'unchanged' if before['correct'] == after['correct'] else 'improved' if after['correct'] else 'declined'
            return {'status': result, 'reason': '同题族、同题库版本的不同新变体，独立作答间隔至少 24 小时，仅比较这两次表现。',
                    'criterion': after['criterion'], 'basis_ids': [before['id'], after['id']],
                    'before': pair_item(before), 'after': pair_item(after)}
    return {'status': 'no_comparable_pair', 'reason': '本月还没有满足同题族、同版本、不同新变体和至少 24 小时间隔的独立作答配对。', 'basis_ids': []}


def pair_item(row):
    return {key: row[key] for key in ('id', 'submitted_at', 'correct', 'family', 'family_label', 'variant', 'version', 'observation_rule_version')}


def status_for(rows, initial, retention, transfer, latest):
    if not rows:
        return 'no_evidence', []
    if initial['status'] == 'limited':
        status = 'initial_evidence' if latest else 'limited_evidence'
    elif initial['status'] == 'mixed':
        status = 'conflicting_evidence'
    elif initial['status'] == 'needs_practice':
        status = 'needs_practice'
    elif initial['status'] == 'supported':
        if retention['status'] in {'mixed', 'needs_practice'}:
            return 'retention_gap', initial['basis_ids'] + retention['basis_ids']
        if transfer['status'] in {'mixed', 'needs_practice'}:
            return 'transfer_gap', initial['basis_ids'] + transfer['basis_ids']
        if retention['status'] == transfer['status'] == 'supported':
            return 'retention_and_transfer', initial['basis_ids'] + retention['basis_ids'] + transfer['basis_ids']
        status = 'initial_supported'
    else:
        status = 'limited_evidence'
    return status, initial['basis_ids']


def learning_report(data, now, month=None):
    period_start, period_end = local_month(month, now)
    cutoff = now if period_end == now.date() else datetime.combine(period_end, datetime.max.time(), tzinfo=now.tzinfo)
    all_rows = ordered([row for row in pilot_data(data)['observations'] if datetime.fromisoformat(row['submitted_at']) <= cutoff])
    current_rows = [row for row in all_rows if datetime.fromisoformat(row['submitted_at']).date() >= period_start]
    subskills = []
    for skill_id, skill in CATALOG.items():
        rows = [row for row in all_rows if row['skill_id'] == skill_id]
        new = [row for row in current_rows if row['skill_id'] == skill_id]
        independent, latest = independent_dimension(rows)
        retention = later_dimension(rows, 'retention', independent['status'] == 'supported')
        transfer = later_dimension(rows, 'transfer')
        next_probe = choose_next(data, skill_id, cutoff, latest, independent, retention, transfer)
        if retention['status'] == 'pending' and next_probe['kind'] == 'retention' and next_probe['available_at'] is None:
            retention = dimension('not_observed', '已满足可观察的间隔条件，可以开始延时复测。', [])
        status, basis_ids = status_for(rows, independent, retention, transfer, latest)
        subskills.append({
            'id': skill_id, 'topic_id': skill['topic_id'], 'title': skill['title'],
            'status': status, 'status_label': STATUS_LABELS[status], 'basis_ids': basis_ids,
            'sample_count': len(rows), 'independent_count': sum(row['signal'] == 'independent' for row in rows),
            'prior_count': len(rows) - len(new), 'new_count': len(new), 'new_basis_ids': [row['id'] for row in new],
            'prior_basis_ids': [row['id'] for row in rows if datetime.fromisoformat(row['submitted_at']).date() < period_start],
            'dimensions': {'independent': independent, 'retention': retention, 'transfer': transfer},
            'patterns': pattern_summary(skill, rows), 'next_probe': next_probe, 'before_after': before_after(rows, period_start),
            'observations': list(reversed(rows)),
        })
    independent_rows = [row for row in current_rows if row['signal'] == 'independent']
    coverage = {
        'pilot_subskills': len(CATALOG), 'observed_subskills': len({row['skill_id'] for row in current_rows}),
        'independently_observed_subskills': len({row['skill_id'] for row in independent_rows}),
        'observation_count': len(current_rows), 'independent_count': len(independent_rows),
        'assisted_count': sum(row['signal'] == 'assisted' for row in current_rows),
        'repeated_count': sum(row['signal'] == 'repeated' for row in current_rows),
        'eligible_retention_count': sum(row['retention_eligible'] for row in current_rows),
        'independent_transfer_count': sum(row['family'] == 'transfer' for row in independent_rows),
        'observation_dates': sorted({datetime.fromisoformat(row['submitted_at']).date().isoformat() for row in current_rows}),
        'paired_subskills': sum(row['before_after']['status'] != 'no_comparable_pair' for row in subskills),
    }
    return {
        'month': period_start.isoformat()[:7], 'period_start': period_start.isoformat(), 'as_of': period_end.isoformat(),
        'evidence_cutoff_at': cutoff.isoformat(),
        'evidence_scope': 'cumulative_through_cutoff', 'catalogue_version': VERSION,
        'observation_rule_version': OBSERVATION_RULE_VERSION, 'coverage': coverage, 'subskills': subskills,
        'interpretation': {
            'retention_delay_hours': RETENTION_DELAY // timedelta(hours=1), 'pair_delay_hours': PAIR_DELAY // timedelta(hours=1),
            'retention_scope': '间隔由系统记录的试点题目、提示、提交和同知识点普通测验计算。报告复看和站外学习无法据此确认。',
            'transfer_scope': '应用证据来自试点内改变情境的选择题，只覆盖该题验证的用法。',
        },
    }


def public_probe(probe):
    question = probe['item']
    hint = question['hints'][0] if probe.get('help_at') else None
    return {
        **{key: probe[key] for key in ('id', 'skill_id', 'family', 'version', 'reason', 'issued_at', 'expires_at')},
        'kind': probe['family'], 'family_label': FAMILIES[probe['family']][0], 'variant': question['variant'],
        'prompt': question['prompt'], 'options': [visible_option(row) for row in question['options']],
        'hints': [{'id': row['id']} for row in question['hints']], 'help_used': hint is not None, 'hint': hint,
    }


def visible_option(row):
    return {'id': row['id'], 'text': row['text']}


def issue_probe(data, body, now):
    skill = checked_skill(body.get('skill_id'))
    pilot = data.setdefault('learning_pilot', {'probes': {}, 'observations': []})
    pending = pending_probe(data, skill, now)
    if pending:
        return public_probe(pending)
    projected = next(row for row in learning_report(data, now)['subskills'] if row['id'] == skill)
    suggestion = projected['next_probe']
    family = suggestion['family']
    if family is None:
        raise conflict(suggestion['reason'])
    if suggestion['available_at']:
        raise ApiError(409, 'probe_not_due', suggestion['reason'])
    fresh = fresh_items(data, skill, family, now)
    item = fresh[0] if fresh else CATALOG[skill]['families'][family][0]
    prior_exposures = exposures(data, skill, now) if family == 'retention' else []
    probe = {
        'id': uuid4().hex, 'skill_id': skill, 'family': family, 'item': item,
        'version': VERSION, 'observation_rule_version': OBSERVATION_RULE_VERSION, 'reason': suggestion['reason'],
        'issued_at': now.isoformat(), 'expires_at': (now + PROBE_VALIDITY).isoformat(),
        'first_seen': bool(fresh), 'help_at': None,
        'retention_anchor': max(prior_exposures).isoformat() if prior_exposures else None,
        'retention_exposure_count': len(prior_exposures),
    }
    pilot['probes'][probe['id']] = probe
    return public_probe(probe)


def checked_probe(data, key):
    probe = pilot_data(data)['probes'].get(key)
    if probe is None:
        raise not_found('学习探测不存在。')
    return probe


def require_unexpired(probe, now):
    if now > datetime.fromisoformat(probe['expires_at']):
        raise ApiError(409, 'probe_expired', '该题已超过有效期，请重新进入探测。')


def probe_help(data, key, now):
    probe = checked_probe(data, key)
    if probe.get('submitted_at'):
        raise conflict('本题已提交，请在证据记录中查看反馈。')
    require_unexpired(probe, now)
    if not probe['help_at']:
        probe['help_at'] = now.isoformat()
    return {'hint': probe['item']['hints'][0], 'help_used': True}


def submit_probe(data, key, body, now):
    probe = checked_probe(data, key)
    question = probe['item']
    options = {row['id']: row for row in question['options']}
    option = body.get('option_id')
    if not isinstance(option, str) or option not in options:
        raise invalid('请选择本题提供的选项。')
    pilot = data['learning_pilot']
    if probe.get('submitted_at'):
        result = next(row for row in pilot['observations'] if row['id'] == key)
        if result['selected_option']['id'] != option:
            raise conflict('本题已有提交结果。')
        return result
    require_unexpired(probe, now)
    issued = datetime.fromisoformat(probe['issued_at'])
    signal = 'assisted' if probe['help_at'] else 'independent' if probe['first_seen'] else 'repeated'
    delay = None
    qualifies = False
    intervening = False
    if probe['retention_anchor']:
        anchor = datetime.fromisoformat(probe['retention_anchor'])
        delay = (issued - anchor).total_seconds() / 3600
        visible = exposures(data, probe['skill_id'], now, exclude_probe=key)
        prior_count = probe.get('retention_exposure_count', sum(instant <= issued for instant in visible))
        intervening = len(visible) > prior_count
        qualifies = issued - anchor >= RETENTION_DELAY and not intervening and signal == 'independent'
    result = {
        **{name: probe[name] for name in ('id', 'skill_id', 'family', 'version', 'observation_rule_version', 'first_seen', 'issued_at')},
        'submitted_at': now.isoformat(), 'family_label': FAMILIES[probe['family']][0],
        'variant': question['variant'], 'criterion': question['criterion'],
        'criterion_label': FAMILIES[probe['family']][1], 'prompt': question['prompt'],
        'selected_option': visible_option(options[option]), 'correct_option': visible_option(options[question['answer']]),
        'correct': option == question['answer'], 'pattern_id': options[option].get('pattern_id'),
        'explanation': question['explanation'], 'feedback': question['explanation'],
        'help_used': bool(probe['help_at']), 'signal': signal, 'elapsed_seconds': max(0, int((now - issued).total_seconds())),
        'retention_eligible': qualifies, 'delay_hours': delay, 'retention_anchor': probe['retention_anchor'],
        'retention_intervening_exposure': intervening,
    }
    pilot['observations'].append(result)
    probe['submitted_at'] = now.isoformat()
    return result


def export_pilot(data):
    pilot = pilot_data(data)
    probes = [{
        'id': probe['id'], 'skill_id': probe['skill_id'], 'family': probe['family'],
        'variant': probe['item']['variant'], 'version': probe['version'], 'issued_at': probe['issued_at'],
        'observation_rule_version': probe['observation_rule_version'],
        'help_at': probe['help_at'], 'submitted_at': probe.get('submitted_at'),
    } for probe in pilot['probes'].values()]
    return {'learning_observations': pilot['observations'], 'learning_probe_exposures': probes}
