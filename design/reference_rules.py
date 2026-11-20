"""Executable examples of SRS rules. This is not a production scheduling service."""
from calendar import monthrange
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction

# Engineering defaults for the pilot. Study data and calibration can motivate
# changing these values without changing the projection or its API contract.
MASTERY_WINDOW_DAYS = 3
MASTERY_MIN_DAYS = 2
MASTERY_THRESHOLD = Fraction(4, 5)
REVIEW_MIN_CORRECT = 2
REVIEW_INTERVAL_DAYS = (1, 3, 7, 14)

def plan_window(start, kind):
    a=date.fromisoformat(start)
    if kind=='day':b=a
    elif kind=='week':b=a+timedelta(days=6)
    elif kind=='month':
        year=a.year+(a.month==12);month=a.month%12+1
        b=date(year,month,min(a.day,monthrange(year,month)[1]))-timedelta(days=1)
    else:raise ValueError('unknown horizon')
    return a.isoformat(),b.isoformat()

def round_score(value):
    return float((Decimal(value.numerator)/Decimal(value.denominator)).quantize(Decimal('.1'),rounding=ROUND_HALF_UP))

def mastery(batches, ever_mastered=False, now=None, next_review_at=None):
    """Each batch has date, correct, total=3 and a chronological order field."""
    by_day={}
    for i,b in enumerate(batches):
        if not b.get('valid',True):continue
        if b.get('total',3)!=3 or not 0<=b['correct']<=3:raise ValueError('invalid three-question batch')
        key=(b.get('submitted_at',b['date']),str(b.get('id',i)))
        if b['date'] not in by_day or key>by_day[b['date']][0]:by_day[b['date']]=(key,b)
    evidence=[by_day[d][1] for d in sorted(by_day)[-MASTERY_WINDOW_DAYS:]]
    if not evidence:return {'state':'unassessed','score':None,'days':0,'questions':0}
    ratio=Fraction(sum(b['correct'] for b in evidence),3*len(evidence))
    lit=len(evidence)>=MASTERY_MIN_DAYS and ratio>=MASTERY_THRESHOLD and evidence[-1]['correct']>=REVIEW_MIN_CORRECT
    core='mastered' if lit else 'weakened' if ever_mastered else 'learning'
    state='due' if core=='mastered' and now is not None and next_review_at is not None and now>=next_review_at else core
    return {'state':state,'core_state':core,'score':round_score(ratio*100),'days':len(evidence),'questions':3*len(evidence)}

def minute(value):
    h,m=map(int,value.split(':'))
    if not 0<=h<=23 or not 0<=m<=59:raise ValueError('invalid time')
    return h*60+m

def validate_candidate(candidate, context):
    """Validate a candidate without mutating data. Issues mean publication is forbidden.

    A conditional study task needs an earlier quiz gate for every unmastered
    prerequisite. Runtime gate success is checked separately before task start.
    Protected tasks must appear unchanged in the full replacement plan.
    """
    issues=[]
    if candidate.get('base_plan_version')!=context['base_plan_version']:issues.append('stale plan version')
    if candidate.get('profile_version')!=context['profile_version']:issues.append('stale profile version')
    tasks=candidate.get('tasks')
    if not isinstance(tasks,list):return issues+['tasks must be a list']
    ids=[t.get('task_id') for t in tasks]
    if None in ids or len(ids)!=len(set(ids)):issues.append('duplicate or missing task id')
    protected={t['task_id']:t for t in context.get('protected_tasks',[])}
    current={t.get('task_id'):t for t in tasks}
    for key,old in protected.items():
        if current.get(key)!=old:issues.append('protected task changed: '+key)
    total_by_slot={};intervals={};eligible={}
    for t in tasks:
        key=t.get('task_id','?');kid=t.get('knowledge_id');kind=t.get('type');day=t.get('date')
        if key in protected:continue # protected past tasks remain historical, not rescheduled
        if kid not in context['knowledge']:issues.append('unknown knowledge: '+str(kid));continue
        if kind not in {'study','review','quiz','journal','stage'}:issues.append('unknown task type: '+str(kind));continue
        if not context['start']<=str(day)<=context['end']:issues.append('outside horizon: '+key)
        goal=context.get('stage_goal',{})
        if kid in goal.get('knowledge_ids',[]) and kind in {'study','quiz','stage'} and str(day)>goal.get('deadline','9999-12-31'):
            issues.append('after stage deadline: '+key)
        rid=t.get('resource_id')
        if rid is not None and rid not in context['resources']:issues.append('unknown resource: '+str(rid))
        if kind in {'study','review'} and rid is None:issues.append('learning resource missing: '+key)
        if rid in context['resources'] and context['resources'][rid]!=kid:issues.append('resource topic mismatch: '+key)
        try:a,b=minute(t['start']),minute(t['end'])
        except (KeyError,ValueError,TypeError):issues.append('bad time: '+key);continue
        if b<=a:issues.append('empty interval: '+key);continue
        slot=None
        for i,(s,e) in enumerate(context['availability'].get(day,[])):
            if minute(s)<=a<b<=minute(e):slot=(day,i);break
        if slot is None:issues.append('outside availability: '+key);continue
        total_by_slot[slot]=total_by_slot.get(slot,0)+b-a
        intervals.setdefault(day,[]).append((a,b,key));eligible[key]=t
    # Protected future intervals still consume capacity and block overlaps.
    for t in protected.values():
        if context['start']<=t['date']<=context['end']:
            a,b=minute(t['start']),minute(t['end']);intervals.setdefault(t['date'],[]).append((a,b,t['task_id']))
            matched=False
            for i,(s,e) in enumerate(context['availability'].get(t['date'],[])):
                if minute(s)<=a<b<=minute(e):
                    slot=(t['date'],i);total_by_slot[slot]=total_by_slot.get(slot,0)+b-a;matched=True;break
            if not matched:issues.append('protected time conflict needs user resolution: '+t['task_id'])
    for slot,used in total_by_slot.items():
        s,e=context['availability'][slot[0]][slot[1]];capacity=(minute(e)-minute(s))*4//5
        if used>capacity:issues.append('capacity exceeded: '+str(slot))
    for day,rows in intervals.items():
        rows.sort()
        for before,after in zip(rows,rows[1:]):
            if before[1]>after[0]:issues.append('overlap: '+before[2]+' '+after[2])
    all_tasks={t.get('task_id'):t for t in tasks}
    for key,t in eligible.items():
        if t['type']!='study':continue
        missing=set(context['knowledge'][t['knowledge_id']]['prerequisites'])-set(context.get('mastered',[]))
        if not missing:continue
        if not t.get('conditional'):issues.append('unmet prerequisite without condition: '+key);continue
        gates=[all_tasks.get(g) for g in t.get('depends_on_task_ids',[])]
        for pre in missing:
            if not any(g and g.get('knowledge_id')==pre and g.get('type') in {'quiz','stage'} and (g['date'],g['end'])<=(t['date'],t['start']) for g in gates):issues.append('missing earlier prerequisite gate: '+key+' '+pre)
    return sorted(set(issues))

def stage_pass(scope, batches, states):
    if set(batches)!=set(scope):return False
    if any(batches[k]<2 for k in scope):return False
    return Fraction(sum(batches.values()),3*len(scope))>=Fraction(4,5) and all(states[k] in {'mastered','due'} for k in scope)

def monthly_rate(committed, completed_on_time):
    if committed<0 or completed_on_time<0 or completed_on_time>committed:raise ValueError('inconsistent counts')
    return None if committed==0 else round_score(Fraction(completed_on_time*100,committed))

def model_cost(input_tokens,output_tokens):
    return (Decimal(input_tokens)*Decimal(2)+Decimal(output_tokens)*Decimal(8))/Decimal(1000000)

def may_publish(auto_enabled, first_plan, changes_boundary, valid):
    return 'reject' if not valid else 'confirm' if first_plan or not auto_enabled or changes_boundary else 'automatic'
