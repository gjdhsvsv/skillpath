from scene_base import *
from srs_data import TOPICS, DEMO_STATES, STATE_LABELS

GREEN='#16845B'; ORANGE='#BA5A16'; PURPLE='#7651C8'; GRAY='#8493A4'
STATE_COLORS={'mastered':GREEN,'weakened':ORANGE,'due':PURPLE,'learning':'#44709B','unassessed':GRAY}
scenes=[]

def usecases(key,title,items,ai_cases=(),clock_cases=()):
    s=Scene(key,title,1150,1000,'models')
    s.rect(240,40,650,875,stroke=INK,r=8);s.boundary=[240,40,650,875]
    s.text(565,59,'SkillPath 系统边界',30,center=True)
    s.actor('learner',48,380,'学习者')
    for i,(uid,label) in enumerate(items):
        y=125+i*123
        s.node(uid,350,y,420,78,uid+' '+label,'ellipse',size=25)
        s.edge('learner',uid,[(148,465),(190,465),(190,y+39),(350,y+39)],arrow=False)
    if ai_cases:
        s.node('api',930,450,180,100,'外部模型\nAPI',fill='#FFF4E5',size=26)
        for uid in ai_cases:
            x,y,w,h=s.nodes[uid];s.edge(uid,'api',[(x+w,y+h/2),(915,y+h/2),(915,500),(930,500)],arrow=False)
    if clock_cases:
        s.node('event',925,800,195,110,'系统时钟\n与业务事件',fill='#F0EAFB',size=25)
        for uid in clock_cases:
            x,y,w,h=s.nodes[uid];points=[(925,855),(850,855),(850,y+h/2),(770,y+h/2)]
            s.line(points,color=PURPLE,dash=True,arrow=False)
            s.edges.append({'a':'event','b':uid,'points':points,'label':'','arrow':False,'color':PURPLE,'dash':True})
    s.text(40,950,'紫色虚线表示时钟或事件触发；模型只返回候选，执行与发布由后端规则控制。' if clock_cases else '线表示参与关系。模型只返回候选内容；执行和发布由后端规则与授权控制。',23)
    scenes.append(s)
    return s

usecases('UC01_path_plan','目标 知识路径与计划用例',[
 ('UC01','注册登录与初始登记'),('UC02','管理目标与可用时间'),('UC03','浏览知识树与资源'),('UC04','生成并发布短期计划'),('UC05','执行今日学习任务')],('UC04',))
usecases('UC02_feedback_cycle','日志 测验 调整与报告用例',[
 ('UC06','记录并分析学习日志'),('UC07','每日 阶段与自由测验'),('UC08','掌握状态与复习依据'),('UC09','调整后续计划与版本'),('UC10','月度报告与下阶段建议'),('UC11','错题解释与问题反馈')],('UC06','UC09','UC10','UC11'),('UC08','UC09','UC10'))

def flow(key,title,lanes,rows,links,height=1320):
    s=Scene(key,title,1200,height,'models');s.lanes(lanes)
    for uid,lane,y,label,kind in rows:
        w,h=(235,100) if kind=='diamond' else (300,80)
        x=lane*400+(400-w)/2
        s.node(uid,x,y,w,h,label,shape=kind,fill='#FFF4E5' if uid.startswith('err') else PALE,size=24)
    for a,b,mode,label in links:
        ax,ay,aw,ah=s.nodes[a];bx,by,bw,bh=s.nodes[b]
        if mode=='down':pts=[(ax+aw/2,ay+ah),(bx+bw/2,by)]
        elif mode=='right':pts=[(ax+aw,ay+ah/2),(bx,by+bh/2)]
        elif mode=='left':pts=[(ax,ay+ah/2),(bx+bw,by+bh/2)]
        elif mode=='wrap':pts=[(ax+aw/2,ay+ah),(ax+aw/2,by-30),(bx+bw/2,by-30),(bx+bw/2,by)]
        elif mode=='around':pts=[(ax+aw,ay+ah/2),(1170,ay+ah/2),(1170,by+bh/2),(bx+bw,by+bh/2)]
        else:pts=[(ax+aw/2,ay+ah),(ax+aw/2,by+bh/2),(bx,by+bh/2)]
        lx=(pts[0][0]+pts[1][0])/2+8;ly=(pts[0][1]+pts[1][1])/2-28
        if len(label)>4:label=''
        s.edge(a,b,pts,label,(lx,ly) if label else None)
    scenes.append(s);return s

flow('BP01_initial_plan','初始登记与API排程流程',['学习者','后端与约束校验','模型API与候选'],[
 ('start',0,95,'注册并登录','ellipse'),('goals',0,230,'登记最终与阶段目标\n兴趣 可用时间和同意','rect'),
 ('context',1,230,'确定日 周 月窗口\n读取知识与资料版本','rect'),('model',2,390,'脱敏上下文输入\n生成排程JSON候选','rect'),
 ('valid',1,570,'候选满足约束','diamond'),('errfallback',2,580,'拒绝无效候选\n使用规则排程','rect'),
 ('preview',0,770,'查看日历与任务详情\n容量缺口和条件任务','rect'),('confirm',0,950,'确认首次发布','rect'),
 ('publish',1,950,'再次校验基版本\n事务发布计划V1','rect'),('end',1,1135,'今日页展示任务','ellipse')],
 [('start','goals','down',''),('goals','context','right',''),('context','model','wrap','同意且可调用'),('model','valid','wrap',''),
  ('valid','errfallback','right','否'),('valid','preview','wrap','是'),('errfallback','preview','wrap','重新校验'),
  ('preview','confirm','down',''),('confirm','publish','right',''),('publish','end','down','')],1240)

flow('BP02_daily_learning','学习 日志 测验与状态更新流程',['学习者','后端业务规则','题库与学习证据'],[
 ('start',0,95,'打开今日任务','ellipse'),('study',0,235,'按资源学习\n标记活动完成','rect'),('journal',1,235,'保存可选日志\n授权分析并确认困难','rect'),
 ('quiz',0,415,'完成每日混合测验\n当天点和到期旧点','rect'),('grade',1,415,'冻结答案与唯一评分\n每知识点3题','rect'),
 ('evidence',2,600,'同日保留最后批次\n最近3个日期聚合','rect'),('state',1,790,'更新分数与指示灯\n计算下一复习日期','rect'),
 ('event',1,970,'未完成 困难或变弱\n触发后续重排UC09','rect'),('result',0,970,'查看结果与理由\n学习完成不等于掌握','rect'),
 ('end',0,1140,'继续或结束学习','ellipse')],
 [('start','study','down',''),('study','journal','right','可跳过日志'),('journal','quiz','wrap',''),('quiz','grade','right',''),
  ('grade','evidence','wrap','事务成功'),('evidence','state','wrap',''),('state','event','down',''),('event','result','left',''),('result','end','down','')],1240)

flow('BP03_adaptive_replan','约束校验与自动调整边界流程',['学习者与事件','后端与计划版本','外部模型API'],[
 ('event',0,95,'未完成 成绩 困难\n或空闲变更事件','rect'),('freeze',1,95,'保护历史 进行中\n锁定任务与目标边界','rect'),
 ('candidate',2,280,'根据允许的输入\n生成未来调整候选','rect'),('valid',1,460,'约束与版本有效','diamond'),
 ('errinvalid',2,470,'过期候选拒绝\n规则降级或保留旧版','rect'),('scope',1,680,'已授权且边界内','diamond'),
 ('human',0,690,'查看差异与缺口\n确认或拒绝变更','rect'),('publish',1,900,'原子发布新版本\n记录原因和差异','rect'),
 ('view',0,1080,'查看调整通知\n可撤销未来可变项','rect'),('end',1,1260,'保留完整历史','ellipse')],
 [('event','freeze','right',''),('freeze','candidate','wrap',''),('candidate','valid','wrap',''),('valid','errinvalid','right','否'),
  ('valid','scope','down','是'),('scope','human','left','否'),('scope','publish','down','是 自动'),('human','publish','wrap','确认'),
  ('publish','view','wrap',''),('view','end','wrap','')],1380)

flow('BP04_monthly_report','月度事实报告与下阶段计划流程',['学习者与时钟','后端与统计','模型API'],[
 ('start',0,100,'查看当前月\n或月初00:05汇总','ellipse'),('metrics',1,280,'按自然月复算指标\n冻结承诺任务作分母','rect'),
 ('version',1,450,'当前月标截至时间\n历史封账与补记版本','rect'),('advice',2,450,'只读聚合统计与\n已同意的困难摘要','rect'),
 ('check',1,650,'核对数字与来源\n标明AI个性化建议','rect'),('view',0,850,'查看进展 复习与难点\n展开统计依据','rect'),
 ('next',0,1030,'确认下阶段目标\n和新的短期窗口','rect'),('plan',1,1030,'进入计划生成UC04\n不自动改当前目标','rect')],
 [('start','metrics','wrap',''),('metrics','version','down',''),('version','advice','right',''),('advice','check','wrap','失败保留事实'),
  ('check','view','wrap',''),('view','next','down',''),('next','plan','right','')],1200)

# Compact logical data model: annotations are not tables implemented already.
s=Scene('DM01_domain','领域数据与可追溯关系',1300,1270,'models')
s.text(650,25,'逻辑领域模型    字段和关系用于后续设计',28,center=True)
entities=[
 ('user',50,120,'User 用户\n时区 同意 自动调整偏好'),('goal',485,120,'Goal 目标\n最终目标 阶段范围 期限'),('avail',920,120,'Availability 可用时间\n重复规则 日期例外 版本'),
 ('know',50,380,'Knowledge 知识点\n分组 前置ID与说明'),('resource',485,380,'Resource 资源\n知识点ID 预审URL 版本'),('plan',920,380,'PlanVersion 计划版本\n目标 资料基版本 状态'),
 ('quiz',50,670,'QuizSnapshot 测验快照\n模式 冻结题目答案 结果'),('evidence',485,670,'DailyEvidence 每日证据\n日期 最后批次 分数 状态'),('task',920,670,'PlanTask 任务\n时间 知识点 门禁 状态'),
 ('journal',50,980,'Journal 日志\n自报时长 授权 困难确认'),('event',485,980,'ChangeEvent 调整事件\n来源 差异 原因 幂等键'),('report',920,980,'MonthlyReport 月报\n月份 指标快照 版本')]
for key,x,y,label in entities:s.node(key,x,y,325,130,label,size=23)
relations=[('user','goal','1 对 多'),('user','avail','1 对 多'),('know','resource','1 对 多'),('goal','plan','1 对 多'),('avail','plan','约束版本'),('plan','task','1 对 多'),('quiz','evidence','选入证据'),('evidence','task','决定复习'),('journal','event','确认困难'),('event','plan','产生新版'),('evidence','report','统计来源'),('task','report','承诺与完成')]
routes={
 ('user','avail'):([(212,120),(212,88),(1082,88),(1082,120)],(610,60)),
 ('goal','plan'):([(810,185),(865,185),(865,320),(1082,320),(1082,380)],(875,285)),
 ('event','plan'):([(647,1110),(647,1140),(1270,1140),(1270,320),(1082,320),(1082,380)],(1170,600)),
 ('evidence','report'):([(647,800),(647,875),(1082,875),(1082,980)],(760,841)),
}
for a,b,label in relations:
 ax,ay,aw,ah=s.nodes[a];bx,by,bw,bh=s.nodes[b]
 if (a,b) in routes:pts,xy=routes[(a,b)]
 elif ay==by:
  pts=[(ax+aw,ay+ah/2),(bx,by+bh/2)];xy=(ax+aw+6,ay+ah/2-30)
 else:
  pts=[(ax+aw/2,ay+ah),(bx+bw/2,by)];xy=(ax+aw/2+16,(ay+ah+by)/2-18)
 s.edge(a,b,pts,label,xy)
s.text(50,1175,'所有学习记录均关联本人账户。日志和证据不可被撤销计划覆盖；模型没有写库关系。',23,width=1190)
scenes.append(s)

def drawio(scenes):
 root=ET.Element('mxfile',host='app.diagrams.net',version='24.7.17')
 for s in scenes:
  d=ET.SubElement(root,'diagram',id=s.key,name=s.title);m=ET.SubElement(d,'mxGraphModel',page='1',pageWidth=str(s.w),pageHeight=str(s.h))
  r=ET.SubElement(m,'root');ET.SubElement(r,'mxCell',id='0');ET.SubElement(r,'mxCell',id='1',parent='0')
  if hasattr(s,'lane_labels'):
   for i,label in enumerate(s.lane_labels):
    c=ET.SubElement(r,'mxCell',id='lane'+str(i),value=label,style='swimlane;horizontal=1;startSize=60;fillColor=#EAF0F7;strokeColor=#D8E1EC;fontSize=25;',vertex='1',parent='1')
    ET.SubElement(c,'mxGeometry',x=str(i*400),y='0',width='400',height=str(s.h),**{'as':'geometry'})
  if hasattr(s,'boundary'):
   x,y,w,h=s.boundary;c=ET.SubElement(r,'mxCell',id='boundary',value='SkillPath 系统边界',style='verticalAlign=top;spacingTop=15;fillColor=#FFFFFF;strokeColor=#172A3D;fontSize=26;',vertex='1',parent='1')
   ET.SubElement(c,'mxGeometry',x=str(x),y=str(y),width=str(w),height=str(h),**{'as':'geometry'})
  for n in s.cells:
   shape={'diamond':'rhombus','ellipse':'ellipse','actor':'umlActor','rect':'rectangle'}[n['shape']]
   c=ET.SubElement(r,'mxCell',id=n['id'],value=n['label'],style=f'shape={shape};whiteSpace=wrap;html=0;rounded=1;fillColor={n["fill"]};strokeColor=#2563EB;fontSize=23;fontFamily=Microsoft YaHei;',vertex='1',parent='1')
   ET.SubElement(c,'mxGeometry',x=str(n['x']),y=str(n['y']),width=str(n['w']),height=str(n['h']),**{'as':'geometry'})
  for i,e in enumerate(s.edges):
   c=ET.SubElement(r,'mxCell',id='edge'+str(i),value=e['label'],style='edgeStyle=orthogonalEdgeStyle;html=0;fontSize=20;strokeColor='+e.get('color','#63758A')+';'+('dashed=1;' if e.get('dash') else '')+('endArrow=block;' if e['arrow'] else 'endArrow=none;'),edge='1',parent='1',source=e['a'],target=e['b'])
   g=ET.SubElement(c,'mxGeometry',relative='1',**{'as':'geometry'});ar=ET.SubElement(g,'Array',**{'as':'points'})
   for x,y in e['points'][1:-1]:ET.SubElement(ar,'mxPoint',x=str(x),y=str(y))
 ET.indent(root);(PKG/'models/SkillPath_models.drawio').write_text(ET.tostring(root,encoding='unicode'))

def shell(key,title,active):
 s=Scene(key,title,1320,760,'ui');s.rect(0,0,1320,760,fill='#F5F7FB',stroke='none');s.rect(0,0,195,760,fill=NAVY,stroke='none')
 s.text(23,28,'SkillPath',32,color='#FFFFFF');s.text(23,75,'知识树与学习计划',18,color='#D3E0EE')
 nav=['今日学习','学习路径','学习日历','空闲时间','学习日志','知识测验','计划调整','月度报告']
 for i,label in enumerate(nav):
  y=139+i*61
  if i==active:s.rect(12,y-9,171,46,fill='#315A83',stroke='none',r=7)
  s.text(28,y,label,24,color='#FFFFFF')
 s.text(24,697,'演示用户  退出',19,color='#D3E0EE');s.rect(195,0,1125,74,fill='#FFFFFF')
 s.text(230,20,title,29);s.text(1110,27,'2026/10/23',21,color=MUTED)
 return s
def btn(s,x,y,w,label,primary=True):
 s.rect(x,y,w,45,fill=BLUE if primary else '#FFFFFF',stroke=BLUE,r=7);s.text(x+w/2,y+10,label,22,color='#FFFFFF' if primary else BLUE,center=True)
def field(s,x,y,w,label,value):
 s.text(x,y,label,21,color=MUTED);s.rect(x,y+31,w,47,r=6);s.text(x+14,y+42,value,23)
def note(s,text):s.text(230,718,text,19,color=MUTED,width=1050)
uis=[]

s=shell('UI01_onboarding','首次使用  目标与偏好',-1)
s.rect(230,110,1050,565,r=12)
s.text(256,130,'1 目标登记     2 可用时间     3 计划预览',24,color=BLUE)
field(s,256,194,995,'最终目标','能够独立完成 Python 数据处理小项目')
field(s,256,306,630,'当前阶段目标','掌握条件分支与循环，并完成阶段验收')
field(s,918,306,333,'目标日期','2026-11-15')
field(s,256,418,995,'希望优先学习的兴趣知识点','K09 for循环、K10 range边界')
s.text(256,526,'AI可分析脱敏摘要；日志原文另行授权。初始自评不直接点亮节点。',21,width=980)
btn(s,256,592,260,'保存并设置空闲时间');note(s,'最终目标指引方向，阶段目标决定接下来日 周 月计划。');uis.append(s)

s=shell('UI02_today','今日学习',0)
for x,value,label in [(230,'48 分钟','今日计划用时'),(590,'4 项','含学习 复习 测验 日志'),(950,'V3','当前计划版本')]:
 s.rect(x,110,330,114,r=10);s.text(x+22,125,label,21,color=MUTED);s.text(x+22,164,value,34,color=BLUE)
s.rect(230,253,1050,369,r=10);s.text(255,274,'今天要完成什么',26)
tasks=[('19:00–19:25','补学 K09 for循环','先修复变弱前置 66.7','待开始'),('19:25–19:35','巩固 K10 range边界','已学内容针对性复习','待开始'),('19:35–19:45','每日混合测验 6题','当天点+旧点 各3题','待开始'),('19:45–19:48','记录学习日志','描述难点 允许跳过','可选')]
for i,(time,title,sub,status) in enumerate(tasks):
 y=327+i*65;s.text(255,y,time,21);s.text(465,y,title,23);s.text(465,y+29,sub,18,color=MUTED);s.text(1150,y,status,21,color=BLUE)
btn(s,230,650,220,'开始今日学习');btn(s,470,650,220,'打开资源链接',False);note(s,'可用区间19:00–20:00，分配48分钟，保留12分钟弹性。活动完成不等于掌握。');uis.append(s)

s=shell('UI03_path','学习路径  Python基础全部知识点',1)
for i,(key,label) in enumerate([('mastered','已掌握'),('weakened','复测变弱'),('due','到期复习'),('learning','学习中'),('unassessed','未评估')]):
 x=230+i*210;s.ellipse(x,111,18,18,fill=STATE_COLORS[key],stroke=STATE_COLORS[key]);s.text(x+26,106,label,20,color=MUTED)
groups=list(dict.fromkeys(t['group'] for t in TOPICS))
s.rect(230,152,1050,342,r=10)
s.rect(645,164,220,33,fill=PALE,stroke=BLUE,r=6);s.text(755,169,'Python基础',21,color=BLUE,center=True)
s.line([(755,197),(755,207)],BORDER,2);s.line([(338,207),(1166,207)],BORDER,2)
for j,g in enumerate(groups):
 x=246+j*207;s.line([(x+91,207),(x+91,215)],BORDER,2);s.text(x+91,218,g,21,center=True);s.line([(x+91,248),(x+91,479)],BORDER,2)
 for k,t in enumerate([t for t in TOPICS if t['group']==g]):
  y=253+k*38;state,score=DEMO_STATES.get(t['id'],('unassessed',None));color=STATE_COLORS[state]
  fill={'mastered':'#E7F5ED','due':'#F0EAFB','weakened':'#FFF0E1','learning':'#ECF2F8','unassessed':'#F2F3F5'}[state]
  s.rect(x,y,185,32,fill=fill,stroke=color,r=6);s.text(x+92.5,y+6,t['name'],20,color=color,center=True)
s.rect(230,517,1050,174,r=10);s.text(252,536,'已选择  K10 range边界   66.7  学习中',25,color=BLUE)
s.text(252,581,'理解range的左闭右开。前置：K09 for循环、K03 数值运算。',22)
s.text(252,618,'建议先修复循环边界，再复测。资源：官方教程、CS50网课与PDF讲义。',22)
btn(s,1050,630,207,'打开学习资源');note(s,'点击任一节点查看详情；绿色表示证据达标，紫色表示到期而非已证实遗忘。');uis.append(s)

s=shell('UI04_calendar','学习日历  日 周 月计划',2)
s.text(230,103,'2026年10月',28);btn(s,480,94,150,'一天',False);btn(s,645,94,150,'一周',False);btn(s,810,94,150,'一个月');btn(s,1040,94,240,'生成或更新计划')
s.rect(230,165,690,470,r=10)
for j,w in enumerate(['一','二','三','四','五','六','日']):s.text(279+j*95,181,w,21,center=True)
for day in range(1,32):
 pos=day+2;row,col=divmod(pos,7);x=248+col*95;y=224+row*70
 if day==23:s.rect(x,y-7,72,60,fill=BLUE,stroke=BLUE,r=8)
 s.text(x+36,y,str(day),22,color='#FFFFFF' if day==23 else INK,center=True)
 if day in [23,26,28,31]:s.text(x+36,y+29,'48分',16,color='#FFFFFF' if day==23 else BLUE,center=True)
s.rect(950,165,330,470,r=10);s.text(972,186,'10月23日 星期五',25)
for i,line in enumerate(['19:00 补学for循环','19:25 巩固range','19:35 混合测验','19:45 可选学习日志']):s.text(972,250+i*64,line,22)
s.text(972,529,'点击其他日期查看详情',20,color=MUTED,width=280)
s.text(230,662,'滚动月窗口：10/23–11/22。灰色条件任务需通过前置测验后解锁。',22)
note(s,'资源和任务详情随选定日期展开；没有可用时间的日期保持空白。');uis.append(s)

s=shell('UI05_availability','可用时间与自动调整偏好',3)
s.rect(230,110,1050,320,r=10)
s.text(254,130,'每周重复空闲时间',26);field(s,255,190,290,'星期','周一、周三、周五');field(s,580,190,290,'开始时间','19:00');field(s,905,190,345,'结束时间','20:00')
s.text(254,308,'日期例外：10/30 不可用；10/31 14:00–16:00。例外优先。',23,width=980)
btn(s,255,367,220,'新增日期例外',False)
s.rect(230,455,1050,227,r=10);s.text(255,477,'计划控制',26)
s.text(255,531,'已开启  在原目标与空闲时间内自动调整未来未开始任务',23)
s.text(255,577,'目标、期限、超出空闲或锁定任务的变化需要再次确认。',22,color=MUTED)
btn(s,1030,610,220,'保存时间与偏好');note(s,'不安排冲突任务，每个空闲区间预留20%弹性。空白例外代表当天不排任务。');uis.append(s)

s=shell('UI06_journal','学习日志与困难理解',4)
s.rect(230,110,1050,348,r=10)
field(s,254,132,345,'学习日期','2026-10-23');field(s,630,132,290,'自报学习分钟','35');field(s,950,132,300,'相关知识点','K09、K10')
s.text(254,248,'今天学了什么 遇到了什么困难',22,color=MUTED)
s.rect(254,283,994,100,r=6);s.text(271,302,'理解了基本for循环，但range结束位置仍会写错；希望明天先做边界练习。',23,width=950)
s.text(254,413,'允许分析本条脱敏片段  已勾选；可撤回。',21,color=MUTED)
s.rect(230,480,1050,177,r=10);s.text(254,500,'AI候选困难  待你确认',25,color=BLUE)
s.text(254,547,'K10 range边界：结束位置判断不稳定；建议先复习10分钟再测验。',23,width=980)
btn(s,254,598,200,'确认困难并调整');btn(s,475,598,180,'修改识别结果',False);note(s,'可跳过日志继续测验。困难摘要影响计划优先级，不直接改变掌握度。');uis.append(s)

s=shell('UI07_quiz','知识测验  每日 阶段 自由自测',5)
btn(s,230,100,210,'每日混合测验');btn(s,460,100,210,'阶段验收',False);btn(s,690,100,210,'自由选择自测',False)
s.text(230,170,'今日：K10 range边界 3题 + 旧点K09 for循环 3题，共6题。',23)
s.rect(230,221,1050,335,r=10);s.text(255,243,'第2题  K10 range边界',23,color=MUTED)
s.text(255,289,'下面程序的输出是什么',27)
s.rect(255,340,995,111,fill='#F2F4F9',stroke='none',r=6)
s.text(281,358,'s = sum(range(1, 4))\nprint(s)',27)
for i,label in enumerate(['A  3','B  4','C  6','D  10']):
 x=255+i*254;s.rect(x,483,235,49,fill='#EEF4FF' if i==0 else '#FFFFFF',stroke=BLUE if i==0 else BORDER,r=6);s.text(x+22,495,label,24)
btn(s,230,599,180,'上一题',False);btn(s,432,599,180,'下一题');s.text(650,610,'完整作答后确认提交，作答期间不显示答案。',21,color=MUTED)
note(s,'阶段模式覆盖全部目标点，可拆节；自由自测可选1至5点，同日证据不重复累加。');uis.append(s)

s=shell('UI08_results','测验结果与知识点变化',5)
s.rect(230,110,1050,118,r=10);s.text(255,134,'每日混合测验  共6题   答对3题',28);s.text(255,180,'本次表现用于知识点证据；下表区分本次成绩与近期估计。',21,color=MUTED)
for i,(name,score,state,detail) in enumerate([('K09 for循环','66.7','复测变弱','最近三日 3/3、2/3、1/3 = 6/9'),('K10 range边界','66.7','学习中','当前仅1个证据日期，尚不能点亮')]):
 y=259+i*111;s.rect(230,y,1050,92,r=9);s.text(255,y+15,name,25);s.text(535,y+15,score,27,color=ORANGE if i==0 else BLUE);s.text(680,y+15,state,24,color=ORANGE if i==0 else BLUE);s.text(255,y+55,detail,21,color=MUTED)
s.rect(230,504,1050,129,r=10);s.text(255,520,'错题解释  range(1,4) 生成1、2、3，总和为6。',24,color=BLUE)
s.text(255,567,'依据预审答案C。AI只解释，不评分；疑问可提交反馈。',22,color=MUTED)
btn(s,230,657,245,'查看后续计划调整');btn(s,498,657,180,'反馈解释问题',False);note(s,'新的不合格证据使节点转橙；仅超过复习日期不会扣减历史分数。');uis.append(s)

s=shell('UI09_replan','后续计划调整与版本',6)
s.rect(230,110,1050,93,r=10);s.text(255,131,'触发：K09复测变弱，日志确认K10边界困难。',25)
s.text(255,168,'V3 → V4候选；今天已执行任务保持原样。',21,color=MUTED)
for x,title,lines in [(230,'原计划 10/26',['19:00 定义函数 25分','19:25 新知识测验 10分']), (770,'候选计划 10/26',['19:00 for/range补学 25分','19:25 旧点复测 10分'])]:
 s.rect(x,230,510,239,r=10);s.text(x+25,250,title,26)
 for i,line in enumerate(lines):s.text(x+25,314+i*55,line,23)
s.rect(230,498,1050,132,r=10);s.text(255,517,'调整理由与取舍',25)
s.text(255,561,'先修复薄弱点；函数任务放回待排队列，不把欠账全部推到次日。',23,width=990)
s.text(255,596,'已授权且边界内可自动发布；需要改期限时仅显示建议，等待确认。',21,color=MUTED)
btn(s,230,656,220,'确认候选调整');btn(s,471,656,220,'保留原计划',False);btn(s,713,656,220,'查看与撤销版本',False)
note(s,'该示例为关闭自动调整后的预览；开启自动调整时显示已发布版本与撤销入口。');uis.append(s)

s=shell('UI10_monthly','月度学习报告',7)
s.text(230,103,'2026年10月  截至10/23  未封账',27,color=BLUE)
for x,value,label in [(230,'80.0%','按时完成 8 / 日初承诺10'),(590,'10 / 24','有测验证据的知识点'),(950,'6 绿 1 紫 1 橙','另2点学习中 14点未评估')]:
 s.rect(x,157,330,116,r=10);s.text(x+20,176,label,19,color=MUTED,width=295);s.text(x+20,218,value,28,color=BLUE)
s.rect(230,301,1050,165,r=10);s.text(255,320,'本月学习事实',26)
s.text(255,367,'按时完成8项，迟完成1项，取消1项；取消任务仍保留在承诺分母。',22,width=990)
s.text(255,411,'日志与自报时长单独展示，不把打开资源时长当作实际学习。',22,color=MUTED)
s.rect(230,492,1050,163,r=10);s.text(255,511,'AI个性化建议  可展开指标依据',25,color=BLUE)
s.text(255,557,'循环复测变弱且日志反映边界困难，下一阶段先补学并复测，再推进函数。',23,width=980)
s.text(255,602,'依据：K09近期6/9、K10困难确认事件；不预言未来成绩。',21,color=MUTED)
btn(s,230,673,260,'确认下阶段目标');note(s,'空月份显示暂无数据；历史封账报告与补记版本均可追溯。');uis.append(s)

manifest=[]
for s in scenes+uis:manifest.append(s.save())
drawio(scenes)
(PKG/'models/model_manifest.json').write_text(json.dumps(manifest[:len(scenes)],ensure_ascii=False,indent=2))
(PKG/'ui/ui_manifest.json').write_text(json.dumps(manifest[len(scenes):],ensure_ascii=False,indent=2))
(ROOT/'asset_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
print(json.dumps({'models':len(scenes),'ui':len(uis),'pngs':len(manifest)},ensure_ascii=False))
