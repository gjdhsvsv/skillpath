from pathlib import Path
import json,re,os
from docx import Document
from docx.shared import Inches,Pt,RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH,WD_BREAK,WD_TAB_ALIGNMENT
from docx.enum.table import WD_TABLE_ALIGNMENT,WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from srs_data import *

ROOT=Path(os.environ.get('SKILLPATH_WORK_DIR',Path(__file__).resolve().parent))
PKG=ROOT/'package'; OUTPUT=PKG/'31小组_SkillPath_SRS.docx'
doc=Document(); sec=doc.sections[0]
sec.page_width=Inches(8.5);sec.page_height=Inches(11)
sec.top_margin=Inches(.63);sec.bottom_margin=Inches(.62);sec.left_margin=Inches(.70);sec.right_margin=Inches(.70)
sec.header_distance=Inches(.22);sec.footer_distance=Inches(.24)
sec.different_first_page_header_footer=True

def clean(s):
    return str(s).replace('\u2011','-').replace('\u2013','-').replace('\u2014','-')
def run_style(r,size=None,bold=False):
    r.font.name='Times New Roman';r.font.color.rgb=RGBColor(0,0,0)
    if size:r.font.size=Pt(size)
    r.bold=bold
    rf=r._element.get_or_add_rPr().get_or_add_rFonts()
    rf.set(qn('w:ascii'),'Times New Roman');rf.set(qn('w:hAnsi'),'Times New Roman');rf.set(qn('w:eastAsia'),'宋体')
    for k in ['asciiTheme','hAnsiTheme','eastAsiaTheme','cstheme']:rf.attrib.pop(qn('w:'+k),None)
    return r
for style in doc.styles:
    if style.type==1:
        style.font.name='Times New Roman';style.font.color.rgb=RGBColor(0,0,0)
        rf=style.element.get_or_add_rPr().get_or_add_rFonts();rf.set(qn('w:eastAsia'),'宋体')
        for e in list(style.element.xpath('.//w:pBdr')):e.getparent().remove(e)
normal=doc.styles['Normal'];normal.font.size=Pt(11)
normal.paragraph_format.line_spacing=1.10;normal.paragraph_format.space_after=Pt(4);normal.paragraph_format.widow_control=True
normal.paragraph_format.keep_with_next=False
for name,size in [('Title',22),('Subtitle',12),('Heading 1',14),('Heading 2',12),('Heading 3',11.5)]:
    st=doc.styles[name];st.font.size=Pt(size);st.font.bold=name!='Subtitle'
    st.paragraph_format.space_before=Pt(6 if name!='Title' else 0);st.paragraph_format.space_after=Pt(6)
    st.paragraph_format.keep_with_next=True;st.paragraph_format.keep_together=True;st.paragraph_format.line_spacing=1.03
    st.font.color.rgb=RGBColor(0,0,0)
    st.font.italic=False

def p(text='',lead=None,size=None,after=4,bold=False):
    q=doc.add_paragraph();q.paragraph_format.space_after=Pt(after)
    if lead:run_style(q.add_run(clean(lead)+'  '),size,bold=True)
    run_style(q.add_run(clean(text)),size,bold=bold)
    return q
def h(text,level=1):
    q=doc.add_paragraph(clean(text),'Heading '+str(level))
    for r in q.runs:run_style(r,bold=True)
    return q
PAGES=[]
def page(key,title,level=1):
    if PAGES:doc.add_page_break()
    PAGES.append({'key':key,'title':title,'expected_page':len(PAGES)+1})
    if title:h(title,level)

def table(headers,rows,widths,font=10):
    t=doc.add_table(rows=1,cols=len(headers));t.alignment=WD_TABLE_ALIGNMENT.CENTER;t.autofit=False
    for col,w in zip(t.columns,widths):col.width=Inches(w)
    borders=OxmlElement('w:tblBorders')
    for side in ['top','left','bottom','right','insideH','insideV']:
        e=OxmlElement('w:'+side)
        for k,v in [('val','single'),('sz','5'),('color','D9D9D9')]:e.set(qn('w:'+k),v)
        borders.append(e)
    t._tbl.tblPr.append(borders)
    for _ in rows:t.add_row()
    for i,row in enumerate(t.rows):
        trp=row._tr.get_or_add_trPr();trp.append(OxmlElement('w:cantSplit'))
        if i==0:trp.append(OxmlElement('w:tblHeader'))
        vals=headers if i==0 else rows[i-1]
        for j,(cell,txt) in enumerate(zip(row.cells,vals)):
            cell.width=Inches(widths[j]);cell.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
            cp=cell._tc.get_or_add_tcPr();m=OxmlElement('w:tcMar')
            for side,val in [('top','64'),('bottom','64'),('left','80'),('right','80')]:
                e=OxmlElement('w:'+side);e.set(qn('w:w'),val);e.set(qn('w:type'),'dxa');m.append(e)
            cp.append(m)
            if i==0:
                sh=OxmlElement('w:shd');sh.set(qn('w:fill'),'E8EEF5');cp.append(sh)
            q=cell.paragraphs[0];q.paragraph_format.space_before=Pt(0);q.paragraph_format.space_after=Pt(0)
            q.paragraph_format.line_spacing=1.04;q.paragraph_format.keep_with_next=False
            q.alignment=WD_ALIGN_PARAGRAPH.CENTER if i==0 or j==0 else WD_ALIGN_PARAGRAPH.LEFT
            run_style(q.add_run(clean(txt)),font,bold=i==0)
    q=doc.add_paragraph();q.paragraph_format.space_after=Pt(0);q.paragraph_format.line_spacing=Pt(3);q.paragraph_format.space_before=Pt(0)
    return t

def image(folder,key,width,caption,note=None):
    q=doc.add_paragraph();q.paragraph_format.space_after=Pt(2);q.paragraph_format.keep_with_next=True;q.alignment=WD_ALIGN_PARAGRAPH.CENTER
    q.add_run().add_picture(str(PKG/folder/(key+'.png')),width=Inches(width))
    c=p(caption,size=10,after=4);c.alignment=WD_ALIGN_PARAGRAPH.CENTER
    if note:p(note,size=10,after=6)

def detail(uid):
    case=next(c for c in CASES if c['id']==uid);d=DETAILS[uid]
    h(uid+' '+case['name'],3)
    p(d['trigger'],lead='触发',size=10.5,after=2)
    p(d['pre'],lead='前置条件',size=10.5,after=3)
    for i,s in enumerate(d['steps'],1):p(f'{i}. {s}',size=10.5,after=2)
    for s in d['alt']:p(s,size=10.5,after=2)
    p(d['post'],lead='后置条件',size=10.5,after=2)
    p(d['verify'],lead='验收关联',size=10,after=7)

def add_field(paragraph,name):
    field=OxmlElement('w:fldSimple');field.set(qn('w:instr'),name)
    rr=OxmlElement('w:r');tt=OxmlElement('w:t');tt.text='1';rr.append(tt);field.append(rr);paragraph._p.append(field)

# Running identification is useful in a multi-page specification.
header=sec.header.paragraphs[0];run_style(header.add_run('SkillPath 软件需求规格说明书    第31组'),9)
for footer in [sec.footer,sec.first_page_footer]:
    q=footer.paragraphs[0];q.alignment=WD_ALIGN_PARAGRAPH.CENTER
    run_style(q.add_run('第 '),9);add_field(q,'PAGE');run_style(q.add_run(' 页    共 '),9);add_field(q,'NUMPAGES');run_style(q.add_run(' 页'),9)

