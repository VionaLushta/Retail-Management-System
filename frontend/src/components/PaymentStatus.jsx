import React from 'react';
import { Badge } from './UI';

const recorded = new Map([
  ['completed', 'Paid'], ['paid', 'Paid'], ['pending', 'Pending'],
  ['cancelled', 'Cancelled'], ['failed', 'Failed'], ['refunded', 'Refunded'],
]);

export function paymentLabel(invoice) {
  if (invoice.payment_status != null) {
    return recorded.get(invoice.payment_status) ?? 'Unverified';
  }
  if (/^WEB-/i.test(invoice.invoice_no)) return 'Unverified';
  // The source dataset uses a C prefix for cancellations, not proof of a refund.
  if (/^C/i.test(invoice.invoice_no)) return 'Cancelled';
  const total = Number(invoice.total);
  if (!String(invoice.total ?? '').trim() || !Number.isFinite(total)) return 'Unverified';
  if (total === 0) return 'No payment due';
  if (total < 0) return 'Credit';
  if (!Number.isSafeInteger(invoice.invoice_id)) return 'Unverified';

  // Stable per invoice, independent of page order, role and browser session.
  const bucket = (invoice.invoice_id % 100) * 37 % 100;
  const sample = bucket < 80 ? 'Paid' : bucket < 95 ? 'Pending' : 'Failed';
  return `${sample} (demo)`;
}

export default function PaymentStatus({ invoice }) {
  const label = paymentLabel(invoice);
  const tone = label.startsWith('Paid') ? 'green' : /^(Pending|Failed)/.test(label) ? 'amber' : '';
  return <Badge tone={tone}>{label}</Badge>;
}
