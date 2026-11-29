// Full product catalog: public Online Retail source rows; all customers/sales/users below are synthetic.
import sourceCatalog from './dataset-products.json';
import { productCanBeOrdered } from '../services/policy';
import { imageFor, productName } from '../services/product-images';
if (sourceCatalog.format !== 'online-retail-product-preview-v1') throw new Error('Unsupported source catalog.');
export const products = sourceCatalog.rows.map(([stock_code,description,current_price,source_row_number],i) => ({
  product_id:i+1,stock_code,description,current_price,source_row_number,
  origin_country:null,is_active:false,price_basis:current_price===null ? 'unavailable' : 'historical_source_row',
}));
export const customers = Array.from({ length: 6 }, (_, i) => ({ customer_id: i + 1,
  original_customer_id: `DEMO-${i + 1}`, first_name: 'Sample', last_name: `Customer ${i + 1}`,
  email: `customer${i + 1}@example.invalid`, phone: null, country: ['United Kingdom','Germany','France'][i % 3] }));
export const invoices = Array.from({ length: 18 }, (_, i) => ({ invoice_id: i + 1,
  invoice_no: `DEMO-${String(i + 1).padStart(4, '0')}`, invoice_date: `2026-${String(i % 6 + 1).padStart(2, '0')}-12T10:00:00`,
  customer: customers[i % 6], total: (Number(products[i % 8].current_price) * (i % 3 + 1)).toFixed(2),
  items: [{ invoice_item_id: i + 1, product: products[i % 8], quantity: i % 3 + 1,
    unit_price: products[i % 8].current_price, line_total: (Number(products[i % 8].current_price) * (i % 3 + 1)).toFixed(2) }] }));
export const expenses = [
  { id: 1, title: 'Sample studio rent', category: 'Premises', amount: '850.00', date: '2026-06-01', note: 'Synthetic monthly fixture' },
  { id: 2, title: 'Sample delivery supplies', category: 'Logistics', amount: '125.50', date: '2026-06-05', note: '' },
  { id: 3, title: 'Sample software plan', category: 'Software', amount: '49.00', date: '2026-05-10', note: '' },
  { id: 4, title: 'Sample packaging', category: 'Logistics', amount: '95.25', date: '2026-04-20', note: '' },
];
export const users = ['super_admin','supervisor','payment_admin','customer'].map((role, i) => ({ user_id: i + 1,
  first_name: 'Demo', last_name: `Member ${i + 1}`, email: `${role}@example.invalid`, role, is_active: i !== 2 }));
export function demoUser(role) {
  return { user_id: 1, first_name: 'Demo', last_name: 'Operator', email: 'demo@example.invalid', role, is_active: true };
}
export function createDemoApi() {
  const collections = { products, 'catalog/products': products, customers, invoices, users,
    'my/invoices': invoices.filter(row => row.customer.customer_id === 1) };
  return {
    async list(resource, { page = 1, search = '', availableOnly = false,
      catalogStatus, status, role, country, year, sort, direction = 'asc' } = {}) {
      const data = collections[resource];
      if (!data) throw new Error('Demo resource unavailable');
      const catalog = resource === 'catalog/products';
      const query = search.toLowerCase();
      const found = data.filter(row => (!catalog || !availableOnly || productCanBeOrdered({ ...row, is_active: true })) &&
        (!status || status === 'all' || row.is_active === (status === 'active')) &&
        (!role || role === 'all' || row.role === role) && (!catalogStatus || row.is_active === (catalogStatus === 'active')) &&
        (!country || row.country?.toLowerCase() === country.toLowerCase()) &&
        (!year || row.invoice_date?.slice(0, 4) === String(year)) &&
        (JSON.stringify(row).toLowerCase().includes(query) ||
          (catalog && productName(row).toLowerCase().includes(query))));
      if (resource === 'catalog/products') {
        found.sort((a, b) => Number(Boolean(imageFor(b))) - Number(Boolean(imageFor(a))));
      }
      if (sort) found.sort((a, b) => {
        if (a[sort] == null || b[sort] == null) return Number(a[sort] == null) - Number(b[sort] == null);
        const comparison = ['current_price', 'total'].includes(sort)
          ? Number(a[sort]) - Number(b[sort]) : String(a[sort]).localeCompare(String(b[sort]));
        return direction === 'desc' ? -comparison : comparison;
      });
      return { items: found.slice((page - 1) * 12, page * 12), total: found.length, page, page_size: 12 };
    },
    async detail(resource, id) {
      const key = { products: 'product_id', 'catalog/products': 'product_id', customers: 'customer_id', invoices: 'invoice_id' }[resource];
      const row = collections[resource]?.find(row => row[key] === Number(id));
      if (!row) throw new Error('Demo record not found');
      return row;
    },
  };
}
