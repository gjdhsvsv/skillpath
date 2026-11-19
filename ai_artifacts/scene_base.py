from pathlib import Path
from html import escape
import json, math, os
import xml.etree.ElementTree as ET
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.colors import HexColor
import fitz

ROOT=Path(os.environ.get('SKILLPATH_WORK_DIR',Path(__file__).resolve().parent))
PKG=ROOT/'package'
ROOT.joinpath('qa').mkdir(parents=True,exist_ok=True)
FONT='/usr/local/share/fonts/skillpath-srs/DroidSansFallback.ttf'
if not Path(FONT).exists():
    FONT=str(ROOT/'qa/DroidSansFallback.ttf')
    Path(FONT).write_bytes(fitz.Font('china-s').buffer)
pdfmetrics.registerFont(TTFont('CJK',FONT))
NAVY='#17324D'; BLUE='#2563EB'; INK='#172A3D'; MUTED='#63758A'; BORDER='#D8E1EC'; PALE='#EEF4FF'

class Scene:
    def __init__(self,key,title,w,h,folder):
        self.key=key; self.title=title; self.w=w; self.h=h; self.folder=folder
        self.svg=[]; self.cells=[]; self.nodes={}; self.edges=[]; self.text_bounds=[]
        self.tmp=ROOT/'qa'/f'{key}.pdf'
        self.c=canvas.Canvas(str(self.tmp),pagesize=(w,h))
        self.c.setFillColor(HexColor('#FFFFFF'));self.c.rect(0,0,w,h,fill=1,stroke=0)
        self.rect(0,0,w,h,fill='#FFFFFF',stroke='none')
    def rect(self,x,y,w,h,fill='#FFFFFF',stroke=BORDER,r=0):
        self.svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" stroke="{stroke}"/>')
        self.c.setFillColor(HexColor(fill));self.c.setStrokeColor(HexColor(stroke if stroke!='none' else fill));self.c.setLineWidth(1)
        if r:self.c.roundRect(x,self.h-y-h,w,h,r,fill=1,stroke=stroke!='none')
        else:self.c.rect(x,self.h-y-h,w,h,fill=1,stroke=stroke!='none')
    def line(self,points,color=MUTED,width=2,dash=False,arrow=False):
        pts=' '.join(f'{x},{y}' for x,y in points)
        self.svg.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="{width}"'+(' stroke-dasharray="8 6"' if dash else '')+'/>' )
        self.c.setStrokeColor(HexColor(color));self.c.setLineWidth(width);self.c.setDash([8,6] if dash else [])
        p=self.c.beginPath();p.moveTo(points[0][0],self.h-points[0][1])
        for x,y in points[1:]:p.lineTo(x,self.h-y)
        self.c.drawPath(p);self.c.setDash([])
        if arrow:
            x,y=points[-1]; px,py=points[-2]; a=math.atan2(y-py,x-px)
            tri=[(x,y),(x-13*math.cos(a-.42),y-13*math.sin(a-.42)),(x-13*math.cos(a+.42),y-13*math.sin(a+.42))]
            self.polygon(tri,color,color)
    def polygon(self,points,fill='#FFFFFF',stroke=INK):
        self.svg.append('<polygon points="'+' '.join(f'{x},{y}' for x,y in points)+f'" fill="{fill}" stroke="{stroke}" stroke-width="2"/>')
        self.c.setFillColor(HexColor(fill));self.c.setStrokeColor(HexColor(stroke));self.c.setLineWidth(2)
        p=self.c.beginPath();p.moveTo(points[0][0],self.h-points[0][1])
        for x,y in points[1:]:p.lineTo(x,self.h-y)
        p.close();self.c.drawPath(p,stroke=1,fill=1)
    def ellipse(self,x,y,w,h,fill='#FFFFFF',stroke=INK):
        self.svg.append(f'<ellipse cx="{x+w/2}" cy="{y+h/2}" rx="{w/2}" ry="{h/2}" fill="{fill}" stroke="{stroke}" stroke-width="2"/>')
        self.c.setFillColor(HexColor(fill));self.c.setStrokeColor(HexColor(stroke));self.c.setLineWidth(2);self.c.ellipse(x,self.h-y-h,x+w,self.h-y,fill=1,stroke=1)
    def text(self,x,y,text,size=24,color=INK,width=None,center=False,line_h=None):
        text=str(text).replace('\u2013','-').replace('\u2014','-').replace('\u2011','-')
        line_h=line_h or size*1.32
        lines=[]
        for raw in str(text).split('\n'):
            if not width:lines.append(raw);continue
            current=''
            for ch in raw:
                if current and pdfmetrics.stringWidth(current+ch,'CJK',size)>width:
                    lines.append(current);current=ch
                else:current+=ch
            lines.append(current)
        for i,line in enumerate(lines):
            yy=y+i*line_h
            measured=pdfmetrics.stringWidth(line,'CJK',size)
            xx=x-measured/2 if center else x
            self.text_bounds.append([round(xx,2),round(yy,2),round(measured,2),round(size*1.15,2),line])
            self.svg.append(f'<text x="{x}" y="{yy+size*.86}" font-size="{size}" fill="{color}"'+(' text-anchor="middle"' if center else '')+' xml:space="preserve">'+escape(line)+'</text>')
            self.c.setFillColor(HexColor(color));self.c.setFont('CJK',size);self.c.drawString(xx,self.h-yy-size*.86,line)
        return len(lines)*line_h
    def node(self,key,x,y,w,h,label,shape='rect',fill=PALE,size=25):
        self.nodes[key]=[x,y,w,h]
        if shape=='diamond':self.polygon([(x+w/2,y),(x+w,y+h/2),(x+w/2,y+h),(x,y+h/2)],fill,BLUE)
        elif shape=='ellipse':self.ellipse(x,y,w,h,fill,BLUE)
        else:self.rect(x,y,w,h,fill=fill,stroke=BLUE,r=12)
        lines=label.split('\n'); yy=y+(h-len(lines)*size*1.32)/2
        self.text(x+w/2,yy,label,size,center=True)
        self.cells.append({'id':key,'x':x,'y':y,'w':w,'h':h,'label':label,'shape':shape,'fill':fill})
    def actor(self,key,x,y,label):
        self.ellipse(x+25,y,50,50,stroke=INK)
        self.line([(x+50,y+50),(x+50,y+130)],INK,3)
        self.line([(x,y+85),(x+100,y+85)],INK,3)
        self.line([(x+50,y+130),(x+10,y+185)],INK,3)
        self.line([(x+50,y+130),(x+90,y+185)],INK,3)
        self.text(x+50,y+200,label,25,center=True)
        self.nodes[key]=[x,y,100,185]
        self.cells.append({'id':key,'x':x,'y':y,'w':100,'h':185,'label':label,'shape':'actor','fill':'#FFFFFF'})
    def edge(self,a,b,points,label='',label_xy=None,arrow=True):
        self.line(points,arrow=arrow)
        if label:self.text(*(label_xy or points[len(points)//2]),label,21,color=MUTED)
        self.edges.append({'a':a,'b':b,'points':points,'label':label,'arrow':arrow})
    def lanes(self,labels):
        self.lane_labels=labels
        lane_w=self.w/len(labels)
        for i,label in enumerate(labels):
            self.rect(i*lane_w,0,lane_w,60,fill='#EAF0F7',stroke=BORDER)
            self.text(i*lane_w+lane_w/2,17,label,27,center=True)
            if i:self.line([(i*lane_w,60),(i*lane_w,self.h)],BORDER,1,dash=True)
    def save(self):
        out=PKG/self.folder;out.mkdir(parents=True,exist_ok=True)
        svg=f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" viewBox="0 0 {self.w} {self.h}"><style>text{{font-family:"Droid Sans Fallback","Microsoft YaHei",SimSun,sans-serif}}</style>'+''.join(self.svg)+'</svg>'
        (out/f'{self.key}.svg').write_text(svg,encoding='utf-8')
        self.c.showPage();self.c.save()
        pdf=fitz.open(self.tmp);pdf[0].get_pixmap(matrix=fitz.Matrix(1.6,1.6),alpha=False).save(out/f'{self.key}.png')
        pdf.close()
        overflow=[b for b in self.text_bounds if b[0]<-1 or b[1]<-1 or b[0]+b[2]>self.w+1 or b[1]+b[3]>self.h+1]
        if overflow:raise ValueError((self.key,'text outside canvas',overflow))
        return {'key':self.key,'title':self.title,'width':self.w,'height':self.h,'folder':self.folder,'text_items':len(self.text_bounds)}

