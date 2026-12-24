"""Download the same delivered-order aggregates as the staff dashboard."""
from io import BytesIO

from fastapi import Response
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from reportlab.pdfgen.canvas import Canvas


def export_sales(report, extension, currency='GBP'):
    output = BytesIO()
    rows = [(row['month'], row['sales']) for row in report['months']]
    rows.append(('All time', report['sales']))
    title = 'Delivered sales by order month'
    if extension == 'xlsx':
        book = Workbook()
        sheet = book.active
        sheet.title = 'Delivered sales'
        sheet.append([title, f'Sales ({currency})'])
        sheet.column_dimensions['A'].width = 38
        sheet.column_dimensions['B'].width = 24
        sheet.freeze_panes = 'A2'
        for cell in sheet[1]:
            cell.font = Font(bold=True, color='FFFFFF')
            cell.fill = PatternFill('solid', fgColor='263D2E')
        for label, amount in rows:
            sheet.append([label, amount])
            sheet.cell(sheet.max_row, 2).number_format = '#,##0.00'
        book.save(output)
        mime = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    else:
        pdf = Canvas(output, pagesize=(595, 842))
        pdf.setTitle(title)
        pdf.setFillColorRGB(.15, .24, .18)
        pdf.setFont('Helvetica-Bold', 20)
        pdf.drawString(48, 770, 'Retail Studio')
        pdf.setFont('Helvetica', 13)
        pdf.drawString(48, 720, title)
        pdf.drawRightString(547, 720, f'Sales ({currency})')
        for i, (label, amount) in enumerate(rows):
            y = 680 - i * 36
            if label == 'All time':
                pdf.line(48, y + 22, 547, y + 22)
                pdf.setFont('Helvetica-Bold', 13)
            pdf.drawString(48, y, label)
            pdf.drawRightString(547, y, f'{amount:,.2f}')
        pdf.save()
        mime = 'application/pdf'
    return Response(output.getvalue(), media_type=mime, headers={
        'Content-Disposition': f'attachment; filename="delivered-sales.{extension}"',
        'Cache-Control': 'private, no-store',
    })
