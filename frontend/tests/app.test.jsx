import test, { afterEach } from 'node:test';
import assert from 'node:assert/strict';
import React from 'react';
import { MemoryRouter } from 'react-router-dom';
import { createApi, ApiError } from '../src/services/api';
import { allowed, cartTotal, pence, money, cartCompatiblePrice } from '../src/services/policy';
import { createDemoApi, demoUser, products } from '../src/demo/fixtures';
import { AppProvider } from '../src/contexts/AppContext';
import AppRoutes from '../src/routes/AppRoutes';
import { localProxy } from '../vite.config';
import { imageFor, provenance } from '../src/services/product-images';
import { ProductArt } from '../src/components/UI';
import { existsSync } from 'node:fs';
const { render, screen, fireEvent, waitFor, cleanup, within } = await import('@testing-library/react');
afterEach(() => { cleanup(); window.localStorage.clear(); });
const denied = async () => { throw new ApiError(401); };
const sampleApi = role => () => ({ ...createDemoApi(), me: async () => demoUser(role) });
function mount(path='/app/overview', apiFactory=sampleApi('super_admin')) {
  return render(<MemoryRouter initialEntries={[path]}><AppProvider apiFactory={apiFactory}><AppRoutes/></AppProvider></MemoryRouter>);
}
test('role boundaries match existing backend roles', () => {
  assert.equal(allowed('supervisor', 'users'), false);
  assert.equal(allowed('supervisor', 'products'), false);
  assert.equal(allowed('payment_admin', 'products'), false);
  assert.equal(allowed('payment_admin', 'invoices'), true);
  assert.equal(allowed('expense_demo', 'expenses'), false);
  assert.equal(allowed('customer', 'customers'), false);
  assert.equal(allowed('invented', 'overview'), false);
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
  assert.ok(screen.getByRole('link',{name:'Team & access'}));
});
test('logistics managers have a separate workspace and no historical catalogue access', async () => {
  const apiFactory = () => ({
    me: async () => demoUser('logistics_manager'),
    logisticsList: async () => ({ incoming: { new_orders: 3, awaiting_assignment: 2 }, counts: { ready: 1 },
      payments: { awaiting: 0, collected: 0 } }),
  });
  const workspace = mount('/logistics-manager', apiFactory);
  assert.ok(await screen.findByRole('navigation', { name: 'Logistics workspace' }));
  assert.ok(await screen.findByRole('link', { name: '3 New orders' }));
  assert.equal(screen.queryByRole('link', { name: 'Products' }), null);
  workspace.unmount();
  mount('/app/products', apiFactory);
  assert.ok(await screen.findByText('This space is not available to your account'));
});
test('expense manager interface is distinct and cannot navigate business records',async()=>{
  mount('/app/invoices', sampleApi('payment_admin'));assert.ok(await screen.findByRole('heading',{name:'Invoices'}));
  assert.equal(screen.queryByRole('link',{name:'Products'}),null);
  assert.equal(screen.queryByRole('link',{name:'Expenses'}),null);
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
  mount('/store', apiFactory);fireEvent.click((await screen.findAllByRole('link',{name:/WHITE HANGING HEART T-LIGHT HOLDER/}))[0]);
  fireEvent.click(await screen.findByRole('button',{name:'Add to bag'}));
  fireEvent.click(screen.getByRole('link',{name:'View bag'}));
  fireEvent.click(screen.getByRole('button',{name:'Increase WHITE HANGING HEART T-LIGHT HOLDER'}));
  assert.ok(screen.getAllByText('€5.10').length>=1);
});
test('customer can add an available product directly from the catalog', async () => {
  const apiFactory = () => {
    const api = sampleApi('customer')();
    return { ...api, list: async (...args) => {
      const result = await api.list(...args);
      return { ...result, items: [{ ...result.items[0], is_active: true }, { ...result.items[1], is_active: false }] };
    } };
  };
  mount('/store/catalog', apiFactory);
  const add = await screen.findByRole('button', { name: 'Add WHITE HANGING HEART T-LIGHT HOLDER to bag' });
  const addInactive = screen.getByRole('button', { name: 'Add WHITE METAL LANTERN to bag' });
  assert.equal(addInactive.disabled, true);
  fireEvent.click(add);
  fireEvent.click(screen.getByRole('link', { name: 'View bag' }));
  assert.ok(await screen.findByRole('button', { name: 'Increase WHITE HANGING HEART T-LIGHT HOLDER' }));
  assert.equal(screen.queryByRole('button', { name: 'Remove WHITE METAL LANTERN' }), null);
  assert.ok(screen.getByRole('link', { name: 'Proceed to checkout' }));
});
test('real API failure remains an error instead of displaying demo products',async()=>{
  const apiFactory=()=>({me:async()=>demoUser('super_admin'),list:async()=>{throw new ApiError(503);}});
  mount('/app/products',apiFactory);
  assert.ok(await screen.findByRole('alert'));assert.equal(screen.queryByText('WHITE HANGING HEART T-LIGHT HOLDER'),null);
});
test('guest sign-in preserves the bag and live checkout submits delivery details and a card-on-delivery preference for the signed-in customer', async () => {
  const requests = [];
  const apiFactory = () => ({
    me: async () => { throw new ApiError(401); },
    login: async () => demoUser('customer'),
    detail: async () => ({ product_id: 444, stock_code: 'TEST', description: 'Test product', current_price: '7.77', is_active: true }),
    placeOrder: async body => {
      requests.push(body);
      if (requests.length === 1) throw new ApiError(503);
      return { order_id: '42', customer_id: '9', payment_method: 'card', total: '7.77', courier: 'mali' };
    },
  });
  const initial = mount('/store/products/444', apiFactory);
  fireEvent.click(await screen.findByRole('button', { name: 'Add to bag' }));
  initial.unmount();
  mount('/store/cart', apiFactory);
  fireEvent.click(await screen.findByRole('link', { name: 'Proceed to checkout' }));
  fireEvent.change(await screen.findByLabelText('Email address'), { target: { value: 'guest@example.test' } });
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'A-strong-password' } });
  fireEvent.click(screen.getByRole('button', { name: /Sign in securely/ }));
  await screen.findByRole('heading', { name: 'Checkout' });
  const fields = {
    'First name': 'Test', 'Last name': 'Recipient', 'Delivery courier (test)': 'mali',
    'Street address': '1 Test Street', 'City or village': 'Test City', 'Postal code': '10000',
    'House or building number': '1', 'Phone number': '+383 44123456',
  };
  for (const [label, value] of Object.entries(fields)) {
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
  }
  assert.equal(screen.queryByRole('button', { name: 'Place order' }), null);
  fireEvent.change(screen.getByLabelText('Municipality'), { target: { value: 'Prishtinë' } });
  const mapUrl = new URL(screen.getByRole('link', { name: 'Check address in Google Maps' }).href);
  assert.equal(mapUrl.searchParams.get('query'), '1 Test Street, Test City, 10000, Kosovo, Prishtinë, 1');
  fireEvent.click(screen.getByLabelText('Use this delivery address'));
  fireEvent.change(screen.getByLabelText('Street address'), { target: { value: '2 Test Street' } });
  assert.equal(screen.getByLabelText('Use this delivery address').checked, false);
  fireEvent.change(screen.getByLabelText('Street address'), { target: { value: fields['Street address'] } });
  fireEvent.click(screen.getByLabelText('Use this delivery address'));
  fireEvent.click(screen.getByRole('button', { name: 'Continue to payment' }));
  assert.ok(screen.getByRole('radio', { name: /Cash on Delivery/ }).checked);
  assert.equal(screen.getByRole('radio', { name: /Credit or Debit Card/ }).disabled, false);
  assert.ok(screen.getByText(/School project/));
  assert.ok(screen.getByText('Total (EUR)'));
  assert.equal(screen.queryByLabelText(/Card number|Security code/), null);
  fireEvent.click(screen.getByRole('radio', { name: /Credit or Debit Card/ }));
  assert.equal(screen.getByRole('button', { name: 'Review Order' }).disabled, true);
  fireEvent.click(screen.getByRole('button', { name: 'Use sample card' }));
  assert.equal(screen.getByLabelText('Card number').readOnly, true);
  assert.equal(screen.getByLabelText('Card number').value, '4242 4242 4242 4242');
  fireEvent.click(screen.getByRole('button', { name: 'Back to Delivery' }));
  assert.equal(screen.getByLabelText('Street address').value, fields['Street address']);
  fireEvent.click(screen.getByRole('button', { name: 'Continue to payment' }));
  fireEvent.click(screen.getByRole('button', { name: 'Review Order' }));
  assert.ok(screen.getByText('Test Recipient'));
  assert.ok(screen.getByText(fields['Street address'] + ' 1'));
  assert.ok(screen.getByText(fields['Phone number']));
  assert.ok(screen.getByText(/4242/));
  assert.equal(screen.queryByRole('region', { name: 'Test card details' }), null);
  fireEvent.click(screen.getByRole('button', { name: 'Edit shipping method' }));
  assert.equal(screen.getByLabelText('Street address').value, fields['Street address']);
  fireEvent.click(screen.getByRole('button', { name: 'Continue to payment' }));
  fireEvent.click(screen.getByRole('button', { name: 'Review Order' }));
  fireEvent.click(screen.getByRole('button', { name: 'Edit payment method' }));
  assert.ok(screen.getByRole('radio', { name: /Credit or Debit Card/ }).checked);
  fireEvent.click(screen.getByRole('button', { name: 'Review Order' }));
  assert.equal(requests.length, 0);
  fireEvent.click(screen.getByRole('button', { name: 'Place order' }));
  await waitFor(() => assert.equal(screen.getByRole('button', { name: 'Place order' }).disabled, false));
  assert.ok(screen.getByRole('alert'));
  assert.ok(screen.getByText('Qty 1'));
  fireEvent.click(screen.getByRole('button', { name: 'Place order' }));
  assert.ok(await screen.findByRole('heading', { name: 'Thank you for your order!' }));
  assert.ok(screen.getByRole('link', { name: 'View my order' }).href.endsWith('/store/orders'));
  assert.ok(screen.getByText('Order #42'));
  assert.equal(requests.length, 2);
  assert.deepEqual(requests[0], requests[1]);
  const { request_id, ...body } = requests[0];
  assert.match(request_id, /^[a-f0-9-]{36}$/);
  assert.deepEqual(body, {
    address: fields['Street address'], city: fields['City or village'], postal_code: fields['Postal code'],
    country: 'Kosovo',
    address_details: { municipality: 'Prishtinë', neighborhood: '', house_number: '1', entrance: '', floor: '', apartment: '', instructions: '' }, phone: fields['Phone number'], payment_method: 'card',
    items: [{ product_id: 444, unit_price: '7.77', quantity: 1 }],
    delivery: { first_name: 'Test', last_name: 'Recipient', courier: 'mali' },
  });
});
test('order filters, saved tracking and Buy Again use historical and live data separately', async () => {
  const item = { product_id: 2, stock_code: 'TEST', description: 'Test product', quantity: 2, unit_price: '2.50' };
  const order = { order_id: '42', user_id: '9', status: 'shipped', total: '5.00',
    created_at: '2026-11-28T12:00:00Z', address: '1 Test Street', city: 'Pristina', postal_code: '10000',
    delivery_latitude: 42.66, delivery_longitude: 21.16, country: 'Kosovo', phone: '+383 44123456',
    payment_method: 'cash', items: [item],
    status_history: [{ status: 'shipped', occurred_at: '2026-11-29T12:00:00Z' }] };
  const requests = [];
  const apiFactory = () => ({
    me: async () => demoUser('customer'),
    list: async (resource, options) => {
      requests.push([resource, options.filters]);
      return { items: resource === 'my/orders/purchases'
        ? [{ order_id: order.order_id, created_at: order.created_at, product: item }]
        : resource === 'my/orders' ? [order] : [], total: 1 };
    },
    detail: async (resource, id) => {
      assert.equal(resource, 'my/orders');
      assert.equal(id, '42');
      return order;
    },
    reorderProduct: async (id, productId) => {
      assert.deepEqual([id, productId], ['42', 2]);
      return { ...item, description: 'Current product', is_active: true, current_price: '3.70' };
    },
  });
  mount('/store/orders', apiFactory);
  assert.ok(await screen.findByText('Shipped'));
  fireEvent.change(screen.getByLabelText('Product name'), { target: { value: 'Test' } });
  fireEvent.change(screen.getByLabelText('Order status'), { target: { value: 'shipped' } });
  fireEvent.click(screen.getByRole('button', { name: 'Apply filters' }));
  await waitFor(() => assert.equal(requests.at(-1)[1]?.status, 'shipped'));
  assert.equal(requests.at(-1)[1].search, 'Test');
  fireEvent.click(await screen.findByRole('link', { name: 'View order' }));
  assert.ok(await screen.findByText('Test product'));
  assert.ok(screen.getByText('1 Test Street'));
  assert.ok(screen.getByRole('list', { name: 'Order tracking' }).textContent.includes('Shipped'));
  assert.equal(new URL(screen.getByRole('link', { name: 'View delivery location in Google Maps' }).href)
    .searchParams.get('query'), '42.66,21.16');
  fireEvent.click(screen.getByRole('link', { name: 'Back to my orders' }));
  fireEvent.click(within(screen.getByRole('navigation', { name: 'Order history' })).getByRole('link', { name: 'Purchase history' }));
  fireEvent.click(await screen.findByRole('button', { name: 'Buy again' }));
  fireEvent.click(await screen.findByRole('link', { name: 'Added. View bag' }));
  assert.ok(await screen.findByRole('link', { name: 'Current product' }));
  assert.ok(screen.getAllByText(/€3\.70/).length);
});

test('customer dashboard edits profile and manages private addresses and wishlist', async () => {
  const customer = demoUser('customer');
  let profile = { phone: null, birth_date: null, language: 'en', remember_views: false };
  const addresses = [];
  let wishlist = [{ product_id: 8, stock_code: 'FAV', description: 'Saved product',
    current_price: '8.00', is_active: true, in_stock: true }];
  const apiFactory = () => ({
    me: async () => customer,
    accountOverview: async () => ({ member_since: '2024-01-01T12:00:00Z', counts: { pending: 2 }, recent_orders: [] }),
    accountPreferences: async () => ({ enabled: true, profile, addresses }),
    updatePreferences: async ({ first_name, last_name, ...details }) => {
      profile = details;
      return { ...customer, first_name, last_name };
    },
    saveAddress: async (_, body) => addresses.push({ ...body, id: 'home-fixture' }),
    wishlist: async () => wishlist,
    setWishlistProduct: async (id, saved) => {
      assert.deepEqual([id, saved], [8, false]);
      wishlist = [];
    },
  });
  mount('/store/account', apiFactory);
  assert.ok(await screen.findByText('Member since January 2024'));
  assert.equal((await screen.findByRole('link', { name: /2 Pending/ })).getAttribute('href'), '/store/orders?status=pending');
  fireEvent.click(screen.getByRole('link', { name: 'Edit profile' }));
  fireEvent.click(await screen.findByRole('button', { name: 'Edit profile' }));
  fireEvent.change(screen.getByLabelText('First name'), { target: { value: 'Updated' } });
  fireEvent.click(screen.getByLabelText('Remember recently viewed products'));
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
  assert.ok(await screen.findByText('Profile saved.'));
  assert.equal(profile.remember_views, true);
  const accountNav = within(screen.getByRole('navigation', { name: 'Customer account' }));
  fireEvent.click(accountNav.getByRole('link', { name: 'My Addresses' }));
  fireEvent.click(await screen.findByRole('button', { name: 'Add address' }));
  for (const [label, value] of Object.entries({
    'Street address': '20 Test Street', 'City or village': 'Pristina', 'House or building number': '20',
    'Postal code': '10000', 'Phone number': '+383 44 123456',
  })) fireEvent.change(screen.getByLabelText(label), { target: { value } });
  fireEvent.change(screen.getByLabelText('Municipality'), { target: { value: 'Prishtinë' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save address' }));
  assert.ok(await screen.findByText('Address saved.'));
  assert.equal(addresses[0].address, '20 Test Street');
  assert.equal(addresses[0].default_shipping, true);
  fireEvent.click(accountNav.getByRole('link', { name: 'My Wishlist' }));
  assert.ok(await screen.findByRole('link', { name: 'Saved product' }));
  fireEvent.click(screen.getByRole('button', { name: 'Remove from wishlist' }));
  assert.ok(await screen.findByRole('heading', { name: 'Your wishlist is empty' }));
});

test('real customer catalog uses only the dedicated read-only catalog and API prices',async()=>{
  const resources=[];
  const apiFactory=()=>({me:async()=>demoUser('customer'),list:async(resource)=>{
    resources.push(resource);return {items:[{product_id:444,stock_code:'85123A',description:'WHITE HANGING HEART T-LIGHT HOLDER',current_price:'7.77',is_active:false}],total:1,page:1,page_size:12};
  }});
  mount('/store/catalog',apiFactory);
  await screen.findByText('WHITE HANGING HEART T-LIGHT HOLDER');
  assert.deepEqual(resources,['catalog/products']);
  assert.ok(screen.getByText('\u20ac7.77'));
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
  fireEvent.change(screen.getByLabelText('New role'), { target: { value: 'logistics_manager' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save role' }));
  assert.match((await screen.findByRole('status')).textContent, /Logistics Manager/);
  assert.deepEqual(submitted, { email: 'user@example.test', role: 'logistics_manager' });
});
test('Read-Only Admin cannot open the role change form directly', async () => {
  mount('/app/users/change-role', sampleApi('supervisor'));
  assert.ok(await screen.findByText('This space is not available to your account'));
  assert.equal(screen.queryByLabelText('New role'), null);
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
test('super admin write interfaces never enable persistence',async()=>{
  mount('/app/products');await screen.findByText('WHITE HANGING HEART T-LIGHT HOLDER');fireEvent.click(screen.getByRole('button',{name:'Add record'}));
  assert.equal(screen.getByRole('button',{name:'Save unavailable'}).disabled,true);
  assert.ok(screen.getByText(/No database changes will be made/));
});
test('responsive navigation exposes an accessible mobile control',async()=>{
  mount();assert.ok(await screen.findByRole('button',{name:'Open navigation'}));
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
  const apiFactory=({onExpired})=>({me:async()=>demoUser('super_admin'),list:async()=>{onExpired();throw new ApiError(401);}});
  mount('/app/products',apiFactory);
  await screen.findByRole('heading',{name:'Choose your role'});
  assert.equal(screen.queryByRole('navigation',{name:'Workspace navigation'}),null);
});
test('product search and numeric sorting work with fixture API data',async()=>{
  mount('/app/products');await screen.findByText('WHITE HANGING HEART T-LIGHT HOLDER');
  fireEvent.click(screen.getByRole('button',{name:'Price'}));
  let rows=screen.getAllByRole('row');
  const prices=rows.slice(1).map(row=>Number(row.cells[2].textContent.replace(/[^0-9.]/g,'')));
  assert.deepEqual(prices,[...prices].sort((a,b)=>a-b));
  fireEvent.change(screen.getByRole('textbox',{name:'Search products'}),{target:{value:'lantern'}});
  fireEvent.click(screen.getByRole('button',{name:'Search',exact:true}));
  await waitFor(()=>assert.ok(screen.getAllByRole('row').slice(1).every(row=>/LANTERN/i.test(row.textContent))));
  assert.ok(screen.getByText('WHITE METAL LANTERN'));
});
test('invoice details preserve historical item fields',async()=>{
  mount('/app/invoices/1');
  await screen.findByRole('heading',{name:'Invoice DEMO-0001'});
  assert.ok(screen.getByRole('columnheader',{name:'Historical price'}));
  assert.ok(screen.getByText('WHITE HANGING HEART T-LIGHT HOLDER'));
  assert.ok(screen.getByText('Not tracked in this response'));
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
  const inventoryNote = {stock_code:'85096',description:'label mix up'};
  assert.equal(imageFor(inventoryNote).src,'/images/products/85096.png');
  assert.match(imageFor(inventoryNote).alt,/HILDA CANDY SPOT RABBIT/);
  assert.equal(imageFor({...inventoryNote,stock_code:'20677'}),null);
  assert.equal(imageFor({stock_code:'84031a',description:'CHARLIE+LOLA RED HOT WATER BOTTLE'}).src,
    '/images/products/84031A.png');
  assert.equal(provenance.origin,'Not provided by the dataset');
  assert.match(provenance.countryNote,/not where the product was made/);
});
test('all local illustrations exist and preview products have matching mappings',()=>{
  const illustrated=products.filter(row=>imageFor(row));
  assert.equal(illustrated.length,188);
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
