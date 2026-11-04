"""Print the generated team memo on A4. Optional dependency: reportlab."""
import os
from pathlib import Path
import re
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph, Table, TableStyle

ROOT = Path(__file__).resolve().parents[1]
INK = colors.HexColor('#192d29')
GREEN = colors.HexColor('#145d49')
LINE = colors.HexColor('#b9ccc4')


def load_fonts():
    candidates = [
        ('/System/Library/Fonts/Supplemental/Arial.ttf','/System/Library/Fonts/Supplemental/Arial Bold.ttf'),
        ('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf','/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'),
        ('C:/Windows/Fonts/arial.ttf','C:/Windows/Fonts/arialbd.ttf')]
    if os.environ.get('MP_REGULAR_FONT') and os.environ.get('MP_BOLD_FONT'):
        candidates.insert(0,(os.environ['MP_REGULAR_FONT'],os.environ['MP_BOLD_FONT']))
    for regular, bold in candidates:
        if Path(regular).exists() and Path(bold).exists():
            pdfmetrics.registerFont(TTFont('Memo',regular))
            pdfmetrics.registerFont(TTFont('MemoBold',bold))
            pdfmetrics.registerFontFamily('Memo',normal='Memo',bold='MemoBold')
            return
    raise RuntimeError('Set MP_REGULAR_FONT and MP_BOLD_FONT to Cyrillic TTF fonts')


def paragraph(text, size=11.1, bold=False, align=0):
    text = re.sub(r'(?<=\d) (?=\d{3}\b)', '\u00a0', text)
    text = re.sub(r'\*\*(.+?)\*\*',r'<b>\1</b>',escape(text.replace(" ₽"," руб.")))
    return Paragraph(text,ParagraphStyle('text',fontName='MemoBold' if bold else 'Memo',
                                         fontSize=size,leading=size*1.34,textColor=INK,alignment=align))


def tabulate(lines, width):
    data = [[v.strip() for v in row.strip('|').split('|')] for row in lines if not row.startswith('|---')]
    cells = [[paragraph(cell,9.7,idx==0,TA_RIGHT if col else 0) for col,cell in enumerate(row)]
             for idx,row in enumerate(data)]
    ratios = (.36,.16,.19,.16,.13) if data[0][0]=='Аудитория' else (.29,.20,.18,.15,.18)
    grid = Table(cells,colWidths=[width*r for r in ratios])
    grid.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#e4f0e9')),
        ('LINEBELOW',(0,-1),(-1,-1),.6,LINE),('LINEBELOW',(0,0),(-1,-2),.25,LINE),
        ('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LEFTPADDING',(0,0),(-1,-1),5),
        ('RIGHTPADDING',(0,0),(-1,-1),5),('TOPPADDING',(0,0),(-1,-1),4),
        ('BOTTOMPADDING',(0,0),(-1,-1),4)]))
    return grid


def main():
    load_fonts()
    target = ROOT/'docs/product_decision.pdf'
    blocks = (ROOT/'docs/product_decision.md').read_text().strip().split('\n\n')
    title = blocks.pop(0).removeprefix('# ')
    w,h = A4
    left, width = 38,w-76
    pdf = Canvas(str(target),pagesize=A4)
    pdf.setTitle(title)
    pdf.setAuthor('MarketPulse')
    pdf.setFillColor(GREEN); pdf.setFont('MemoBold',10)
    pdf.drawString(left,h-33,'MarketPulse   /   Продуктовая аналитика')
    pdf.setFont('Memo',9); pdf.drawRightString(w-left,h-33,'Решение о пилоте')
    pdf.setStrokeColor(LINE); pdf.line(left,h-42,w-left,h-42)
    y = h-54
    for obj, gap in [(paragraph(title,19,True),10)]+[
            (tabulate(block.splitlines(),width),10) if block.startswith('|') else (paragraph(block),9)
            for block in blocks if not block.startswith('[')]:
        _,height = obj.wrap(width,y)
        y -= height
        if y<43:
            raise ValueError('The memo no longer fits on one page')
        obj.drawOn(pdf,left,y)
        y -= gap
    pdf.line(left,35,w-left,35)
    pdf.setFillColor(GREEN); pdf.setFont('Memo',8.2)
    pdf.drawString(left,22,'Retailrocket  /  май – сентябрь 2015  /  учебный сценарий')
    pdf.drawRightString(w-left,22,'1 / 1')
    pdf.showPage()
    pdf.save()


if __name__=='__main__':
    main()
