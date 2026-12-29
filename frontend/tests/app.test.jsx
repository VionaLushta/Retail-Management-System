import test, { afterEach } from 'node:test';
import assert from 'node:assert/strict';
import React from 'react';
import { MemoryRouter } from 'react-router-dom';
import { createApi, ApiError } from '../src/services/api';
import { allowed, cartTotal, pence, money, cartCompatiblePrice } from '../src/services/policy';
import { createDemoApi, demoUser, products } from '../src/demo/fixtures';
import { useStream } from '../src/hooks/useStream';
import { AppProvider, startsInDemo } from '../src/contexts/AppContext';
import AppRoutes from '../src/routes/AppRoutes';
import { localProxy } from '../vite.config';
import { imageFor, provenance } from '../src/services/product-images';
import { ProductArt } from '../src/components/UI';
import { ActivityTimeline, InternalAdminNotes } from '../src/components/EntityProfileSections';
import { existsSync } from 'node:fs';
const { render, screen, within, fireEvent, waitFor, cleanup, act } = await import('@testing-library/react');
afterEach(() => { cleanup(); window.sessionStorage.clear(); });
test('a policy close stops stream retries and transient failures have a finite budget', t => {
  const original=window.WebSocket;
  const sockets=[];
  window.WebSocket=class {
    constructor(){ sockets.push(this); }
    close(){}
  };
  function Probe(){ useStream({user_id:1,role:'customer'},false,true); return null; }
  t.mock.timers.enable({apis:['setTimeout']});
  try {
    const first=render(<Probe/>);
    act(()=>{ sockets.at(-1).onclose({code:1008}); t.mock.timers.tick(60000); });
    assert.equal(sockets.length,1);
    first.unmount();
    const second=render(<Probe/>);
    for(let i=0;i<7;i++) act(()=>{
      const socket=sockets.at(-1);
      socket.onmessage({data:JSON.stringify({type:'sync',online:true})});
      socket.onclose({code:1011});
      t.mock.timers.tick(30000);
    });
    assert.equal(sockets.length,8);
    second.unmount();
  } finally { window.WebSocket=original; }
});

const forbiddenApi = () => ({ me:async()=>{throw new Error('Network forbidden in demo');} });
function mount(path='/app/overview', demo=true, apiFactory=forbiddenApi) {
  const makeApi = options => ({ readiness: async () => ({status:'ready'}),
    eurQuote: async (items, quoteOptions = {}) => {
      const subtotal = items.reduce((sum, item) => sum + Number(item.unit_price) * item.quantity, 0);
      const delivery_fee = quoteOptions.municipality ? '0.00' : null;
      return { currency:'EUR', items:items.map(item => ({...item, original_unit_price:item.unit_price})),
        exchange_rate:'1.00000000', exchange_rate_date:'2026-12-27', discount:'0.00',
        subtotal:subtotal.toFixed(2), delivery_fee, total:delivery_fee == null ? null : subtotal.toFixed(2),
        quote_complete:Boolean(delivery_fee != null) };
    },
    profileActivity: async () => ({items:[],total:0,page:1,page_size:20}),
    profileNotes: async () => ({items:[],total:0,page:1,page_size:20}),
    productSales: async () => ({historical_source:{signed_units:0,invoices:0,recorded_gbp_value:'0.00'},live_orders_by_currency:[],explanation:'Recorded values only.'}),
    productMovements: async () => ({balance:{available:0,order_reserved:0,manual_reserved:0,physical_total:0,incoming:0},items:[],total:0,counts:[]}),
    entityProfile: async () => ({orders_by_currency:[]}), ...apiFactory(options) });
  return render(<MemoryRouter initialEntries={[path]}><AppProvider initialDemo={demo} apiFactory={makeApi}><AppRoutes/></AppProvider></MemoryRouter>);
}

test('customer create and edit persist in the staff detail while Supervisor sees history read-only', async () => {
  let row;
  let role = 'super_admin';
  const apiFactory = () => ({
    me: async () => demoUser(role),
    list: async () => ({items:row ? [row] : [],total:row ? 1 : 0}),
    detail: async () => row,
    createCustomer: async values => row = { ...values, customer_id:401, has_account:false, customer_revision:'0' },
    updateCustomer: async (id, values) => {
      assert.equal(id, 401);
      assert.equal(values.expected_revision, '0');
      const {expected_revision,...fields}=values;
      return row = {...row,...fields,customer_revision:'1'};
    },
    customerHistory: async (id, options) => {
      assert.equal(String(id),'401');
      assert.equal(options.orderPage,1);
      return {order_count:0,recorded_order_value:'0.00',last_order_at:null,
        orders:{items:[],total:0},invoices:{items:[{invoice_id:1,invoice_no:'TEST-INV',
          total:'12.50',invoice_date:'2026-11-01T12:00:00'}],total:1}};
    },
  });
  mount('/app/customers',false,apiFactory);
  fireEvent.click(await screen.findByRole('button',{name:'Create customer'}));
  fireEvent.change(screen.getByLabelText('Source ID'),{target:{value:'TEST-401'}});
  fireEvent.change(screen.getByLabelText('First name'),{target:{value:'Synthetic'}});
  fireEvent.change(screen.getByLabelText('Last name'),{target:{value:'Customer'}});
  fireEvent.click(screen.getByRole('button',{name:'Save customer'}));
  fireEvent.click(await screen.findByRole('link',{name:'View created customer'}));
  fireEvent.click(await screen.findByRole('button',{name:'Edit customer'}));
  fireEvent.change(screen.getByLabelText('City'),{target:{value:'Test City'}});
  fireEvent.click(screen.getByRole('button',{name:'Save customer'}));
  await screen.findByText('Test City');
  await screen.findByText('No recorded orders.');
  cleanup();
  role='supervisor';
  mount('/app/customers/401',false,apiFactory);
  await screen.findByText('Test City');
  assert.ok(await screen.findByRole('link',{name:'TEST-INV'}));
  assert.equal(screen.queryByRole('button',{name:'Edit customer'}),null);
});

test('inventory refreshes low-stock results after a manual correction and remount', async () => {
  let quantity = 4;
  const product = { product_id: 700, stock_code: 'TEST-STOCK', description: 'Synthetic fixture',
    current_price: '2.50', is_active: true };
  const createInventoryApi = () => ({
    me: async () => demoUser('super_admin'),
    list: async (resource, { lowStock }) => {
      assert.equal(resource, 'inventory');
      const items = lowStock && quantity > 5 ? [] : [{ ...product, stock_quantity: quantity }];
      return { items, total: items.length };
    },
    updateStock: async (id, previous, next) => {
      assert.equal(id, product.product_id);
      assert.equal(previous, quantity);
      quantity = next;
    },
  });
  mount('/app/inventory', false, createInventoryApi);
  await screen.findByText('Low stock', { exact: true });
  fireEvent.click(screen.getByLabelText('Low stock only'));
  const input = await screen.findByLabelText('Stock quantity for TEST-STOCK');
  fireEvent.change(input, { target: { value: '6' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save', exact: true }));
  await screen.findByText('No matching products.');
  assert.equal(quantity, 6);
  cleanup();
  mount('/app/inventory', false, createInventoryApi);
  const restored = await screen.findByLabelText('Stock quantity for TEST-STOCK');
  assert.equal(restored.value, '6');
});

test('stock history next page loads the next adjustments', async () => {
  const pages = [];
  mount('/app/inventory', false, () => ({
    me: async () => demoUser('super_admin'),
    list: async () => ({total:1, items:[{product_id:1, stock_code:'QA', description:'Test', stock_quantity:5, inventory_version:1}]}),
    inventoryHistory: async (id, page) => {
      pages.push(page);
      return {page, total:21, items:[]};
    },
  }));
  fireEvent.click(await screen.findByRole('button', {name:'Stock history'}));
  const history = await screen.findByRole('region', {name:'Stock history'});
  fireEvent.click(history.querySelector('[aria-label="Next page"]'));
  await screen.findByText(/Page 2 of 2/);
  assert.deepEqual(pages, [1, 2]);
});

test('signed-out users see when the live database is unavailable', async () => {
  mount('/login', false, () => ({
    me: async () => { throw new ApiError(401); },
    readiness: async () => { throw new ApiError(503); },
  }));
  await screen.findByText('The database is unavailable. Live sign-in requires a database connection.');
  fireEvent.click(screen.getByText('Explore the isolated demo'));
  fireEvent.click(screen.getByRole('button', {name:'Customer'}));
  await screen.findByRole('heading', {name:/Little things/});
});
async function asRole(role) {
  mount('/login', false);
  fireEvent.click(screen.getByText('Explore the isolated demo'));
  fireEvent.click(screen.getByRole('button',{name:role}));
}
test('role boundaries permit real expenses only for administrators',()=>{
  assert.equal(allowed('supervisor','users'),false);
  assert.equal(allowed('supervisor','products'),true);
  assert.equal(allowed('payment_admin','products'),false);
  assert.equal(allowed('payment_admin','invoices'),true);
  assert.equal(allowed('expense_demo','expenses',false),false);
  assert.equal(allowed('expense_demo','expenses',true),true);
  assert.equal(allowed('super_admin','expenses',false),true);
  assert.equal(allowed('supervisor','expenses',false),false);
  assert.equal(allowed('customer','customers'),false);
  assert.equal(allowed('invented','overview'),false);
});
test('live financial report forwards date filters and labels recorded orders', async () => {
  const calls = [];
  mount('/app/reports', false, () => ({
    me: async () => demoUser('supervisor'),
    list: async (resource, filters) => {
      assert.equal(resource, 'finance/report');
      calls.push(filters);
      return {start:filters.start || '2026-11-01', end:filters.end || '2026-11-28',
        group:filters.group, order_count:2, order_value:'10.25', product_count:6, customer_count:3,
        cancelled_order_count:1, cancelled_order_value:'4.25',
        orders:[{period:'2026-11-01',order_count:2,order_value:'10.25'}],
        top_products:[{product_id:7,stock_code:'X7',description:'Synthetic widget',quantity:4}],
        expenses:null, expense_total:null};
    },
  }));
  await screen.findByText('Recorded order value');
  assert.ok(screen.getByText('Cancelled orders', {exact:true}));
  assert.ok(screen.getByText('Cancelled order value'));
  assert.ok(screen.getByText(new Intl.NumberFormat('en-GB', {style:'currency', currency:'GBP'}).format(4.25)));
  assert.ok(screen.getByText('Quantities include items from cancelled orders.'));
  assert.ok(screen.getByText(/Realized revenue and profit are unavailable/));
  assert.ok(screen.getByText('Expense records are unavailable.'));
  fireEvent.change(screen.getByLabelText('From'), {target:{value:'2026-11-01'}});
  fireEvent.change(screen.getByLabelText('Through'), {target:{value:'2026-11-02'}});
  fireEvent.change(screen.getByLabelText('Group by'), {target:{value:'day'}});
  fireEvent.click(screen.getByRole('button',{name:'Apply dates'}));
  await screen.findByText(/2026-11-01 through 2026-11-02/);
  assert.deepEqual([calls.at(-1).start,calls.at(-1).end,calls.at(-1).group],['2026-11-01','2026-11-02','day']);
});

test('live expense form records and cancels through the API after confirmation', async () => {
  let row;
  mount('/app/expenses', false, () => ({
    me: async () => demoUser('super_admin'),
    list: async (resource, {status}) => {
      assert.equal(resource,'finance/expenses');
      return row && (status === 'cancelled' ? row.cancelled_at : !row.cancelled_at) ?
        {items:[row],total:1} : {items:[],total:0};
    },
    createExpense: async body => { row = {...body,expense_id:4,cancelled_at:null}; },
    cancelExpense: async id => { assert.equal(id,4); row.cancelled_at = '2026-11-28T12:00:00Z'; },
  }));
  await screen.findByText('No expenses in this view');
  fireEvent.click(screen.getByRole('button', {name:'Add expense'}));
  for (const [label,value] of Object.entries({
    Category:'Hosting', Description:'Synthetic expense', 'Amount (GBP)':'19.99', Date:'2026-11-28',
  })) fireEvent.change(screen.getByLabelText(label), {target:{value}});
  fireEvent.click(screen.getByRole('button', {name:'Save expense'}));
  await screen.findByText('Synthetic expense');
  fireEvent.click(screen.getByRole('button', {name:'Cancel expense',exact:true}));
  assert.equal(row.cancelled_at,null);
  fireEvent.click(screen.getByRole('button', {name:'Confirm cancellation'}));
  await screen.findByText('Expense cancelled.');
  fireEvent.change(screen.getByLabelText('Expense status'), {target:{value:'cancelled'}});
  await screen.findByText('Synthetic expense');
});

test('integer-pence cart totals and quantity bounds',()=>{
  assert.equal(cartTotal([{product:{current_price:'0.10'},quantity:3},{product:{current_price:'0.20'},quantity:1}]),50);
  for(const price of ['-2','NaN','1.234','1e2'])assert.throws(()=>pence(price));
  assert.throws(()=>cartTotal([{product:{current_price:'1.00'},quantity:0}]));
  assert.throws(()=>cartTotal([{product:{current_price:'1.00'},quantity:100}]));
});
test('API enforces same-origin base and fixed resource allowlist',()=>{
  assert.throws(()=>createApi({base:'https://other.invalid'}));
  assert.throws(()=>createApi().list('password_reset_tokens'));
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
test('API requests allow bounded time for slow development database reads',async()=>{
  const delays=[];
  const originalSetTimeout=globalThis.setTimeout, originalClearTimeout=globalThis.clearTimeout;
  const api=createApi({fetcher:async()=>({ok:true,status:200,json:async()=>({})})});
  try {
    globalThis.setTimeout=(callback,delay)=>{delays.push(delay);return 1;};
    globalThis.clearTimeout=()=>{};
    await api.me();
  } finally { globalThis.setTimeout=originalSetTimeout; globalThis.clearTimeout=originalClearTimeout; }
  assert.deepEqual(delays,[30000]);
});
test('login uses exact cookie-session contract and listing encodes search',async()=>{
  const calls=[];
  const api=createApi({fetcher:async(...args)=>{calls.push(args);return {ok:true,status:200,json:async()=>({})};}});
  await api.login('test@example.invalid','synthetic');await api.list('products',{page:2,search:'a&b'});
  assert.equal(calls[0][0],'/api/auth/login');assert.equal(calls[0][1].method,'POST');
  assert.equal(calls[0][1].credentials,'same-origin');assert.equal(calls[0][1].redirect,'error');
  assert.equal(new URL(calls[1][0],'http://127.0.0.1').searchParams.get('search'),'a&b');
});
test('order submission allows a longer bounded database round trip',async()=>{
  let request;
  const delays=[];
  const originalSetTimeout=globalThis.setTimeout, originalClearTimeout=globalThis.clearTimeout;
  const api=createApi({fetcher:async(...args)=>{request=args;return {ok:true,status:201,json:async()=>({order_id:'88'})};}});
  try {
    globalThis.setTimeout=(callback,delay)=>{delays.push(delay);return 1;};
    globalThis.clearTimeout=()=>{};
    await api.placeOrder({request_id:'00000000-0000-4000-8000-000000000001'});
  } finally { globalThis.setTimeout=originalSetTimeout; globalThis.clearTimeout=originalClearTimeout; }
  assert.equal(request[0],'/api/my/orders');
  assert.deepEqual(delays,[45000]);
});
test('360 profile API scopes entity ids, encodes activity filters and preserves note concurrency fields', async()=>{
  const calls=[];
  const api=createApi({fetcher:async(...args)=>{calls.push(args);return {ok:true,status:200,json:async()=>({items:[]})};}});
  await api.profileActivity('product',42,{search:'price update',category:'pricing',page:2});
  await api.createProfileNote('customer',19,'Follow up','00000000-0000-4000-8000-000000000001');
  await api.updateProfileNote(5,'Updated note',3);
  await api.profileNoteHistory(5);
  await api.productSales(42);
  assert.equal(new URL(calls[0][0],'http://127.0.0.1').pathname,'/api/profiles/product/42/activity');
  assert.equal(new URL(calls[0][0],'http://127.0.0.1').searchParams.get('search'),'price update');
  assert.equal(calls[1][1].method,'POST');
  assert.equal(JSON.parse(calls[1][1].body).request_id,'00000000-0000-4000-8000-000000000001');
  assert.equal(calls[2][1].method,'PATCH');
  assert.equal(JSON.parse(calls[2][1].body).expected_version,3);
  assert.equal(calls[3][0],'/api/profiles/notes/5/history');
  assert.equal(calls[4][0],'/api/profiles/products/42/sales');
  assert.throws(()=>api.profileActivity('invoice',42));
  assert.throws(()=>api.profileNotes('order','../1'));
});
test('360 activity filters and Super Admin notes render persisted API results', async()=>{
  let note=null;
  let activityParams;
  const apiFactory=()=>({
    me:async()=>demoUser('super_admin'),
    profileActivity:async(_type,_id,params)=>{activityParams=params;return {items:[{event_id:'product-order:8',event_type:'product_order_recorded',category:'order',description:'Product included in order #8',created_at:'2026-12-01T10:00:00Z',actor_id:'3',actor_role:'customer',previous_values:{},new_values:{quantity:2},related_entity_type:'order',related_entity_id:'8',reason:null,metadata:{customer_account_id:'3'}}],total:1,page:1,page_size:20};},
    profileNotes:async()=>({items:note?[note]:[],total:Number(Boolean(note)),page:1,page_size:20}),
    createProfileNote:async(_type,_id,body,requestId)=>note={note_id:9,body,request_id:requestId,created_by_name:'QA Admin',created_at:'2026-12-01T10:00:00Z',version:1},
    updateProfileNote:async()=>note,
    profileNoteHistory:async()=>({items:[]}),
  });
  render(<MemoryRouter><AppProvider initialDemo={false} apiFactory={apiFactory}><ActivityTimeline entityType="product" entityId="42"/><InternalAdminNotes entityType="product" entityId="42"/></AppProvider></MemoryRouter>);
  assert.ok(await screen.findByText('Product included in order #8'));
  assert.ok(screen.getByRole('link',{name:'Open related order #8'}));
  assert.ok(screen.getByRole('link',{name:'Open customer account #3'}));
  fireEvent.change(screen.getByLabelText('Search history'),{target:{value:'price'}});
  fireEvent.click(screen.getByRole('button',{name:'Search history'}));
  await waitFor(()=>assert.equal(activityParams.search,'price'));
  fireEvent.change(screen.getByLabelText('Add internal note'),{target:{value:'Confirm return receipt'}});
  fireEvent.click(screen.getByRole('button',{name:'Add note'}));
  assert.ok(await screen.findByText('Confirm return receipt'));
  assert.equal(note.body,'Confirm return receipt');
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
test('Super Admin demo exposes shared communication actions without inventing live messages',async()=>{
  mount('/admin');
  assert.ok(await screen.findByRole('link',{name:'Communication Center'}));
  fireEvent.click(screen.getByRole('link',{name:'Notifications'}));
  assert.ok(await screen.findByRole('heading',{name:'Notifications'}));
  assert.ok(screen.getByText('This synthetic workspace has no real messages or notification history.'));
  fireEvent.click(screen.getByRole('link',{name:'Messages'}));
  assert.ok(await screen.findByRole('heading',{name:'Communication Center'}));
  assert.ok(screen.getByText('This synthetic workspace has no real messages or notification history.'));
  fireEvent.click(screen.getByRole('button', {name:'New Message'}));
  assert.ok(screen.getByRole('dialog',{name:'New Message'}));
  const recipient = await screen.findByRole('combobox', {name:'Recipient'});
  assert.ok(await screen.findByRole('option', {name:/Arta Demo.*Customer/}));
  assert.ok(screen.getByRole('option', {name:/Lira Demo.*Courier/}));
  fireEvent.change(recipient, {target:{value:'803'}});
  fireEvent.change(screen.getByLabelText('Subject'), {target:{value:'Test delivery'}});
  fireEvent.change(screen.getByLabelText('Message'), {target:{value:'Isolated demo message'}});
  fireEvent.click(screen.getByRole('button', {name:'Send message'}));
  assert.ok(await screen.findByText('Demo message recorded locally.'));
});
test('read-only admin navigation excludes users and modifications',async()=>{
  await asRole('Read-Only Admin');fireEvent.click(await screen.findByRole('link',{name:'Products'}));
  assert.ok(await screen.findByText('WHITE HANGING HEART T-LIGHT HOLDER'));
  assert.equal(screen.queryByRole('link',{name:'Team Accounts'}),null);
  assert.equal(screen.queryByRole('button',{name:'Add record'}),null);
});
test('expense manager interface is distinct and cannot navigate business records',async()=>{
  await asRole('Expense Manager');assert.ok(await screen.findByRole('heading',{name:'Expense overview'}));
  assert.equal(screen.queryByRole('link',{name:'Products'}),null);
  fireEvent.click(screen.getByRole('link',{name:'Expenses'}));
  assert.ok(await screen.findByRole('heading',{name:'Expense workspace'}));
});
test('expense demo edits only in memory with explicit notice',async()=>{
  await asRole('Expense Manager');fireEvent.click(await screen.findByRole('link',{name:'Expenses'}));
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
test('demo cart quantities calculate correctly and checkout cannot submit',async()=>{
  await asRole('Customer');fireEvent.click(await screen.findByRole('link',{name:/85123A/}));
  fireEvent.click(await screen.findByRole('button',{name:'Add to preview bag'}));
  assert.ok(await screen.findByRole('heading',{name:'Your shopping bag'}));
  fireEvent.click(screen.getByRole('button',{name:'Increase WHITE HANGING HEART T-LIGHT HOLDER'}));
  assert.ok(screen.getAllByText('£5.10').length>=1);
  fireEvent.click(screen.getByRole('link',{name:'Review checkout'}));
  assert.equal(screen.getByRole('button',{name:/^Place order/}).disabled,true);
  assert.equal(screen.getByLabelText('Email').autocomplete,'off');
  assert.equal(screen.getByLabelText('Email').value,'');
  const preview={
    'First name':'Demo','Last name':'Customer','Email':'preview@example.test',
    'Delivery address':'1 Preview Street',City:'Preview City','Postal code':'10000',
  };
  for(const [label,value] of Object.entries(preview)) fireEvent.change(screen.getByLabelText(label),{target:{value}});
  fireEvent.click(screen.getByRole('button',{name:'Review delivery details'}));
  assert.ok(await screen.findByRole('heading',{name:'Order review preview'}));
  assert.ok(screen.getByText('preview@example.test'));
  assert.equal(screen.getByRole('button',{name:/^Place order/}).disabled,true);
  fireEvent.click(screen.getByRole('button',{name:'Back to edit details'}));
  fireEvent.change(screen.getByLabelText('Email'),{target:{value:'not-an-email'}});
  fireEvent.click(screen.getByRole('button',{name:'Review delivery details'}));
  assert.ok(screen.getByRole('heading',{name:'Delivery details preview'}));
  fireEvent.change(screen.getByLabelText('Email'),{target:{value:preview.Email}});
  fireEvent.click(screen.getByRole('button',{name:'Review delivery details'}));
  fireEvent.click(screen.getByRole('link',{name:'Continue to live customer checkout'}));
  assert.ok(await screen.findByRole('heading',{name:'Customer sign in'}));
  assert.ok(screen.getByRole('button',{name:/Continue to live sign-in/}));
});
test('catalog quick add enforces availability and the current stock limit', async () => {
  const available={product_id:3,stock_code:'TEST-A',description:'Synthetic active product',
    current_price:'2.50',is_active:true,stock_quantity:1};
  const inactive={product_id:4,stock_code:'TEST-B',description:'Synthetic inactive product',
    current_price:'3.00',is_active:false,stock_quantity:5};
  mount('/store/catalog', false, () => ({
    me:async()=>demoUser('customer'),
    list:async()=>({items:[available,inactive],total:2}),
  }));
  const add=await screen.findByRole('button',{name:'Add Synthetic active product to bag'});
  const blocked=screen.getByRole('button',{name:'Add Synthetic inactive product to bag'});
  assert.equal(blocked.disabled,true);
  fireEvent.click(add);
  assert.ok(await screen.findByRole('heading',{name:'Your shopping bag & checkout'}));
  const increase=await screen.findByRole('button',{name:'Increase Synthetic active product'});
  assert.equal(increase.disabled,true);
  assert.equal(screen.queryByRole('button',{name:'Remove Synthetic inactive product'}),null);
  assert.ok(screen.getByRole('link',{name:'Shopping bag, 1 items'}));
});
test('live bag survives reload, stays isolated by account and remembers removals', async () => {
  let signedIn = { ...demoUser('customer'), user_id: 81 };
  const product = { product_id: 444, stock_code: 'TEST-BAG', description: 'Synthetic bag product',
    current_price: '2.50', is_active: true, stock_quantity: 4 };
  const api = () => ({
    me: async () => { if (!signedIn) throw new ApiError(401); return signedIn; },
    list: async () => ({items:[product],total:1}),
  });
  mount('/store/catalog', false, api);
  fireEvent.click(await screen.findByRole('button', {name:'Add Synthetic bag product to bag'}));
  assert.ok(await screen.findByRole('heading', {name:'Your shopping bag & checkout'}));
  fireEvent.click(await screen.findByRole('button', {name:'Increase Synthetic bag product'}));
  cleanup();
  mount('/store/cart', false, api);
  await screen.findByRole('link', {name:'Shopping bag, 2 items'});
  cleanup();
  signedIn = { ...signedIn, user_id:82 };
  mount('/store/cart', false, api);
  await screen.findByText('Your bag is empty');
  cleanup();
  signedIn = null;
  mount('/store/cart', false, api);
  await screen.findByText('Your bag is waiting');
  cleanup();
  signedIn = { ...demoUser('customer'), user_id:81 };
  mount('/store/cart', false, api);
  fireEvent.click(await screen.findByRole('button', {name:'Remove Synthetic bag product'}));
  cleanup();
  mount('/store/cart', false, api);
  await screen.findByText('Your bag is empty');
});

test('EUR checkout loads a live quote when currency is selected and shows the total without submitting', async () => {
  const quoteCalls = [];
  const product = { product_id: 445, stock_code: 'EUR-TEST', description: 'EUR quote test product',
    current_price: '3.39', is_active: true, stock_quantity: 4 };
  const apiFactory = () => ({
    me: async () => ({ ...demoUser('customer'), user_id: 83 }),
    list: async resource => resource === 'public/products' ? { items: [product], total: 1 } : { items: [], total: 0 },
    detail: async () => product,
    eurQuote: async (items, options = {}) => {
      quoteCalls.push({ items, options });
      return { currency: 'EUR', items: items.map(item => ({ product_id: item.product_id,
        quantity: item.quantity, unit_price: '3.00', original_unit_price: '2.50' })),
        exchange_rate: '1.20000000', exchange_rate_date: '2026-12-24', discount: '0.00',
        subtotal: '3.00', delivery_fee: options.municipality ? '2.30' : null,
        total: options.municipality ? '5.30' : null, quote_complete: Boolean(options.municipality) };
    },
  });
  mount('/store/products/445', false, apiFactory);
  fireEvent.click(await screen.findByRole('button', { name: 'Add to bag' }));
  await screen.findByRole('heading', { name: 'Your shopping bag & checkout' });
  assert.equal(screen.getByLabelText('Currency').value, 'EUR');
  assert.equal((await screen.findByLabelText('Country')).value, 'Kosovo');
  assert.ok((await screen.findAllByText(/€3\.00/)).length >= 1);
  fireEvent.change(screen.getByLabelText('Municipality'), { target: { value: 'Prishtinë' } });
  assert.ok(await screen.findByText('Choose Posta Mali or Posta Lumi to get the delivery quote.'));
  fireEvent.change(screen.getByLabelText('Delivery courier (test)'), { target: { value: 'mali' } });
  await screen.findByText(money(5.30, 'EUR'));
  assert.ok(quoteCalls.length >= 2);
  assert.equal(quoteCalls.filter(call => call.options.municipality && call.options.courier).length, 1);
  assert.equal(quoteCalls[0].items[0].product_id, product.product_id);
  assert.equal(quoteCalls.at(-1).options.municipality, 'Prishtinë');
  assert.equal(quoteCalls.at(-1).options.courier, 'mali');
  assert.equal(screen.getByRole('button', { name: /Place order/ }).disabled, false);
});

test('checkout automatically applies the best active coupon without manual entry', async () => {
  const apiFactory = () => ({
    me: async () => ({ ...demoUser('customer'), user_id: 84 }),
    detail: async () => ({ product_id: 448, stock_code: 'AUTO-COUPON', description: 'Coupon test item',
      current_price: '10.00', is_active: true, stock_quantity: 5 }),
    bestCoupon: async () => ({ coupon: { code: 'SAVE20', percent: 20 } }),
  });
  mount('/store/products/448', false, apiFactory);
  fireEvent.click(await screen.findByRole('button', { name: 'Add to bag' }));
  await screen.findByRole('heading', { name: 'Your shopping bag & checkout' });
  fireEvent.change(screen.getByLabelText('Currency'), { target: { value: 'GBP' } });
  assert.ok(await screen.findByText('Discount'));
  assert.ok(await screen.findByText(/£2\.00/));
  const automaticCouponNotice = await screen.findByText((_, element) =>
    element?.classList?.contains('coupon-auto-applied') &&
    element.textContent.includes('SAVE20') && element.textContent.includes('20% off'));
  assert.ok(automaticCouponNotice);
  assert.ok(screen.queryByLabelText('Coupon code') === null);
});

test('saved delivery details restore Kosovo municipality and house number', async () => {
  const product = { product_id: 449, stock_code: 'SAVED-ADDRESS', description: 'Saved address test',
    current_price: '2.00', is_active: true, stock_quantity: 4 };
  const savedOrder = { order_id: '3', address: 'Rruga Ali Sokoli/Bregu i Diellit, House 5',
    city: 'Pristina', postal_code: '10000', country: 'Kosovo', phone: '+38348663622',
    delivery_address_details: { municipality: 'Prishtinë', house_number: '5' } };
  const apiFactory = () => ({
    me: async () => ({ ...demoUser('customer'), user_id: 85 }),
    list: async resource => resource === 'my/orders' ? { items: [{ order_id: '3' }], total: 1 } : { items: [] },
    detail: async resource => resource === 'my/orders' ? savedOrder : product,
  });
  mount('/store/products/449', false, apiFactory);
  fireEvent.click(await screen.findByRole('button', { name: 'Add to bag' }));
  await screen.findByRole('heading', { name: 'Your shopping bag & checkout' });
  await waitFor(() => assert.equal(screen.getByLabelText('Use this delivery address').checked, true));
  assert.equal(screen.getByLabelText('Municipality').value, 'Prishtinë');
  assert.equal(screen.getByLabelText('Street address').value, 'Rruga Ali Sokoli/Bregu i Diellit');
  assert.equal(screen.getByLabelText('House number').value, '5');
  assert.equal(screen.getByLabelText('Postal code').value, '10000');
  assert.equal(screen.getByLabelText('Phone number').value, '+38348663622');
  fireEvent.change(screen.getByLabelText('Street address'), { target: { value: 'Rruga e re 12' } });
  assert.equal(screen.getByLabelText('Use this delivery address').checked, false);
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
    list: async () => ({ items: [{ product_id: 444, stock_code: 'TEST', description: 'Test product', current_price: '7.77', is_active: true }] }),
    detail: async () => ({ product_id: 444, stock_code: 'TEST', description: 'Test product', current_price: '7.77', is_active: true }),
    placeOrder: async body => {
      requests.push(body);
      return { order_id: '42', customer_id: '9', payment_method: 'card', total: '7.77', courier: 'mali' };
    },
  });
  mount('/store/products/444', false, apiFactory);
  fireEvent.click(await screen.findByRole('button', { name: 'Add to bag' }));
  cleanup();
  mount('/store/cart', false, apiFactory);
  await screen.findByRole('link', { name: 'Shopping bag, 1 items' });
  fireEvent.click(screen.getByRole('button', { name: 'Already have an account? Sign in' }));
  fireEvent.change(await screen.findByLabelText('Email address'), { target: { value: 'guest@example.test' } });
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'A-strong-password' } });
  fireEvent.click(screen.getByRole('button', { name: 'Sign in', exact: true }));
  await screen.findByRole('heading', { name: 'Your shopping bag & checkout' });
  fireEvent.change(screen.getByLabelText('Currency'), { target: { value: 'GBP' } });
  const fields = {
    'First name': 'Test', 'Last name': 'Recipient', 'Delivery courier (test)': 'mali',
    'Street address': '1 Test Street', City: 'Test City', 'Postal code': '10000',
    Country: 'Test Country', 'Phone number': '+383 44123456',
  };
  for (const [label, value] of Object.entries(fields)) {
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
  }
  await waitFor(() => assert.equal(screen.getByRole('button', { name: /Place order/ }).disabled, false));
  fireEvent.click(screen.getByRole('radio', { name: /Card on delivery/ }));
  assert.equal(screen.getByRole('button', { name: /Place order/ }).disabled, false);
  fireEvent.click(screen.getByRole('button', { name: /Place order/ }));
  assert.ok(await screen.findByText('Confirm the delivery address by checking “Use this delivery address”.'));
  assert.equal(document.activeElement, screen.getByLabelText('Use this delivery address'));
  const mapUrl = new URL(screen.getByRole('link', { name: 'Check address in Google Maps' }).href);
  assert.equal(mapUrl.searchParams.get('query'), '1 Test Street, Test City, 10000, Test Country');
  fireEvent.click(screen.getByLabelText('Use this delivery address'));
  fireEvent.change(screen.getByLabelText('Street address'), { target: { value: '2 Test Street' } });
  assert.equal(screen.getByLabelText('Use this delivery address').checked, false);
  fireEvent.change(screen.getByLabelText('Street address'), { target: { value: fields['Street address'] } });
  fireEvent.click(screen.getByLabelText('Use this delivery address'));
  act(() => {
    const placeOrder = screen.getByRole('button', { name: /Place order/ });
    fireEvent.click(placeOrder);
    fireEvent.click(placeOrder);
  });
  assert.ok(await screen.findByText('Order #42 · Customer #9'));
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
    orderLifecycle: async id => {
      assert.equal(id,'42');
      return {...order,payment_status:'outstanding',shipment_status:'out_for_delivery',currency:'EUR',
        customer_name:'Test Buyer',address:'1 Test Street',city:'Pristina',postal_code:'10000',country:'Kosovo',
        items:[{product_id:2,stock_code:'TEST-2',description:'Test product',quantity:2,unit_price:'2.50'}],
        status_history:[{status:'pending',at:'2026-11-28T12:00:00Z'}],shipment_history:[],returns:[]};
    },
  });
  mount('/store/orders', false, apiFactory);
  assert.ok(await screen.findByText('Shipped'));
  fireEvent.click(screen.getByRole('link', { name: 'View order' }));
  assert.ok(await screen.findByText('Test product'));
  assert.ok(screen.getByText('1 Test Street, Pristina, 10000, Kosovo'));
  assert.ok(screen.getByRole('tab',{name:'Delivery & Tracking'}));
  fireEvent.click(screen.getByRole('tab',{name:'Products'}));
  assert.ok(screen.getByRole('table',{name:'Ordered products'}));
});

test('Super Admin order profile uses the real lifecycle and invoice APIs across tabs',async()=>{
  const lifecycle={order_id:'42',user_id:'9',customer_name:'Test Buyer',email:'buyer@example.test',
    created_at:'2026-11-28T12:00:00Z',status:'delivered',payment_status:'paid',total:'5.00',currency:'EUR',
    payment_method:'cash',shipment_status:'delivered',assigned_courier:'Courier One',items:[
      {product_id:2,stock_code:'SKU-2',description:'Saved order item',quantity:2,unit_price:'2.50'}],
    status_history:[{status:'confirmed',at:'2026-11-28T12:30:00Z'}],shipment_history:[{status:'delivered',at:'2026-11-29T12:00:00Z'}],
    returns:[],threads:[{id:'thread-1',subject:'Delivery question',created_at:'2026-11-28T12:45:00Z'}],invoice_no:'RS-42'};
  mount('/app/orders/42',false,()=>({
    me:async()=>demoUser('super_admin'),
    detail:async(resource,id)=>{assert.equal(resource,'staff/orders');assert.equal(id,'42');return lifecycle;},
    orderLifecycle:async id=>{assert.equal(id,'42');return lifecycle;},
    operationalInvoice:async id=>{assert.equal(id,'42');return {invoice_no:'RS-42',currency:'EUR',total:'5.00',delivery_fee:'0.00',paid:'5.00',refunded:'0.00',outstanding:'0.00',payment_status:'paid',payments:[{kind:'payment',amount:'5.00',method:'cash',recorded_at:'2026-11-29T12:05:00Z'}]};},
    communicationThread:async(id,action)=>{assert.equal(id,'thread-1');assert.equal(action,'list');return [{id:'message-1',body:'Courier confirmed delivery',sender_id:'9',sender_name:'Test Buyer',sender_role:'customer',created_at:'2026-11-29T12:00:00Z',read_at:null}];},
    profileNotes:async()=>({items:[],total:0}),
    list:async()=>({items:[],total:0}),
  }));
  assert.ok(await screen.findByRole('heading',{name:'Order #42'}));
  assert.ok(await screen.findByRole('heading',{name:'Order progress'}));
  assert.ok(screen.getByRole('heading',{name:'Financial summary'}));
  assert.ok(screen.getByRole('heading',{name:'Recent activity'}));
  assert.ok(screen.getByRole('heading',{name:'Delivery details'}));
  assert.ok(await screen.findByRole('heading',{name:'Internal notes'}));
  assert.ok(screen.getAllByRole('link',{name:/Test Buyer/}).length>=1);
  assert.ok(screen.getAllByText('Courier One').length>=1);
  fireEvent.click(screen.getByText('Actions'));
  fireEvent.click(screen.getByRole('button',{name:'Process return'}));
  assert.equal(screen.getByRole('tab',{name:'Returns & Refunds'}).getAttribute('aria-selected'),'true');
  fireEvent.click(screen.getByRole('tab',{name:'Payments & Invoices'}));
  assert.ok(await screen.findByRole('link',{name:/Invoice RS-42/}));
  assert.ok(screen.getByText(/payment \| €5\.00/i));
  fireEvent.click(screen.getByRole('tab',{name:'Communications'}));
  assert.ok(screen.getByRole('link',{name:'Open conversation in Communication Center'}));
  assert.ok(await screen.findByText('Courier confirmed delivery'));
  assert.ok(screen.getByText('Received | Unread'));
});


test('checkout refreshes stale prices without clearing delivery and recovers a lost response after reload', async () => {
  const requests = [];
  let committed = false;
  let lookup = false;
  const apiFactory = () => ({
    me: async () => demoUser('customer'),
    detail: async () => ({ product_id: 446, stock_code: 'TEST', description: 'Synthetic lamp', current_price: '7.77', is_active: true }),
    quoteOrder: async () => [{product_id:446, unit_price:'8.00', available:true}],
    placeOrder: async payload => {
      requests.push(payload);
      if (requests.length === 1) throw new ApiError(409);
      committed = true;
      throw new ApiError(0);
    },
    orderByRequest: async reference => {
      assert.equal(reference, requests[1].request_id);
      if (!lookup || !committed) throw new ApiError(404);
      return {order_id:'88', payment_method:'cash', total:'8.00', status:'recorded'};
    },
  });
  mount('/store/products/446', false, apiFactory);
  fireEvent.click(await screen.findByRole('button', {name:'Add to bag'}));
  await screen.findByRole('heading', {name:'Your shopping bag & checkout'});
  fireEvent.change(screen.getByLabelText('Currency'), {target:{value:'GBP'}});
  for (const [label, value] of Object.entries({
    'Street address':'1 Test Street', City:'Test City', 'Postal code':'10000',
    Country:'Test Country', 'Phone number':'+383 44123456', 'Delivery courier (test)':'lumi',
  })) fireEvent.change(screen.getByLabelText(label), {target:{value}});
  fireEvent.click(screen.getByLabelText('Use this delivery address'));
  fireEvent.click(screen.getByRole('button', {name:/Place order/}));
  await screen.findByText(/Synthetic lamp changed/);
  assert.equal(screen.getByLabelText('Street address').value, '1 Test Street');
  const button = screen.getByRole('button', {name:/Place order/});
  fireEvent.click(button);
  fireEvent.click(button);
  await screen.findByText(/We could not confirm the submission/);
  assert.ok(await screen.findByText(/No order was found for this reference/));
  const retry = screen.getByRole('button', {name:'Retry same order'});
  assert.equal(retry.disabled, false);
  fireEvent.change(screen.getByLabelText('Street address'), {target:{value:'2 Test Street'}});
  fireEvent.click(retry);
  await screen.findByText(/We could not confirm the submission/);
  assert.equal(requests.length, 3);
  assert.equal(requests[2].request_id, requests[1].request_id);
  assert.equal(requests[2].items[0].unit_price, '8.00');
  assert.notEqual(requests[0].request_id, requests[1].request_id);
  assert.ok(!window.sessionStorage.getItem('retail-checkout:1').includes('1 Test Street'));
  lookup = true;
  cleanup();
  mount('/store/checkout', false, apiFactory);
  await screen.findByRole('heading', {name:'Order confirmed'});
  assert.equal(screen.getByRole('link', {name:'View order receipt'}).getAttribute('href'), '/store/order-history/88');
  assert.equal(requests.length, 3);
});

test('checkout rejects a phone number mistakenly filled as the street address',async()=>{
  let submissions=0;
  const apiFactory=()=>({
    me:async()=>demoUser('customer'),
    detail:async()=>({product_id:447,stock_code:'TEST-447',description:'Address test product',current_price:'2.00',is_active:true}),
    placeOrder:async()=>{submissions++;return {order_id:'90',payment_method:'cash',total:'2.00'};},
  });
  mount('/store/products/447',false,apiFactory);
  fireEvent.click(await screen.findByRole('button',{name:'Add to bag'}));
  await screen.findByRole('heading',{name:'Your shopping bag & checkout'});
  fireEvent.change(screen.getByLabelText('Currency'),{target:{value:'GBP'}});
  for(const [label,value] of Object.entries({
    'Street address':'+38348622622',City:'Pristina','Postal code':'10000',Country:'Kosovo',
    'Phone number':'+38348663622','Delivery courier (test)':'lumi',
  }))fireEvent.change(screen.getByLabelText(label),{target:{value}});
  fireEvent.click(screen.getByLabelText('Use this delivery address'));
  fireEvent.click(screen.getByRole('button',{name:/Place order/}));
  assert.ok(await screen.findByText(/street address is a phone number/i));
  assert.equal(screen.getByLabelText('Street address').value, '');
  assert.equal(document.activeElement, screen.getByLabelText('Street address'));
  assert.equal(submissions,0);
});

test('customer order history opens a real receipt and displays the saved price', async () => {
  const record = {order_id:'88', created_at:'2026-11-28T13:00:00Z', payment_method:'cash', total:'8.00', status:'recorded'};
  mount('/store/order-history', false, () => ({
    me: async () => demoUser('customer'),
    list: async resource => {
      assert.equal(resource, 'my/orders');
      return {items:[record], total:1, page:1, page_size:12};
    },
    detail: async (resource, id) => {
      assert.equal(resource, 'my/orders'); assert.equal(id, '88');
      return {...record, items:[{stock_code:'TEST', description:'Saved historical lamp', quantity:2, unit_price:'4.00'}]};
    },
  }));
  fireEvent.click(await screen.findByRole('link', {name:'Order #88'}));
  await screen.findByText('Saved historical lamp');
  assert.ok(screen.getByText('£4.00'));
  assert.ok(screen.getByText(/Payment has not been confirmed/));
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

test('live team settings refresh after editing and confirmed deactivation', async () => {
  let row = { ...demoUser('supervisor'), user_id: 22, email: 'member@example.test' };
  const calls = [];
  mount('/app/users', false, () => ({
    me: async () => demoUser('super_admin'),
    list: async (resource, options) => {
      assert.equal(resource, 'users');
      calls.push(options);
      return {items:[row], total:1, page:1, page_size:12};
    },
    updateTeamAccount: async (id, body) => {
      assert.equal(id, 22);
      row = {...row, ...body};
    },
    deactivateTeamAccount: async id => {
      assert.equal(id, 22);
      row = {...row, is_active:false};
    },
  }));
  await screen.findByText('member@example.test');
  fireEvent.click(screen.getByRole('button', {name:'Email'}));
  await waitFor(() => assert.equal(calls.at(-1).sort, 'email'));
  await screen.findByText('member@example.test');
  fireEvent.change(screen.getByRole('combobox', {name:'Filter team role'}), {target:{value:'supervisor'}});
  await waitFor(() => assert.equal(calls.at(-1).role, 'supervisor'));
  fireEvent.click(await screen.findByRole('button', {name:'Edit'}));
  fireEvent.change(screen.getByLabelText('First name'), {target:{value:'Updated'}});
  fireEvent.click(screen.getByRole('button', {name:'Save changes'}));
  await screen.findByText('Updated Operator');
  fireEvent.click(screen.getByRole('button', {name:'Deactivate',exact:true}));
  assert.ok(screen.getByRole('dialog', {name:'Deactivate account?'}));
  assert.equal(row.is_active, true);
  fireEvent.click(screen.getByRole('button', {name:'Deactivate account',exact:true}));
  await screen.findByRole('button', {name:'Reactivate'});
  assert.equal(row.is_active, false);
});
test('missing real session redirects to login',async()=>{
  mount('/app/overview',false,()=>({me:async()=>{throw new ApiError(401);}}));
  assert.ok(await screen.findByRole('heading',{name:'Choose your role'}));
});
test('login error clears password and keeps sign-in usable',async()=>{
  mount('/login/customer',false,()=>({me:async()=>{throw new ApiError(401);},login:async()=>{throw new ApiError(401);}}));
  fireEvent.change(screen.getByLabelText('Email address'),{target:{value:'sample@example.invalid'}});
  fireEvent.change(screen.getByLabelText('Password'),{target:{value:'synthetic'}});
  fireEvent.click(await screen.findByRole('button',{name:'Sign in securely'}));
  assert.ok(await screen.findByRole('alert'));assert.equal(screen.getByLabelText('Password').value,'');
});
test('Super Admin demo keeps operational orders live-only',async()=>{
  mount('/app/orders');
  assert.ok(await screen.findByRole('heading',{name:'Orders',exact:true}));
  assert.ok(screen.getByText('Live order history is not loaded in demo mode'));
  assert.equal(screen.queryByText('DEMO-101'),null);
  assert.ok(screen.getByRole('button',{name:'Open live Orders'}));
  for (const name of ['Orders','Inventory','AI & Business Intelligence','Expenses','Logistics','Communication Center']) {
    assert.ok(within(screen.getByRole('navigation',{name:'Workspace navigation'})).getByRole('link',{name,exact:true}));
  }
  assert.equal(screen.queryByRole('button',{name:'Export CSV'}),null);
  fireEvent.click(screen.getByRole('button',{name:'Open live Orders'}));
  assert.ok(await screen.findByRole('heading',{name:'Super Admin sign in'}));
});

test('demo order detail URL never displays synthetic operational data',async()=>{
  mount('/app/orders/DEMO-102');
  assert.ok(await screen.findByRole('heading',{name:'Orders',exact:true}));
  assert.ok(screen.getByText(/Order #DEMO-102 was not loaded/));
  assert.equal(screen.queryByText('Sample customer 102'),null);
});

test('demo build settings respect explicit login and a live choice after reload',()=>{
  assert.equal(startsInDemo('demo','/admin'),true);
  assert.equal(startsInDemo('demo','/login/super-admin'),false);
  window.sessionStorage.setItem('retail-workspace-mode','live');
  assert.equal(startsInDemo('demo','/app/orders'),false);
});
test('an existing Super Admin session returns from demo to the requested live page',async()=>{
  let inventoryRequests = 0;
  mount('/app/inventory',true,()=>({
    me:async()=>demoUser('super_admin'),
    list:async(resource)=>{assert.equal(resource,'inventory');inventoryRequests++;return {items:[],total:0};},
  }));
  assert.ok(await screen.findByRole('table',{name:'Inventory demo sample'}));
  assert.equal(inventoryRequests,0);
  fireEvent.click(screen.getByRole('button',{name:'Open live Inventory'}));
  await screen.findByRole('heading',{name:'Inventory',exact:true});
  await waitFor(()=>assert.ok(inventoryRequests>0));
  assert.equal(screen.queryByRole('table',{name:'Inventory demo sample'}),null);
});
test('product creation is available to live Super Admin only',async()=>{
  mount('/app/products');
  await screen.findByText('WHITE HANGING HEART T-LIGHT HOLDER');
  assert.equal(screen.queryByRole('button',{name:'Create product'}),null);
  assert.ok(screen.getByRole('link',{name:'Inventory'}));
  cleanup();
  mount('/app/products',false,()=>({
    me:async()=>demoUser('super_admin'), list:async()=>({items:[],total:0}),
  }));
  assert.ok(await screen.findByRole('link',{name:'Inventory'}));
  assert.ok(screen.getByRole('button',{name:'Create product'}));
  cleanup();
  mount('/app/products',false,()=>({
    me:async()=>demoUser('supervisor'), list:async()=>({items:[],total:0}),
  }));
  await screen.findByRole('navigation',{name:'Records navigation'});
  assert.equal(screen.queryByRole('button',{name:'Create product'}),null);
});

test('live products can be created, edited and toggled with revision checks', async () => {
  let product;
  let duplicate = true;
  let stale = true;
  const apiFactory = () => ({
    me: async () => demoUser('super_admin'),
    list: async resource => {
      assert.equal(resource, 'products');
      return { items: product ? [product] : [], total: Number(Boolean(product)) };
    },
    detail: async (resource, id) => {
      assert.equal(resource, 'products');
      assert.equal(String(id), '700');
      return product;
    },
    createProduct: async body => {
      assert.deepEqual(body, {stock_code:'TEST-CATALOG', description:'Synthetic product', current_price:'5.50'});
      if (duplicate) {
        duplicate = false;
        throw new ApiError(409);
      }
      return product = {...body, product_id:700, is_active:false, catalog_revision:'0'};
    },
    updateProduct: async (id, body) => {
      assert.equal(id, 700);
      assert.equal(body.expected_revision, product.catalog_revision);
      if (stale) {
        stale = false;
        product = {...product, catalog_revision:'1'};
        throw new ApiError(412);
      }
      const {expected_revision, ...values} = body;
      return product = {...product, ...values, catalog_revision:'2'};
    },
    setProductStatus: async (id, body) => {
      assert.equal(id, 700);
      assert.equal(body.expected_revision, product.catalog_revision);
      return product = {...product, is_active:body.is_active,
        catalog_revision:String(Number(product.catalog_revision)+1)};
    },
  });
  mount('/app/products',false,apiFactory);
  fireEvent.click(await screen.findByRole('button',{name:'Create product'}));
  for (const [label,value] of [['Stock code','TEST-CATALOG'],['Description','Synthetic product'],['Current price (GBP)','5.50']])
    fireEvent.change(screen.getByLabelText(label),{target:{value}});
  fireEvent.click(screen.getByRole('button',{name:'Save product'}));
  await screen.findByText('This stock code is already in use.');
  fireEvent.click(screen.getByRole('button',{name:'Save product'}));
  fireEvent.click(await screen.findByRole('link',{name:'View created product'}));
  fireEvent.click(await screen.findByRole('button',{name:'Edit product'}));
  fireEvent.change(screen.getByLabelText('Description'),{target:{value:'Edited fixture'}});
  fireEvent.click(screen.getByRole('button',{name:'Save product'}));
  await screen.findByText(/Another update changed this product/);
  fireEvent.click(screen.getByRole('button',{name:'Close',exact:true}));
  fireEvent.click(await screen.findByRole('button',{name:'Edit product'}));
  fireEvent.change(screen.getByLabelText('Description'),{target:{value:'Edited fixture'}});
  fireEvent.click(screen.getByRole('button',{name:'Save product'}));
  await screen.findByRole('heading',{name:'Edited fixture'});
  fireEvent.click(screen.getByRole('button',{name:'Reactivate product'}));
  fireEvent.click(screen.getByRole('button',{name:'Confirm reactivate'}));
  await screen.findByText('Product reactivated.');
  fireEvent.click(await screen.findByRole('button',{name:'Deactivate product'}));
  fireEvent.click(screen.getByRole('button',{name:'Confirm deactivate'}));
  await screen.findByText('Product deactivated.');
  cleanup();
  mount('/app/products/700',false,apiFactory);
  await screen.findByRole('heading',{name:'Edited fixture'});
  assert.ok(screen.getByRole('button',{name:'Reactivate product'}));
});
test('responsive navigation exposes an accessible mobile control',async()=>{
  mount();await screen.findByRole('heading',{name:'Business overview'});
  fireEvent.click(screen.getByRole('button',{name:'Open navigation'}));
  assert.ok(screen.getByRole('button',{name:'Close navigation'}));
});
test('late live-session expiration cannot replace an explicit demo session',async()=>{
  let expire;
  const apiFactory=({onExpired})=>{expire=onExpired;return {me:()=>new Promise(()=>{})};};
  mount('/login',false,apiFactory);
  fireEvent.click(screen.getByText('Explore the isolated demo'));
  fireEvent.click(screen.getByRole('button',{name:'Super Admin'}));
  await screen.findByRole('heading',{name:'Business overview'});
  act(()=>expire());
  assert.ok(screen.getByRole('heading',{name:'Business overview'}));
});
test('customer and staff navigation keeps the existing role forms separate',async()=>{
  mount('/login/customer',false,()=>({me:async()=>{throw new ApiError(401);}}));
  const staff = await screen.findByRole('link',{name:'Staff Login'});
  assert.ok(screen.getByText('Are you a staff member?'));
  assert.equal(staff.getAttribute('href'),'/staff/login');
  assert.equal(staff.closest('form'),null);
  fireEvent.click(staff);
  await screen.findByRole('heading',{name:'Staff Login'});
  assert.equal(screen.queryByRole('link',{name:'Customer'}),null);
  fireEvent.click(screen.getByRole('link',{name:'Back to Customer Login'}));
  fireEvent.click(await screen.findByRole('link',{name:'Staff Login'}));
  fireEvent.click(await screen.findByRole('link',{name:'Super Admin'}));
  await screen.findByRole('heading',{name:'Super Admin sign in'});
  assert.equal(screen.queryByRole('checkbox'),null);
  fireEvent.click(screen.getByRole('link',{name:'Back to Customer Login'}));
  await screen.findByRole('heading',{name:'Customer sign in'});
});
test('successful real login redirects to role home and logout clears the UI session',async()=>{
  let logoutCalls=0;
  const apiFactory=()=>({me:async()=>{throw new ApiError(401);},
    login:async()=>demoUser('payment_admin'),logout:async()=>{logoutCalls++;},
    list:async()=>({items:[],total:0,page:1,page_size:12})});
  mount('/login/customer',false,apiFactory);
  await screen.findByRole('button',{name:'Sign in securely'});
  fireEvent.change(screen.getByLabelText('Email address'),{target:{value:'sample@example.invalid'}});
  fireEvent.change(screen.getByLabelText('Password'),{target:{value:'synthetic'}});
  fireEvent.click(screen.getByRole('button',{name:'Sign in securely'}));
  fireEvent.click(await screen.findByRole('link',{name:'Continue as Finance workspace'}));
  await screen.findByRole('heading',{name:'Invoices'});
  assert.equal(screen.queryByRole('link',{name:'Expenses'}),null);
  fireEvent.click(screen.getByRole('button',{name:'Sign out'}));
  await screen.findByRole('heading',{name:'Choose your role'});
  assert.equal(logoutCalls,1);
});
test('a live 401 during record loading revokes the frontend session',async()=>{
  const apiFactory=({onExpired})=>({me:async()=>demoUser('supervisor'),list:async()=>{onExpired();throw new ApiError(401);}});
  mount('/app/products',false,apiFactory);
  await screen.findByRole('heading',{name:'Choose your role'});
  assert.equal(screen.queryByRole('navigation',{name:'Workspace navigation'}),null);
});
test('logistics credentials at Super Admin sign-in require an explicit workspace choice', async () => {
  let logoutCalls = 0;
  const apiFactory = () => ({
    me: async () => { throw new ApiError(401); },
    readiness: async () => {},
    login: async () => ({ ...demoUser('super_admin'), role: 'logistics_manager' }),
    logout: async () => { logoutCalls++; },
  });
  mount('/admin', false, apiFactory);
  await screen.findByRole('heading', { name: 'Super Admin sign in' });
  fireEvent.change(screen.getByLabelText('Email address'), { target: { value: 'sample@example.invalid' } });
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'synthetic' } });
  fireEvent.click(screen.getByRole('button', { name: 'Sign in securely' }));
  await screen.findByRole('link', { name: 'Continue as Logistics Manager' });
  assert.equal(screen.queryByRole('navigation', { name: 'Logistics workspace' }), null);
  fireEvent.click(screen.getByRole('button', { name: 'Sign out' }));
  await screen.findByRole('button', { name: 'Sign in securely' });
  assert.equal(logoutCalls, 1);

});
test('read-only workspace loads real sales and submits a date range',async()=>{
  const requests=[];
  const sales={gross_sales:'19.25',returns:'2.00',net_sales:'17.25',invoice_count:2,
    cancellation_count:1,total_products:4,total_customers:2,monthly:[],countries:[],top_products:[],recent:[]};
  mount('/readonly-admin',false,()=>({me:async()=>demoUser('supervisor'),
    salesSummary:async({start,end})=>{requests.push({start,end});return sales;}}));
  await screen.findByText('£17.25');
  fireEvent.change(screen.getByLabelText('From'),{target:{value:'2010-12-01'}});
  fireEvent.change(screen.getByLabelText('Through'),{target:{value:'2010-12-31'}});
  fireEvent.click(screen.getByRole('button',{name:'Apply dates'}));
  await waitFor(()=>assert.deepEqual(requests.at(-1),{start:'2010-12-01',end:'2010-12-31'}));
});
test('read-only users cannot open the super-admin workspace directly',async()=>{
  mount('/admin/products',false,()=>({me:async()=>demoUser('supervisor')}));
  await screen.findByRole('heading',{name:'This space is not available to your account'});
  assert.equal(screen.queryByRole('navigation',{name:'Workspace navigation'}),null);
});
test('product search and numeric sorting work in demo without writes',async()=>{
  mount('/app/products');await screen.findByText('WHITE HANGING HEART T-LIGHT HOLDER');
  fireEvent.click(screen.getByRole('button',{name:'Price'}));
  const rows=await screen.findAllByRole('row');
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
test('registration in demo does not collect data or call real account APIs',async()=>{
  mount('/register');assert.ok(await screen.findByRole('button',{name:'Return to real sign-in'}));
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
  await screen.findByRole('heading',{name:'Customer sign in'});
});

test('forgot password opens a generic confirmation with a resend cooldown',async()=>{
  let email;
  mount('/forgot-password',false,()=>({me:async()=>{throw new ApiError(401);},forgotPassword:async value=>{email=value;return {message:'If an eligible account exists, password reset instructions will be sent.'};}}));
  fireEvent.change(screen.getByLabelText('Email address'),{target:{value:'missing@example.test'}});
  fireEvent.click(screen.getByRole('button',{name:'Send reset link'}));
  await screen.findByRole('heading',{name:'Check your email'});
  assert.equal(email,'missing@example.test');
  assert.match(screen.getByText('If an account exists with this email address, you will receive a password reset link shortly.').textContent,/If an account exists/);
  assert.equal(screen.getByLabelText('Submitted email address').textContent,'missing@example.test');
  assert.equal(screen.getByRole('button',{name:/Resend email/}).disabled,true);
  assert.ok(screen.getByRole('link',{name:'Change email address'}));
  assert.ok(screen.getByRole('link',{name:'Back to sign in'}));
});

test('reset link submits its fragment token and opens the success confirmation',async()=>{
  const token='a'.repeat(43);let submitted;
  mount(`/reset-password#token=${token}`,false,()=>({me:async()=>{throw new ApiError(401);},resetPassword:async(...args)=>{submitted=args;}}));
  fireEvent.change(screen.getByLabelText('New password'),{target:{value:'Long-New-Password!'}});
  fireEvent.change(screen.getByLabelText('Confirm password'),{target:{value:'Long-New-Password!'}});
  fireEvent.click(screen.getByRole('button',{name:'Reset password'}));
  await waitFor(()=>assert.deepEqual(submitted,[token,'Long-New-Password!']));
  await screen.findByRole('heading',{name:'Password reset successful'});
  assert.equal(screen.getAllByRole('link',{name:'Back to sign in'}).length,2);
});

test('reset password visibility controls toggle both fields accessibly',async()=>{
  mount(`/reset-password#token=${'b'.repeat(43)}`,false,()=>({me:async()=>{throw new ApiError(401);}}));
  const password=screen.getByLabelText('New password');
  assert.equal(password.type,'password');
  fireEvent.click(screen.getByRole('button',{name:'Show new password'}));
  assert.equal(password.type,'text');
  fireEvent.click(screen.getByRole('button',{name:'Show confirm password'}));
  assert.equal(screen.getByLabelText('Confirm password').type,'text');
});

test('change email returns to forgot password with the submitted address',async()=>{
  mount({ pathname:'/email-confirmation', state:{ email:'person@example.test',resendAt:Date.now()+60_000 } },false,()=>({me:async()=>{throw new ApiError(401);}}));
  fireEvent.click(screen.getByRole('link',{name:'Change email address'}));
  assert.equal((await screen.findByLabelText('Email address')).value,'person@example.test');
});

test('resend submits the same address and starts a fresh cooldown',async()=>{
  let requested;
  mount({ pathname:'/email-confirmation', state:{ email:'person@example.test',resendAt:Date.now()-1 } },false,()=>({
    me:async()=>{throw new ApiError(401);},forgotPassword:async email=>{requested=email;return {message:'generic'};},
  }));
  fireEvent.click(screen.getByRole('button',{name:'Resend email'}));
  await waitFor(()=>assert.equal(requested,'person@example.test'));
  assert.equal(screen.getByRole('button',{name:/Resend email/}).disabled,true);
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
  assert.equal(new URL(image.src).hostname,'1.bonami.cz');
  assert.match(image.alt,/Reference photo/);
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
  for(const row of illustrated){const image=imageFor(row);if(image.kind==='illustration')assert.ok(existsSync('public'+image.src));}

});
test('preview attaches reference photos only to individually mapped products',async()=>{
  const {items}=await createDemoApi().list('catalog/products');
  assert.equal(items.length,12);
  const photographed=items.filter(row=>imageFor(row));
  assert.equal(photographed.length,12);
  assert.equal(new Set(photographed.map(row=>imageFor(row).src)).size,12);
  const api=createDemoApi();
  const pages=await Promise.all([1,2,3,4,5].map(page=>api.list('catalog/products',{page})));
  const localPhotos=pages.flatMap(page=>page.items).filter(row=>imageFor(row,{localDemo:true}));
  assert.equal(localPhotos.length,20);
  assert.equal(new Set(localPhotos.map(row=>imageFor(row,{localDemo:true}).src)).size,20);
});
test('failed image loading shows that the product photo is unavailable',()=>{
  render(<ProductArt product={{stock_code:'85123A',description:'WHITE HANGING HEART T-LIGHT HOLDER'}}/>);
  const image=screen.getByRole('img',{name:/Reference photo/});
  fireEvent.error(image);
  assert.ok(screen.getByLabelText('Product photo unavailable'));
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

test('Team & access lets a Super Admin update an existing account by email', async () => {
  let submitted;
  mount('/app/users', false, () => ({
    me: async () => demoUser('super_admin'),
    list: async () => ({items:[], total:0}),
    changeAccountRole: async body => { submitted = body; return body; },
  }));
  fireEvent.click(await screen.findByRole('link', { name: 'Change account role' }));
  const roleOptions = Array.from(screen.getByLabelText('New role').options, option => option.value);
  assert.ok(roleOptions.includes('expense_manager'));
  assert.equal(roleOptions.includes('expense_demo'), false);
  fireEvent.change(screen.getByLabelText('Account email'), { target: { value: 'user@example.test' } });
  fireEvent.change(screen.getByLabelText('New role'), { target: { value: 'supervisor' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save role' }));
  await waitFor(() => assert.deepEqual(submitted, { email: 'user@example.test', role: 'supervisor' }));
  assert.ok(document.body.textContent.includes('Read-Only Admin'));
  assert.deepEqual(submitted, { email: 'user@example.test', role: 'supervisor' });
});

test('Read-Only Admin cannot open the role change form directly', async () => {
  mount('/app/users/change-role', false, () => ({me: async () => demoUser('supervisor')}));
  assert.ok(await screen.findByText('This space is not available to your account'));
  assert.equal(screen.queryByLabelText('New role'), null);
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

test('financial performance switches currency, displays ledger KPIs and exports applied filters', async () => {
  const calls = [];
  const exports = [];
  const totals = {order_value:'100.00',invoiced_amount:'80.00',collected_payments:'50.00',
    outstanding_balance:'30.00',refunds:'10.00',net_collections:'40.00',order_count:2,
    cancelled_order_count:1,cancellation_rate:'50.00',expenses:null};
  mount('/app/reports',false,() => ({
    me: async () => demoUser('supervisor'),
    list: async (resource, filters) => {
      if (resource === 'finance/report') return {start:'2024-01-01',end:'2024-01-31',group:'month',
        order_count:0,order_value:'0',cancelled_order_count:0,cancelled_order_value:'0',
        customer_count:0,product_count:0,orders:[],top_products:[],expenses:null,expense_total:null};
      assert.equal(resource,'finance/performance');
      calls.push(filters);
      return {start:filters.start || '2024-01-01',end:filters.end || '2024-01-31',
        group:filters.group,currency:filters.currency,summary:totals,
        quality:{missing_invoices:1,total_mismatches:0,overpayments:0,excess_refunds:0,currency_mismatches:0},
        rows:[{period:'2024-01-01',...totals}],notes:'Confirmed ledger payments and refunds.'};
    },
    financialExport: async (format, filters) => { exports.push({format,filters}); throw new Error('Synthetic download blocked'); }
  }));
  await screen.findByText('Recorded order value');
  fireEvent.click(screen.getByRole('button',{name:'Financial performance'}));
  await screen.findByText('Financial performance by period');
  assert.ok(screen.getByText('Confirmed orders without an invoice: 1'));
  fireEvent.change(screen.getByLabelText('Currency'),{target:{value:'EUR'}});
  fireEvent.change(screen.getByLabelText('Group by'),{target:{value:'year'}});
  fireEvent.click(screen.getByRole('button',{name:'Apply filters'}));
  await screen.findByText(/2024-01-01 through 2024-01-31.*EUR/);
  assert.equal(calls.at(-1).currency,'EUR');
  assert.equal(calls.at(-1).group,'year');
  assert.ok(screen.getAllByText(money(40,'EUR')).length >= 1);
  assert.ok(screen.getAllByText('Unavailable').length >= 1);
  fireEvent.click(screen.getByRole('button',{name:'CSV'}));
  await screen.findByText('Synthetic download blocked');
  assert.deepEqual(exports[0],{format:'csv',filters:{start:'2024-01-01',end:'2024-01-31',group:'year',currency:'EUR'}});
  fireEvent.click(screen.getByRole('button',{name:'Order reports'}));
  await screen.findByText('Recorded order value');
});
