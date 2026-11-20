"""Build the Phase II diagram set as PNG, SVG and editable diagrams.net pages."""

import argparse
import json
import math
import os
from functools import lru_cache
from html import escape
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image, ImageDraw, ImageFont


OUT = Path(__file__).resolve().parent
SCALE = 2
INK = '#182D43'
MUTED = '#455F75'
SILVER = '#BBCDDC'
PALE = '#F3F7FA'
BLUE = '#23588F'
BLUE_BG = '#ECF4FE'
TEAL = '#087565'
TEAL_BG = '#EAF7F3'
PURPLE = '#693F9E'
PURPLE_BG = '#F3EEFB'
ORANGE = '#955016'
ORANGE_BG = '#FFF2E6'
WHITE = '#FFFFFF'
FONT_DIR = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
FONT_PATHS = (
    os.environ.get('SKILLPATH_DIAGRAM_FONT', str(FONT_DIR / 'msyh.ttc')),
    os.environ.get('SKILLPATH_DIAGRAM_BOLD_FONT', str(FONT_DIR / 'msyhbd.ttc')),
)


@lru_cache(maxsize=64)
def font(size, bold=False):
    return ImageFont.truetype(FONT_PATHS[int(bold)], round(size * SCALE))


def scaled(values):
    return tuple(round(value * SCALE) for value in values)


def text_width(value, size, bold=False):
    return font(size, bold).getlength(value) / SCALE


def element(parent, tag, attrs):
    return ET.SubElement(parent, tag, {key: str(value) for key, value in attrs.items()})


class Diagram:
    def __init__(self, key, title, width, height):
        self.key, self.title, self.w, self.h = key, title, width, height
        self.image = Image.new('RGB', scaled((width, height)), WHITE)
        self.painter = ImageDraw.Draw(self.image)
        self.svg = []
        self.page = ET.Element('diagram', {'name': f'{key[:3]} {title}', 'id': key})
        graph = element(self.page, 'mxGraphModel', {
            'grid': 1, 'gridSize': 10, 'guides': 1, 'tooltips': 1, 'connect': 1,
            'arrows': 1, 'page': 1, 'pageScale': 1, 'pageWidth': width, 'pageHeight': height,
        })
        self.cells = element(graph, 'root', {})
        element(self.cells, 'mxCell', {'id': 0})
        element(self.cells, 'mxCell', {'id': 1, 'parent': 0})
        self.cell_count = 1

    def cell(self, value, style, bounds):
        self.cell_count += 1
        cell = element(self.cells, 'mxCell', {
            'id': self.cell_count, 'parent': 1, 'vertex': 1, 'value': value, 'style': style,
        })
        element(cell, 'mxGeometry', dict(zip(('x', 'y', 'width', 'height', 'as'), (*bounds, 'geometry'))))

    def rect(self, x, y, w, h, fill=WHITE, stroke=SILVER, radius=10, dashed=False):
        box = scaled((x, y, x + w, y + h))
        if dashed:
            self.painter.rounded_rectangle(box, radius * SCALE, fill=fill)
            for a, b in (((x + radius, y), (x + w - radius, y)),
                         ((x + w, y + radius), (x + w, y + h - radius)),
                         ((x + w - radius, y + h), (x + radius, y + h)),
                         ((x, y + h - radius), (x, y + radius))):
                self._stroke_segment(a, b, stroke, 1.4, (6, 5))
        else:
            self.painter.rounded_rectangle(box, radius * SCALE, fill=fill, outline=stroke, width=3)
        dash_attr = ' stroke-dasharray="6 5"' if dashed else ''
        self.svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" '
                        f'fill="{fill}" stroke="{stroke or "none"}" stroke-width="1.5"{dash_attr}/>')
        self.cell('', f'rounded={int(bool(radius))};arcSize=9;fillColor={fill};strokeColor={stroke or "none"};'
                      f'strokeWidth=1.5;dashed={int(dashed)};', (x, y, w, h))

    def text(self, x, y, value, size=17, color=INK, bold=False, align='left', limit=None):
        spacing = size * 1.42
        for i, line in enumerate(value.split('\n')):
            yy = y + i * spacing
            w = text_width(line, size, bold)
            left = x - w / 2 if align == 'center' else x
            if left < 1 or left + w > self.w - 1 or yy < 0 or yy + size * 1.35 > self.h:
                raise ValueError(f'{self.key} out-of-bounds text: {line}')
            if limit is not None and w > limit:
                raise ValueError(f'{self.key} text wider than {limit}: {line} ({w:.1f})')
            baseline = yy + size
            self.painter.text(scaled((left, baseline)), line, font=font(size, bold), fill=color, anchor='ls')
            anchor = 'middle' if align == 'center' else 'start'
            self.svg.append(f'<text x="{x}" y="{baseline}" font-size="{size}" fill="{color}" '
                            f'font-weight="{700 if bold else 400}" text-anchor="{anchor}">{escape(line)}</text>')
            self.cell(escape(line), f'text;html=1;align={align};verticalAlign=middle;whiteSpace=nowrap;'
                      f'spacing=0;fontFamily=Microsoft YaHei;fontSize={size};fontColor={color};'
                      f'fontStyle={int(bold)};strokeColor=none;fillColor=none;', (left, yy, w + 2, size * 1.35))

    def _stroke_segment(self, a, b, color, width, dash):
        if not dash:
            self.painter.line(scaled((*a, *b)), fill=color, width=round(width * SCALE))
            return
        x, y = a
        dx, dy = b[0] - x, b[1] - y
        distance = math.hypot(dx, dy)
        step = sum(dash)
        for start in range(0, math.ceil(distance), step):
            end = min(start + dash[0], distance)
            start_point = (x + dx * start / distance, y + dy * start / distance)
            end_point = (x + dx * end / distance, y + dy * end / distance)
            self.painter.line(scaled((*start_point, *end_point)), fill=color, width=round(width * SCALE))

    def line(self, points, color=BLUE, width=2, dash=None, arrow=True):
        for a, b in zip(points, points[1:]):
            self._stroke_segment(a, b, color, width, dash)
        pts = ' '.join(f'{x},{y}' for x, y in points)
        dash_attr = f' stroke-dasharray="{dash[0]} {dash[1]}"' if dash else ''
        self.svg.append(f'<polyline points="{pts}" fill="none" stroke="{color}" '
                        f'stroke-width="{width}"{dash_attr}/>')
        if arrow:
            x, y = points[-1]
            a, b = points[-2]
            angle = math.atan2(y - b, x - a)
            head = [(x, y), (x - 10 * math.cos(angle - .49), y - 10 * math.sin(angle - .49)),
                    (x - 10 * math.cos(angle + .49), y - 10 * math.sin(angle + .49))]
            self.painter.polygon([scaled(p) for p in head], fill=color)
            self.svg.append('<polygon points="' + ' '.join(f'{a:.2f},{b:.2f}' for a, b in head)
                            + f'" fill="{color}"/>')
        self.cell_count += 1
        cell = element(self.cells, 'mxCell', {
            'id': self.cell_count, 'parent': 1, 'edge': 1,
            'style': f'edgeStyle=none;rounded=0;strokeWidth={width};strokeColor={color};'
                     f'endArrow={"block" if arrow else "none"};dashed={int(bool(dash))};',
        })
        geo = element(cell, 'mxGeometry', {'as': 'geometry', 'relative': 1})
        element(geo, 'mxPoint', {'as': 'sourcePoint', 'x': points[0][0], 'y': points[0][1]})
        element(geo, 'mxPoint', {'as': 'targetPoint', 'x': points[-1][0], 'y': points[-1][1]})
        if points[1:-1]:
            via = element(geo, 'Array', {'as': 'points'})
            for x, y in points[1:-1]:
                element(via, 'mxPoint', {'x': x, 'y': y})

    def dot(self, x, y, color=INK):
        self.painter.ellipse(scaled((x - 7, y - 7, x + 7, y + 7)), fill=color)
        self.svg.append(f'<circle cx="{x}" cy="{y}" r="7" fill="{color}"/>')
        self.cell('', f'ellipse;fillColor={color};strokeColor=none;', (x - 7, y - 7, 14, 14))

    def label(self, x, y, value, color=MUTED, size=15, bg=WHITE):
        w = text_width(value, size) + 15
        self.rect(x - w / 2, y - 2, w, size * 1.38 + 3, bg, None, 3)
        self.text(x, y, value, size, color, align='center')

    def card(self, x, y, w, h, title, desc='', fg=BLUE, bg=BLUE_BG):
        self.rect(x, y, w, h, bg, fg)
        if desc:
            self.text(x + w / 2, y + 11, title, 19, fg, True, 'center', w - 18)
            self.text(x + w / 2, y + 38, desc, 15, MUTED, False, 'center', w - 18)
        else:
            self.text(x + w / 2, y + (h - 24) / 2, title, 18, fg, True, 'center', w - 12)

    def note(self, x, y, w, value, accent=TEAL, bg=TEAL_BG):
        h = 22 * len(value.split('\n')) + 15
        self.rect(x, y, w, h, bg, None, 8)
        self.text(x + 14, y + 7, value, 15, accent, limit=w - 28)

    def save(self):
        self.image.save(OUT / f'{self.key}.png', optimize=True)
        fragments = ''.join(self.svg)
        (OUT / f'{self.key}.svg').write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
            f'viewBox="0 0 {self.w} {self.h}" role="img"><title>{escape(self.title)}</title>'
            '<style>text{font-family:"Microsoft YaHei","PingFang SC","Noto Sans CJK SC",sans-serif}</style>'
            f'<rect width="100%" height="100%" fill="white"/>{fragments}</svg>\n', encoding='utf-8',
        )
        return {'id': self.key, 'title': self.title, 'width': self.w, 'height': self.h}


def context():
    d = Diagram('G01_context', '系统上下文图', 1060, 510)
    d.card(46, 194, 168, 79, '学习者', '学习与复盘')
    d.card(373, 182, 300, 106, 'SkillPath', '目标、路径、计划、测验与复盘', TEAL, TEAL_BG)
    d.card(838, 62, 176, 76, '外部模型 API', '生成结构化候选', PURPLE, PURPLE_BG)
    d.card(838, 209, 176, 76, '预审题库与资源', '课程团队维护', MUTED, PALE)
    d.card(838, 357, 176, 76, '系统时钟', 'Asia/Shanghai', MUTED, PALE)
    d.card(373, 354, 180, 76, '课程维护者', '审核题库与资源', MUTED, PALE)
    d.line([(214, 218), (373, 218)])
    d.label(294, 191, '目标与学习活动', size=14)
    d.line([(373, 251), (214, 251)])
    d.label(294, 257, '任务、证据和月报', size=14)
    d.line([(673, 200), (721, 200), (721, 91), (838, 91)], PURPLE, dash=(8, 5))
    d.label(779, 64, '脱敏输入', PURPLE, 14)
    d.line([(838, 119), (752, 119), (752, 217), (673, 217)], PURPLE, dash=(8, 5))
    d.label(794, 134, '仅返回候选', PURPLE, 14)
    d.line([(673, 251), (838, 251)])
    d.label(756, 224, '读预审内容', size=14)
    d.line([(838, 384), (784, 384), (784, 277), (673, 277)], MUTED)
    d.label(725, 315, '复习日期与月结', size=14)
    d.line([(470, 430), (470, 440), (1034, 440), (1034, 251), (1014, 251)], MUTED)
    d.label(683, 414, '审核与发布', size=14)
    d.note(46, 453, 968, '系统边界由 SkillPath 定义。外部模型通过候选接口交互，只有服务端校验与发布模块能写入计划。')
    return d


def logical():
    d = Diagram('G02_logical', '逻辑架构与模块职责', 1120, 676)
    d.card(180, 23, 750, 49, '浏览器学习界面 / HTTP JSON')
    d.line([(555, 72), (555, 105)])
    d.rect(25, 105, 1070, 464, PALE, BLUE, 13)
    d.text(45, 117, '应用服务 · 模块化单体', 17, BLUE, True)
    d.card(46, 157, 320, 78, 'C1 身份与同意', '保护访问；控制模型授权')
    d.card(400, 157, 320, 78, 'C2 目标与可用时间', '提供目标、期限、有效区间')
    d.card(754, 157, 320, 78, 'C3 课程与资源', '课程 DAG、题库及资源白名单')
    d.card(46, 253, 320, 78, 'C4 测验与掌握度', '提交幂等；读证据推导状态')
    d.card(400, 253, 320, 78, 'C7 日志与困难', '用户确认后参与排程')
    d.card(754, 253, 320, 78, 'C8 月度报告', '事实统计、封账与建议')
    d.card(46, 348, 320, 78, 'C9 账户与数据权利', '导出、日记删除与注销')
    d.card(400, 348, 320, 78, 'C5 候选生成', '规则排程或外部模型')
    d.card(754, 348, 320, 78, 'C6 校验与发布', '独立检查；确认或授权发布', TEAL, TEAL_BG)
    d.line([(720, 388), (754, 388)], TEAL)
    d.line([(560, 426), (560, 455), (286, 455), (286, 484)], PURPLE, dash=(7, 5))
    d.label(410, 440, '同意后出站 / 候选 JSON', PURPLE, 14, PALE)
    d.line([(920, 426), (920, 484)], TEAL)
    d.label(945, 450, '授权发布', TEAL, 14, PALE)
    d.card(82, 484, 407, 58, '模型适配端口 · 候选或建议', '', PURPLE, PURPLE_BG)
    d.card(600, 484, 441, 58, '持久化端口 · 事实记录与计划版本', '', TEAL, TEAL_BG)
    d.line([(286, 542), (286, 600)], PURPLE, dash=(7, 5))
    d.line([(830, 542), (830, 600)], TEAL)
    d.card(82, 600, 407, 54, '外部模型 API（目标设计）', '', PURPLE, PURPLE_BG)
    d.card(600, 600, 441, 54, '数据存储 · 事务与幂等约束', '', TEAL, TEAL_BG)
    return d


def deployment():
    d = Diagram('G03_deployment', '部署架构图', 1100, 590)
    d.rect(25, 25, 1050, 194, PALE, SILVER)
    d.text(45, 40, '当前 · 本地演示 · 单个样例档案', 19, TEAL, True)
    d.card(48, 87, 220, 77, '浏览器', 'HTML / CSS / JavaScript')
    d.card(398, 87, 294, 77, '本机 HTTP 服务', 'Python 标准库 · 静态文件与 API', TEAL, TEAL_BG)
    d.card(822, 87, 224, 77, 'SQLite 文件', '样例档案与本地记录', TEAL, TEAL_BG)
    d.line([(268, 126), (398, 126)])
    d.label(333, 99, 'localhost HTTP', size=13, bg=PALE)
    d.line([(692, 126), (822, 126)], TEAL)
    d.label(757, 99, 'sqlite3', TEAL, 14, PALE)
    d.note(48, 175, 998, '本机运行规则排程、测验证据与数据权利流程。')

    d.rect(25, 239, 1050, 328, PALE, SILVER)
    d.text(45, 252, '目标 · 单课程试点 · 5–20 名受邀学习者', 19, BLUE, True)
    d.rect(364, 289, 682, 225, WHITE, BLUE, 12, True)
    d.text(382, 301, '试点主机 · 单一 HTTPS 站点', 16, BLUE, True)
    d.card(48, 346, 197, 78, '学习者浏览器', '受邀账户访问')
    d.card(384, 338, 346, 143, 'Python 应用', '同源静态网页与 API\n学习者会话 · 请求归属检查\n进程内调度 · 月报封账、导出、到期注销\n规则排程与候选校验')
    d.card(835, 364, 189, 100, 'SQLite 持久卷', '事务数据与版本\n备份及恢复验证', TEAL, TEAL_BG)
    d.card(48, 444, 197, 62, '外部模型 API', '可选 · 只返回候选', PURPLE, PURPLE_BG)
    d.line([(245, 383), (384, 383)])
    d.label(308, 353, 'HTTPS / 同源', size=14, bg=PALE)
    d.line([(384, 475), (245, 475)], PURPLE, dash=(7, 5))
    d.label(305, 446, '授权后脱敏出站', PURPLE, 13, PALE)
    d.line([(730, 413), (835, 413)], TEAL)
    d.label(783, 385, '事务读写', TEAL, 13)
    d.note(48, 523, 998, '模型不可用时沿用规则排程。SQLite 调优后若仍有持续写入争用并影响提交，再评估 PostgreSQL。')
    return d


def domain():
    d = Diagram('G04_domain', '领域类图与证据投影', 1140, 850)

    def cls(x, y, w, title, *attributes, fg=BLUE, bg=BLUE_BG):
        h = 47 + len(attributes) * 24
        d.rect(x, y, w, h, WHITE, fg, 7)
        d.rect(x, y, w, 35, bg, None, 7)
        d.line([(x, y + 35), (x + w, y + 35)], fg, 1, arrow=False)
        d.text(x + 10, y + 6, title, 16, fg, True, limit=w - 20)
        for i, value in enumerate(attributes):
            d.text(x + 10, y + 40 + i * 24, value, 13, MUTED, limit=w - 20)
        return h

    def rel(a, b, x, y, label, accent=MUTED, arrow=False, dash=None):
        d.line([a, b], accent, 1.8, dash, arrow)
        d.label(x, y, label, accent, 13)

    xs, w = (30, 313, 596, 879), 228
    a, b, c, e = xs
    cls(a, 38, w, 'Account / 账户', 'accountId · status', 'consent · deletionDueAt')
    cls(b, 38, w, 'Goal / 学习目标', 'goalId · accountId · statement', 'stageScope · deadline')
    cls(c, 38, w, 'Availability / 空闲', 'accountId · timezone', 'recurring · exceptions')
    cls(e, 38, w, 'KnowledgePoint / 知识点', 'topicId · group · prerequisiteIds', 'resourceId · minutes')
    rel((a + w, 82), (b, 82), 285, 54, '1   *')
    d.line([(143, 134), (143, 167), (709, 167), (709, 134)], MUTED, 1.5, (5, 4), False)
    d.label(417, 149, '1 : 1 空闲配置', size=13)
    d.line([(425, 38), (425, 17), (994, 17), (994, 38)], MUTED, 1.5, arrow=False)
    d.label(711, 6, '阶段范围 * : *', size=13)

    cls(a, 234, w, 'Plan / 计划', 'planId · accountId · horizon')
    cls(a, 353, w, 'PlanVersion / 计划版本', 'versionId · baseVersionId', 'sourceEvent · publishedAt')
    cls(a, 498, w, 'Task / 学习任务', 'taskId · topicId · startAt · endAt', 'type · status · locked')
    rel((143, 306), (143, 353), 145, 316, '1 : 1..* 只追加')
    rel((143, 448), (143, 498), 144, 461, '1 : 0..*')

    cls(b, 234, w, 'JournalEntry / 日志', 'entryId · accountId · date', 'content · reportedMinutes')
    cls(b, 373, w, 'DifficultyTag / 困难标签', 'tagId · topicId · journalId', 'pending / confirmed / revoked')
    rel((425, 330), (425, 373), 425, 343, '1 : 0..*')
    cls(b, 498, w, 'Report / 月度报告', 'accountId · month · cutoffAt', '数值快照 · snapshotVersion')

    cls(c, 234, w, 'QuizAttempt / 有效提交', 'attemptId · accountId · mode', 'submittedAt · reviewContext')
    cls(e, 234, w, 'QuestionSnapshot / 快照', 'issuedAt · expiresAt', 'questionIds · answerVersion')
    cls(e, 373, w, 'Answer / 作答', 'questionId · choice · correct')
    rel((824, 277), (879, 277), 851, 255, '*   1')
    d.line([(709, 330), (709, 377), (879, 377)], MUTED, 1.8, arrow=False)
    d.label(793, 356, '每知识点 3 题', size=13)
    d.rect(560, 464, 560, 275, TEAL_BG, TEAL, 10, True)
    d.text(580, 478, '派生读模型 · 从有效测验计算', 16, TEAL, True)
    cls(582, 518, 245, 'DailyEvidence / 每日证据', 'topicId · date · latestBatch', '保留每个自然日最后一次', fg=TEAL, bg=WHITE)
    cls(854, 518, 244, 'EvidenceWindow / 窗口', '最近 3 个有证据日期', 'Σ答对 / Σ题数', fg=TEAL, bg=WHITE)
    d.line([(696, 330), (696, 439), (812, 439), (812, 518)], TEAL, 2, (6, 4))
    d.line([(827, 565), (854, 565)], TEAL, 2, (6, 4))
    d.line([(977, 612), (977, 652)], TEAL, 2, (6, 4))
    cls(854, 652, 244, 'MasteryState / 掌握状态', '状态 · 分数', fg=TEAL, bg=WHITE)
    d.line([(622, 330), (622, 450), (571, 450), (571, 685), (582, 685)], PURPLE, 2, (6, 4))
    d.text(590, 625, '按有效提交的时间顺序重算', 14, PURPLE)
    cls(582, 652, 245, 'ReviewSchedule / 复习安排', '状态 · 下次日期 · 间隔', fg=PURPLE, bg=WHITE)

    cls(a, 652, w, 'DataRequest / 数据请求', 'requestId · accountId · status', 'type · requestedAt · deadlineAt')
    cls(b, 652, w, 'DeletionRecord / 删除留痕', 'targetType=journal · deletedAt', 'affectedMonths · revokedTags')
    d.line([(425, 652), (425, 615), (554, 615), (554, 422), (541, 422)], ORANGE, 2, (6, 4))
    d.label(474, 597, '撤销关联标签', ORANGE, 13)
    d.line([(331, 652), (331, 593)], PURPLE, 1.8, (5, 4))
    d.label(378, 620, '封账影响', PURPLE, 12)
    d.note(30, 772, 1077, '根据有效证据窗口派生掌握状态，根据测验顺序与当前日期派生复习状态。\n学习时间线汇集有效测验、已完成的学习任务和已确认的日志困难，并标记样例记录。')
    return d


def mastery_state():
    d = Diagram('G05_mastery_state', '知识点掌握与复习状态机', 1120, 610)
    d.rect(25, 21, 1070, 516, WHITE, SILVER, 12)
    d.text(45, 31, '知识点状态', 21, INK, True)
    d.text(174, 34, '两个并行区域', 15, MUTED)
    d.line([(25, 63), (1095, 63)], SILVER, 1.5, arrow=False)
    d.line([(25, 315), (1095, 315)], SILVER, 1.5, (8, 5), False)
    d.text(45, 70, '掌握状态', 17, BLUE, True)
    d.dot(49, 146)
    d.line([(56, 146), (78, 146)])
    d.card(78, 108, 173, 76, '未评估', '尚无有效批次', MUTED, PALE)
    d.card(381, 108, 175, 76, '学习中', '从未达标')
    d.card(784, 108, 227, 76, '已掌握', '满足 BR13', TEAL, TEAL_BG)
    d.card(784, 226, 227, 69, '复测变弱', '曾达标，现未达标', ORANGE, ORANGE_BG)
    d.line([(251, 146), (381, 146)])
    d.label(316, 120, '首次有效批次', BLUE, 15)
    d.line([(556, 146), (784, 146)])
    d.label(670, 118, '新证据满足 BR13', BLUE, 15)
    d.line([(839, 184), (839, 226)])
    d.label(754, 192, '新证据不再达标', BLUE, 14)
    d.line([(956, 226), (956, 184)])
    d.label(1020, 192, '重新达标', BLUE, 14)
    d.note(78, 231, 618, '同日取最后一批有效测验，最多取最近 3 个证据日。\n新有效证据重算分数，满足迁移条件时同时更新掌握状态。', BLUE, BLUE_BG)

    d.text(45, 323, '复习状态', 17, PURPLE, True)
    d.dot(49, 403, PURPLE)
    d.line([(56, 403), (78, 403)], PURPLE)
    d.card(78, 366, 173, 74, '无复习', '尚无复习日期', MUTED, PALE)
    d.card(381, 366, 175, 74, '已排复习', '当前日期早于复习日', PURPLE, PURPLE_BG)
    d.card(784, 366, 227, 74, '到期', '已到或超过复习日', PURPLE, PURPLE_BG)
    d.line([(251, 403), (381, 403)], PURPLE)
    d.label(316, 376, '首次有效 / +1 天', PURPLE, 13)
    d.line([(556, 389), (784, 389)], PURPLE, 2, (7, 4))
    d.label(670, 360, '到复习日 / 分数不变', PURPLE, 14)
    d.line([(784, 425), (556, 425)], PURPLE)
    d.label(670, 428, '符合条件的测验 / 更新复习日', PURPLE, 14)
    d.line([(431, 440), (431, 460), (508, 460), (508, 440)], PURPLE)
    d.label(590, 448, '有效结果更新日程', PURPLE, 13)
    d.note(78, 474, 933, '首测默认 1 天。不同日期的复习测验合格后，依次延至 3、7、14 天。\n少于 2/3 回到 1 天。到期节点和已排任务均可发起复习。其他合格练习保留日程。', PURPLE, PURPLE_BG)
    d.note(25, 544, 1070,
           'BR13 的达标条件为至少 2 个日期、6 题，窗口分数 ≥80%，且最新批次至少答对 2/3。\n复习适用于所有已有有效批次的知识点。复习日到期仅改变复习状态，两个标签可同时显示。')
    return d


def task_state():
    d = Diagram('G06_task_state', '任务生命周期状态机', 1090, 585)
    d.dot(28, 108)
    d.line([(35, 108), (63, 108)])
    d.card(63, 75, 171, 68, '待开始')
    d.card(442, 75, 190, 68, '进行中', '受 BR08 保护', TEAL, TEAL_BG)
    d.card(830, 75, 193, 68, '已完成', '保留执行记录', TEAL, TEAL_BG)
    d.line([(234, 108), (442, 108)])
    d.label(330, 80, '开始 / 检查门禁')
    d.line([(632, 108), (830, 108)])
    d.label(727, 80, '完成 / 记录活动')
    d.card(63, 265, 171, 73, '已跳过', '保留跳过结果', MUTED, PALE)
    d.card(442, 265, 190, 73, '已逾期', '保留原任务记录', ORANGE, ORANGE_BG)
    d.card(830, 265, 193, 73, '重排候选', '面向新的未来安排', PURPLE, PURPLE_BG)
    d.line([(149, 143), (149, 265)])
    d.label(149, 212, '跳过')
    d.line([(198, 143), (198, 181), (484, 181), (484, 265)], PURPLE, 2, (7, 4))
    d.label(350, 153, '越过结束时间', PURPLE)
    d.line([(537, 143), (537, 265)], PURPLE, 2, (7, 4))
    d.label(600, 239, '未完成到时', PURPLE)
    d.line([(632, 301), (830, 301)])
    d.label(727, 273, '产生未来重排事件')
    d.line([(234, 124), (294, 124), (294, 227), (925, 227), (925, 265)])
    d.label(728, 199, '版本调整 [仅未来、未开始且未锁定]')
    d.card(434, 430, 212, 69, '待办 backlog', '记录不可排原因', MUTED, PALE)
    d.card(830, 430, 193, 69, '新版本任务', '带来源事件与基版本', TEAL, TEAL_BG)
    d.line([(927, 338), (927, 430)], TEAL)
    d.label(927, 384, '通过校验并发布', TEAL)
    d.line([(859, 338), (859, 376), (540, 376), (540, 430)], MUTED)
    d.label(686, 353, '无合规排程位置')
    d.note(62, 530, 961, 'BR08 / BR23：进行中、已完成及过去的任务保留在历史记录中。重排提交新的计划版本。')
    return d


class Sequence(Diagram):
    def __init__(self, key, title, labels, height, width=1120):
        super().__init__(key, title, width, height)
        interval = (width - 220) / (len(labels) - 1)
        self.lanes = [int(110 + interval * i) for i in range(len(labels))]
        for x in self.lanes:
            self.line([(x, 86), (x, height - 78)], SILVER, 1.3, (5, 5), False)
        for x, (label, desc) in zip(self.lanes, labels):
            self.card(x - 83, 19, 166, 67, label, desc)

    def message(self, origin, target, y, label, response=False, color=BLUE, size=15):
        x1, x2 = self.lanes[origin], self.lanes[target]
        self.line([(x1, y), (x2, y)], color, 2, (6, 4) if response else None)
        self.label((x1 + x2) / 2, y - 23, label, color, size)

    def band(self, y, label, color=TEAL, bg=TEAL_BG):
        self.rect(27, y, self.w - 54, 29, bg, None, 5)
        self.text(42, y + 4, label, 15, color, bold=True)


def plan_sequence():
    d = Sequence('G08_plan_sequence', '计划预览与事务发布',
                 [('学习者', '浏览器'), ('排程服务', '编排与确认'),
                  ('独立校验', '结构与业务规则'), ('计划存储', '草稿与正式版本')], 655)
    d.band(92, '预览 · 草稿记录资料版本、计划基版本、修订号及可替换任务集合。', BLUE, BLUE_BG)
    d.message(0, 1, 148, '请求计划预览')
    d.message(1, 3, 175, '读权威资料、当前计划与修订号')
    d.message(1, 2, 201, '提交候选与权威上下文校验（G13）')
    d.message(2, 1, 227, '合规结果或拒绝原因', True, TEAL)
    d.message(1, 3, 253, '在修订号匹配时保存合规草稿')
    d.message(1, 0, 279, '返回草稿号、差异与待排任务', True, BLUE)

    d.band(295, '原子发布 · 本地由学习者确认。试点自动发布须满足授权边界。')
    d.message(0, 1, 350, '确认发布草稿')
    d.message(1, 3, 382, '事务内核对归属、版本与可替换任务')
    d.message(1, 2, 414, '按当前资料重验候选')
    d.message(2, 1, 446, '合规才继续发布', True, TEAL)
    d.message(1, 3, 478, '比较并交换，追加版本及切换任务', color=TEAL)
    d.message(3, 1, 510, '写入成功 / 版本冲突保持当前计划', True, TEAL)
    d.message(1, 0, 542, '返回新版本或提示重新预览', True)
    d.note(27, 578, 1066, '本地 SQLite 单档案行使用 BEGIN IMMEDIATE，在同一事务内比较修订号、追加版本并切换任务。\n试点关系表保存独立版本列，使用按账户的条件更新与约束。比较不通过时保留当前计划。')
    return d


def quiz_sequence():
    d = Sequence('G09_quiz_sequence', '测验提交与状态派生',
                 [('学习者', '浏览器'), ('测验 API', '发题与评分'), ('证据存储', '快照与提交事务'),
                  ('状态读模型', 'BR12–BR15')], 718)
    d.band(92, '发题 · 生成独立快照，冻结题目、选项、答案与题库版本。', BLUE, BLUE_BG)
    d.message(0, 1, 149, '请求测验')
    d.message(1, 2, 181, '保存不可变快照及到期时刻')
    d.message(1, 0, 213, '返回快照号、公开题目及到期时刻', True)

    d.band(230, '交卷 · 按账户和快照归属，先判断已提交，再检查首次提交的有效期。')
    d.message(0, 1, 286, '提交快照号、作答及可选信心')
    d.message(1, 2, 320, '事务内按快照查已保存的答卷')
    d.message(2, 1, 354, '同一答卷返回原结果 · 改答返回冲突', True, TEAL)
    d.band(372, '首次有效提交 · 作答须完整且在 30 分钟内。使用快照答案评分。')
    d.message(1, 2, 426, '原子保存答卷、评分、证据及关联任务', color=TEAL)
    d.message(2, 1, 459, '确认提交。并发重复读回唯一结果', True, TEAL)
    d.message(1, 3, 492, '用已提交证据派生读视图')
    d.message(3, 1, 525, '分数、掌握度、复习状态与报告', True, TEAL)
    d.message(1, 0, 558, '返回评分、错题与当前状态', True)
    d.note(27, 602, 1066, '本地 SQLite 单档案行使用 BEGIN IMMEDIATE，保证评分及附属记录整批提交。\n试点使用关系表的账户和快照组合唯一键，在同一事务内保存答卷与关联记录。')
    return d


def account_sequence():
    d = Sequence('G11_account_sequence', '账户与数据权利顺序图',
                 [('学习者', '账户与数据'), ('数据权利 API', '申请与状态'),
                  ('数据存储', 'SQLite / 导出包'), ('同机调度', '导出与到期')], 867)
    d.band(96, '课程试点 · 申请、查询、下载和修改均校验登录会话与记录归属。', BLUE, BLUE_BG)

    d.band(137, '导出个人数据 · FR25')
    d.message(0, 1, 191, '申请导出并取得任务号')
    d.message(1, 2, 218, '持久化排队任务')
    d.message(3, 2, 245, '按任务号打包 JSON 与 CSV', color=TEAL)
    d.message(0, 1, 272, '凭任务号查询或请求下载')
    d.message(1, 0, 299, '排队、就绪或失败 · 就绪后下载', True, TEAL)
    d.note(27, 307, 1066, '排队任务随服务重启恢复。自申请起 24 小时有效，到期回收导出包并使下载链接失效。')

    d.band(351, '预览并删除日志 · FR26 / FR28', ORANGE, ORANGE_BG)
    d.message(0, 1, 407, '选择单条日志或日期区间')
    d.message(1, 0, 437, '返回预计影响与预览令牌', True)
    d.message(0, 1, 467, '携令牌确认删除')
    d.message(1, 2, 497, '核对影响范围并事务删除', color=ORANGE)
    d.message(1, 0, 527, '返回删除数量和影响 · 预览不一致则重做', True)
    d.note(27, 545, 1066, '移除日志和困难关联，重新计算当前月。撤下含被删日志的旧导出。\n封账历史保留原数值，并另记影响标记。测验证据保留。', ORANGE, ORANGE_BG)

    d.band(613, '申请注销、撤回或到期清除 · FR27 / FR29')
    d.message(0, 1, 668, '确认申请注销')
    d.message(1, 2, 699, '截止时刻 = 首次申请时刻 + 7 天')
    d.message(0, 1, 730, '[当前时刻 < 截止] 可撤回并继续使用')
    d.message(1, 2, 752, '保存撤回状态')
    d.message(3, 2, 778, '[当前时刻 ≥ 截止且仍待注销] 事务清除', color=ORANGE)
    d.note(27, 793, 1066, '到期清除账户关联记录、测验证据、封账报告及导出。重复执行按同一申请处理。\n本地演示保留匿名注销状态，课程试点到期后使会话失效。')
    return d


def user_flows():
    d = Diagram('G12_user_flows', '用户任务流程', 1120, 726)

    def row(y, heading, labels, h=68, bg=PALE):
        d.rect(25, y, 1070, h, bg, None, 8)
        d.text(40, y + 9, heading, 17, BLUE, True)
        span = 864 // len(labels)
        previous_end = None
        for i, (title, desc) in enumerate(labels):
            x = 205 + span * i
            if previous_end is not None:
                d.line([(previous_end, y + 32), (x, y + 32)])
            d.card(x, y + 6, span - 20, 52, title)
            if desc:
                d.text(x + (span - 20) / 2, y + 64, desc, 14, MUTED, align='center', limit=span - 6)
            previous_end = x + span - 20

    row(30, 'F1 首次安排', [('目标与时间', '目标 · 时段'), ('学习计划', '选择计划跨度'),
                       ('查看首次预览', '审核候选'), ('确认并发布', '更新日历'), ('首页 · 今日', '执行任务')], 98)
    row(153, 'F2 每日学习', [('首页 · 今日', ''), ('学习路径', '前置 · 资源'), ('测验中心', '测验及结果'),
                        ('学习日志', '可选 · 确认困难'), ('学习计划', '按证据调整')], 124)
    d.line([(1030, 211), (1053, 211), (1053, 263), (280, 263), (280, 212)], TEAL, 2)
    d.label(630, 251, '下次进入首页查看更新的任务', TEAL, 14, PALE)
    row(304, 'F3 调整计划', [('学习计划', ''), ('调整预览', '差异 · 原因'), ('确认发布', '本地演示'),
                        ('返回日历', '查看版本')], 97)
    row(425, 'F4 月度复盘', [('月度报告', ''), ('查看事实与建议', '进度 · 证据'), ('目标与时间', '修订下一目标'),
                        ('学习计划', '生成后续预览')], 97)
    d.rect(25, 547, 1070, 115, PALE, None, 8)
    d.text(40, 561, 'F5 个人数据', 17, BLUE, True)
    d.card(205, 570, 178, 61, '账户与数据')
    d.line([(383, 600), (415, 600), (415, 563), (458, 563)])
    d.line([(415, 600), (458, 600)])
    d.line([(415, 600), (415, 637), (458, 637)])
    for y, label, desc in [(563, '导出', '请求 ZIP → 查看进度 → 下载'),
                           (600, '删除日志', '预览影响 → 确认删除 → 查看结果'),
                           (637, '注销', '申请 → 冷静期（可撤销）→ 到期执行')]:
        d.card(458, y - 15, 130, 32, label)
        d.line([(588, y), (617, y)], MUTED)
        d.text(632, y - 12, desc, 16, MUTED)
    d.note(26, 680, 1068, '学习路径节点支持查看证据。账户与数据页可分别管理计划生成与日志分析的模型授权。')
    return d


def validation():
    d = Diagram('G13_validation', '候选校验、回退与发布门禁', 1080, 662)
    d.card(36, 44, 340, 74, '规则排程', '本地默认 · 模型路径的兜底')
    d.card(601, 44, 444, 74, '可选模型候选 · 课程试点', '校验同意、额度、预算与当前修订号', PURPLE, PURPLE_BG)
    d.card(538, 144, 293, 89, '结构校验 · Draft 2020-12',
           '非空且完整的 JSON 对象\nplan_candidate.schema.json')
    d.line([(823, 118), (823, 130), (682, 130), (682, 144)], PURPLE)
    d.line([(196, 118), (196, 263)], BLUE)
    d.label(139, 193, '内部候选', BLUE, 13)
    d.line([(682, 233), (682, 263)], TEAL)
    d.label(634, 236, '结构通过', TEAL, 13)

    d.rect(36, 263, 711, 182, PALE, SILVER)
    d.text(53, 273, '独立业务校验 · 两类候选共用', 19, BLUE, True)
    for i, (name, desc) in enumerate([
        ('1 范围与期限', '计划窗口与阶段截止日'), ('2 可用区间', '例外覆盖与时段包含'),
        ('3 任务冲突', '区间内互不重叠'), ('4 时段容量', '分配时长不超过 80%'),
        ('5 前置与门禁', '前置已掌握或候选具备先行测验'), ('6 标识白名单', '知识点和资源 ID 匹配'),
        ('7 版本及保护', '核对版本及保护任务一致性'),
    ]):
        x = 54 + (i % 3) * 227
        y = 310 + (i // 3) * 42
        d.text(x, y, name, 15, BLUE, True)
        d.text(x, y + 20, desc, 13, MUTED, limit=216)

    d.card(836, 278, 209, 73, '拒绝留痕', '记录阶段、原因码和版本', ORANGE, ORANGE_BG)
    d.line([(831, 184), (941, 184), (941, 278)], ORANGE)
    d.label(891, 157, '结构失败', ORANGE, 13)
    d.line([(747, 317), (836, 317)], ORANGE)
    d.label(791, 293, '业务失败', ORANGE, 13)
    d.line([(941, 351), (941, 386)], ORANGE)
    d.rect(811, 386, 234, 170, PURPLE_BG, PURPLE, 10)
    d.text(828, 398, '限次修复与回退', 17, PURPLE, True)
    d.text(828, 432, '修订变化 → 重新预览\n校验失败的模型候选最多修复 2 次\n模型路径不可用 → 尝试规则排程\n规则校验失败 → 停止发布', 13, PURPLE, limit=203)
    d.line([(1045, 526), (1062, 526), (1062, 20), (206, 20), (206, 44)], PURPLE, 1.6, (6, 4))
    d.line([(822, 20), (822, 44)], PURPLE, 1.6, (6, 4))
    d.label(514, 6, '修订号仍匹配时，修复或回退后重新校验', PURPLE, 13)

    d.line([(391, 445), (391, 483)], TEAL)
    d.label(445, 448, '全部通过', TEAL, 13)
    d.card(36, 483, 711, 74, '发布门禁 · 见 G08',
           '确认或预授权 · 同一事务复核版本与保护任务', TEAL, TEAL_BG)
    d.line([(204, 557), (204, 593)], TEAL)
    d.line([(582, 557), (582, 593)], ORANGE)
    d.card(36, 593, 337, 50, '通过后追加版本与任务差异', '', TEAL, TEAL_BG)
    d.card(417, 593, 330, 50, '冲突留因并保留现行计划', '', ORANGE, ORANGE_BG)
    return d


def login_sequence():
    d = Sequence('G07_login_sequence', '登录与今日首页（目标设计）',
                 [('学习者', '浏览器'), ('身份服务', 'C1'), ('首页读服务', '聚合视图'),
                  ('个人数据', '只读查询')], 486)
    d.message(0, 1, 125, '提交登录凭据')
    d.message(1, 3, 164, '核对账户凭据和状态')
    d.message(1, 0, 205, '签发会话 / 返回校验错误', True)
    d.message(0, 2, 244, '读取今日首页')
    d.message(2, 1, 283, '验证会话及账户归属')
    d.message(2, 3, 322, '查询任务、资源和最近调整')
    d.message(2, 0, 361, '今日视图或空态', True, TEAL)
    d.note(27, 424, 1066, '本地演示使用单档案直接打开首页；目标部署的登录与会话隔离将在后续验证。')
    return d


def journal_sequence():
    d = Sequence('G10_journal_sequence', '学习日志与困难确认',
                 [('学习者', '日志页面'), ('日志服务', 'C7'), ('候选提取', '可选模型'),
                  ('排程编排', 'C5')], 517)
    d.message(0, 1, 124, '保存日志与自报时长')
    d.message(1, 0, 162, '日志已保存', True)
    d.message(1, 2, 200, '[授权时] 发送脱敏片段', False, PURPLE)
    d.message(2, 1, 237, '返回关联知识点候选', True, PURPLE)
    d.message(1, 0, 275, '展示待确认困难', True)
    d.message(0, 1, 313, '确认或忽略困难标签')
    d.message(1, 3, 351, '[已确认] 提供后续排程信号', False, TEAL)
    d.band(383, '删除日志时撤销关联确认。模型候选与日志内容均不改变测验分数。')
    d.note(27, 456, 1066, '本地运行仅使用演示能力与人工确认。脱敏外部提取属于目标设计。')
    return d


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    drawio = ET.Element('mxfile', {'host': 'app.diagrams.net', 'type': 'device'})
    figures = (context, logical, deployment, domain, mastery_state, task_state,
               login_sequence, plan_sequence, quiz_sequence, journal_sequence, account_sequence,
               user_flows, validation)
    manifest = []
    for make_figure in figures:
        diagram = make_figure()
        manifest.append(diagram.save())
        drawio.append(diagram.page)
    ET.indent(drawio, space='  ')
    ET.ElementTree(drawio).write(OUT / 'SkillPath_Phase2.drawio', encoding='utf-8', xml_declaration=True)
    (OUT / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
