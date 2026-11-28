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
const { render, screen, fireEvent, waitFor, cleanup, act } = await import('@testing-library/react');
afterEach(cleanup);
const forbiddenApi = () => ({ me:async()=>{throw new Error('Network forbidden in demo');} });
function mount(path='/app/overview', demo=true, apiFactory=forbiddenApi) {
  return render(<MemoryRouter initialEntries={[path]}><AppProvider initialDemo={demo} apiFactory={apiFactory}><AppRoutes/></AppProvider></MemoryRouter>);
}
async function asRole(role) {
  mount('/login');
  fireEvent.click(screen.getByRole('button',{name:role}));
}
test('role boundaries match existing backend roles; expenses are demo only',()=>{
  assert.equal(allowed('supervisor','users'),false);
  assert.equal(allowed('supervisor','products'),true);
  assert.equal(allowed('payment_admin','products'),false);
  assert.equal(allowed('payment_admin','invoices'),true);
  assert.equal(allowed('expense_demo','expenses',false),false);
  assert.equal(allowed('expense_demo','expenses',true),true);
  assert.equal(allowed('customer','customers'),false);
  assert.equal(allowed('invented','overview'),false);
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
  assert.ok(screen.getAllByText('DEMO DATA').length);assert.ok(screen.getByRole('link',{name:'Team & access'}));
});
test('read-only admin navigation excludes users and modifications',async()=>{
  await asRole('Read-Only Admin');fireEvent.click(screen.getByRole('link',{name:'Products'}));
  assert.ok(await screen.findByText('WHITE HANGING HEART T-LIGHT HOLDER'));
  assert.equal(screen.queryByRole('link',{name:'Team & access'}),null);
  assert.equal(screen.queryByRole('button',{name:'Add record'}),null);
});
test('expense manager interface is distinct and cannot navigate business records',async()=>{
  await asRole('Expense Manager');assert.ok(await screen.findByRole('heading',{name:'Expense overview'}));
  assert.equal(screen.queryByRole('link',{name:'Products'}),null);
  fireEvent.click(screen.getByRole('link',{name:'Expenses'}));
  assert.ok(await screen.findByRole('heading',{name:'Expense workspace'}));
});
test('expense demo edits only in memory with explicit notice',async()=>{
  await asRole('Expense Manager');fireEvent.click(screen.getByRole('link',{name:'Expenses'}));
  fireEvent.click(await screen.findByRole('button',{name:'Add demo expense'}));
  fireEvent.change(screen.getByLabelText('Title'),{target:{value:'Synthetic test cost'}});
  fireEvent.change(screen.getByLabelText('Amount (GBP)'),{target:{value:'12.34'}});
  fireEvent.change(screen.getByLabelText('Date'),{target:{value:'2026-06-02'}});
  fireEvent.click(screen.getByRole('button',{name:'Save in demo memory'}));
  assert.ok(await screen.findByText('Synthetic test cost'));
  assert.match(screen.getByRole('status').textContent,/Nothing was saved to PostgreSQL/);
});
test('customer lands in storefront without administrative sidebar',async()=>{
  await asRole('Customer');assert.ok(await screen.findByRole('heading',{name:/Little things/}));
  await screen.findByText('WHITE HANGING HEART T-LIGHT HOLDER');
  assert.equal(screen.queryByRole('navigation',{name:'Workspace navigation'}),null);
  assert.ok(screen.getByRole('navigation',{name:'Store navigation'}));
});
test('demo bag registers in place before checking live prices',async()=>{
  let lookups = 0;
  const apiFactory = () => ({
    me: async () => { throw new ApiError(401); },
    list: async (resource, { search }) => {
      lookups += 1;
      assert.equal(resource, 'public/products');
      assert.equal(search, '85123A');
      return { items: [{ product_id: 999, stock_code: search, description: 'Live product',
        current_price: '3.75', is_active: true }] };
    },
    login: async () => demoUser('customer'),
    register: async body => {
      assert.deepEqual(body, { first_name: 'Test', last_name: 'Customer',
        email: 'guest@example.test', password: 'A-strong-password' });
    },
  });
  mount('/login', true, apiFactory);
  fireEvent.click(screen.getByRole('button',{name:'Customer'}));
  fireEvent.click(await screen.findByRole('link',{name:/85123A/}));
  fireEvent.click(await screen.findByRole('button',{name:'Add to preview bag'}));
  fireEvent.click(screen.getByRole('link',{name:'View bag'}));
  fireEvent.click(screen.getByRole('button',{name:'Create account'}));
  assert.ok(screen.getByRole('heading', { name: 'Your shopping bag' }));
  fireEvent.change(await screen.findByLabelText('Email address'), { target: { value: 'guest@example.test' } });
  assert.equal(lookups, 0);
  fireEvent.change(screen.getByLabelText('First name'), { target: { value: 'Test' } });
  fireEvent.change(screen.getByLabelText('Last name'), { target: { value: 'Customer' } });
  assert.equal(screen.queryByRole('button',{name:'Place order'}),null);
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'A-strong-password' } });
  fireEvent.change(screen.getByLabelText('Confirm password'), { target: { value: 'A-strong-password' } });
  await waitFor(() => assert.equal(screen.getByRole('button', { name: 'Create account' }).disabled, false));
  fireEvent.click(screen.getByRole('button', { name: 'Create account' }));
  assert.ok(await screen.findByRole('heading', { name: 'Checkout' }));
  assert.ok(await screen.findByText('£3.75'));
  assert.equal(lookups, 1);
});
test('real API failure remains an error instead of displaying demo products',async()=>{
  const apiFactory=()=>({me:async()=>demoUser('super_admin'),list:async()=>{throw new ApiError(503);}});
  mount('/app/products',false,apiFactory);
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
      return { order_id: '42', customer_id: '9', payment_method: 'card', total: '7.77', courier: 'mali' };
    },
  });
  mount('/store/products/444', false, apiFactory);
  fireEvent.click(await screen.findByRole('button', { name: 'Add to bag' }));
  fireEvent.click(screen.getByRole('link', { name: 'View bag' }));
  fireEvent.click(screen.getByRole('button', { name: 'Already have an account? Sign in' }));
  fireEvent.change(await screen.findByLabelText('Email address'), { target: { value: 'guest@example.test' } });
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'A-strong-password' } });
  fireEvent.click(screen.getByRole('button', { name: 'Sign in', exact: true }));
  await screen.findByRole('heading', { name: 'Checkout' });
  assert.ok(screen.getByRole('heading', { name: 'Your shopping bag' }));
  const fields = {
    'First name': 'Test', 'Last name': 'Recipient', 'Delivery courier (test)': 'mali',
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
  assert.ok(screen.getByText('Test courier · Posta Mali'));
  assert.equal(requests.length, 1);
  const { request_id, ...body } = requests[0];
  assert.match(request_id, /^[a-f0-9-]{36}$/);
  assert.deepEqual(body, {
    address: fields['Street address'], city: fields.City, postal_code: fields['Postal code'],
    country: fields.Country, phone: fields['Phone number'], payment_method: 'card',
    items: [{ product_id: 444, unit_price: '7.77', quantity: 1 }],
    delivery: { first_name: 'Test', last_name: 'Recipient', courier: 'mali' },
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
  mount('/store/orders', false, apiFactory);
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
  mount('/store/catalog',false,apiFactory);
  await screen.findByText('WHITE HANGING HEART T-LIGHT HOLDER');
  assert.deepEqual(resources,['catalog/products']);
  assert.ok(screen.getByText('\u00a37.77'));
  assert.equal(screen.queryByText('\u00a32.55'),null);
});
test('real customer invoices use own-invoice endpoint only',async()=>{
  const resources=[];
  const apiFactory=()=>({me:async()=>demoUser('customer'),list:async resource=>{resources.push(resource);return {items:[],total:0,page:1,page_size:12};}});
  mount('/store/invoices',false,apiFactory);
  assert.ok(await screen.findByText('No linked invoices'));assert.deepEqual(resources,['my/invoices']);
});
test('direct restricted route denies read-only user without requesting users',async()=>{
  const apiFactory=()=>({me:async()=>demoUser('supervisor'),list:async()=>assert.fail('Forbidden list')});
  mount('/app/users',false,apiFactory);
  assert.ok(await screen.findByText('This space is not available to your account'));
});
test('missing real session redirects to login',async()=>{
  mount('/app/overview',false,()=>({me:async()=>{throw new ApiError(401);}}));
  assert.ok(await screen.findByRole('heading',{name:'Welcome back'}));
});
test('login error clears password and keeps sign-in usable',async()=>{
  mount('/login',false,()=>({me:async()=>{throw new ApiError(401);},login:async()=>{throw new ApiError(401);}}));
  fireEvent.change(screen.getByLabelText('Email address'),{target:{value:'sample@example.invalid'}});
  fireEvent.change(screen.getByLabelText('Password'),{target:{value:'synthetic'}});
  fireEvent.click(await screen.findByRole('button',{name:'Sign in securely'}));
  assert.ok(await screen.findByRole('alert'));assert.equal(screen.getByLabelText('Password').value,'');
});
test('super admin write interfaces never enable persistence',async()=>{
  mount('/app/products');await screen.findByText('WHITE HANGING HEART T-LIGHT HOLDER');fireEvent.click(screen.getByRole('button',{name:'Add record'}));
  assert.equal(screen.getByRole('button',{name:'Save unavailable'}).disabled,true);
  assert.ok(screen.getByText(/No database changes will be made/));
});
test('responsive navigation exposes an accessible mobile control',()=>{
  mount();assert.ok(screen.getByRole('button',{name:'Open navigation'}));
  fireEvent.click(screen.getByRole('button',{name:'Open navigation'}));
  assert.ok(screen.getByRole('button',{name:'Close navigation'}));
});
test('late live-session expiration cannot replace an explicit demo session',async()=>{
  let expire;
  const apiFactory=({onExpired})=>{expire=onExpired;return {me:()=>new Promise(()=>{})};};
  mount('/login',false,apiFactory);
  fireEvent.click(screen.getByRole('button',{name:'Super Admin'}));
  await screen.findByRole('heading',{name:'Business overview'});
  act(()=>expire());
  assert.ok(screen.getByRole('heading',{name:'Business overview'}));
});
test('successful real login redirects to role home and logout clears the UI session',async()=>{
  let logoutCalls=0;
  const apiFactory=()=>({me:async()=>{throw new ApiError(401);},
    login:async()=>demoUser('payment_admin'),logout:async()=>{logoutCalls++;},
    list:async()=>({items:[],total:0,page:1,page_size:12})});
  mount('/login',false,apiFactory);
  await screen.findByRole('button',{name:'Sign in securely'});
  fireEvent.change(screen.getByLabelText('Email address'),{target:{value:'sample@example.invalid'}});
  fireEvent.change(screen.getByLabelText('Password'),{target:{value:'synthetic'}});
  fireEvent.click(screen.getByRole('button',{name:'Sign in securely'}));
  await screen.findByRole('heading',{name:'Invoices'});
  assert.equal(screen.queryByRole('link',{name:'Expenses'}),null);
  fireEvent.click(screen.getByRole('button',{name:'Sign out'}));
  await screen.findByRole('heading',{name:'Welcome back'});
  assert.equal(logoutCalls,1);
});
test('a live 401 during record loading revokes the frontend session',async()=>{
  const apiFactory=({onExpired})=>({me:async()=>demoUser('supervisor'),list:async()=>{onExpired();throw new ApiError(401);}});
  mount('/app/products',false,apiFactory);
  await screen.findByRole('heading',{name:'Welcome back'});
  assert.equal(screen.queryByRole('navigation',{name:'Workspace navigation'}),null);
});
test('product search and numeric sorting work in demo without writes',async()=>{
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
test('registration in demo does not collect data or call real account APIs',()=>{
  mount('/register');assert.ok(screen.getByRole('button',{name:'Return to real sign-in'}));
  assert.equal(screen.queryByLabelText('Password'),null);
});

test('real registration submits customer fields without a client-selected role',async()=>{
  let submitted;
  mount('/register',false,()=>({me:async()=>{throw new ApiError(401);},register:async body=>{submitted=body;return {role:'customer'};}}));
  fireEvent.change(screen.getByLabelText('First name'),{target:{value:'Test'}});
  fireEvent.change(screen.getByLabelText('Last name'),{target:{value:'User'}});
  fireEvent.change(screen.getByLabelText('Email address'),{target:{value:'new@example.test'}});
  fireEvent.change(screen.getByLabelText('Password'),{target:{value:'Long-Test-Password!'}});
  fireEvent.change(screen.getByLabelText('Confirm password'),{target:{value:'Long-Test-Password!'}});
  fireEvent.click(screen.getByRole('button',{name:'Create an account'}));
  await waitFor(()=>assert.ok(submitted));
  assert.deepEqual(submitted,{first_name:'Test',last_name:'User',email:'new@example.test',password:'Long-Test-Password!'});
  await screen.findByRole('heading',{name:'Welcome back'});
});

test('forgot password uses the generic server message',async()=>{
  let email;
  mount('/forgot-password',false,()=>({me:async()=>{throw new ApiError(401);},forgotPassword:async value=>{email=value;return {message:'If an eligible account exists, password reset instructions will be sent.'};}}));
  fireEvent.change(screen.getByLabelText('Email address'),{target:{value:'missing@example.test'}});
  fireEvent.click(screen.getByRole('button',{name:'Send reset link'}));
  await screen.findByRole('status');
  assert.equal(email,'missing@example.test');
  assert.match(screen.getByRole('status').textContent,/If an eligible account exists/);
});

test('reset link submits its fragment token and redirects to sign-in',async()=>{
  const token='a'.repeat(43);let submitted;
  mount(`/reset-password#token=${token}`,false,()=>({me:async()=>{throw new ApiError(401);},resetPassword:async(...args)=>{submitted=args;}}));
  fireEvent.change(screen.getByLabelText('New password'),{target:{value:'Long-New-Password!'}});
  fireEvent.change(screen.getByLabelText('Confirm password'),{target:{value:'Long-New-Password!'}});
  fireEvent.click(screen.getByRole('button',{name:'Reset password'}));
  await waitFor(()=>assert.deepEqual(submitted,[token,'Long-New-Password!']));
  await screen.findByRole('heading',{name:'Welcome back'});
});

test('password change requires current password and signs out after success',async()=>{
  let submitted;let signedOut=false;
  mount('/change-password',false,()=>({me:async()=>demoUser('customer'),changePassword:async(...args)=>{submitted=args;},logout:async()=>{signedOut=true;}}));
  await screen.findByLabelText('Current password');
  fireEvent.change(screen.getByLabelText('Current password'),{target:{value:'Long-Old-Password!'}});
  fireEvent.change(screen.getByLabelText('New password'),{target:{value:'Long-New-Password!'}});
  fireEvent.change(screen.getByLabelText('Confirm password'),{target:{value:'Long-New-Password!'}});
  fireEvent.click(screen.getByRole('button',{name:'Change password'}));
  await waitFor(()=>assert.deepEqual(submitted,['Long-Old-Password!','Long-New-Password!']));
  await screen.findByRole('heading',{name:'Welcome back'});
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
