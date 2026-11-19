// Executes the actual embedded JavaScript with a small DOM fixture. This does
// not replace browser rendering, accessibility, or backend acceptance tests.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),html=fs.readFileSync(path.join(root,'ui/phase1.html'),'utf8');
const course=html.match(/<script id="course-data" type="application\/json">([\s\S]*?)<\/script>/)[1];
const script=[...html.matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/g)].at(-1)[1];
new vm.Script(script);
class Element {
 constructor(){this.innerHTML='';this.textContent='';this.value='';this.className='';}
 querySelectorAll(){return [];}
}
const elements=new Map();
function el(q){if(!elements.has(q))elements.set(q,new Element());return elements.get(q);}
el('#course-data').textContent=course;
const storage=new Map();let hash='';
const location={get hash(){return hash},set hash(v){hash='#'+v.replace(/^#/,'')}};
let answers=new Map();
class FormDataFixture {constructor(){}has(id){return answers.has(id)}get(id){return answers.get(id)}}
const context={document:{querySelector:el,querySelectorAll:()=>[]},location,localStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v)},structuredClone,FormData:FormDataFixture,console};
vm.createContext(context);vm.runInContext(script,context);
const checks=[];
function run(name,source){try{const value=vm.runInContext(source,context);assert.equal(value,true);checks.push({name,status:'passed'});}catch(e){checks.push({name,status:'failed',error:String(e)})}}
run('initial today page renders',"current==='today' && document.querySelector('#view').innerHTML.includes('今天要完成什么')");
run('all nine navigation pages render',"PAGES.every(([id])=>{navigate(id);return document.querySelector('#view').innerHTML.length>200})");
run('all knowledge points available',"TOPICS.length===24 && new Set(TOPICS.map(t=>t.id)).size===24");
run('topic detail includes curated video and file links',"navigate('path');selected='K10';detail();document.querySelector('#topic-detail').innerHTML.includes('lecture2.pdf')");
run('calendar day and month windows',"JSON.stringify(windows('2026-10-23','month'))===JSON.stringify(['2026-10-23','2026-11-22'])");
run('month end clamping matches reference',"windows('2027-01-31','month')[1]==='2027-02-27'");
run('date exception overrides weekly time',"slotsFor('2026-10-30').length===0");
run('default plan uses 48 minutes',"S.tasks.reduce((n,t)=>n+minutes(t.end)-minutes(t.start),0)===48");
run('rule draft uses allowed dates and fits capacity',"(()=>{const c=generateCandidate(TODAY,'week');return c.tasks.length>0&&c.tasks.every(t=>slotsFor(t.date).some(([a,b])=>a<=t.start&&t.end<=b))})()");
run('stale candidate cannot publish',"(()=>{candidate=generateCandidate(TODAY,'week');const before=S.version;S.profileVersion++;publishCandidate();return S.version===before})()");
vm.runInContext("quizSession={mode:'daily',ids:['K09','K10'],submitted:false,questions:BANK};showQuestions()",context);
const answerPairs=vm.runInContext('BANK.map(q=>[q.id,String(q.answer)])',context);answers=new Map(answerPairs);
el('#quiz-form').onsubmit({preventDefault(){},target:{}});
run('quiz grades and records same-day evidence',"quizSession.submitted===true && S.evidence.K10.length===1 && S.evidence.K10[0].correct===3");
run('one perfect day cannot light unproven node',"state('K10').s==='learning'");
run('same day repeated submission does not append evidence',"(()=>{const n=S.evidence.K10.length;document.querySelector('#quiz-form').onsubmit({preventDefault(){},target:{}});return S.evidence.K10.length===n})()");
const result={status:checks.every(c=>c.status==='passed')?'passed':'failed',scope:'JavaScript syntax and actual prototype script executed using a DOM fixture; this is not a browser rendering or production integration test.',total:checks.length,passed:checks.filter(c=>c.status==='passed').length,checks};
fs.writeFileSync(path.join(__dirname,'prototype_script_check.json'),JSON.stringify(result,null,2)+'\n');
console.log(JSON.stringify(result));
if(result.status!=='passed')process.exit(1);
