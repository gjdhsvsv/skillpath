"""Static package checks using Python's standard library only."""
from pathlib import Path
import json,re,hashlib,zipfile,struct
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
data=json.loads((ROOT/'validation/requirements_snapshot.json').read_text(encoding='utf-8'))
results=[]
def check(name,condition):
    results.append({'name':name,'status':'passed' if condition else 'failed'})
def words(t):return len(re.findall(r"\b[A-Za-z0-9]+(?:['’\-][A-Za-z0-9]+)*\b",t))
check('introduction 400 to 800 words',400<=words(data['introduction'])<=800)
check('24 functional requirements',len(data['functional'])==24)
check('11 use cases',len(data['use_cases'])==11)
check('at least five detailed specifications',len(data['detailed_ids'])>=5)
check('at least ten glossary terms',len(data['glossary'])>=10)
check('36 planned acceptance cases',len(data['acceptance'])==36)
for r in data['references']:check(r['id']+' annotation 30 to 60 words',30<=words(r['annotation'])<=60)
uc={x['id'] for x in data['use_cases']};ui={'UI'+str(i).zfill(2) for i in range(1,11)};at={x[0] for x in data['acceptance']}
for fr in data['functional']:
    check(fr[0]+' traceable to valid use case UI and test',set(fr[3].split())<=uc and set(fr[4].split())<=ui and set(fr[5].split())<=at)
topics=json.loads((ROOT/'design/curriculum.json').read_text(encoding='utf-8'));ids={t['id'] for t in topics}
check('24 unique knowledge points',len(ids)==len(topics)==24)
deps={t['id']:t['prerequisites'] for t in topics}
check('all prerequisite identifiers exist',all(set(p)<=ids for p in deps.values()))
def visit(node,path):
    if node in path:return False
    return all(visit(p,path|{node}) for p in deps[node])
check('prerequisites are acyclic',all(visit(k,set()) for k in ids))
resources=json.loads((ROOT/'design/resources.json').read_text(encoding='utf-8'))
check('resource catalogue has documentation video and PDF',{'documentation','video_course','pdf'}<=set(r['type'] for r in resources))
check('resource topics exist and links HTTPS',all(r['knowledge_id'] in ids and r['url'].startswith('https://') for r in resources))
tree=ET.parse(ROOT/'models/SkillPath_models.drawio')
diagrams=tree.findall('diagram');check('seven editable models',len(diagrams)==7)
covered=set()
for diagram in diagrams:
    cells=diagram.findall('.//mxCell');cell_ids={c.get('id') for c in cells}
    check(diagram.get('id')+' connected endpoints exist',all(c.get('source') in cell_ids and c.get('target') in cell_ids for c in cells if c.get('edge')=='1'))
    covered|={c.get('id') for c in cells if c.get('id') in uc}
check('use case diagrams cover all use cases',covered==uc)
assets=json.loads((ROOT/'models/model_manifest.json').read_text(encoding='utf-8'))+json.loads((ROOT/'ui/ui_manifest.json').read_text(encoding='utf-8'))
with zipfile.ZipFile(ROOT/'31小组_SkillPath_SRS.docx') as z:
    text=''.join(ET.fromstring(z.read('word/document.xml')).itertext())
    hashes={hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist() if n.startswith('word/media/')}
for asset in assets:
    base=ROOT/asset['folder']/asset['key'];png=base.with_suffix('.png').read_bytes()
    check(asset['key']+' PNG and SVG valid',png[:8]==b'\x89PNG\r\n\x1a\n' and ET.parse(base.with_suffix('.svg')).getroot().tag.endswith('svg'))
    check(asset['key']+' current image embedded in report',hashlib.sha256(png).hexdigest() in hashes)
check('report contains all requirement IDs',all(fr[0] in text for fr in data['functional']))
check('report contains all use case IDs',all(i in text for i in uc))
check('report contains all acceptance IDs',all(i in text for i in at))
html=(ROOT/'ui/phase1.html').read_text(encoding='utf-8')
check('interactive prototype contains 24 topics',all('"id": "'+i+'"' in html for i in ids))
check('interactive prototype has all major page functions',all('function '+name in html for name in ['renderToday','renderPath','renderCalendar','renderAvailability','renderJournal','renderQuiz','renderReplan','renderReport','renderOnboarding']))
check('prototype labels demonstration boundary','离线交互原型' in html and '本原型仅本地规则演示' in html)
check('no real API key embedded in prototype','sk-' not in html and 'Bearer ' not in html)
check('reference examples passed',json.loads((ROOT/'validation/reference_rule_results.json').read_text(encoding='utf-8'))['status']=='passed')
summary={'status':'passed' if all(r['status']=='passed' for r in results) else 'failed','passed':sum(r['status']=='passed' for r in results),'total':len(results),'introduction_words':words(data['introduction']),'annotation_words':{r['id']:words(r['annotation']) for r in data['references']},'scope':'Static files, cross references and example calculations, not completed system acceptance.','checks':results}
(ROOT/'validation/static_check_results.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps({k:v for k,v in summary.items() if k!='checks'},ensure_ascii=False))
for r in results:
    if r['status']!='passed':print(r)
if summary['status']!='passed':raise SystemExit(1)
