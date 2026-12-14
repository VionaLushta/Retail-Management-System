const statuses = {
  unconfirmed: 'Payment unconfirmed', collected: 'Cash collected', failed: 'Cash collection failed',
};

export function statusLabel(value, fallback = '—') {
  return statuses[value] ?? (value ? value[0].toUpperCase() + value.slice(1) : fallback);
}

export function invoiceMoney(value, currency) {
  const [whole, fraction = ''] = String(value).split('.');
  const grouping = new Intl.NumberFormat('en-GB').format(BigInt(whole));
  const sign = whole === '-0' ? '-' : '';
  return currency + ' ' + sign + grouping + '.' + fraction.padEnd(2, '0');
}

export function invoicePresentation(invoice) {
  const { billing, currency } = invoice;
  const money = value => invoiceMoney(value, currency);
  return {
    number: invoice.invoice_no,
    metadata: [
      ['Order', invoice.order_id ? '#' + invoice.order_id : 'Historical invoice'],
      ['Invoice date', invoice.invoice_date.slice(0, 10)],
      ['Order status', statusLabel(invoice.order_status, 'Unavailable')],
      ['Payment status', statusLabel(invoice.payment_status)],
    ],
    billing: billing ? [billing.name, billing.address, billing.city, billing.postal_code, billing.country].filter(Boolean) : [],
    columns: ['Product', 'Quantity', 'Unit price', 'Line total'],
    lines: invoice.items.map(line => ({
      id: line.invoice_item_id,
      cells: [line.description ? line.description + ' · ' + line.stock_code : line.stock_code,
        String(line.quantity), money(line.unit_price), money(line.line_total)],
    })),
    total: money(invoice.total),
    notice: 'Non-fiscal billing document.',
  };
}
