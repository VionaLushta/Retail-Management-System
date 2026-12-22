"""Revenue report export using the same daily rows as the dashboard."""
import csv
from io import BytesIO, StringIO

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

HEADERS = ('Date', 'Gross sales (GBP)', 'Purchase invoices', 'Units')


LIVE_HEADERS = ('Date (UTC)', 'Currency', 'Order value', 'Orders', 'Units', 'Cancelled', 'Returned', 'Restocked')


def export_report(rows, file_format, *, source='historical', period=None):
    historical = source == 'historical'
    headers = HEADERS if historical else LIVE_HEADERS
    records = ([tuple(row[key] for key in ('date','sales_gbp','invoices','units')) for row in rows]
               if historical else
               [tuple(row[key] for key in ('date','currency','order_value','invoices','units','cancelled')) + (row.get('returned_units'),row.get('restocked_units')) for row in rows])
    title = 'Historical purchase sales' if historical else 'Live Retail Studio orders'
    notes = ('Online Retail invoices. Positive-price purchase lines, excluding returns and cancellations.'
             if historical else 'Retail Studio orders by UTC order date and native currency. Cancelled orders are excluded from value and units.')
    if file_format == 'pdf':
        return pdf_report(title, notes, headers, records, period), 'application/pdf'
    if file_format == 'csv':
        output = StringIO(newline='')
        writer = csv.writer(output)
        writer.writerow(headers)
        writer.writerows(records)
        return output.getvalue().encode('utf-8-sig'), 'text/csv'
    book = Workbook()
    sheet = book.active
    sheet.title = 'Historical sales' if historical else 'Live orders'
    sheet.append(headers)
    for record in records:
        sheet.append(record)
    sheet.freeze_panes = 'B2'
    sheet.auto_filter.ref = sheet.dimensions
    for cell in sheet[1]:
        cell.fill = PatternFill('solid', fgColor='12243B')
        cell.font = Font(color='FFFFFF', bold=True)
    for column, width in zip('ABCDEFGH'[:len(headers)], (19, 23, 23, 16, 16, 16, 16, 16)[:len(headers)], strict=True):
        sheet.column_dimensions[column].width = width
    for cell in sheet['B' if historical else 'C'][1:]:
        cell.number_format = '#,##0.00'
    about = book.create_sheet('About')
    about.column_dimensions['A'].width = 105
    about.append([notes])
    output = BytesIO()
    book.save(output)
    return output.getvalue(), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


def pdf_report(title, notes, headers, records, period):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

    output = BytesIO()
    ink = colors.HexColor('#12243B')
    teal = colors.HexColor('#14665E')
    headings = ParagraphStyle('Title', fontName='Helvetica-Bold', fontSize=22, leading=26, textColor=ink)
    body = ParagraphStyle('Body', fontName='Helvetica', fontSize=10, leading=15, textColor=ink)
    date_line = f"{period['start']} to {period['end']}" if period else 'No matching period'
    content = [Paragraph(title, headings), Spacer(1,8), Paragraph(date_line, body),
               Paragraph(notes, body), Spacer(1,16)]
    if not records:
        content.append(Paragraph('No rows in this period.', body))
    else:
        rows = [headers, *[[f'{value:,.2f}' if hasattr(value,'as_tuple') else '' if value is None else str(value)
                            for value in record] for record in records]]
        widths = ([120,140,115,110] if len(headers)==4 else [78,54,70,53,48,56,60,65])
        table = LongTable(rows, colWidths=widths, repeatRows=1, hAlign='LEFT')
        table.setStyle(TableStyle([
            ('BACKGROUND',(0,0),(-1,0),ink), ('TEXTCOLOR',(0,0),(-1,0),colors.white),
            ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'), ('FONTSIZE',(0,0),(-1,-1),9),
            ('BOTTOMPADDING',(0,0),(-1,-1),6), ('TOPPADDING',(0,0),(-1,-1),6),
            ('ALIGN',(1,1),(-1,-1),'RIGHT'), ('ROWBACKGROUNDS',(0,1),(-1,-1),
              [colors.white,colors.HexColor('#F0F7F5')]),
        ]))
        content.append(table)

    def footer(canvas, doc):
        canvas.setFillColor(teal)
        canvas.setFont('Helvetica',9)
        canvas.drawString(doc.leftMargin,29,'Retail Studio | AI & Business Intelligence')
        canvas.drawRightString(A4[0]-doc.rightMargin,29,f'Page {doc.page}')

    document = SimpleDocTemplate(output,pagesize=A4,rightMargin=48,leftMargin=48,
                                 topMargin=48,bottomMargin=49,title=title,author='Retail Studio')
    document.build(content,onFirstPage=footer,onLaterPages=footer)
    return output.getvalue()