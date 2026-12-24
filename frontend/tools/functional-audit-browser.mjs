import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { readFile, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { chromium } from 'playwright-core';
import { createServer } from 'vite';

const apiPort = Number(process.env.RETAIL_COMMS_API_PORT);
const port = Number(process.env.RETAIL_COMMS_FRONT_PORT);
const password = process.env.RETAIL_COMMS_PASSWORD;
const output = process.env.RETAIL_COMMS_OUTPUT;
const order = process.env.RETAIL_AUDIT_ORDER;
assert.ok(apiPort && port && password && output && order, 'Use the disposable release harness');
const origin = 'http://127.0.0.1:' + port;
const vite = await createServer({ configLoader: 'runner', server: {
  port, host: '127.0.0.1', strictPort: true,
  proxy: { '/api': { target: 'http://127.0.0.1:' + apiPort, changeOrigin: false } },
} });
let browser;
const evidence = [];
const errors = [];
const requestFailures = [];
const heading = (page, name) => page.getByRole('heading', { name, level: 1 });

try {
  await vite.listen();
  browser = await chromium.launch({ headless: true, ...(process.env.RETAIL_TEST_BROWSER
    ? { executablePath: process.env.RETAIL_TEST_BROWSER } : { channel: 'chrome' }) });
  async function workspace(name, mobile = false) {
    const context = await browser.newContext({ viewport: { width: mobile ? 390 : 1360, height: 900 } });
    const page = await context.newPage();
    page.setDefaultTimeout(18000);
    page.on('pageerror', error => errors.push({ role: name, error: error.message }));
    page.on('response', response => {
      const url = new URL(response.url());
      if (url.pathname.startsWith('/api/') && response.status() >= 400) {
        requestFailures.push({ role: name, page: new URL(page.url()).pathname,
          method: response.request().method(), path: url.pathname, status: response.status() });
      }
    });
    const get = (path) => context.request.get(origin + path);
    const post = (path, data) => context.request.post(origin + path, { headers: { Origin: origin }, data });
    async function login(slug, title) {
      await page.goto(origin + '/login/' + slug, { waitUntil: 'domcontentloaded' });
      await heading(page, title + ' sign in').waitFor();
      await page.getByLabel('Email address').fill(name + '@example.invalid');
      await page.getByLabel('Password', { exact: true }).fill(password);
      const [response] = await Promise.all([
        page.waitForResponse(value => value.url().endsWith('/api/auth/login') && value.request().method() === 'POST'),
        page.getByRole('button', { name: 'Sign in securely' }).click(),
      ]);
      assert.equal(response.status(), 200, name);
      assert.ok((await context.cookies()).some(cookie => cookie.name === 'retail_session'));
    }
    async function visit(path, title) {
      await page.goto(origin + path, { waitUntil: 'domcontentloaded' });
      await heading(page, title).waitFor();
      assert.equal(new URL(page.url()).pathname, new URL(path,origin).pathname);
      const main = page.locator('main');
      await main.waitFor();
      const controls = await main.locator('a[href],button,input,select,textarea,summary').evaluateAll(nodes =>
        nodes.filter(node => node.getClientRects().length).map(node => ({
          kind: node.tagName.toLowerCase(),
          label: (node.getAttribute('aria-label') || node.labels?.[0]?.textContent || node.textContent || node.placeholder || node.name || '').trim().slice(0, 80),
          disabled: node.matches(':disabled'),
        })));
      const fits = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
      assert.ok(fits, name + ' viewport overflow on ' + path);
      evidence.push({ role: name, path, width: page.viewportSize().width, heading: title.toString(), viewportFits: fits, controls });
    }
    const change = (method,path,data) => context.request.fetch(origin+path,{method,headers:{Origin:origin},data});
    return { context, page, get, post, change, login, visit };
  }

  async function verifyLifecycle(admin,buyer,courier,product) {
    // Create a real order through the customer API and keep all three browser contexts independent.
    const movements='/api/inventory-movements?product_id='+product.product_id;
    const movementData=async (query='')=>{
      const response=await admin.get(movements+query);
      assert.equal(response.status(),200);
      return response.json();
    };
    const baseline=(await movementData()).balance;
    assert.equal((await buyer.get(movements)).status(),403);
    assert.equal((await courier.get(movements)).status(),403);
    const fresh=await buyer.post('/api/my/orders',{request_id:randomUUID(),address:'Lifecycle fixture street',
      city:'Prishtinë',postal_code:'10000',country:'Kosovo',phone:'+383 44 123456',payment_method:'cash',
      items:[{product_id:product.product_id,quantity:1,unit_price:String(product.current_price)}]});
    assert.equal(fresh.status(),201,await fresh.text());
    const lifecycle=(await fresh.json()).order_id;
    const target='&search='+lifecycle;
    const snapshot=async (stage,available,reserved,quantity=1)=>{
      const result=await movementData(target);
      assert.deepEqual(result.balance,{available,reserved});
      const lines=result.items.filter(row=>row.order_id===String(lifecycle));
      assert.equal(lines.filter(row=>row.status===stage).reduce((total,row)=>total+row.quantity,0),quantity,stage);
      assert.equal(lines.reduce((total,row)=>total+row.quantity,0),1);
    };
    await snapshot('reserved',baseline.available-1,baseline.reserved+1);
    const orderPath='/api/orders/'+lifecycle+'/lifecycle';
    await buyer.visit('/store/orders/'+lifecycle,'Order #'+lifecycle);
    await buyer.page.getByText('Current shipment status: pending',{exact:true}).waitFor();
    const status=await admin.change('PATCH','/api/staff/orders/'+lifecycle+'/status',{status:'confirmed'});
    assert.equal(status.status(),200,await status.text());
    await buyer.page.getByText('Current shipment status: confirmed',{exact:true}).waitFor();
    const companies=(await (await admin.get('/api/logistics/couriers')).json());
    const company=companies.couriers.find(item=>item.name==='Staging Courier');
    assert.ok(company,JSON.stringify(companies));
    const shipment='/api/logistics/shipments/'+lifecycle;
    const registered=await admin.post(shipment,{courier_id:Number(company.courier_id)});
    assert.equal(registered.status(),201,await registered.text());
    const ready=await admin.change('PATCH',shipment,{status:'ready'});
    assert.equal(ready.status(),200,await ready.text());
    const identity=await (await courier.get('/api/auth/me')).json();
    const assignment=await admin.change('PUT','/api/staff/deliveries/'+lifecycle+'/courier',{user_id:Number(identity.user_id)});
    assert.equal(assignment.status(),200,await assignment.text());
    await snapshot('ready',baseline.available-1,baseline.reserved);
    await admin.visit('/app/inventory','Inventory');
    await admin.page.getByRole('link',{name:'Product Movement & Tracking'}).click();
    await admin.page.getByLabel('Search movements').fill(String(lifecycle));
    await admin.page.getByRole('button',{name:'Apply movement filters'}).click();
    const searchMovement=async()=>{
      await admin.page.getByLabel('Search movements').fill(String(lifecycle));
      await admin.page.getByRole('button',{name:'Apply movement filters'}).click();
    };
    const row=admin.page.getByRole('row').filter({has:admin.page.getByRole('link',{name:'#'+lifecycle,exact:true})});
    await row.waitFor();
    const orderLink=row.getByRole('link',{name:'#'+lifecycle,exact:true});
    const links=await row.getByRole('link').evaluateAll(nodes=>nodes.map(node=>node.getAttribute('href')));
    assert.ok(links.includes('/app/orders/'+lifecycle));
    assert.ok(links.includes('/app/orders/'+lifecycle+'#order-courier'));
    assert.ok(links.some(href=>href.includes('/app/customers/') || href.endsWith('#order-customer')));
    const buyerAccount=await (await buyer.get('/api/auth/me')).json();
    const buyerName=[buyerAccount.first_name,buyerAccount.last_name].filter(Boolean).join(' ');
    const customerLink=row.getByRole('link',{name:buyerName,exact:true});
    await customerLink.click();
    if (links.some(href=>href.includes('/app/customers/'))) {
      await admin.page.getByRole('heading',{name:buyerName,exact:true}).waitFor();
    } else {
      await admin.page.locator('#order-customer').filter({hasText:buyerName}).waitFor();
    }
    await admin.page.goBack();
    await searchMovement();
    await row.getByRole('link',{name:'BI-QA',exact:true}).click();
    await admin.page.getByRole('heading',{name:'Product movement history',exact:true}).waitFor();
    await admin.page.getByRole('link',{name:'Product details',exact:true}).click();
    await admin.page.getByRole('heading',{name:'Staging fixture',exact:true}).waitFor();
    await admin.page.goBack();
    await admin.page.goBack();
    await searchMovement();
    await row.locator('a[href$="#order-courier"]').click();
    await admin.page.locator('#order-courier').waitFor();
    await admin.page.goBack();
    await searchMovement();
    await orderLink.click();
    await admin.page.getByRole('heading',{name:'Order #'+lifecycle,exact:true}).waitFor();
    await admin.visit('/logistics-manager/shipments?order='+lifecycle,'All Shipments');
    const shipmentRows=await (await admin.get('/api/logistics/shipments?search='+lifecycle)).json();
    assert.ok(shipmentRows.some(row=>String(row.order_id)===String(lifecycle) && row.status==='ready'));
    await courier.visit('/courier','My deliveries');
    await courier.page.getByRole('heading',{name:'Delivery #'+lifecycle}).waitFor();
    await admin.visit('/app/orders','Orders');
    await admin.page.getByRole('link',{name:'Order #'+lifecycle}).waitFor();
    const delivery='/api/courier/deliveries/'+lifecycle;
    const deliveryCard=courier.page.locator('section.panel').filter({
      has:courier.page.getByRole('heading',{name:'Delivery #'+lifecycle,exact:true}),
    });
    async function updateDelivery(status,fields) {
      await deliveryCard.getByLabel('Update status').selectOption(status);
      if (fields.notes) await deliveryCard.getByLabel(/Failure reason|Reschedule reason/).fill(fields.notes);
      if (fields.scheduled_for) {
        const time=new Date(fields.scheduled_for);
        const local=new Date(time.getTime()-time.getTimezoneOffset()*60000);
        await deliveryCard.getByLabel('New delivery time').fill(local.toISOString().slice(0,16));
      }
      if (fields.collection==='collected') await deliveryCard.getByLabel('Cash received in full').check();
      const response=courier.page.waitForResponse(reply=>new URL(reply.url()).pathname===delivery &&
        reply.request().method()==='PATCH');
      await deliveryCard.getByRole('button',{name:'Update delivery'}).click();
      return response;
    }

    for (const [status,fields] of [
      ['accepted',{}],['picked_up',{}],['in_transit',{}],['failed',{notes:'Private isolated failure note'}],
      ['rescheduled',{notes:'Private isolated reschedule note',scheduled_for:new Date(Date.now()+86400000).toISOString()}],
    ]) {
      const changed=await updateDelivery(status,fields);
      assert.equal(changed.status(),200);
      await buyer.page.getByText('Current shipment status: '+status.replaceAll('_',' '),{exact:true}).waitFor();
      await courier.page.getByRole('heading',{name:'Delivery #'+lifecycle}).locator('..').locator('p').filter({hasText:new RegExp('^'+status.replaceAll('_','[ _]'))}).waitFor();
      await snapshot(({accepted:'ready',picked_up:'handed_over',in_transit:'handed_over'})[status] || status,baseline.available-1,baseline.reserved);
    }
    await buyer.page.getByText('Current shipment status: rescheduled',{exact:true}).waitFor();
    await admin.page.getByRole('row').filter({hasText:'Order #'+lifecycle}).getByText('rescheduled',{exact:true}).waitFor();
    await courier.page.getByRole('heading',{name:'Delivery #'+lifecycle}).locator('..').locator('p').filter({hasText:/^rescheduled/}).waitFor();
    const customerHistory=await (await buyer.get(orderPath)).json();
    assert.equal(customerHistory.shipment_status,'rescheduled');
    assert.ok(!JSON.stringify(customerHistory).includes('Private isolated'));
    const staffHistory=await (await admin.get(orderPath)).json();
    assert.ok(staffHistory.shipment_history.some(event=>event.previous_status==='failed'));
    const csv=await admin.get('/api/staff/order-lifecycle?stage=rescheduled&search='+lifecycle+'&export=csv');
    assert.equal(csv.status(),200);
    assert.match(await csv.text(),/rescheduled/);
    await admin.page.screenshot({path:join(output,'lifecycle-super-admin.png'),fullPage:true});
    await courier.page.screenshot({path:join(output,'lifecycle-courier.png'),fullPage:true});
    await buyer.page.screenshot({path:join(output,'lifecycle-customer.png'),fullPage:true});
    for (const [status,fields] of [['out_for_delivery',{}],['delivered',{collection:'collected'}]]) {
      const changed=await updateDelivery(status,fields);
      assert.equal(changed.status(),200);
      await buyer.page.getByText('Current shipment status: '+status.replaceAll('_',' '),{exact:true}).waitFor();
      await snapshot(status,baseline.available-1,baseline.reserved);

    }
    await buyer.page.getByText('Current shipment status: delivered',{exact:true}).waitFor();
    await admin.page.getByRole('row').filter({hasText:'Order #'+lifecycle}).getByText('delivered',{exact:true}).waitFor();
    await courier.page.getByRole('heading',{name:'Delivery #'+lifecycle}).locator('..').locator('p').filter({hasText:/^delivered/}).waitFor();
    await buyer.page.reload();
    await buyer.page.getByText('Current shipment status: delivered',{exact:true}).waitFor();
    for (const session of [[buyer,'customer','Customer'],[courier,'courier','Courier'],[admin,'super-admin','Super Admin']]) {
      const [workspace,slug,title]=session;
      assert.equal((await workspace.post('/api/auth/logout',{})).status(),204);
      await workspace.login(slug,title);
    }
    assert.equal((await (await buyer.get(orderPath)).json()).status,'delivered');
    assert.equal((await (await admin.get(orderPath)).json()).status,'delivered');
    assert.equal((await (await courier.get('/api/courier/deliveries?order_id='+lifecycle)).json()).items[0].status,'delivered');

    const amount=(await (await admin.get(orderPath)).json()).total;
    const paymentEndpoint='/api/operational-invoices/'+lifecycle+'/payments';
    const payment={request_id:randomUUID(),kind:'payment',amount:String(amount),reference:'lifecycle-browser-cash'};
    for (const attempt of [payment,payment]) {
      const response=await admin.post(paymentEndpoint,attempt);
      assert.equal(response.status(),200,await response.text());
      assert.equal((await response.json()).payments.length,1);
    }
    const refund=await admin.post(paymentEndpoint,{request_id:randomUUID(),kind:'refund',amount:'1.00',reference:'lifecycle-browser-refund'});
    assert.equal(refund.status(),200,await refund.text());
    const transportReturn=await admin.change('PATCH',shipment,{status:'returned',notes:'Awaiting warehouse receipt'});
    assert.equal(transportReturn.status(),200);
    await snapshot('awaiting_receipt',baseline.available-1,baseline.reserved);
    await buyer.visit('/store/orders/'+lifecycle,'Order #'+lifecycle);
    await buyer.page.getByText('Current shipment status: returned',{exact:true}).waitFor();
    await courier.visit('/courier?order='+lifecycle,'Delivery for order #'+lifecycle);
    await courier.page.getByRole('heading',{name:'Delivery #'+lifecycle}).locator('..').locator('p').filter({hasText:/^returned/}).waitFor();
    const returned=await admin.post('/api/staff/orders/'+lifecycle+'/returns',
      {request_id:randomUUID(),product_id:Number(product.product_id),quantity:1,restock:true});
    assert.equal(returned.status(),200,await returned.text());
    const updated=await (await buyer.get(orderPath)).json();
    assert.equal(updated.payment_status,'partially_refunded');
    assert.equal(updated.returns.length,1);
    await buyer.page.getByRole('heading',{name:'Returns',exact:true}).waitFor();
    await snapshot('restocked',baseline.available,baseline.reserved);
    assert.equal((await (await courier.get('/api/courier/deliveries?order_id='+lifecycle)).json()).items[0].status,'returned');


    evidence.push({role:'staff, courier, buyer',check:'same order synchronized without reload, private notes protected, persisted after three sign-ins'});

  }

  if (process.env.RETAIL_LIFECYCLE_ONLY === '1') {
    const admin=await workspace('staff');
    const buyer=await workspace('buyer',true);
    const courier=await workspace('courier',true);
    await admin.login('super-admin','Super Admin');
    await buyer.login('customer','Customer');
    await courier.login('courier','Courier');
    const catalog=await (await buyer.get('/api/catalog/products?search=BI-QA')).json();
    await verifyLifecycle(admin,buyer,courier,catalog.items[0]);
    assert.deepEqual(errors,[]);
    console.log('PASS: synchronized order lifecycle in three independent authenticated browser sessions');
  } else {
  const admin = await workspace('staff');
  await admin.login('super-admin', 'Super Admin');
  for (const [path, title] of [
    ['/admin','Business overview'], ['/app/users','Team Accounts'], ['/app/inventory','Inventory'],
    ['/app/products','Products'], ['/app/customers','Customers'], ['/app/invoices','Invoices'],
    ['/app/orders','Orders'], ['/app/reports','Reports & analytics'], ['/app/expenses','Expense workspace'],
    ['/app/intelligence','AI & Business Intelligence'], ['/admin/messages','Messages'],
    ['/admin/notifications','Notifications'], ['/admin/security','Account security'],
  ]) await admin.visit(path,title);

  const search = admin.page.getByRole('searchbox',{ name:'Search business records' });
  await search.fill('BI-QA');
  const searchResult = admin.page.locator('.admin-search-results').getByRole('link',{ name:/Staging fixture/i });
  await searchResult.waitFor();
  await search.fill('BI-QA ');
  await searchResult.waitFor();
  await search.fill('#' + order);
  await admin.page.locator('.admin-search-results').getByRole('link',{ name:'Order #' + order }).click();
  await heading(admin.page,'Order #' + order).waitFor();
  evidence.push({ role:'staff', check:'global search product, whitespace and order link' });

  await admin.page.getByRole('button',{ name:'Use dark mode' }).click();
  await admin.page.reload();
  await admin.page.getByRole('button',{ name:'Use light mode' }).waitFor();
  await admin.page.getByRole('button',{ name:'Use light mode' }).click();

  const secondAdmin = await workspace('staff');
  assert.equal((await secondAdmin.post('/api/auth/login',{email:'staff@example.invalid',password})).status(),200);
  await admin.visit('/admin/security','Account security');
  await admin.page.getByRole('button',{ name:'Sign out other sessions' }).click();
  await admin.page.getByRole('button',{ name:'Confirm sign-out' }).click();
  await admin.page.getByText('Other sessions signed out.').waitFor();
  assert.equal((await secondAdmin.get('/api/auth/me')).status(),401);
  assert.equal((await admin.get('/api/auth/me')).status(),200);
  evidence.push({ role:'staff', check:'dark-mode reload and revocation of independent PostgreSQL-backed session' });

  await admin.visit('/app/intelligence','AI & Business Intelligence');
  await admin.page.getByRole('button',{name:'Advanced reports',exact:true}).click();
  await admin.page.getByLabel('Data source').selectOption('live');
  await admin.page.getByRole('button',{name:'Apply filters',exact:true}).click();
  for (const format of ['CSV','Excel','PDF']) {
    const [download] = await Promise.all([admin.page.waitForEvent('download'),admin.page.getByRole('button',{name:format,exact:true}).click()]);
    assert.ok((await readFile(await download.path())).length > 0);
    evidence.push({ role:'staff', check:'BI export ' + format });
  }

  const finance = await workspace('finance-audit');
  await finance.login('finance','Finance workspace');
  await heading(finance.page,'Invoices').waitFor();
  await finance.page.getByRole('link',{name:'Operational invoices'}).click();
  await heading(finance.page,'Operational invoices').waitFor();
  await finance.page.locator('a[href="/operational-invoices/' + order + '"]').click();
  const [pdf] = await Promise.all([finance.page.waitForEvent('download'),
    finance.page.getByRole('button',{name:'Download PDF'}).click()]);
  assert.ok((await readFile(await pdf.path())).subarray(0,5).equals(Buffer.from('%PDF-')));
  assert.equal(await finance.page.getByRole('button',{name:'Record event'}).count(),0);
  assert.equal((await finance.get('/api/products')).status(),403);
  assert.equal((await finance.post('/api/operational-invoices/' + order + '/payments',{})).status(),403);
  evidence.push({ role:'finance-audit',check:'dedicated login, invoice navigation, real PDF and payment denial' });

  const supervisor = await workspace('review-audit', true);
  await supervisor.login('read-only-admin','Read-Only Admin');
  for (const [path,title] of [['/app/products','Products'],['/app/customers','Customers'],
    ['/app/invoices','Invoices'],['/app/overview','Business overview'],['/app/reports','Reports & analytics']])
    await supervisor.visit(path,title);
  assert.equal((await supervisor.get('/api/inventory')).status(),403);
  assert.equal((await supervisor.get('/api/bi/reports')).status(),403);


  if (process.env.RETAIL_FINANCIAL_TEST === 'true') {
    await admin.visit('/app/reports','Reports & analytics');
    await admin.page.getByRole('button',{name:'Financial performance',exact:true}).click();
    await admin.page.getByLabel('From').fill('2024-01-31');
    await admin.page.getByLabel('Through').fill('2024-02-02');
    await admin.page.getByLabel('Currency').selectOption('GBP');
    await admin.page.getByRole('button',{name:'Apply filters'}).click();
    await admin.page.locator('.stat').filter({hasText:'Net collections'}).getByText('£55.00',{exact:true}).waitFor();
    const [csv] = await Promise.all([admin.page.waitForEvent('download'),admin.page.getByRole('button',{name:'CSV',exact:true}).click()]);
    assert.equal(csv.suggestedFilename(),'retail-financial-GBP.csv');
    assert.ok((await readFile(await csv.path(),'utf8')).includes('Total,GBP,165.00,140.00,105.00,50.00,50.00,55.00'));
    const [xlsx] = await Promise.all([admin.page.waitForEvent('download'),admin.page.getByRole('button',{name:'Excel',exact:true}).click()]);
    assert.equal(xlsx.suggestedFilename(),'retail-financial-GBP.xlsx');
    assert.ok((await readFile(await xlsx.path())).subarray(0,2).equals(Buffer.from('PK')));
    await admin.page.getByLabel('Currency').selectOption('EUR');
    await admin.page.getByRole('button',{name:'Apply filters'}).click();
    await admin.page.locator('.stat').filter({hasText:'Net collections'}).getByText('€15.00',{exact:true}).waitFor();
    await supervisor.page.getByRole('button',{name:'Financial performance',exact:true}).click();
    await supervisor.page.getByRole('heading',{name:'Financial performance by period'}).waitFor();
    await supervisor.page.locator('.stat').filter({hasText:'Expenses (GBP)'}).getByText('Unavailable',{exact:true}).waitFor();
    assert.ok(await supervisor.page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1));
    assert.equal((await finance.get('/api/finance/performance')).status(),403);
    evidence.push({role:'staff and supervisor',check:'Financial GBP/EUR, CSV/XLSX downloads, expense privacy and mobile layout'});
  }
  const buyer = await workspace('buyer', true);
  await buyer.login('customer','Customer');
  for (const [path,title] of [['/store',/Little things/i],['/store/catalog','Find your next favourite'],
    ['/store/cart','Your shopping bag'],['/store/account','My Account'],['/store/orders','My orders'],
    ['/store/invoices','My invoices'],['/store/account/support','Customer support'],
    ['/store/account/notifications','Notifications'],['/store/orders/'+order,'Order #'+order]])
    await buyer.visit(path,title);
  const items = await (await buyer.get('/api/catalog/products?search=BI-QA')).json();
  assert.ok(items.items?.[0]?.product_id);
  await buyer.visit('/store/products/' + items.items[0].product_id,/Staging fixture/i);
  await buyer.page.getByRole('button',{name:'Add to bag'}).click();
  await buyer.visit('/store/cart','Your shopping bag');
  await buyer.page.getByText('Staging fixture',{exact:true}).waitFor();
  await buyer.page.reload();
  await buyer.page.getByText('Staging fixture',{exact:true}).waitFor();
  await buyer.visit('/store/checkout','Checkout');
  for (const [name,value] of Object.entries({
    'First name':'Audit', 'Last name':'Buyer', 'Phone number':'+38344123456',
    'Street address':'Isolated checkout street', City:'Prishtine',
    'Postal code':'10000', Country:'Kosovo',
  })) await buyer.page.getByLabel(name,{exact:true}).fill(value);
  await buyer.page.getByLabel('Delivery courier (test)').selectOption('mali');
  await buyer.page.getByLabel('Payment on delivery').selectOption('cash');
  await buyer.page.getByLabel('Use this delivery address').check();
  const [checkoutResponse] = await Promise.all([
    buyer.page.waitForResponse(response => response.url().endsWith('/api/my/orders') &&
      response.request().method() === 'POST' && response.status() === 201),
    buyer.page.getByRole('button',{name:'Place order'}).click(),
  ]);
  const checkoutReceipt = await checkoutResponse.json();
  assert.ok(checkoutReceipt.order_id);
  await buyer.page.getByRole('heading',{name:'Order placed'}).waitFor();
  assert.match(await buyer.page.getByRole('status').innerText(),new RegExp('Order #'+checkoutReceipt.order_id));
  await buyer.visit('/store/orders/'+checkoutReceipt.order_id,'Order #'+checkoutReceipt.order_id);
  await buyer.page.getByText('Current shipment status: pending',{exact:true}).waitFor();
  evidence.push({role:'buyer',check:'live isolated UI checkout submitted and order detail reloaded from PostgreSQL',
    order_id:checkoutReceipt.order_id});
  await buyer.page.screenshot({path:join(output,'customer-checkout-live-isolated.png'),fullPage:true});
  await buyer.visit('/store/account','My Account');
  await buyer.page.getByLabel('First name').fill('Audit buyer');
  await buyer.page.getByRole('button',{name:'Save profile'}).click();
  await buyer.page.getByText('Profile saved.').waitFor();
  await buyer.page.reload();
  assert.equal(await buyer.page.getByLabel('First name').inputValue(),'Audit buyer');
  assert.equal((await buyer.get('/api/staff/orders')).status(),403);
  await buyer.page.screenshot({path:join(output,'customer-profile-mobile.png'),fullPage:true});
  await buyer.visit('/store/catalog','Find your next favourite');
  await buyer.page.getByLabel('Search collection').fill('BI-QA');
  await buyer.page.getByRole('button',{name:'Search',exact:true}).click();
  const heart=buyer.page.getByRole('button',{name:/Save to wishlist: Staging fixture/i});
  await heart.click();
  await buyer.page.getByRole('button',{name:/Remove from wishlist: Staging fixture/i}).waitFor();
  await buyer.visit('/store/wishlist','Wishlist');
  await buyer.page.getByRole('heading',{name:'Staging fixture',exact:true}).waitFor();
  await buyer.page.reload();
  await buyer.page.getByRole('heading',{name:'Staging fixture',exact:true}).waitFor();
  await buyer.page.screenshot({path:join(output,'wishlist-mobile.png'),fullPage:true});
  await buyer.page.getByRole('button',{name:'Add to bag'}).click();
  await buyer.page.getByText('Added to your bag.').waitFor();
  await buyer.visit('/notification-settings','Notification preferences');
  await buyer.page.getByLabel('Promotional notifications').check();
  await buyer.page.getByRole('button',{name:'Save preferences'}).click();
  await buyer.page.getByText('Preferences saved.').waitFor();
  await buyer.page.reload();
  await buyer.page.getByLabel('Promotional notifications').waitFor();
  assert.ok(await buyer.page.getByLabel('Promotional notifications').isChecked());
  await buyer.page.screenshot({path:join(output,'notification-preferences.png'),fullPage:true});
  await buyer.visit('/store/orders/'+order,'Order #'+order);
  await buyer.page.getByText('Current shipment status:',{exact:false}).waitFor();
  await buyer.page.screenshot({path:join(output,'delivery-timeline.png'),fullPage:true});
  evidence.push({ role:'buyer',check:'wishlist and preferences persisted, order timeline from PostgreSQL' });

  evidence.push({ role:'buyer',check:'cart reload, persisted profile and staff API denial' });

  const courier = await workspace('courier', true);
  await courier.login('courier','Courier');
  for (const [path,title] of [['/courier','My deliveries'],['/courier/messages','Messages'],['/courier/notifications','Notifications']])
    await courier.visit(path,title);
  assert.equal((await courier.get('/api/operational-invoices')).status(),200);
  assert.equal((await courier.get('/api/operational-invoices/'+order)).status(),404);
  const assignee = await workspace('courier2', true);
  await assignee.login('courier','Courier');
  await assignee.page.goto(origin+'/operational-invoices/'+order,{waitUntil:'domcontentloaded'});
  await assignee.page.getByRole('article',{name:'Billing document'}).waitFor();
  const [courierPdf]=await Promise.all([assignee.page.waitForEvent('download'),
    assignee.page.getByRole('button',{name:'Download PDF'}).click()]);
  assert.ok((await readFile(await courierPdf.path())).subarray(0,5).equals(Buffer.from('%PDF-')));
  await assignee.page.evaluate(()=>{window.print=()=>{window.invoicePrintAuthorized=!!document.querySelector('.invoice-sheet.print-authorized')}});
  await assignee.page.getByRole('button',{name:'Print invoice'}).click();
  await assignee.page.waitForFunction(()=>window.invoicePrintAuthorized===true);
  evidence.push({role:'courier2',check:'assigned invoice, real PDF and reauthorized print'});

  await verifyLifecycle(admin,buyer,courier,items.items[0]);

  const logistics = await workspace('logistics',true);
  await logistics.login('logistics-manager','Logistics Manager');
  for (const [path,title] of [
    ['','Overview'], ['/orders','Incoming orders'], ['/shipments','All shipments'],
    ['/map','Delivery map'], ['/couriers','Courier companies'], ['/zones','Coverage zones'], ['/payments','Payment collection'],
    ['/failed','Failed deliveries'], ['/returns','Returns'], ['/reports','Reports'], ['/activity','Activity log'],
    ['/settings','Account settings'], ['/messages','Messages'], ['/notifications','Notifications'],
  ]) await logistics.visit('/logistics-manager'+path,new RegExp(title,'i'));
  const settingsSearch = logistics.page.getByRole('searchbox',{name:'Search logistics pages'});
  await settingsSearch.fill('account settings');
  await settingsSearch.press('Enter');
  await heading(logistics.page,/Account Settings/i).waitFor();
  await logistics.page.getByRole('link',{name:'Change password'}).click();
  await heading(logistics.page,'Change password').waitFor();
  await logistics.page.getByLabel('Current password').fill(password);
  await logistics.page.getByLabel('New password').fill('Isolated-Changed-Password-2026!');
  await logistics.page.getByLabel('Confirm password').fill('Isolated-Changed-Password-2026!');
  const [change] = await Promise.all([
    logistics.page.waitForResponse(value => value.url().endsWith('/auth/change-password')),
    logistics.page.getByRole('button',{name:'Change password'}).click(),
  ]);
  assert.equal(change.status(),200);
  assert.equal((await logistics.get('/api/auth/me')).status(),401);
  evidence.push({role:'logistics',check:'page search, password change and old session denial' });
  assert.deepEqual(errors,[]);
  console.log('PASS:', evidence.length, 'route and control checks on six authenticated workspaces');
  }
} finally {
  await writeFile(join(output,process.env.RETAIL_LIFECYCLE_ONLY === '1'?'lifecycle-browser-evidence.json':'browser-evidence.json'),JSON.stringify({evidence,errors,requestFailures},null,2)+'\n');
  await browser?.close();
  await vite.close();
}
