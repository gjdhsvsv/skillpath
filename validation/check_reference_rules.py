"""Checks executable SRS examples, not the unimplemented application or API."""
from pathlib import Path
import sys,json,copy
from datetime import datetime,timedelta
from decimal import Decimal
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'design'))
from reference_rules import *

BASE=Path(__file__).resolve().parents[1]
CONTEXT=json.loads((BASE/'design/context_example.json').read_text(encoding='utf-8'))
CANDIDATE=json.loads((BASE/'design/plan_candidate_example.json').read_text(encoding='utf-8'))
results=[]
def check(name,fn):
    try:fn();results.append({'name':name,'status':'passed'})
    except Exception as e:results.append({'name':name,'status':'failed','error':str(e)})
def eq(a,b):
    assert a==b,(a,b)
def batch(day,n,id='a',valid=True):return {'date':day,'correct':n,'total':3,'id':id,'valid':valid}
def changed_task(index,key,value):
    c=copy.deepcopy(CANDIDATE);c['tasks'][index][key]=value;return c
def bad(c,needle,context=CONTEXT):assert any(needle in x for x in validate_candidate(c,context)),validate_candidate(c,context)

check('day horizon',lambda:eq(plan_window('2026-10-23','day'),('2026-10-23','2026-10-23')))
check('seven day horizon',lambda:eq(plan_window('2026-10-23','week'),('2026-10-23','2026-10-29')))
check('rolling month horizon',lambda:eq(plan_window('2026-10-23','month'),('2026-10-23','2026-11-22')))
check('month end clamping',lambda:eq(plan_window('2027-01-31','month'),('2027-01-31','2027-02-27')))
check('unassessed is not zero',lambda:eq(mastery([])['score'],None))
check('one date cannot light a node',lambda:eq(mastery([batch('2026-10-21',3)])['state'],'learning'))
two=[batch('2026-10-20',3),batch('2026-10-21',2)]
check('two date mastery threshold',lambda:eq(mastery(two)['state'],'mastered'))
check('score decimal rounding',lambda:eq(mastery(two)['score'],83.3))
check('new weak evidence turns orange',lambda:eq(mastery(two+[batch('2026-10-22',1)],True)['state'],'weakened'))
check('weakened score uses all recent evidence',lambda:eq(mastery(two+[batch('2026-10-22',1)],True)['score'],66.7))
check('same date only final batch',lambda:eq(mastery([batch('2026-10-20',3,'1'),batch('2026-10-20',0,'2')])['score'],0.0))
check('only last three dates',lambda:eq(mastery([batch('2026-10-19',3)]+two+[batch('2026-10-22',1)])['questions'],9))
check('invalid batch excluded',lambda:eq(mastery(two+[batch('2026-10-22',0,valid=False)])['state'],'mastered'))
due=datetime(2026,10,23,19)
check('not due one minute before',lambda:eq(mastery(two,True,due-timedelta(minutes=1),due)['state'],'mastered'))
check('due exact boundary',lambda:eq(mastery(two,True,due,due)['state'],'due'))
check('time does not change score',lambda:eq(mastery(two,True,due+timedelta(days=10),due)['score'],83.3))
check('48 minute valid candidate',lambda:eq(validate_candidate(CANDIDATE,CONTEXT),[]))
check('one minute capacity overflow rejected',lambda:bad(changed_task(3,'end','19:49'),'capacity'))
check('overlap rejected',lambda:bad(changed_task(1,'start','19:24'),'overlap'))
check('outside availability rejected',lambda:bad(changed_task(0,'start','18:59'),'outside availability'))
check('outside horizon rejected',lambda:bad(changed_task(0,'date','2026-10-24'),'outside horizon'))
check('unknown resource rejected',lambda:bad(changed_task(0,'resource_id','INVENTED'),'unknown resource'))
check('resource topic mismatch rejected',lambda:bad(changed_task(0,'resource_id','RES-K01'),'resource topic mismatch'))
check('stale plan rejected',lambda:bad({**CANDIDATE,'base_plan_version':2},'stale plan'))
check('stale profile rejected',lambda:bad({**CANDIDATE,'profile_version':0},'stale profile'))

def conditional(gate=True,earlier=True):
    c=copy.deepcopy(CANDIDATE)
    # K10 requires K09 and K03. K03 already mastered; K09 needs a gate.
    c['tasks'][0].update({'knowledge_id':'K10','resource_id':'RES-K10','conditional':gate,'depends_on_task_ids':['GATE']})
    c['tasks'][0].update({'start':'19:05','end':'19:25'})
    c['tasks'].append({'task_id':'GATE','knowledge_id':'K09','type':'quiz','date':'2026-10-23','start':'19:00' if earlier else '19:48','end':'19:05' if earlier else '19:53','resource_id':None,'conditional':False,'depends_on_task_ids':[],'reason':'前置检查点'})
    return c
check('unmet prerequisite needs condition',lambda:bad(conditional(False),'unmet prerequisite'))
check('conditional task can follow earlier quiz gate',lambda:eq(validate_candidate(conditional(),CONTEXT),[]))
check('future gate cannot unlock earlier task',lambda:bad(conditional(True,False),'missing earlier prerequisite gate'))
def protected_edit():
    ctx=copy.deepcopy(CONTEXT);ctx['protected_tasks']=[CANDIDATE['tasks'][0]]
    bad(changed_task(0,'end','19:24'),'protected task changed',ctx)
check('protected task cannot change',protected_edit)
def deadline():
    ctx=copy.deepcopy(CONTEXT);ctx['stage_goal']['deadline']='2026-10-22'
    bad(CANDIDATE,'after stage deadline',ctx)
check('stage deadline cannot be silently extended',deadline)
def protected_time():
    ctx=copy.deepcopy(CONTEXT);ctx['protected_tasks']=[CANDIDATE['tasks'][0]];ctx['availability']={}
    bad(CANDIDATE,'protected time conflict needs user resolution',ctx)
check('protected task outside new availability blocks publication',protected_time)
check('completion rate fixed denominator',lambda:eq(monthly_rate(10,8),80.0))
check('zero activity rate is not applicable',lambda:eq(monthly_rate(0,0),None))
check('first plan requires confirmation',lambda:eq(may_publish(True,True,False,True),'confirm'))
check('authorized within bounds can be automatic',lambda:eq(may_publish(True,False,False,True),'automatic'))
check('goal changes need confirmation',lambda:eq(may_publish(True,False,True,True),'confirm'))
check('invalid plans cannot publish',lambda:eq(may_publish(True,False,False,False),'reject'))
check('normal plan cost',lambda:eq(model_cost(6000,3000),Decimal('0.036')))
check('journal cost',lambda:eq(model_cost(2000,600),Decimal('0.0088')))
check('monthly report cost',lambda:eq(model_cost(5000,1500),Decimal('0.022')))
check('maximum call cost',lambda:eq(model_cost(12000,8000),Decimal('0.088')))
check('missing stage topic cannot pass',lambda:eq(stage_pass(['K09','K10'],{'K09':3},{'K09':'mastered','K10':'mastered'}),False))
check('full stage pass',lambda:eq(stage_pass(['K09','K10'],{'K09':3,'K10':3},{'K09':'mastered','K10':'mastered'}),True))

summary={'status':'passed' if all(r['status']=='passed' for r in results) else 'failed','scope':'SRS reference-rule examples only; no production backend, real model, performance or user test was executed.','passed':sum(r['status']=='passed' for r in results),'total':len(results),'checks':results}
(BASE/'validation/reference_rule_results.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps({k:v for k,v in summary.items() if k!='checks'},ensure_ascii=False))
for r in results:
    if r['status']=='failed':print(r)
if summary['status']!='passed':raise SystemExit(1)
