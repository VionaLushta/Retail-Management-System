import assert from 'node:assert/strict';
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
      assert.equal(new URL(page.url()).pathname, path);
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
    return { context, page, get, post, login, visit };
  }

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
} finally {
  await writeFile(join(output,'browser-evidence.json'),JSON.stringify({evidence,errors,requestFailures},null,2)+'\n');
  await browser?.close();
  await vite.close();
}
