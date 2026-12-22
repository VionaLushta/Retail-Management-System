import test, { afterEach } from 'node:test';
import assert from 'node:assert/strict';
import React from 'react';
import { MemoryRouter } from 'react-router-dom';
import { createApi, ApiError } from '../src/services/api';
import { allowed, cartTotal, pence, money, cartCompatiblePrice, productCanBeOrdered } from '../src/services/policy';
import { createDemoApi, demoUser, products } from '../src/demo/fixtures';
import { AppProvider } from '../src/contexts/AppContext';
import AppRoutes from '../src/routes/AppRoutes';
import { localProxy } from '../vite.config';
import { imageFor, provenance } from '../src/services/product-images';
import { ProductArt } from '../src/components/UI';
import { paymentLabel } from '../src/components/PaymentStatus';
import { existsSync } from 'node:fs';
const { render, screen, fireEvent, waitFor, cleanup } = await import('@testing-library/react');
afterEach(() => { cleanup(); window.sessionStorage.clear(); });
const denied = async () => { throw new ApiError(401); };
const sampleApi = role => () => {
  const api = createDemoApi();
  return { ...api, me: async () => demoUser(role), async list(resource, options) {
    // The offline import has no active products. Supply one verified storefront item.
    if (resource === 'catalog/products' && options?.availableOnly) {
      const row = products.find(product => product.stock_code === '85123A');
      return {items: [{...row, is_active:true}], total: 1, page:1, page_size:12};
    }
    return api.list(resource, options);
  }};
};
function mount(path='/app/overview', apiFactory=sampleApi('super_admin')) {
  return render(<MemoryRouter initialEntries={[path]}><AppProvider apiFactory={apiFactory}><AppRoutes/></AppProvider></MemoryRouter>);
}
test('anonymous customers retain the same alias, email and source ID across views', async () => {
  const customer = Object.freeze({ customer_id: 1, original_customer_id: '16692', country: 'United Kingdom',
    first_name: null, last_name: null, email: null, phone: null });
  mount('/app/customers', () => ({ ...sampleApi('super_admin')(),
    list: async () => ({ items: [customer], total: 1 }), detail: async () => customer }));
  await screen.findByText('Oliver Meyer');
  const email = screen.getByText('oliver.meyer.1@example.invalid').textContent;
  assert.ok(screen.getByText('16692'));
  fireEvent.click(screen.getByRole('link', { name: /View record Oliver Meyer/ }));
  await screen.findByRole('heading', { name: 'Oliver Meyer' });
  assert.ok(screen.getByText(email));
  assert.ok(screen.getByText('16692'));
  assert.equal(screen.queryByText('Not provided'), null);
});
test('role boundaries match existing backend roles', () => {
  assert.equal(allowed('supervisor', 'users'), false);
  assert.equal(allowed('supervisor', 'products'), true);
  assert.equal(allowed('payment_admin', 'products'), false);
  assert.equal(allowed('payment_admin', 'invoices'), true);
  assert.equal(allowed('expense_demo', 'expenses'), false);
  assert.equal(allowed('customer', 'customers'), false);
  assert.equal(allowed('invented', 'overview'), false);
});
test('restocking restores ordering only when other catalog requirements are met', () => {
  const item = { stock_code: 'SKU1', is_active: true, current_price: '1.25' };
  assert.equal(productCanBeOrdered({ ...item, stock_quantity: 0 }), false);
  assert.equal(productCanBeOrdered({ ...item, stock_quantity: 1 }), true);
  assert.equal(productCanBeOrdered({ ...item, stock_quantity: 1, is_active: false }), false);
  assert.equal(productCanBeOrdered({ ...item, stock_quantity: 1, current_price: '0.00' }), false);
  assert.equal(productCanBeOrdered({ ...item, stock_quantity: 1, stock_code: 'POST' }), false);
});
test('inventory requests use the FastAPI filter names and omit inactive defaults', async () => {
  const requests = [];
  const api = createApi({ fetcher: async path => {
    const url = new URL(path, 'http://127.0.0.1');
    requests.push([url.pathname, Object.fromEntries(url.searchParams)]);
    return new Response(path.startsWith('/api/inventory/export') ? 'SKU\n' : '{"items":[]}');
  } });
  await api.list('inventory', { page: 1, pageSize: 25, search: ' ', stockStatus: '', sort: '', direction: '' });
  assert.deepEqual(requests.shift(), ['/api/inventory', { page: '1', page_size: '25' }]);
  for (const stockStatus of ['in_stock', 'low_stock', 'out_of_stock']) {
    const controls = { search: ' A&B ', stockStatus, sort: 'stock_quantity', direction: 'desc' };
    const filters = { search: 'A&B', stock_status: stockStatus, sort: 'stock_quantity', direction: 'desc' };
    await api.list('inventory', { ...controls, page: 2, pageSize: 50 });
    assert.deepEqual(requests.shift(), ['/api/inventory', { ...filters, page: '2', page_size: '50' }]);
    await api.exportInventory(controls);
    assert.deepEqual(requests.shift(), ['/api/inventory/export', filters]);
  }
});
test('integer-pence cart totals and quantity bounds',()=>{
  assert.equal(cartTotal([{product:{current_price:'0.10'},quantity:3},{product:{current_price:'0.20'},quantity:1}]),50);
  for(const price of ['-2','NaN','1.234','1e2'])assert.throws(()=>pence(price));
  assert.throws(()=>cartTotal([{product:{current_price:'1.00'},quantity:0}]));
  assert.throws(()=>cartTotal([{product:{current_price:'1.00'},quantity:100}]));
});
test('API enforces same-origin base and fixed resource allowlist',()=>{
  assert.throws(()=>createApi({base:'https://other.invalid'}));
  assert.throws(()=>createApi().list('users'));
  assert.throws(()=>createApi().detail('invoices','../users'));
});
test('API expiration is explicit and never falls back to fixtures',async()=>{
  let expired=0;
  const api=createApi({fetcher:async()=>({ok:false,status:401}),onExpired:()=>expired++});
  await assert.rejects(api.list('products'),error=>error.status===401);
  assert.equal(expired,1);
});
test('missing initial session and rejected sign-in do not announce expiration', async () => {
  let expired = 0;
  const api = createApi({ fetcher: async () => ({ ok: false, status: 401 }), onExpired: () => expired++ });
  await assert.rejects(api.me(), { status: 401 });
  await assert.rejects(api.login('test@example.invalid', 'synthetic'), {
    status: 401, message: 'Invalid email or password.',
  });
  assert.equal(expired, 0);
});
test('API ignores raw server error messages and protects credentials from responses',async()=>{
  const api=createApi({fetcher:async()=>({ok:false,status:503,json:async()=>({error:'DO_NOT_DISPLAY'})})});
  await assert.rejects(api.me(),error=>error instanceof ApiError && !error.message.includes('DO_NOT_DISPLAY'));
});
test('product details retry a transient failure once but respect cancellation and access errors', async () => {
  for (const status of [0, 503, 403, 404]) {
    let calls = 0;
    const api = createApi({ fetcher: async url => {
      assert.equal(url, '/api/products/12');
      calls++;
      if (!status) throw new TypeError('offline');
      return { ok: false, status };
    }});
    await assert.rejects(api.detail('products', 12), { status });
    assert.equal(calls, status === 0 || status === 503 ? 2 : 1);
  }
  const controller = new AbortController();
  let attempts = 0;
  const api = createApi({ fetcher: async () => {
    attempts++;
    controller.abort();
    return { ok: false, status: 503 };
  }});
  await assert.rejects(api.detail('products', 12, { signal: controller.signal }));
  assert.equal(attempts, 1);
});
test('login uses exact cookie-session contract and listing encodes search',async()=>{
  const calls=[];
  const api=createApi({fetcher:async(...args)=>{calls.push(args);return {ok:true,status:200,json:async()=>({})};}});
  await api.login('test@example.invalid','synthetic');await api.list('products',{page:2,search:'a&b'});
  assert.equal(calls[0][0],'/api/auth/login');assert.equal(calls[0][1].method,'POST');
  assert.equal(calls[0][1].credentials,'same-origin');assert.equal(calls[0][1].redirect,'error');
  assert.equal(new URL(calls[1][0],'http://127.0.0.1').searchParams.get('search'),'a&b');
});
test('proxy preserves host/origin and pins loopback backend',()=>{
  assert.equal(localProxy.target,'http://127.0.0.1:8000');assert.equal(localProxy.changeOrigin,false);
  assert.equal(localProxy.ws,false);assert.equal('rewrite' in localProxy,false);
});
test('demo API pagination and customer scope stay synthetic',async()=>{
  const api=createDemoApi();const page=await api.list('invoices',{page:2});
  assert.equal(page.items.length,6);assert.equal(page.total,18);
  const own=await api.list('my/invoices');assert.ok(own.items.every(i=>i.customer.customer_id===1));
});
test('super admin overview renders synthetic metrics without network',async()=>{
  mount();assert.ok(await screen.findByRole('heading',{name:'Business overview'}));
  await screen.findByText('Total invoices');
  assert.ok(screen.getByRole('link',{name:'Team Accounts'}));
});
test('read-only admin navigation excludes users and modifications',async()=>{
  mount('/app/products', sampleApi('supervisor'));
  assert.ok(await screen.findByText('WHITE HANGING HEART T-LIGHT HOLDER'));
  assert.equal(screen.queryByRole('link',{name:'Team Accounts'}),null);
  assert.equal(screen.queryByRole('button',{name:'Add record'}),null);
});
test('expense manager interface is distinct and cannot navigate business records',async()=>{
  mount('/app/invoices', sampleApi('payment_admin'));assert.ok(await screen.findByRole('heading',{name:'Invoices'}));
  assert.equal(screen.queryByRole('link',{name:'Products'}),null);
  assert.equal(screen.queryByRole('link',{name:'Expenses'}),null);
});
test('visitors land on the public store and direct checkout requires sign-in',async()=>{
  const guest = () => ({ me: denied, list: async resource => {
    assert.equal(resource, 'public/products');
    return {items:[],total:0};
  }});
  const home = mount('/', guest);
  await screen.findByRole('heading',{name:/Little things/});
  assert.equal(screen.queryByRole('heading',{name:'Choose your role'}), null);
  home.unmount();
  mount('/store/checkout', guest);
  await screen.findByRole('heading',{name:'Choose your role'});
});
test('customer lands in storefront without administrative sidebar',async()=>{
  mount('/store', sampleApi('customer'));assert.ok(await screen.findByRole('heading',{name:/Little things/}));
  await screen.findByText('WHITE HANGING HEART T-LIGHT HOLDER');
  assert.equal(screen.queryByRole('navigation',{name:'Workspace navigation'}),null);
  assert.ok(screen.getByRole('navigation',{name:'Store navigation'}));
});
test('cart quantities calculate correctly',async()=>{
  const apiFactory = () => {
    const api = sampleApi('customer')();
    return { ...api, detail: async (...args) => ({ ...await api.detail(...args), is_active: true }) };
  };
  mount('/store', apiFactory);fireEvent.click(await screen.findByRole('link',{name:/85123A/}));
  fireEvent.click(await screen.findByRole('button',{name:'Add to bag'}));
  fireEvent.click(screen.getByRole('link',{name:'View bag'}));
  fireEvent.click(screen.getByRole('button',{name:'Increase WHITE HANGING HEART T-LIGHT HOLDER'}));
  assert.ok(screen.getAllByText('£5.10').length>=1);
});
test('real API failure remains an error instead of displaying demo products',async()=>{
  const apiFactory=()=>({me:async()=>demoUser('super_admin'),list:async()=>{throw new ApiError(503);}});
  mount('/app/products',apiFactory);
  assert.ok(await screen.findByRole('alert'));assert.equal(screen.queryByText('WHITE HANGING HEART T-LIGHT HOLDER'),null);
});
test('guest sign-in preserves the bag and live checkout submits delivery details and card choice for the signed-in customer', async () => {
  const requests = [];
  const apiFactory = () => ({
    me: async () => { throw new ApiError(401); },
    login: async () => demoUser('customer'),
    detail: async () => ({ product_id: 444, stock_code: 'TEST', description: 'Test product', current_price: '7.77', is_active: true }),
    placeOrder: async body => {
      requests.push(body);
      return { order_id: '42', customer_id: '9', payment_method: 'card', total: '7.77', courier: 'albanian_courier' };
    },
  });
  mount('/store/products/444', apiFactory);
  fireEvent.click(await screen.findByRole('button', { name: 'Add to bag' }));
  fireEvent.click(screen.getByRole('link', { name: 'View bag' }));
  fireEvent.click(screen.getByRole('link', { name: 'Checkout' }));
  await screen.findByRole('heading', { name: 'Choose your role' });
  fireEvent.click(screen.getByRole('link', { name: 'Customer' }));
  fireEvent.change(await screen.findByLabelText('Email address'), { target: { value: 'guest@example.test' } });
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'A-strong-password' } });
  fireEvent.click(screen.getByRole('button', { name: 'Sign in securely' }));
  await screen.findByRole('heading', { name: 'Checkout' });
  assert.ok(screen.getByRole('heading', { name: 'Your shopping bag' }));
  const fields = {
    'First name': 'Test', 'Last name': 'Recipient', 'Delivery courier': 'albanian_courier',
    'Street address': '1 Test Street', City: 'Test City', 'Postal code': '10000',
    Country: 'Test Country', 'Phone number': '+383 44123456', 'Payment on delivery': 'card',
  };
  for (const [label, value] of Object.entries(fields)) {
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
  }
  assert.equal(screen.getByRole('button', { name: 'Place order' }).disabled, true);
  const mapUrl = new URL(screen.getByRole('link', { name: 'Check address in Google Maps' }).href);
  assert.equal(mapUrl.searchParams.get('query'), '1 Test Street, Test City, 10000, Test Country');
  fireEvent.click(screen.getByLabelText('Use this delivery address'));
  fireEvent.change(screen.getByLabelText('Street address'), { target: { value: '2 Test Street' } });
  assert.equal(screen.getByLabelText('Use this delivery address').checked, false);
  fireEvent.change(screen.getByLabelText('Street address'), { target: { value: fields['Street address'] } });
  fireEvent.click(screen.getByLabelText('Use this delivery address'));
  fireEvent.click(screen.getByRole('button', { name: 'Place order' }));
  assert.ok(await screen.findByText('Order #42 · Customer #9'));
  assert.ok(screen.getByRole('heading', { name: 'Your shopping bag' }));
  assert.ok(screen.getByRole('heading', { name: 'Order placed' }));
  assert.ok(screen.getByText('Courier · Albanian Courier'));
  assert.equal(requests.length, 1);
  const { request_id, ...body } = requests[0];
  assert.match(request_id, /^[a-f0-9-]{36}$/);
  assert.deepEqual(body, {
    address: fields['Street address'], city: fields.City, postal_code: fields['Postal code'],
    country: fields.Country, phone: fields['Phone number'], payment_method: 'card',
    items: [{ product_id: 444, unit_price: '7.77', quantity: 1 }],
    delivery: { first_name: 'Test', last_name: 'Recipient', courier: 'albanian_courier' },
  });
});
test('my order history shows the saved status and opens the matching order details', async () => {
  const order = { order_id: '42', user_id: '9', status: 'shipped', total: '5.00',
    created_at: '2026-11-28T12:00:00Z' };
  const apiFactory = () => ({
    me: async () => demoUser('customer'),
    list: async resource => {
      assert.equal(resource, 'my/orders');
      return { items: [order], total: 1 };
    },
    detail: async (resource, id) => {
      assert.equal(resource, 'my/orders');
      assert.equal(id, '42');
      return { ...order, address: '1 Test Street', city: 'Pristina', postal_code: '10000',
        delivery_latitude: 42.66, delivery_longitude: 21.16,
        country: 'Kosovo', phone: '+383 44123456', payment_method: 'cash',
        items: [{ product_id: 2, description: 'Test product', quantity: 2, unit_price: '2.50' }] };
    },
  });
  mount('/store/orders', apiFactory);
  assert.ok(await screen.findByText('Shipped'));
  fireEvent.click(screen.getByRole('link', { name: 'View order' }));
  assert.ok(await screen.findByText('Test product'));
  assert.ok(screen.getByText('1 Test Street, Pristina, 10000, Kosovo'));
  assert.equal(new URL(screen.getByRole('link', { name: 'View delivery location in Google Maps' }).href)
    .searchParams.get('query'), '42.66,21.16');
});

test('real customer catalog uses only the dedicated read-only catalog and API prices',async()=>{
  const resources=[];
  const apiFactory=()=>({me:async()=>demoUser('customer'),list:async(resource)=>{
    resources.push(resource);return {items:[{product_id:444,stock_code:'85123A',description:'WHITE HANGING HEART T-LIGHT HOLDER',current_price:'7.77',is_active:false}],total:1,page:1,page_size:12};
  }});
  mount('/store/catalog',apiFactory);
  await screen.findByText('WHITE HANGING HEART T-LIGHT HOLDER');
  assert.deepEqual(resources,['catalog/products']);
  assert.ok(screen.getByText('\u00a37.77'));
  assert.equal(screen.queryByText('\u00a32.55'),null);
});
test('real customer invoices use own-invoice endpoint only',async()=>{
  const resources=[];
  const apiFactory=()=>({me:async()=>demoUser('customer'),list:async resource=>{resources.push(resource);return {items:[],total:0,page:1,page_size:12};}});
  mount('/store/invoices',apiFactory);
  assert.ok(await screen.findByText('No linked invoices'));assert.deepEqual(resources,['my/invoices']);
});
test('direct restricted route denies read-only user without requesting users',async()=>{
  const apiFactory=()=>({me:async()=>demoUser('supervisor'),list:async()=>assert.fail('Forbidden list')});
  mount('/app/users',apiFactory);
  assert.ok(await screen.findByText('This space is not available to your account'));
});
test('Team & access lets a Super Admin update an existing account by email', async () => {
  let submitted;
  mount('/app/users', () => ({
    me: async () => demoUser('super_admin'),
    changeAccountRole: async body => { submitted = body; return body; },
  }));
  fireEvent.click(await screen.findByRole('link', { name: 'Change account role' }));
  assert.equal(screen.queryByRole('option', { name: 'Expense Manager' }), null);
  fireEvent.change(screen.getByLabelText('Account email'), { target: { value: 'user@example.test' } });
  fireEvent.change(screen.getByLabelText('New role'), { target: { value: 'supervisor' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save role' }));
  assert.ok(await screen.findByText(/now has the.*Read-Only Admin/));
  assert.deepEqual(submitted, { email: 'user@example.test', role: 'supervisor' });
});
test('Read-Only Admin cannot open the role change form directly', async () => {
  mount('/app/users/change-role', sampleApi('supervisor'));
  assert.ok(await screen.findByText('This space is not available to your account'));
  assert.equal(screen.queryByLabelText('New role'), null);
});
test('Inventory autocomplete ignores a superseded response and selects by exact ID', async () => {
  const summary = { total: 2, in_stock: 1, low_stock: 0, out_of_stock: 1 };
  const item = { product_id: 8, stock_code: 'BETA', description: 'Beta lamp', stock_quantity: 8, stock_status: 'in_stock' };
  const first = { ...item, product_id: 1, stock_code: 'ALPHA', description: 'Alpha lamp' };
  const requests = [];
  let releaseFirst;
  const page = items => ({ items, total: items.length, summary, history_available: false });
  mount('/app/inventory', () => ({
    me: async () => demoUser('super_admin'),
    list: async (_resource, options) => {
      requests.push(options);
      if (options.search === 'al') return new Promise(resolve => { releaseFirst = () => resolve(page([first])); });
      return page([item]);
    },
  }));
  const input = await screen.findByRole('combobox', { name: 'Search by product name or SKU' });
  fireEvent.change(input, { target: { value: 'al' } });
  await waitFor(() => assert.equal(typeof releaseFirst, 'function'));
  fireEvent.change(input, { target: { value: 'BE' } });
  assert.ok(await screen.findByRole('option', { name: /Beta lamp/ }));
  assert.equal(requests.find(request => request.search === 'al').signal.aborted, true);
  releaseFirst();
  await waitFor(() => assert.equal(screen.queryByRole('option', { name: /Alpha lamp/ }), null));
  fireEvent.keyDown(input, { key: 'ArrowDown' });
  fireEvent.keyDown(input, { key: 'Enter' });
  await waitFor(() => assert.equal(requests.some(request => request.productId === 8 && !request.search), true));
});
test('missing real session redirects to login',async()=>{
  mount('/app/overview',()=>({me:async()=>{throw new ApiError(401);}}));
  assert.ok(await screen.findByRole('heading',{name:'Choose your role'}));
});
test('login error clears password and keeps sign-in usable',async()=>{
  mount('/login/customer',()=>({me:denied,login:async()=>{throw new ApiError(401);}}));
  fireEvent.change(screen.getByLabelText('Email address'),{target:{value:'sample@example.invalid'}});
  fireEvent.change(screen.getByLabelText('Password'),{target:{value:'synthetic'}});
  await waitFor(() => assert.equal(screen.getByRole('button',{name:'Sign in securely'}).disabled, false));
  fireEvent.click(screen.getByRole('button',{name:'Sign in securely'}));
  assert.ok(await screen.findByRole('alert'));assert.equal(screen.getByLabelText('Password').value,'');
});
test('super admin product list omits unsupported record creation',async()=>{
  mount('/app/products');
  await screen.findByText('WHITE HANGING HEART T-LIGHT HOLDER');
  assert.equal(screen.queryByRole('button',{name:'Add record'}),null);
  assert.ok(screen.getByRole('link',{name:'Inventory'}));
});
test('responsive navigation exposes an accessible mobile control',async()=>{
  mount();assert.ok(await screen.findByRole('button',{name:'Open navigation'}));
  await screen.findByText('Total invoices');
  fireEvent.click(screen.getByRole('button',{name:'Open navigation'}));
  assert.ok(screen.getByRole('button',{name:'Close navigation'}));
});
test('successful real login redirects to role home and logout clears the UI session',async()=>{
  let logoutCalls=0;
  const apiFactory=()=>({me:async()=>{throw new ApiError(401);},
    login:async()=>demoUser('payment_admin'),logout:async()=>{logoutCalls++;},
    list:async()=>({items:[],total:0,page:1,page_size:12})});
  mount('/login/customer',apiFactory);
  await waitFor(() => assert.equal(screen.getByRole('button',{name:'Sign in securely'}).disabled, false));
  fireEvent.change(screen.getByLabelText('Email address'),{target:{value:'sample@example.invalid'}});
  fireEvent.change(screen.getByLabelText('Password'),{target:{value:'synthetic'}});
  fireEvent.click(screen.getByRole('button',{name:'Sign in securely'}));
  await screen.findByRole('heading',{name:'Invoices'});
  assert.equal(screen.queryByRole('link',{name:'Expenses'}),null);
  fireEvent.click(screen.getByRole('button',{name:'Sign out'}));
  await screen.findByRole('heading',{name:'Choose your role'});
  assert.equal(logoutCalls,1);
});
test('a live 401 during record loading revokes the frontend session',async()=>{
  const apiFactory=({onExpired})=>({me:async()=>demoUser('supervisor'),list:async()=>{onExpired();throw new ApiError(401);}});
  mount('/app/products',apiFactory);
  await screen.findByRole('heading',{name:'Choose your role'});
  assert.equal(screen.queryByRole('navigation',{name:'Workspace navigation'}),null);
});
test('product search and numeric sorting work with fixture API data',async()=>{
  mount('/app/products');await screen.findByText('WHITE HANGING HEART T-LIGHT HOLDER');
  fireEvent.click(screen.getByRole('button',{name:'Price'}));
  const rows=await screen.findAllByRole('row');
  assert.equal(screen.getByRole('columnheader',{name:'Price'}).getAttribute('aria-sort'),'ascending');
  const prices=rows.slice(1).map(row=>Number(row.cells[2].textContent.replace(/[^0-9.]/g,'')));
  assert.deepEqual(prices,[...prices].sort((a,b)=>a-b));
  fireEvent.change(screen.getByRole('combobox',{name:'Search products'}),{target:{value:'lantern'}});
  fireEvent.click(screen.getByRole('button',{name:'Search',exact:true}));
  await waitFor(()=>assert.ok(screen.getAllByRole('row').slice(1).every(row=>/LANTERN/i.test(row.textContent))));
  assert.ok(screen.getByText('WHITE METAL LANTERN'));
});
test('payment labels distinguish demo payments, recorded payments and adjustments', () => {
  const invoice = { invoice_id: 1, invoice_no: '536365', total: '139.12' };
  assert.equal(paymentLabel(invoice), 'Paid (demo)');
  assert.equal(paymentLabel({ ...invoice, invoice_id: 5 }), 'Pending (demo)');
  assert.equal(paymentLabel({ ...invoice, invoice_id: 8 }), 'Failed (demo)');
  assert.equal(paymentLabel({ ...invoice, invoice_no: 'C123', total: '-9.00' }), 'Cancelled');
  assert.equal(paymentLabel({ ...invoice, total: '-9.00' }), 'Credit');
  assert.equal(paymentLabel({ ...invoice, total: '0.00' }), 'No payment due');
  assert.equal(paymentLabel({ ...invoice, total: null }), 'Unverified');
  assert.equal(paymentLabel({ ...invoice, payment_status: 'refunded' }), 'Refunded');
});
test('customer cancels only after confirming the pending order', async () => {
  let cancelled = false;
  const saved = window.confirm;
  window.confirm = () => true;
  try {
    mount('/store/orders/9', () => ({
      me: async () => demoUser('customer'),
      detail: async () => ({ order_id: '9', status: cancelled ? 'cancelled' : 'pending',
        items: [], total:'10.00', payment_method:'cash', created_at:'2026-01-01T12:00:00Z' }),
      cancelOrder: async id => { assert.equal(id, '9'); cancelled = true; },
    }));
    await screen.findByRole('list', {name:'Order progress'});
    fireEvent.click(screen.getByRole('button', {name:'Cancel order'}));
    await screen.findByText('Cancelled');
    assert.equal(screen.queryByRole('button', {name:'Cancel order'}), null);
  } finally { window.confirm = saved; }
});
test('invoice list shows labeled demo payments', async () => {
  mount('/app/invoices');
  await screen.findByRole('columnheader', { name: 'Payment status' });
  assert.ok(screen.getAllByText('Paid (demo)').length);
});
test('invoice details preserve historical item fields',async()=>{
  mount('/app/invoices/1');
  await screen.findByRole('heading',{name:'Invoice DEMO-0001'});
  assert.ok(screen.getByRole('columnheader',{name:'Historical price'}));
  assert.ok(screen.getByText('WHITE HANGING HEART T-LIGHT HOLDER'));
  assert.ok(screen.getByText('Paid (demo)'));
});

test('real registration submits customer fields without a client-selected role',async()=>{
  let submitted;
  mount('/register',()=>({me:async()=>{throw new ApiError(401);},register:async body=>{submitted=body;return {role:'customer'};}}));
  fireEvent.change(screen.getByLabelText('First name'),{target:{value:'Test'}});
  fireEvent.change(screen.getByLabelText('Last name'),{target:{value:'User'}});
  fireEvent.change(screen.getByLabelText('Email address'),{target:{value:'new@example.test'}});
  fireEvent.change(screen.getByLabelText('Password'),{target:{value:'Long-Test-Password!'}});
  fireEvent.change(screen.getByLabelText('Confirm password'),{target:{value:'Long-Test-Password!'}});
  fireEvent.click(screen.getByRole('button',{name:'Create an account'}));
  await waitFor(()=>assert.ok(submitted));
  assert.deepEqual(submitted,{first_name:'Test',last_name:'User',email:'new@example.test',password:'Long-Test-Password!'});
  await screen.findByRole('heading',{name:'Customer sign in'});
});

test('forgot password uses the generic server message',async()=>{
  let email;
  mount('/forgot-password',()=>({me:async()=>{throw new ApiError(401);},forgotPassword:async value=>{email=value;return {message:'If an eligible account exists, password reset instructions will be sent.'};}}));
  fireEvent.change(screen.getByLabelText('Email address'),{target:{value:'missing@example.test'}});
  fireEvent.click(screen.getByRole('button',{name:'Send reset link'}));
  await screen.findByRole('status');
  assert.equal(email,'missing@example.test');
  assert.match(screen.getByRole('status').textContent,/If an eligible account exists/);
});

test('reset link submits its fragment token and redirects to sign-in',async()=>{
  const token='a'.repeat(43);let submitted;
  mount(`/reset-password#token=${token}`,()=>({me:async()=>{throw new ApiError(401);},resetPassword:async(...args)=>{submitted=args;}}));
  fireEvent.change(screen.getByLabelText('New password'),{target:{value:'Long-New-Password!'}});
  fireEvent.change(screen.getByLabelText('Confirm password'),{target:{value:'Long-New-Password!'}});
  fireEvent.click(screen.getByRole('button',{name:'Reset password'}));
  await waitFor(()=>assert.deepEqual(submitted,[token,'Long-New-Password!']));
  await screen.findByRole('heading',{name:'Choose your role'});
});

test('password change requires current password and signs out after success',async()=>{
  let submitted;let signedOut=false;
  mount('/change-password',()=>({me:async()=>demoUser('customer'),changePassword:async(...args)=>{submitted=args;},logout:async()=>{signedOut=true;}}));
  await screen.findByLabelText('Current password');
  fireEvent.change(screen.getByLabelText('Current password'),{target:{value:'Long-Old-Password!'}});
  fireEvent.change(screen.getByLabelText('New password'),{target:{value:'Long-New-Password!'}});
  fireEvent.change(screen.getByLabelText('Confirm password'),{target:{value:'Long-New-Password!'}});
  fireEvent.click(screen.getByRole('button',{name:'Change password'}));
  await waitFor(()=>assert.deepEqual(submitted,['Long-Old-Password!','Long-New-Password!']));
  await screen.findByRole('heading',{name:'Choose your role'});
  // The password endpoint already revoked sessions; no redundant logout request.
  assert.equal(signedOut,false);
});

test('dataset preview preserves source codes, historical prices and unknown origin',async()=>{
  const data=await createDemoApi().list('catalog/products');
  assert.equal(data.items[0].stock_code,'85123A');
  assert.equal(data.items[0].current_price,'2.55');
  assert.equal(data.items[0].price_basis,'historical_source_row');
  assert.ok(data.items.every(row=>row.origin_country===null));
});

test('images match source stock code AND description, never database IDs or countries',()=>{
  const product={product_id:999,stock_code:'85123A',description:'WHITE HANGING HEART T-LIGHT HOLDER'};
  const image=imageFor(product);
  assert.equal(image.src,'/images/products/85123A.png');
  assert.match(image.alt,/AI-generated illustration/);
  assert.equal(imageFor({...product,description:'Unrelated item'}),null);
  assert.equal(imageFor({...product,stock_code:'UNKNOWN'}),null);
  assert.equal(provenance.origin,'Not provided by the dataset');
  assert.match(provenance.countryNote,/not where the product was made/);
});
test('all local illustrations exist and preview products have matching mappings',()=>{
  const illustrated=products.filter(row=>imageFor(row));
  assert.equal(illustrated.length,144);
  for(const row of illustrated){const image=imageFor(row);assert.ok(existsSync('public'+image.src));}
});
test('failed image loading shows an honest placeholder',()=>{
  render(<ProductArt product={{stock_code:'85123A',description:'WHITE HANGING HEART T-LIGHT HOLDER'}}/>);
  const image=screen.getByRole('img',{name:/AI-generated illustration/});
  fireEvent.error(image);
  assert.ok(screen.getByText('PHOTO NOT AVAILABLE'));
});

test('full offline catalog is searchable and paginated beyond the illustrated sample',async()=>{
  const api=createDemoApi();
  const first=await api.list('catalog/products');
  const second=await api.list('catalog/products',{page:2});
  assert.ok(first.total>4000);
  assert.equal(first.items.length,12);assert.equal(second.items.length,12);
  assert.ok(second.items.every(row=>!first.items.some(other=>other.stock_code===row.stock_code)));
  const last=await api.list('catalog/products',{page:Math.ceil(first.total/12)});
  assert.ok(last.items.length>0);
  const code=last.items.at(-1).stock_code;
  const search=await api.list('catalog/products',{search:code});
  assert.ok(search.items.some(row=>row.stock_code===code));
});

test('missing and fractional-penny source prices are never offered as free products',()=>{
  assert.equal(money(null),'Price unavailable');
  assert.match(money('0.001'),/0.001/);
  assert.equal(cartCompatiblePrice(null),false);
  assert.equal(cartCompatiblePrice('0.001'),false);
  assert.equal(cartCompatiblePrice('2.55'),true);
});
