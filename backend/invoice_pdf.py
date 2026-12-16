"""Printable invoices with original line prices, without simulated payments."""
from io import BytesIO
from datetime import datetime
from xml.sax.saxutils import escape
from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, LongTable, TableStyle
from fastapi import Response


def download(row):
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=38, rightMargin=38,
                            topMargin=42, bottomMargin=48, title='Retail Studio invoice')
    style = getSampleStyleSheet()
    issued = datetime.fromisoformat(str(row['invoice_date']))
    status = row.get('payment_status') or ('cancelled' if row['invoice_no'].upper().startswith('C') else 'unverified')
    story = [Paragraph('Retail Studio', style['Title']),
             Paragraph('Invoice ' + escape(row['invoice_no']), style['Heading1']),
             Paragraph(f"{issued:%d %b %Y} &nbsp; | &nbsp; Payment: {escape(status.title())}", style['Normal']),
             Spacer(1, 18)]
    lines = [['Item', 'Qty', 'Unit (GBP)', 'Line (GBP)']]
    for line in row['items']:
        product = line['product']
        title = product['description'] or product['stock_code']
        lines.append([Paragraph(escape(title), style['Normal']), str(line['quantity']),
                      f"{line['unit_price']:,.2f}", f"{line['line_total']:,.2f}"])
    table = LongTable(lines, colWidths=[267, 52, 86, 110], repeatRows=1)
    table.setStyle(TableStyle([
        ('BACKGROUND',(0,0),(-1,0),HexColor('#244135')), ('TEXTCOLOR',(0,0),(-1,0),white),
        ('ALIGN',(1,0),(-1,-1),'RIGHT'), ('VALIGN',(0,0),(-1,-1),'MIDDLE'),
        ('ROWBACKGROUNDS',(0,1),(-1,-1),[white,HexColor('#f3f6ef')]),
        ('TOPPADDING',(0,0),(-1,-1),7), ('BOTTOMPADDING',(0,0),(-1,-1),7),
    ]))
    story.extend([table, Paragraph(f"Total GBP {row['total']:,.2f}", style['Heading2'])])
    doc.build(story)
    return Response(buf.getvalue(), media_type='application/pdf', headers={
        'Content-Disposition': f'attachment; filename="invoice-{int(row["invoice_id"])}.pdf"'})
