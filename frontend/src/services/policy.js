export const roles = {
  super_admin: { title: 'Super Admin', home: '/admin', pages: ['overview','products','customers','invoices','users','inventory','orders','expenses','reports','intelligence','logistics'] },
  supervisor: { title: 'Read-Only Admin', home: '/app/products', pages: ['overview','products','customers','invoices','reports'] },
  expense_demo: { title: 'Expense Manager', home: '/app/overview', pages: ['overview','expenses','reports'] },
  expense_manager: { title: 'Expense Manager', home: '/expense-manager', pages: ['overview','expenses','reports'] },
  payment_admin: { title: 'Finance workspace', home: '/app/invoices', pages: ['invoices'] },
  logistics_manager: { title: 'Logistics Manager', home: '/logistics-manager', pages: [] },
  courier: { title: 'Courier', home: '/courier', pages: [] },
  customer: { title: 'Customer', home: '/store', pages: [] },
};
export const assignableRoles = ['customer', 'supervisor', 'payment_admin', 'logistics_manager', 'courier', 'expense_manager', 'super_admin'];
export function workspacePath(role, page = 'overview') {
  const home = roles[role].home;
  const base = ['super_admin', 'supervisor', 'payment_admin', 'expense_demo'].includes(role) ? '/app' : home;
  return page === 'overview' ? home : `${base}/${page}`;
}
export function allowed(role, page, demo = false) {
  if (role === 'expense_demo' && !demo) return false;
  return Object.hasOwn(roles, role) && roles[role].pages.includes(page);
}
export function superAdminReturn(path) {
  return typeof path === 'string' &&
    /^\/app\/(inventory(?:\/movements)?|intelligence|logistics|orders(?:\/[0-9]+)?)$/.test(path) ? path : null;
}
export const unavailable = 'Unavailable: no approved backend endpoint. No database changes will be made.';
export function money(value, currency = 'GBP') {
  if (value === null || value === undefined || value === '') return 'Price unavailable';
  return new Intl.NumberFormat('en-GB', { style: 'currency', currency, maximumFractionDigits:6 }).format(Number(value));
}
export function cartCompatiblePrice(value) {
  return /^\d+(\.\d{1,2})?$/.test(String(value)) && Number(value)>0;
}
export function productCanBeOrdered(product) {
  return Boolean(product?.is_active && product.stock_code !== 'D' &&
    product.stock_code !== 'POST' && orderQuantityLimit(product) > 0 && cartCompatiblePrice(product.current_price));
}

export function orderQuantityLimit(product) {
  return Math.min(99, product?.stock_quantity ?? 99);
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
