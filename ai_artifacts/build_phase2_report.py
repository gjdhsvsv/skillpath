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

from phase2_costs import (
    DAILY_MODEL_BUDGET, DEEPSEEK_PRICES_URL, HOST_LIST_PRICE, HOST_PRICES_URL, MAX_CALL_RESERVE,
    MAX_TOKENS, OFF_PEAK_RATES, PEAK_RATES, PRICES_CHECKED_ON, TYPICAL_TOKENS,
    calls_after_sequential_settlement, daily_scenarios, flash_text_cost,
)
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

    r.h('运行支出的边界')
    r.p('课堂原型可用现有设备和本地规则完成演示。课程邀测另核算主机、备份、域名和模型用量。额度按实际活跃人数与计费调用估计，并用于选择何时继续使用规则排程。', 10.5)

    r.page('2.2  试点代价与预算')
    r.h('固定支出')
    r.p(f'以腾讯云中国内地入门型月付刊例作为核算样例。2 核、2 GB 内存、40 GB SSD 的套餐为 {HOST_LIST_PRICE:g} 元/月，含本机盘，标称带宽 2 Mbps，含 100 GB/月流量。实际部署前测交卷、月报和 ZIP 下载负载，按所选地域和配置核对报价。', 10.5)
    r.p('月度基础支出 = 主机与所需盘 + 7 日滚动备份存储 + 域名年费摊销。备份和域名依实际资源计价。备份、恢复和测试人工另外记录人时。', 10.5)
    r.link('腾讯云轻量应用服务器月付刊例', HOST_PRICES_URL)
    r.h('模型变动支出')
    typical = flash_text_cost(*TYPICAL_TOKENS)
    boundary = flash_text_cost(*MAX_TOKENS)
    peak_rates = ' / '.join(f'{rate:g}' for rate in PEAK_RATES)
    off_peak_rates = ' / '.join(f'{rate:g}' for rate in OFF_PEAK_RATES)
    r.p(f'{PRICES_CHECKED_ON} 核对 DeepSeek Flash 人民币价目。每百万 Token 的输入命中、输入未命中、输出单价依次为高峰 {peak_rates} 元、闲时 {off_peak_rates} 元。按三类实际 Token 分别乘费率后求和。', 10.5)
    r.table(['当日活跃', '每人计费调用', '全组调用', f'典型 {typical:.3f} 元/次', f'边界 {boundary:.3f} 元/次'], [
        (f'{users} 人', f'{per_user} 次', f'{calls} 次', f'{typical_total:.2f} 元/日', f'{max_total:.2f} 元/日')
        for users, per_user, calls, typical_total, max_total in daily_scenarios()
    ], [1.15, 1.40, 1.10, 1.65, 1.74])
    r.p('表按高峰、输入缓存未命中计算。典型每次输入 6,000、输出 3,000 Token，边界为 12,000 和 8,000。计费修复与重试算入调用。应用候选缓存命中可省一次出站，供应商缓存命中按实耗结算。', 10)
    cap_requests = int(DAILY_MODEL_BUDGET // MAX_CALL_RESERVE)
    boundary_requests = calls_after_sequential_settlement(boundary)
    r.p(f'全组每天 {DAILY_MODEL_BUDGET:g} 元。若每次满额预留 {MAX_CALL_RESERVE:.2f} 元且尚未结算，最多覆盖 {cap_requests} 次预留。20 人各 3 次的边界需求为 {60 * boundary:.2f} 元。即使逐笔立即结算，每次实付 {boundary:.3f} 元也只放行 {boundary_requests} 次，其余走规则排程。账号每日 20 次属于另一道限制。', 10)
    r.p(f'按 30 天、每天 20 人各 1 次典型调用，主机与模型小计为 {HOST_LIST_PRICE + 30 * 20 * typical:.2f} 元。若每天用完模型额度，两项小计为 {HOST_LIST_PRICE + 30 * DAILY_MODEL_BUDGET:.2f} 元。按已核对费率测算，另加备份及域名。', 10)
    r.link('DeepSeek API 人民币价格与高峰定义', DEEPSEEK_PRICES_URL)

    r.page('系统边界与逻辑架构')
    r.p('学习者使用 SkillPath 安排 Python 学习、查看测验证据并管理自己的记录。预审资源由应用按 ID 解析。模型 API 接收按次组装的最小上下文，返回候选或建议。')
    r.figure('G01_context', 'G01  系统上下文', 2.55)
    r.figure('G02_logical', 'G02  逻辑架构与职责边界', 4.55)
    r.p('计划生成组件负责提出方案，计划校验组件负责判定可行性，发布服务拥有写权限。测验、日志和报告各自维护本域记录。账户与数据组件协调跨域级联，冻结用户可下载的数据快照。', 10)

    r.page('部署入口与运行边界')
    r.figure('G03_deployment', 'G03  本机原型与邀测试点部署', 4.6)
    r.p('课程试点在一台主机上运行一个应用实例。HTTPS 入口提供同源界面和 API，SQLite 使用本机持久卷。后台作业处理封账、导出和到期清理。')
    r.table(['边界', '试点设计', '选择依据'], [
        ('浏览器', '同源 HTTPS 和静态资源', '学员通过浏览器访问同一入口，沿用现有核心交互。'),
        ('应用', 'Python 单体 API', 'FastAPI 和 Pydantic 是目标 API 选型。会话、领域规则和预算检查由同一应用处理。'),
        ('领域数据', 'SQLite 持久盘与备份', '在事务中保存计分、计划和报告。按账户与月份查询证据，备份恢复须重放删除记录。'),
        ('后台任务', '同实例调度与数据库任务记录', '按任务标识去重，重启扫描未完成作业。ZIP 压缩与模型请求在目标设计中移出写事务。'),
        ('模型与规则', '服务端模型适配器和 Python 规则', '网络故障或预算不足时可生成规则候选。模型和规则都由发布服务校验。'),
    ], [1.15, 2.16, 3.73])

    r.page('试点技术选型与切换条件')
    r.table(['层级', '选择与备选', '依据及复核条件'], [
        ('界面', '原生 HTML、CSS、JavaScript\n备选 Vue', '复用第二阶段页面和同源接口。观察跨页面状态重复与组件维护成本后决定是否引入框架。'),
        ('应用', 'Python、FastAPI、Pydantic\n备选 TypeScript 服务', '沿用 Python 计分和排程规则。请求模型约束 API 输入，独立校验器执行领域约束。本机仍以标准库启动。'),
        ('数据', 'SQLite 事务与关系表\n备选 PostgreSQL 或事件溯源', '单机可用唯一键与版本列。把事实记录和查询投影分开。读写持续受锁等待影响且短事务优化后仍未达标时比较 PostgreSQL。'),
        ('作业', '单实例定时扫描持久任务\n备选 cron 或独立队列', '导出、封账和清理按业务键幂等。应用重启后扫描待办。需要跨实例执行时再拆作业进程与协调。'),
        ('部署', 'Docker Compose 单应用容器\n备选直接部署到主机', '容器固定应用依赖，主机提供 HTTPS 入口和本机数据卷。备份、恢复和日志轮转由试点运维负责。'),
        ('模型', 'DeepSeek Flash JSON 适配器\n备选纯规则或替换供应商', '接口结果可分层校验。按同一组需求与失败用例评估候选质量、延迟和价格，模型调用可拔插。'),
    ], [1.08, 2.28, 3.68], 10)
    r.p('本机原型用单档案 JSON 行验证闭环，请求和维护进入 SQLite 写事务。课程部署应将计分、计划版本、任务和作业按业务对象落表，缩短写事务。SQLite 同一时刻只有一个写事务。试点先测锁等待，若评估 WAL，则在含相应修复的运行时复测并验证备份恢复。', 10.5)
    r.link('SQLite 事务与并发说明', 'https://www.sqlite.org/lang_transaction.html')
    r.link('SQLite WAL 与运行时版本说明', 'https://sqlite.org/wal.html')
    r.link('FastAPI 应用生命周期', 'https://fastapi.tiangolo.com/advanced/events/')

    r.page('关键决策记录')
    r.table(['编号与选择', '考虑过的方案', '依据与代价'], [
        ('ADR-01 两层校验与独立发布', '仅检查模型 JSON，或由模型直接写计划', '用 Schema 检查形状，用共享规则检查可行性。发布服务保存确认、版本和来源。'),
        ('ADR-02 由证据派生知识点状态', '另存节点分数和掌握标志', '节点详情与月报按时间重算，可回溯到批次。聚合开销随作答量增长。'),
        ('ADR-03 分开显示掌握与复习', '将到期列为掌握度的一种状态', '测验更新掌握度，时间更新复习提示。用两个标签解释同一节点。'),
        ('ADR-04 事务计分与条件发布', '分别写入分数与证据，或直接覆盖计划', '测验唯一结果与证据同事务。计划核对预览版本并追加快照。以冲突响应换取一致性。'),
        ('ADR-05 规则排程作为基线', '依赖单一模型，或引入整数约束求解', '可在模型停用时解释未排原因。贪心排序可能错过较好的组合，需与样本方案比较。'),
        ('ADR-06 单实例模块化单体', '本机单档案或多服务部署', '5至20人的课程邀测需要独立账号。单主机减少部署协调，并通过备份验证单节点恢复。'),
        ('ADR-07 按数据类型处理删除', '允许逐条改删成绩，或只支持整账户清除', '日志与其标签可单独清除，成绩保留至注销。封账月报保存汇总值及独立的删除影响提示。'),
    ], [1.85, 2.03, 3.16], 10.1)
    r.h('优先质量属性')
    r.table(['属性', '设计机制与可检查结果'], [
        ('隐私与安全', '会话与记录归属检查、同意前置、密钥仅服务端。AT37 至 AT42 覆盖数据权利。'),
        ('可靠性与追溯', '事务提交、发布版本比较及幂等键。提交重试应回原结果，冲突保留当前有效计划。'),
        ('性能', '模拟5人同时交卷、查报告与改计划。再按 NFR-P1/P2 用24节点、31天、500条历史记录测试20并发，非AI请求 P95 ≤2秒。'),
        ('可维护性', '集中维护规则阈值、Schema 与任务原因码。模型和规则方案执行相同校验，分别记录违反项。'),
    ], [1.65, 5.39])

    r.page('测验计分与计划发布的一致性')
    r.table(['事务', '服务器保存的事实与前置条件', '提交结果与重试'], [
        ('交卷计分', '发题时冻结题目、选项、答案和有效期。试点按账号与测验 ID 对一次有效结果建立唯一约束。满题作答在首次计分前校验有效期。', '同一事务写入作答结果、知识点证据和关联任务。相同作答重试返回原计分结果，修改已交答案返回冲突。'),
        ('确认计划', '候选保存计划基版本、资料版本、排程修订及替换范围。发布时确认记录归属、确认权限、当前保护任务与任务开始时间。', '条件更新当前版本。匹配才追加计划版本、任务差异及来源；旧版本或换窗冲突返回409，由当前状态重新预览。'),
        ('撤销发布', '从上一版本取仍可执行的未来任务，并按当前证据和可用时间校验。', '追加新版本描述恢复结果。历史版本、已完成、已开始和锁定任务继续可追溯。'),
    ], [1.1, 2.97, 2.97], 10.3)
    r.p('试点将活跃计划版本、资料版本和排程修订放在同一个按账号索引的计划头中。比较并交换要求三个期望值同时命中，条件写入、版本快照和任务更新处于同一事务。目标、可用时间、任务执行和有效测验证据变化时，发布须重新核对相应版本。', 10.5)
    r.p('本机原型用 BEGIN IMMEDIATE 把读取、比较和写回放在同一个 SQLite 事务中。候选记录预览版本与替换任务集合，发布前重算并核对保护边界。G08 与 G09 给出提交序列。', 10.5)
    r.h('并发验收')
    r.table(['场景', '预期结果'], [
        ('AT21 重试交卷', '并发提交同一快照5次仅有一条计分与证据。交卷成功超过30分钟后重试仍取原分。不同答案只接受首次提交。'),
        ('AT25、AT27 并发发布', '同时确认同一候选仅追加一个版本。候选过期、输入变更或任务已进入保护范围时，当前有效计划可继续执行。'),
        ('NFR-P1、NFR-P2 试点负载', '按课程数据量各采集至少100次非AI读写请求，分别记录 P95、数据库锁等待、版本冲突和错误率。'),
    ], [1.88, 5.16], 10.1)

    r.page('候选结构与业务校验')
    r.figure('G13_validation', 'G13  候选校验、降级与独立发布', 4.55)
    r.table(['边界', '负责的检查'], [
        ('输入契约', '服务端生成窗口、例外日覆盖后的时段、证据摘要、前置依赖、保护任务和预审资源 ID，保留生成时的版本。'),
        ('候选结构', '适配器检查返回状态并解析 JSON 对象。用 Draft 2020-12 Schema 检查版本、字段、任务上限和日期格式。'),
        ('业务规则', '模型或规则候选均调用同一校验器，检查可用时间、负荷、冲突、前置门禁、资源、保护任务和版本。'),
        ('有效发布', '失败给出可解释的约束原因。授权和确认由发布服务判断，事务中重新核对版本和保护任务。'),
    ], [1.42, 5.62], 10)
    r.p('滚动月可按周拆成最多 5 个候选片段，每片最多 60 项。合并后校验重叠、跨片依赖及负荷，一次发布完整计划。生成或校验失败时保留现行计划。', 10)
    r.link('JSON Schema Draft 2020-12 验证规范', 'https://json-schema.org/draft/2020-12/json-schema-validation')

    r.page('规则排程与模型适配')
    r.p('规则排程按到期或变弱、已确认困难、阶段目标排序，在允许窗口内选择最早可容纳的区间。锁定和进行中的任务占用时段与可用容量，每段最多安排80%。前置不足、没空闲或超过期限的项目留在待排列表并解释原因。', 10.5)
    r.p('课程范围为24个知识点，基线优先保证可复算与易解释。贪心规则可能遗漏有更好组合的任务。在相同场景比较高优先级任务的排入比例、耗时与解释质量，持续出现可行任务遗漏时评估 CP-SAT。条件前置在实际测验通过后才解锁；本机原型将前置不足的学习任务留在待排。', 10.5)
    r.link('OR-Tools CP-SAT 求解器说明', 'https://developers.google.com/optimization/cp/cp_solver')
    r.table(['角色', '按次上下文', '输出与批准'], [
        ('Planner', '阶段目标、证据摘要、时段与资源 ID', '计划候选 JSON。校验后由发布服务依授权处理。'),
        ('Diagnostician', '单独同意后的脱敏日志片段、课程节点', '候选困难标签。用户逐项确认后才进入排程。'),
        ('Narrator（预留）', '获报告用途同意的月度指标与困难摘要', '带事实依据的建议。学习者确认后才能形成新目标。'),
    ], [1.35, 2.54, 3.15])
    r.h('计量与降级')
    r.table(['阶段', '适配层规则'], [
        ('放行与预留', '核验用途同意与版本。北京时间按发起日记账。新调用须满足每账号每日20次、间隔10秒、单次预留≤0.10元、全组累计与未结算预留≤5元。检查与占额原子完成。'),
        ('结算与缓存', '用供应商 usage 结算，重试单独预留。计费未知时先保留额度，核账后调整。缓存按账号、用途、窗口、输入版本及模型、提示、Schema 版本隔离，命中仍复核。'),
        ('触发降级', '无同意、额度不足、服务故障或整轮20秒内无法取得有效候选时走规则。模型候选最多修复两次，每次受剩余时间与预算约束。规则校验失败时保留现行计划。'),
    ], [1.4, 5.64], 10)
    r.p('日志与候选内容按数据处理，配置与密钥保存在服务端。记录请求来源、结果码、耗时、实际用量及计费口径。模型只提供建议，状态写入由应用服务处理。', 10)
    r.link('DeepSeek JSON 输出与空白返回说明', 'https://api-docs.deepseek.com/guides/json_mode/')
    r.p('AT33 用超时、空白或非法候选验证规则降级。AT34 在剩余额度只够一笔时并发预留，核对只有一笔通过。AT36 使月计划中一段失败，核对现行计划仍完整可用。', 10)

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
        ('C-06 未来任务保护', '重排与执行可能并发', 'FR19 / FR20 在事务中比较预览版本和可替换范围，成功后追加版本。见 G06、G08、AT27。'),
        ('C-07 校验与发布', '模型接入需要可判定边界', 'FR08 / FR24 用 G13 分层校验并按预算降级。见 AT09–AT11、AT33–AT36。'),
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

    r.page('7  AI 工具使用反思')
    r.p('DeepSeek 草拟了架构决策、状态迁移、账户规则及图示规格。ChatGPT / Codex 将选定的决策落实到设计报告、可编辑模型、原型和验证脚本。小组依据课堂反馈确定问题与试点范围，生成结果按验收条件核对。')
    r.table(['实际问题', '复核所得', '采纳结果与依据'], [
        ('复习到期与掌握度', '草稿把到期设为多个掌握状态的汇合点，掩盖了时间提醒与实际作答的区别。', 'G05 将掌握与复习分成两个区域。AT43 验证跨过到期日后，原分数及掌握状态保留。'),
        ('删除日志与历史月报', '草稿的报表统计口径需明确删除影响。直接重算历史月无法复核当时的数值。', 'G11 规定当前月重算、封账数值保留并标记。模拟时钟复验删除、导出及封账边界。'),
        ('合法 JSON 候选', '结构可通过检查，候选仍可能使用旧版本或超过空闲时段负荷。', 'G13 与离线适配器用例分别验 JSON Schema 和共享业务规则，复验越界、旧版本及无法发布。'),
        ('专项探针的尝试', '曾生成针对少数知识点的探针原型。该路线结束后，项目按证据时间线重新设计。', '原型记录在独立提交 c94dec1。现行设计用 G05 与 AT43–AT45 解释掌握、复习与月报。'),
    ], [1.47, 2.61, 2.96], 10)
    r.h('人机协作的四步')
    r.table(['步骤', '工作与验收'], [
        ('1  定义问题', '成员记录课堂反馈、待检验假设和反例。关键争议用 ADR 记录背景、备选、理由及代价。'),
        ('2  限定生成', '每轮让 AI 处理一张图、一段规则或一份接口，附验收用例。优先修改触发失败的部分。'),
        ('3  独立核对', '运行规则算例、HTTP 用例和包结构检查。成员用反例解释是否满足需求，复核图与原型。'),
        ('4  决定下一轮', '记录采纳、局部修复或放弃的原因。同类问题反复出现时，回到需求假设和 ADR 复审。'),
    ], [1.55, 5.49], 10)

    r.page('AI 迭代的用量与人工代价')
    r.p('归档的 Part I SRS 第 11 节报告调用 API 费用 10.28 元、用量 11,888,301 Token、人均工时约 4 小时。按两名成员同一范围折算约 8 人时。若金额与用量是同一统计范围，折合约 0.865 元/百万 Token。这些数字用于复盘当时的设计工作。', 10.5)
    r.p('汇总未记录每轮请求、人工修改时间与采纳关系，无法可靠归因哪些用量来自重复生成、每项有效产出花多少时间或节省了几轮。Part II 的接口检查使用本地服务与离线响应。项目运行的试点支出按第 2.2 节另算。', 10.5)
    r.table(['逐项记录', '填写内容'], [
        ('工作项与基线', '需求或 ADR 编号、起始提交、预期产物和独立验收用例。'),
        ('生成与返工', '每轮使用的工具及版本、首次生成或局部修复、采用或拒绝原因。按已取得的账单记录输入、输出与缓存 Token。'),
        ('采纳与人时', '采纳的提交和验收记录。分开登记构思、提示、等待、人工复核及返工时间。'),
    ], [1.74, 5.30])
    r.h('怎样比较下一轮效率')
    r.p('有效产出须通过所列用例并经成员复核。首次采纳率以首轮即被采纳的工作项除以有首轮记录的工作项。每项采纳代价用全部相关尝试的用量、费用或人时除以采纳项数。另统计整段重生成所占用量，并核对局部修改能否解决同类失败。', 10.5)
    r.p('现行路线可追溯至应用模式、知识跟踪、账户生命周期和技术架构四次提交。本机通过 25 项 HTTP 测试、43 条规则算例及 6 组离线模型响应校验。分支和测试记录可复核设计取舍与覆盖，探索耗时和实际节省由逐项记录评估。', 10.5)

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
