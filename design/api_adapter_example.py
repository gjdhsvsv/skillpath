"""Candidate-only API example. Default is dry-run; no database operations.

Example: python api_adapter_example.py context_example.json
Real call: set DEEPSEEK_API_KEY, then add --execute. No API call was made for
the submission. The production caller must enforce per-user consent, shared
daily quota, atomic budget reservation and idempotent publishing separately.
"""
import argparse,json,os,sys
from decimal import Decimal
from pathlib import Path
from urllib.request import Request,urlopen
from reference_rules import validate_candidate,model_cost

def main():
    p=argparse.ArgumentParser();p.add_argument('context');p.add_argument('--execute',action='store_true');args=p.parse_args()
    context=json.loads(Path(args.context).read_text(encoding='utf-8'))
    prompts=json.loads((Path(__file__).parent/'runtime_prompts.json').read_text(encoding='utf-8'))
    user=json.dumps(context,ensure_ascii=False,separators=(',',':'))
    system=prompts['runtime_scheduler']
    # Conservative UTF-8 byte bound plus framing reserve; reduce context rather
    # than silently clipping it. Deployment should use the provider tokenizer.
    token_bound=len((system+user).encode('utf-8'))+512
    if token_bound>12000:raise SystemExit('Context is too large; summarize or split before calling.')
    reserved=model_cost(12000,8000)
    payload={'model':'deepseek-flash','thinking':{'type':'disabled'},'messages':[{'role':'system','content':system},{'role':'user','content':user}],'response_format':{'type':'json_object'},'max_tokens':8000}
    if not args.execute:
        print(json.dumps({'mode':'dry-run','model':payload['model'],'input_upper_bound':token_bound,'output_cap':8000,'maximum_text_cost_rmb':str(reserved),'network_called':False},ensure_ascii=False));return
    key=os.environ.get('DEEPSEEK_API_KEY')
    if not key:raise SystemExit('DEEPSEEK_API_KEY is required for --execute.')
    if reserved>Decimal('0.10'):raise SystemExit('Budget refused.')
    req=Request('https://api.deepseek.com/chat/completions',data=json.dumps(payload).encode('utf-8'),headers={'Content-Type':'application/json','Authorization':'Bearer '+key},method='POST')
    with urlopen(req,timeout=30) as response:result=json.load(response)
    choice=result['choices'][0]
    if choice.get('finish_reason')=='length':raise SystemExit('Truncated output; never publish.')
    text=choice['message'].get('content')
    if not text:raise SystemExit('Empty output; use rule fallback.')
    candidate=json.loads(text)
    issues=validate_candidate(candidate,context)
    # This example emits a candidate only. Real publishing is a separate guarded
    # transaction that rechecks schema, context version, consent and ownership.
    print(json.dumps({'candidate':candidate,'validation_issues':issues,'publish_permitted_by_this_script':False,'usage':result.get('usage')},ensure_ascii=False,indent=2))

if __name__=='__main__':main()
