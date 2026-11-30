export const roles = {
  super_admin: { title: 'Super Admin', home: '/app/overview', pages: ['overview','products','customers','invoices','users','reports'] },
  supervisor: { title: 'Awaiting role assignment', home: '/unauthorized', pages: [] },
  logistics_manager: { title: 'Logistics Manager', home: '/logistics-manager', pages: [] },
  payment_admin: { title: 'Expense Manager', home: '/app/invoices', pages: ['invoices'] },
  customer: { title: 'Customer', home: '/store', pages: [] },
};
export const assignableRoles = ['customer', 'logistics_manager', 'super_admin'];

export function allowed(role, page) {
  return Object.hasOwn(roles, role) && roles[role].pages.includes(page);
}
export const unavailable = 'Unavailable: no approved backend endpoint. No database changes will be made.';
export function money(value, currency = 'GBP') {
  if (value === null || value === undefined || value === '') return 'Price unavailable';
  return new Intl.NumberFormat('en-GB', { style: 'currency', currency, maximumFractionDigits:6 }).format(Number(value));
}
export const storefrontMoney = value => money(value, 'EUR');
export function cartCompatiblePrice(value) {
  return /^\d+(\.\d{1,2})?$/.test(String(value)) && Number(value)>0;
}
// Decimal strings are converted to integer pence, never summed as floats.
export function pence(value) {
  if (!/^\d+(\.\d{1,2})?$/.test(String(value))) throw new Error('Invalid price');
  const [whole, fraction = ''] = String(value).split('.');
  const result = Number(whole) * 100 + Number(fraction.padEnd(2, '0'));
  if (!Number.isSafeInteger(result)) throw new Error('Price out of range');
  return result;
}
export function cartTotal(items) {
  return items.reduce((total, item) => {
    if (!Number.isInteger(item.quantity) || item.quantity < 1 || item.quantity > 99) throw new Error('Invalid quantity');
    const next = total + pence(item.product.current_price) * item.quantity;
    if (!Number.isSafeInteger(next)) throw new Error('Cart out of range');
    return next;
  }, 0);
}
