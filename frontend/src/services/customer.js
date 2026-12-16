import names from './customer-names.json';

export function customerName(row) {
  return [row.first_name, row.last_name].map(part => part?.trim()).filter(Boolean).join(' ');
}

export function customerLabel(row) {
  return customerName(row) || sampleContact(row).name;
}

export function customerEmail(row) {
  return row.email?.trim() || (!customerName(row) ? sampleContact(row).email : '');
}

// Presentation only. Never attach sample contact details to a customer record.
export function sampleContact(row) {
  const id = Number(row.customer_id);
  const given = names.first[id % names.first.length];
  const family = names.last[(id * 7) % names.last.length];
  return {
    name: `${given} ${family}`,
    email: `${given}.${family}.${id}@example.invalid`.toLowerCase(),
  };
}
