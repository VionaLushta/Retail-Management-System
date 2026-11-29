"""Shared, self-contained HTML layout for notification emails."""
from html import escape


def render_email(title, paragraphs, *, action=None, items=(), total=None):
    content = ''.join(f'<p style="margin:0 0 14px">{escape(line)}</p>' for line in paragraphs)
    if items:
        content += '<h2 style="font-size:18px;margin:24px 0 8px">Produktet</h2>'
        content += '<ul style="padding-left:22px;margin:0 0 18px">'
        content += ''.join(f'<li style="margin-bottom:6px">{escape(item)}</li>' for item in items)
        content += '</ul>'
    if total is not None:
        content += f'<p style="margin:0 0 14px"><strong>{escape(total)}</strong></p>'
    if action is not None:
        label, url = action
        content += (f'<p style="margin:22px 0 0"><a href="{escape(url, quote=True)}" '
                    'style="display:inline-block;padding:12px 18px;background:#2454a4;'
                    f'color:#fff;text-decoration:none;border-radius:6px">{escape(label)}</a></p>')
    return (
        '<!doctype html><html lang="sq"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1"></head>'
        '<body style="margin:0;background:#f5f7fb;color:#18243a;font-family:Arial,sans-serif;'
        'font-size:16px;line-height:1.55">'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" '
        'style="width:100%;max-width:600px;margin:0 auto;background:#fff">'
        '<tr><td style="background:#18243a;color:#fff;padding:18px 20px;font-weight:bold">'
        'Retail Management System</td></tr>'
        '<tr><td style="padding:24px 20px;overflow-wrap:anywhere">'
        f'<h1 style="font-size:24px;line-height:1.25;margin:0 0 18px">{escape(title)}</h1>{content}'
        '</td></tr></table></body></html>'
    )
