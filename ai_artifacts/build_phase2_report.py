"""Build the editable Assignment 2 report from its text, diagrams and UI captures."""

import argparse
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.shared import Inches, Pt, RGBColor
from PIL import Image

from phase2_text import REFERENCES, SUMMARY


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / '31小组_SkillPath_Assignment2_设计报告.docx'
TOTAL_WIDTH = 7.04
FIGURES = ROOT / 'models' / 'phase2'
CAPTURES = ROOT / 'ui' / 'phase2'


def element(name, **attrs):
    node = OxmlElement(f'w:{name}')
    for key, value in attrs.items():
        node.set(qn(f'w:{key}'), str(value))
    return node


class Report:
    def __init__(self, draft=False):
        self.doc = Document()
        self.draft = draft
        section = self.doc.sections[0]
        section.page_width, section.page_height = Inches(8.27), Inches(11.69)
        section.left_margin = section.right_margin = Inches(.615)
        section.top_margin = section.bottom_margin = Inches(.69)
        section.header_distance = section.footer_distance = Inches(.32)
        for style in self.doc.styles:
            if style.type == 1:
                style.font.name = 'Calibri'
                style.font.color.rgb = RGBColor.from_string('000000')
                style.element.get_or_add_rPr().get_or_add_rFonts().set(qn('w:eastAsia'), 'Microsoft YaHei')
                for border in list(style.element.xpath('.//w:pBdr')):
                    border.getparent().remove(border)
        normal = self.doc.styles['Normal']
        normal.font.size = Pt(11)
        normal.paragraph_format.line_spacing = 1.16
        normal.paragraph_format.space_after = Pt(7)
        for name, size, before, after in [('Title', 30, 0, 8), ('Subtitle', 13, 0, 15),
                                           ('Heading 1', 22, 0, 10), ('Heading 2', 13, 10, 5)]:
            style = self.doc.styles[name]
            style.font.size = Pt(size)
            style.font.bold = name != 'Subtitle'
            style.font.italic = False
            style.paragraph_format.space_before = Pt(before)
            style.paragraph_format.space_after = Pt(after)
            style.paragraph_format.keep_with_next = True
            style.paragraph_format.line_spacing = 1.08
        header = section.header.paragraphs[0]
        header.add_run('系统分析与设计     第31组     Assignment 2').font.size = Pt(8.5)
        footer = section.footer.paragraphs[0]
        footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        footer.add_run('SkillPath     ').font.size = Pt(8.5)
        footer._p.append(element('fldSimple', instr='PAGE'))
        props = self.doc.core_properties
        props.title = 'SkillPath 第二阶段系统设计'
        props.subject = 'System Analysis and Design Assignment 2'
        props.author = '第31组 梁瀚文 李佳雨'

    def p(self, text, size=None):
        paragraph = self.doc.add_paragraph()
        run = paragraph.add_run(text)
        if size:
            run.font.size = Pt(size)
        return paragraph

    def h(self, text):
        return self.doc.add_heading(text, 2)

    def page(self, title):
        heading = self.doc.add_heading(title, 1)
        heading.paragraph_format.page_break_before = True

    def link(self, label, url):
        paragraph = self.doc.add_paragraph()
        hyperlink = element('hyperlink')
        hyperlink.set(qn('r:id'), paragraph.part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True))
        run = element('r')
        props = element('rPr')
        props.append(element('color', val='164C66'))
        props.append(element('u', val='single'))
        run.append(props)
        target = element('t')
        target.text = label
        run.append(target)
        hyperlink.append(run)
        paragraph._p.append(hyperlink)

    def table(self, headers, rows, widths, font=10):
        table = self.doc.add_table(rows=0, cols=len(headers))
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = False
        for column, width in zip(table.columns, widths):
            column.width = Inches(width)
        borders = element('tblBorders')
        for side in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
            borders.append(element(side, val='single', sz=5, color='D9D9D9'))
        table._tbl.tblPr.append(borders)
        for index, values in enumerate([headers, *rows]):
            row = table.add_row()
            row._tr.get_or_add_trPr().append(element('cantSplit'))
            if index == 0:
                row._tr.get_or_add_trPr().append(element('tblHeader'))
            for cell, width, value in zip(row.cells, widths, values):
                cell.width = Inches(width)
                cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                cell_props = cell._tc.get_or_add_tcPr()
                margins = element('tcMar')
                for side in ('top', 'bottom', 'left', 'right'):
                    margins.append(element(side, w=78 if side in ('top', 'bottom') else 106, type='dxa'))
                cell_props.append(margins)
                if index == 0:
                    cell_props.append(element('shd', fill='E8EEF1'))
                paragraph = cell.paragraphs[0]
                paragraph.paragraph_format.space_after = Pt(0)
                paragraph.paragraph_format.line_spacing = 1.07
                run = paragraph.add_run(value)
                run.font.size = Pt(font)
                run.bold = index == 0
        space = self.p('', 3)
        space.paragraph_format.space_after = Pt(4)

    def figure(self, name, caption, max_height, folder=FIGURES, width=TOTAL_WIDTH):
        path = folder / f'{name}.png'
        paragraph = self.doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.space_after = Pt(3)
        paragraph.paragraph_format.line_spacing = 1.0
        paragraph.paragraph_format.keep_with_next = True
        if path.exists():
            with Image.open(path) as bitmap:
                width = min(width, max_height * bitmap.width / bitmap.height)
            picture = paragraph.add_run().add_picture(str(path), width=Inches(width))
            picture._inline.docPr.set('descr', caption)
        elif self.draft:
            paragraph.add_run(f'[{name}]')
        else:
            raise FileNotFoundError(path)
        note = self.p(caption, 9.5)
        note.alignment = WD_ALIGN_PARAGRAPH.CENTER


def build(draft=False):
    r = Report(draft)
    r.doc.add_paragraph('SkillPath 第二阶段系统设计', 'Title')
    r.doc.add_paragraph('第31组   梁瀚文   李佳雨     2026年11月20日', 'Subtitle')
    r.h('1  Design Summary')
    for block in SUMMARY:
        r.p(block)

    r.page('2  架构与关键决策')
    r.h('2.1  应用模式与试点边界')
    r.p('SkillPath 的目标应用是课程内邀测 Web 服务。学习者用浏览器和独立账号学习 Python 基础课程的24个知识点，按自己的目标和空闲时间安排练习、提交测验、查看复习依据与月报。项目组负责组织邀测及收集使用反馈。')
    r.table(['场景', '范围与作用'], [
        ('本机原型', '开发机通过 localhost 提供单个样例档案。用于课堂演示及验证功能流程。'),
        ('课程邀测', '首批招募5名学员做可用性评估，验证后最多开放20个学员账号。通过同源 HTTPS 访问一台主机，服务器按账号校验访问和记录归属。'),
        ('负载验证', '先模拟5人同时完成典型操作。Part I 的20并发指标用于额外压力测试，试点人数以获得访问资格的学员总数统计。'),
        ('入组条件', '邀测前验证跨账号读写、导出隔离及备份恢复。首批至少4人在10分钟内设置目标和空闲并找到今日任务，再结合负载验收决定是否扩至20名。'),
    ], [1.36, 5.68])
    r.p('试点核心流程使用确定性评分和规则排程。学员同意且预算充足时，服务端可为计划或建议调用模型。试点主要检验个人学习闭环和数据归属。', 10.5)

    r.h('试点成本口径')
    r.p('基础成本按所选主机、持久盘、备份和域名条件核算。模型成本按每日活跃人数 × 人均计费调用数 × 单次估算额计算。下表沿用 Part I 2026年10月23日的费率示例，计费重试也计入。', 10.5)
    r.table(['当日活跃人数', '每人计费调用', '0.036 元/次', '0.088 元/次'], [
        ('5 人', '1 次', '0.18 元/日', '0.44 元/日'),
        ('20 人', '1 次', '0.72 元/日', '1.76 元/日'),
        ('20 人', '3 次', '2.16 元/日', '5.28 元/日'),
    ], [1.90, 1.68, 1.73, 1.73])
    r.p('全组每日预算为5元。按单次0.10元上限测算，预算对应50次。运行时按累计实耗与未结算预留放行，预算不足时使用规则排程。按0.088元/次计算，60次预计超出预算。人数、频次和费率是测算输入，接入前复核费率，试点期间记录实耗。', 10.5)

    r.page('系统边界与逻辑架构')
    r.p('学习者使用 SkillPath 安排 Python 学习、查看测验证据并管理自己的记录。预审资源由应用按 ID 解析。模型 API 接收按次组装的最小上下文，返回候选或建议。')
    r.figure('G01_context', 'G01  系统上下文', 2.55)
    r.figure('G02_logical', 'G02  逻辑架构与职责边界', 4.55)
    r.p('计划生成组件负责提出方案，计划校验组件负责判定可行性，发布服务拥有写权限。测验、日志和报告各自维护本域记录。账户与数据组件协调跨域级联，冻结用户可下载的数据快照。', 10)

    r.page('部署与技术架构')
    r.figure('G03_deployment', 'G03  本机原型与邀测试点部署', 4.6)
    r.p('试点将同源静态界面、Python API 与同实例的后台调度部署在一台主机。API 检查会话及记录归属。后台调度处理月报封账、导出、复习到期检查及到期注销。')
    r.table(['边界', '试点设计', '选择依据'], [
        ('浏览器', '同源 HTTPS 和静态资源', '学员通过浏览器访问同一入口，沿用现有核心交互。'),
        ('应用', 'Python 单体 API', 'FastAPI 和 Pydantic 是目标 API 选型。会话、领域规则和预算检查由同一应用处理。'),
        ('领域数据', 'SQLite 持久盘与备份', '单节点共享事务。若调优后写锁仍影响交卷或写入目标，再评估 PostgreSQL。'),
        ('后台任务', '同实例调度与数据库任务记录', '月初00:05封账。任务按标识重试，重启后可恢复，试点维护集中在同一主机。'),
        ('模型与规则', '服务端模型适配器和 Python 规则', '学员授权且预算充足时才出站调用。其余场景可使用规则候选。'),
    ], [1.15, 2.16, 3.73])

    r.page('关键决策记录')
    r.table(['编号与选择', '考虑过的方案', '依据与代价'], [
        ('ADR-01 候选与发布分离', '模型直接写计划，或只用规则', '模型可表达软偏好，确定性校验保证可行。需要同时维护 Schema 与业务约束。'),
        ('ADR-02 由证据派生知识点状态', '另存节点分数和掌握标志', '节点详情与月报按时间重算，可回溯到批次。聚合开销随作答量增长。'),
        ('ADR-03 分开显示掌握与复习', '将到期列为掌握度的一种状态', '测验更新掌握度，时间更新复习提示。用两个标签解释同一节点。'),
        ('ADR-04 计划版本追加', '直接覆盖计划和任务', '来源、差异和保护任务可追溯。需监控存储，裁剪策略待验证。'),
        ('ADR-05 常驻规则排程', '只在异常分支临时运行', '可独立处理无授权与服务故障。两种候选共用不变式测试。'),
        ('ADR-06 单实例模块化单体', '本机单档案或多服务部署', '5至20人的课程邀测需要独立账号。单主机减少部署协调，并通过备份验证单节点恢复。'),
        ('ADR-07 按数据类型处理删除', '允许逐条改删成绩，或只支持整账户清除', '日志与其标签可单独清除，成绩保留至注销。封账月报保存汇总值及独立的删除影响提示。'),
    ], [1.85, 2.03, 3.16], 10.1)
    r.h('优先质量属性')
    r.table(['属性', '设计机制与可检查结果'], [
        ('隐私与安全', '会话与记录归属检查、同意前置、密钥仅服务端。AT37 至 AT42 覆盖数据权利。'),
        ('可靠性与追溯', '事务提交、发布版本比较及幂等键。提交重试应回原结果，冲突保留当前有效计划。'),
        ('性能', '首批模拟5人同时交卷、查报告与改计划，记录 P95、锁等待及冲突。另按 NFR-P1/P2 使用20并发及 P95 ≤2秒的原压力测试目标。'),
        ('可维护性', '集中维护规则阈值、Schema 与任务原因码。模型和规则方案执行相同校验，分别记录违反项。'),
    ], [1.65, 5.39])

    r.page('模型角色与执行护栏')
    r.table(['角色', '按次上下文', '输出与批准'], [
        ('Planner', '阶段目标、证据摘要、时段与资源 ID', '计划候选 JSON。校验后由发布服务依授权处理。'),
        ('Diagnostician', '单独同意后的脱敏日志片段、课程节点', '候选困难标签。用户逐项确认后才进入排程。'),
        ('Narrator', '可复算月度指标与已确认困难摘要', '带事实依据的建议。学习者确认后才能形成新目标。'),
    ], [1.35, 2.54, 3.15])
    r.p('编排服务先核对同意、版本、额度与预算。BR22 的每账号每日20次、间隔至少10秒和单次0.10元是防护上限。全组每天最多5元，按累计成本与未结算预留放行。候选调用上限20秒，业务修复最多两次，仍不可用时走规则排程。')
    r.figure('G13_validation', 'G13  计划候选的确定性校验', 4.55)
    r.p('上下文由服务端读接口按需组装。目标设计的工具等价接口是课程目录、证据摘要、可用时间和资源查询。模型写工具数为零。单次上下文不形成模型长期记忆，缓存按账户与资料版本隔离。日志、资源与模型输出都作为数据解析。')

    r.page('3  设计模型')
    r.h('3.1  领域结构与责任归属')
    r.p('按学习者与知识点聚合测验批次、学习记录和已确认的困难，形成证据时间线。节点详情与月报从各自截止时点读取证据。测验批次保留计分来源，困难随来源日志清除。')
    r.figure('G04_domain', 'G04  领域类图与派生读模型', 7.35)
    r.p('关系、关键属性与职责以图为准。课程知识点仍使用 Part I 的 K01 至 K24 和同一组前置依赖、资源白名单。', 10)

    r.page('知识点状态与测验证据')
    r.figure('G05_mastery_state', 'G05  掌握度与复习调度的正交状态区域（FR05、FR17、FR18）', 6.15)
    r.table(['事件', '掌握度', '复习调度'], [
        ('第 1 天答对 3/3', '学习中。当前只有 1 个有效证据日。', '已安排复习'),
        ('第 2 天答对 2/3', '已掌握，窗口成绩为 5/6。', '复习合格时推进间隔'),
        ('到期，尚无新作答', '已掌握，仍为 5/6。', '待复习'),
        ('下一次复习答对 0/3', '复测变弱，窗口成绩为 5/9。', '复位后安排下次复习'),
    ], [1.76, 3.48, 1.8])
    r.p('掌握度沿用近期有效日期与题量门槛。原型使用最近 3 个证据日、累计至少 6 题且正确率达 80%、最新批次至少答对 2/3 的工程基线。复习间隔基线为 1、3、7、14 天。试点记录题库覆盖与作答分布后再校准参数。', 10)

    r.page('月报如何判断学习效果')
    r.p('FR21 与 UC10 优先回答学习者现在能答对什么、隔一段时间还能答对什么。月报以北京时间划定月份，展示统计截至日，并为每项观测给出正确题数、总题数或批次数。')
    r.table(['报告内容', '证据与解释'], [
        ('即时表现与延迟复测', '同主题学习任务完成后，当天的关联测验计为即时表现。发起复习测验时，距最近一次站内学习、发题或交卷满 24 小时才计为延迟复测。其余归入一般练习。'),
        ('掌握度趋势', '按每个证据日当时可见的测验窗口重算，附日期和题数。只有时间流逝时，轨迹没有新的成绩点。'),
        ('概念易错点', '按题目关联的概念聚合对错，显示错题数与作答量，结合原题解释下一步复习内容。'),
        ('学习者自评', '将已确认困难匹配到同主题 7 天内的后续测验。选填的交卷前信心与该批次结果对照，汇总高信心未达标、低信心达标的次数。'),
        ('保持率估计与复习风险', '使用截止时点前同版本题库的个人历史。至少 3 次延迟复测、跨至少 2 档整天间隔，且有合格与不合格两类结果时才拟合。'),
        ('学习过程', '任务完成率、测验数与日志覆盖放在结果之后，帮助解释做了多少以及哪些主题有证据。'),
    ], [1.78, 5.26])
    r.h('估计的适用范围')
    r.p('以每次复测间隔和合格结果做有界似然搜索，得到半衰期 H。按 p(t) = 2^(−t/H) 计算统计时点 72 小时后的通过概率，其中 t 从最近的学习完成或交卷起算。按概率从低到高提示风险。掌握度由测验更新，复习排程按间隔规则推导。', 10.5)
    r.p('原型使用固定题组，作答可能受重复题熟悉度影响。系统只能核对站内记录的学习间隔，个人结果剔除合成样例。试点可在每次复测前冻结估计，用间隔相近的预审新题记录实际通过情况，并和固定间隔规则比较。', 10.5)
    r.link('Settles 与 Meeder  A Trainable Spaced Repetition Model for Language Learning', 'https://aclanthology.org/P16-1174/')

    r.page('月报界面与验收')
    r.figure('UI10_report', 'UI10  学习月报的观测结果与趋势（受控演示数据）', 5.3, CAPTURES)
    r.p('学习者可以先核对有效作答和题量，再从概念易错点、复习日期与证据时间线决定下一次练习内容。月报在证据不足时显示相应原因。', 10.5)
    r.h('需求与验收增量')
    r.table(['验收', '操作与可检查结果'], [
        ('AT43  两个状态维度', '跨过复习日期而不交卷，检查成绩和掌握度。再提交合格与不合格的复习，验证日期分别按推进和复位规则更新。'),
        ('AT44  观测报告', '提交即时练习、跨日但不足 24 小时的复习和符合间隔要求的复测，核对分类、分母、趋势日期及概念对应。'),
        ('AT45  估计与自评', '分别使用稀疏与满足条件的个人复测记录。检查未估计提示、风险顺序和自评配对。删除日志后对照测验统计。'),
    ], [1.78, 5.26], 9.85)

    r.page('计划生成与任务生命周期')
    r.figure('G08_plan_sequence', 'G08  计划生成校验与版本发布顺序', 4.95)
    r.figure('G06_task_state', 'G06  计划任务生命周期与重排保护', 3.4)
    r.p('首发须确认。自动发布限已授权范围，并在发布时再次检查资料和计划基版本。撤销产生新的版本，恢复仍可执行的未来任务。', 10)

    r.page('测验提交与日志确认')
    r.figure('G09_quiz_sequence', 'G09  提交计分与状态派生顺序', 4.6)
    r.figure('G10_journal_sequence', 'G10  学习日志与困难确认顺序', 3.28)
    r.p('测验服务在有效提交后生成每日证据。日志困难须经用户确认才进入排程，供调整优先级。', 10)

    r.page('账户生命周期与数据操作')
    r.p('学习者在账户与数据页申请导出、预览日志删除影响、分用途授权模型及申请注销。取消注销以服务端记录的北京时间截止点为准。')
    r.figure('G11_account_sequence', 'G11  导出、日志删除与注销的操作顺序', 7.4)

    r.page('账户访问与数据保留')
    r.figure('G07_login_sequence', 'G07  邀测试点的登录与会话校验（目标设计）', 2.65)
    r.p('邀测服务从会话解析账号身份。导出状态、下载、日志删除和注销按会话账号查找记录。请求入口检查注销截止点，到期立即拒绝个人数据请求。后台可重试清理，注销状态与清除记录须能复核。', 10.5)
    r.table(['数据', '操作后的处理'], [
        ('日志及已确认困难', '支持单条或闭区间删除。预览显示相关日志、困难和导出的数量及受影响月份。提交时核对影响范围，变化时重新确认。'),
        ('测验作答与计分', '可导出，统一随账户注销清除。删除日志时按剩余日志重算困难对照与实时月报，作答和成绩保留。'),
        ('月报', '北京时间月初00:05起，用仍保留的上月记录封存数值汇总。封账后删除日志时独立标记受影响月份。邀测若接收迟到记录则另存新版。'),
        ('服务端导出', '后台任务从处理时点读取数据。导出就绪且申请尚未满24小时可下载。到期、来源日志删除或账户注销均使相关链接失效。'),
        ('备份及恢复', '邀测设计采用每日备份、滚动保留7天。独立保留最小删除记录至相关备份轮转结束。恢复时先重放账户与日志删除，再验证访问及导出链接。'),
    ], [1.6, 5.44], 10)
    r.p('本地原型在单档案 SQLite 中验证导出、日志删除、封账标记及注销。Part III 在课程部署中验证跨账号隔离、会话撤销与备份恢复。', 10)

    r.page('4  需求更新与变更记录')
    r.p('以下为 Part I SRS v2.0 的增量。UC12 覆盖学习者的账户与数据操作。C-09 明确 FR01 的课程邀测入口和账号归属，见第2.1节、G03 与 ADR-06。')
    r.table(['需求', '设计要求', '验收'], [
        ('FR25 数据导出', '后台打包个人资料、目标、空闲、日志、测验、计划与月报的 JSON 和 CSV。状态与下载校验记录归属。', 'AT37'),
        ('FR26 删除日志', '预览单条或日期区间的删除影响，确认后清除原文、时长、来源标签与相关分析缓存，实时更新月报。', 'AT38'),
        ('FR27 注销账户', '确认后可在7天内继续使用和撤销。到截止时停用个人数据访问并级联清理。重复申请保留首次截止点。', 'AT39'),
        ('FR28 数据分级', '用户生成内容支持相应删除入口。测验作答、快照与分数可导出，统一随账户注销清除。', 'AT40'),
        ('FR29 清除及保留', '到期清除个人记录、会话、导出与缓存。恢复备份前应用删除记录，再开放访问。', 'AT41'),
        ('FR30 选择与撤回同意', '分别管理计划与日志的模型授权。撤回阻断该用途的后续外发并清除相关分析缓存。', 'AT42'),
    ], [1.65, 4.62, .77])
    r.h('业务规则增量')
    r.table(['编号', '规则'], [
        ('BR25  数据分级', '日志与评估证据按 FR28 处理。删除日志不改变测验证据。'),
        ('BR26  冷静期与清除', '截止点为首次申请后7天。取消须早于截止。到期拒绝个人数据请求，清理可幂等重试。'),
        ('BR27  删除传播', '移除日志及来源标签，含相关日志的服务端导出失效。实时月重算，封账保留数值并单独标记影响。'),
        ('BR28  同意授权', '每次模型调用核对该用途的同意状态。未授权的计划请求使用规则候选，日志困难由学习者手动确认。'),
    ], [1.65, 5.39])
    r.p('NFR-S3 要求数据权利操作可验证。导出的身份归属、日志删除的证据不变和到期注销的不可访问性须通过 AT37 至 AT42 的复验。', 10)

    r.page('需求追溯与新增验收')
    r.table(['变更', '触发原因', '改动与追溯'], [
        ('C-01 账户生命周期', '一阶段反馈缺少数据操作', 'FR25–FR27、UC12、G11、UI11、AT37–AT39。'),
        ('C-02 数据分级与清除', '证据和日志产生不同依赖', 'FR28–FR29、BR25–BR27、ADR-07、AT40–AT41。'),
        ('C-03 撤回同意', '明确撤回后的调用和缓存处理', 'FR24、FR30、BR28、AI-P1、AT42。'),
        ('C-04 双维度状态', '分别回答学得怎样与何时复习', 'FR05 / FR18，G05、UI03、UI08、AT43。到期时保留掌握状态和成绩。'),
        ('C-05 证据与月报', '区分练习和延迟保持', 'FR17 / FR21，ADR-02、G04、G09、UI10、AT44–AT45。'),
        ('C-06 未来任务保护', '重排与执行可能并发', 'FR19 / FR20 只调整未来、未开始且未锁定任务。新发布追加版本。见 G06、G08。'),
        ('C-07 校验与发布', '模型接入需要明确可判定边界', 'FR08 执行 G13 七项校验并解释未排原因。FR24 禁止模型写工具。见 AT09–AT11。'),
        ('C-08 首次测验澄清', '两日期门槛在状态图中可见', 'BR13、G05、AT22。验证首次满分只能进入学习中。'),
    ], [1.62, 1.73, 3.69], 9.8)
    r.table(['场景', '准备与操作', '通过条件'], [
        ('AT37 导出', '申请导出后重启服务。分别在有效期内、到期时和以另一账号下载。', '包内容可读，到期及跨账号访问被拒绝。'),
        ('AT38 删除日志', '预览单条及区间删除。影响范围变更后再提交。', '范围变更须重确认。删除后实时月重算，成绩保留。'),
        ('AT39 申请及取消', '申请后在截止前取消，重新申请并于截止点重试。', '取消后可用。精确到期拒绝访问，清除可重试。'),
        ('AT40 证据边界', '搜索逐条删除测验操作；触发整账户注销。', '证据无逐条删除入口，随注销清除。'),
        ('AT41 清除与保留', '删除封账月日志并核对汇总。注销后恢复旧备份。', '封账数值保留并标记。恢复开放时删除数据不可读。'),
        ('AT42 撤回同意', '分别授权计划与日志，撤回其中一项后再次使用。', '撤回用途停止外发，仍授权用途按预算运行。'),
    ], [1.42, 2.83, 2.79])

    r.page('5  界面与用户体验')
    r.p('新原型沿用提供的 HTML 的侧栏、纸色背景和绿色层级。首页集中显示任务与学习入口。路径节点分开展示掌握度、复习安排及证据日期。')
    r.figure('UI02_today', 'UI02  今日首页的任务与学习入口', 3.75, CAPTURES)
    r.figure('UI03_path', 'UI03  知识路径与节点依据', 3.75, CAPTURES)
    r.p('完整界面包括初始目标（UI01）、今日（UI02）、路径（UI03）、日历（UI04）、可用时间（UI05）、日志（UI06）、测验（UI07）、证据（UI08）、调整（UI09）、月报（UI10）及账户（UI11）。', 10)

    r.page('关键操作与用户流程')
    r.figure('G12_user_flows', 'G12  目标计划、日常学习及账户数据用户流程', 3.9)
    r.figure('UI11_account', 'UI11  账户与数据设置（受控演示数据）', 3.85, CAPTURES)
    r.p('UI11 显示导出状态、删除前的影响、分用途授权与北京时间注销截止点。日志删除影响可从日志列表或账户页查看。', 10)

    r.page('6  待验证问题与风险')
    r.table(['问题与影响', 'Part III 验证方法或决策条件'], [
        ('模型首轮可用率与费用', '分批验证50组固定生成案例，在线调用计入日预算。分别记空返回、解析、规则错误、耗时和成本。首次通过率低于60%时评估模型角色。'),
        ('题库覆盖与重复练习偏差', '检查24个知识点是否各有至少6道预审题。用同概念的新题做延迟复测，检查重复题偏差、保持率估计及风险排序。'),
        ('首次满分仍显示学习中', '5名学习者完成自测并解释该状态。若多数误解，先调整证据说明，再评估阈值。'),
        ('计划频繁变化或授权不明', '让用户判断哪些修改应确认，并回到日历复述差异。比较立即重排和按日合并事件。'),
        ('证据查询及冲突开销', '用24个知识点和典型记录量模拟5人同时交卷、查报告及发计划，记录 P95、锁等待和冲突。20并发另作压力场景。'),
        ('数据权利与备份恢复', '以两账号测访问隔离。从删除前的备份恢复，重放删除记录后验证账号、日志及导出链接不可读。'),
        ('日历粒度与负荷', '观察5名用户如何切换日周月和定位未排项目，以任务实际用时检验80%负荷基线。'),
    ], [2.45, 4.59])
    r.p('暂保留计划版本全集，等测出记录增长后确定裁剪。阶段历史归属、自动重排节流与弱网恢复列为后续设计决策。')
    r.h('7  AI 工具反思')
    r.table(['工具', '贡献', '输出检查与局限'], [
        ('DeepSeek', '初拟 ADR、状态迁移、账户规则与图示规格。', '图示规格需比对已有实现。草稿把到期扩展到多种状态，也给出相互冲突的删除后月报口径。'),
        ('ChatGPT / Codex', '对照作业、SRS 与原规则重写设计，绘图并调整 HTML 及演示 API。', '以原规则和代表场景复核首次计分与到期行为，明确目标与本地服务边界。真实模型表现与学习效果仍需测量。'),
    ], [1.37, 2.42, 3.25])
    r.p('采纳草稿对账户生命周期和候选校验的组织方式。以状态图、事件顺序、要求追溯与端到端演示检查关键主张。模型生成是辅助材料，团队须复核设计选择及分工记录。', 10)

    r.page('8  注释参考文献')
    for heading, url, blocks in REFERENCES[:2]:
        r.h(heading)
        for block in blocks:
            r.p(block, 10.5)
        r.link(url, url)

    r.page('参考文献与成员贡献')
    heading, url, blocks = REFERENCES[2]
    r.h(heading)
    for block in blocks:
        r.p(block, 10.5)
    r.link(url, url)
    r.h('9  成员贡献')
    r.p('下表依据 Part I 已记录方向及 Part II 草稿整理。第二阶段的实际贡献仍待两位成员提交前共同核实。')
    r.table(['成员', '分析与建模', '设计与决策'], [
        ('梁瀚文', '目标、可用时间、知识路径与可验证掌握规则。对应领域类图、状态机。', '知识树与可用时间，证据派生与到期显示决策（ADR-02、03）。'),
        ('李佳雨', '测验、日志和报告场景。对应计划、测验交互与任务生命周期。', '候选接口、规则排程、质量与报告（ADR-01、05）。'),
        ('共同', '账户生命周期需求与三种架构视图评审。', '计划版本、部署边界与数据分级（ADR-04、06、07）。'),
    ], [1.02, 2.97, 3.05])
    return r.doc


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    parser.add_argument('--draft', action='store_true', help='Allow figures that are still being authored.')
    args = parser.parse_args()
    build(args.draft).save(args.output)
