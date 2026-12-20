import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { readFile, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { chromium } from 'playwright-core';
import { createServer } from 'vite';
import { scanControls, sortRoutes, probeDisclosures, inspectDialogs, routeTemplate } from './super-admin-discovery.mjs';

const { RETAIL_COMMS_API_PORT, RETAIL_COMMS_FRONT_PORT, RETAIL_COMMS_PASSWORD, RETAIL_COMMS_OUTPUT, RETAIL_AUDIT_ORDER } = process.env;
assert.ok(RETAIL_COMMS_API_PORT && RETAIL_COMMS_PASSWORD && RETAIL_AUDIT_ORDER);
const origin = 'http://127.0.0.1:' + RETAIL_COMMS_FRONT_PORT;
const vite = await createServer({configLoader:'runner',server:{host:'127.0.0.1',port:Number(RETAIL_COMMS_FRONT_PORT),
  strictPort:true,proxy:{'/api':{target:'http://127.0.0.1:'+RETAIL_COMMS_API_PORT,changeOrigin:false}}}});
const results=[], failures=[], mutations=[], actions=[], network=[];
let browser;
try {
  await vite.listen();
  browser = await chromium.launch({headless:true,...(process.env.RETAIL_TEST_BROWSER
    ? {executablePath:process.env.RETAIL_TEST_BROWSER} : {channel:'chrome'})});
  const context=await browser.newContext({viewport:{width:1440,height:900},acceptDownloads:true});
  const page=await context.newPage();
  page.setDefaultTimeout(12000);
  page.setDefaultNavigationTimeout(30000);
  await page.exposeBinding('recordSuperAdminAction', (_source,action)=>actions.push(action));
  await page.addInitScript(()=>{
    for (const type of ['click','submit','change']) {
      document.addEventListener(type,event=>{
        if (!event.isTrusted) return;
        const control=event.target.closest('button,a,summary,input,select,textarea,form');
        if (!control) return;
        const label=(control.getAttribute('aria-label') || control.labels?.[0]?.textContent ||
          (control.matches('form') ? control.closest('dialog')?.querySelector('h2')?.textContent : control.textContent) ||
          control.name || '').trim().replace(/\s+/g,' ').slice(0,100);
        window.recordSuperAdminAction({path:location.pathname,type,kind:control.tagName.toLowerCase(),label});
      },true);
    }
  });

  page.on('pageerror',error=>failures.push({page:page.url(),kind:'uncaught',message:error.message}));
  page.on('response',response=>{
    const path=new URL(response.url()).pathname;
    if (path.startsWith('/api/')) network.push({page:new URL(page.url()).pathname,path,
      method:response.request().method(),status:response.status()});
    if (response.status()>=400 && path.startsWith('/api/'))
      failures.push({page:page.url(),kind:'http',path:new URL(response.url()).pathname,status:response.status()});
  });
  const get=async path=>{
    const response=await context.request.get(origin+path);
    assert.equal(response.status(),200,path);
    return response.json();
  };
  await page.goto(origin+'/login/super-admin',{waitUntil:'domcontentloaded'});
  await page.getByLabel('Email address').fill('staff@example.invalid');
  await page.getByLabel('Password',{exact:true}).fill(RETAIL_COMMS_PASSWORD);
  await page.getByRole('button',{name:'Sign in securely'}).click();
  await page.locator('.admin-shell').waitFor();
  assert.equal((await get('/api/auth/me')).role,'super_admin');
  const order=RETAIL_AUDIT_ORDER;
  const [products,customers,invoices]=await Promise.all([
    get('/api/products'),get('/api/customers'),get('/api/invoices'),
  ]);
  const queue = new Set([
    '/admin','/admin/messages','/admin/notifications','/admin/security','/notification-settings','/change-password',
    '/app/products','/app/customers','/app/invoices','/app/inventory','/app/orders','/app/reports','/app/intelligence',
    '/app/expenses','/app/users','/app/users/create','/app/users/change-role','/app/orders/'+order,
    '/operational-invoices','/operational-invoices/'+order,
    ...['','/orders','/shipments','/couriers','/zones','/map','/payments','/failed','/returns','/reports','/activity','/settings','/messages','/notifications'].map(path=>'/logistics-manager'+path),
  ]);
  if (products.items[0]) {
    queue.add('/app/products/'+products.items[0].product_id);
    queue.add('/app/products/'+products.items[0].product_id+'/preview');
  }
  if (customers.items[0]) queue.add('/app/customers/'+customers.items[0].customer_id);
  if (invoices.items[0]) queue.add('/app/invoices/'+invoices.items[0].invoice_id);
  const focus=process.env.RETAIL_AUDIT_FOCUS?.replaceAll('{order}',order);
  const pending=new Set(focus ? focus.split(',') : queue);
  const seen=new Set();
  const routeKinds=new Set([...pending].map(routeTemplate));
  while (pending.size) {
    const [path]=sortRoutes(pending);
    pending.delete(path);
    if (seen.has(path)) continue;
    seen.add(path);
    const entry={path,controls:[],interactions:[],viewports:[]};
    results.push(entry);
    const record=(kind,label,status,detail,fully_verified=false)=>entry.interactions.push({kind,label,status,detail,fully_verified});
    try {
      await page.setViewportSize({width:1440,height:900});
      await page.goto(origin+path,{waitUntil:'domcontentloaded'});
      await page.locator('main h1').first().waitFor();
      const main=page.locator('main');
      await page.waitForFunction(()=>!document.querySelector('main .loading'));
      entry.title=await main.locator('h1').first().innerText();
      entry.renderedPath=new URL(page.url()).pathname;
      const snapshot=()=>page.locator('main :is(button,a[href],input,select,textarea,summary,form), header :is(button,a[href],input), aside nav a[href]').evaluateAll(nodes=>
        nodes.filter(node=>node.getClientRects().length).map(node=>({kind:node.tagName.toLowerCase(),
          label:(node.getAttribute('aria-label') || node.labels?.[0]?.textContent || node.textContent || node.placeholder || node.name || '').trim().replace(/\s+/g,' ').slice(0,100),
          disabled:node.matches(':disabled'),href:node.getAttribute('href')})));
      entry.controls=await snapshot();
      if (process.env.RETAIL_AUDIT_FRAMEWORK==='1') {
        entry.discovery=await scanControls(page);
        await probeDisclosures(page,async(parent,label)=>{
          entry.discovery.push(...await scanControls(page,'disclosure:'+label,parent));
        });
        const dialogLabels={
          '/app/products':['Create product'],
          '/app/customers':['Create customer'],
          '/app/expenses':['Add expense'],
        }[path] || [];
        await inspectDialogs(page,dialogLabels,async(dialog,label)=>{
          entry.discovery.push(...await scanControls(page,'dialog:'+label,dialog));
        });
      }
      for (const link of entry.controls) {
        if (!focus && link.href?.startsWith('/') &&
            /^\/(admin|app|logistics-manager|operational-invoices)(\/|$)/.test(link.href) && !link.href.includes('?')) {
          const template=routeTemplate(link.href);
          if (!routeKinds.has(template)) {
            routeKinds.add(template);
            pending.add(link.href);
          }
        }
      }
      if (path==='/app/orders' || path==='/admin' || path==='/app/intelligence' || path==='/logistics-manager/shipments')
        await page.screenshot({path:join(RETAIL_COMMS_OUTPUT,'super-admin-'+path.replaceAll('/','-')+'.png'),fullPage:true});
      if (path==='/admin' && process.env.RETAIL_AUDIT_FRAMEWORK==='1') {
        const expected = JSON.parse(process.env.RETAIL_AUDIT_DASHBOARD);
        const overviewEndpoint = '/api/logistics/overview';
        const overview = await get(overviewEndpoint);
        const queues = [
          ['Orders awaiting confirmation', 'pending', overview.incoming.new_orders],
          ['Orders awaiting courier', 'unassigned', overview.incoming.awaiting_assignment],
          ['Shipments currently failed', 'failed', overview.counts.failed ?? 0],
          ['Shipments currently returned', 'returned', overview.counts.returned ?? 0],
        ];
        for (const [label, key, count] of queues) {
          assert.equal(count, expected[key], label);
          const card = page.locator('.admin-operations .stats-grid a').filter({has:page.getByText(label,{exact:true})});
          assert.equal(await card.locator('strong').innerText(), String(count));
          record('link', await card.textContent(), 'PARTIAL', {endpoint:overviewEndpoint, database:count, visible:count});
        }
        const sidebar = page.getByRole('button',{name:'Toggle compact sidebar'});
        const shell = page.locator('.admin-shell');
        await sidebar.click();
        assert.match(await shell.getAttribute('class'), /\bcollapsed\b/);
        await sidebar.click();
        assert.doesNotMatch(await shell.getAttribute('class'), /\bcollapsed\b/);
        record('button','Toggle compact sidebar','PASS',{actual:'Sidebar collapsed and expanded again'},true);
        const skip = page.getByRole('link',{name:'Skip to content'});
        await skip.focus();
        await skip.press('Enter');
        assert.equal(new URL(page.url()).hash,'#main-content');
        assert.equal(await page.locator(':target').getAttribute('id'),'main-content');
        record('link','Skip to content','PASS',{actual:'Keyboard activation reached the main content landmark'},true);
        const search = page.getByRole('searchbox', {name:'Search business records'});
        const suggestion = page.locator('.admin-search-results');
        const sources = ['/api/products', '/api/customers', '/api/invoices'];
        const searchCases = [
          ['  bi-qa  ', '/app/products/'+expected.product_id],
          ['Staging fixture', '/app/products/'+expected.product_id],
          ['Audit', '/app/customers/'+expected.customer_id],
          ['#'+order, '/app/orders/'+order],
          ['%_!', null],
          ['NoSuchRecordAuditGlobally', null],
        ];
        for (const [input, href] of searchCases) {
          const query = input.trim();
          const replies = sources.map(endpoint => page.waitForResponse(response => {
            const url = new URL(response.url());
            return url.pathname === endpoint && url.searchParams.get('search') === query;
          }));
          if (input.startsWith('#')) replies.push(page.waitForResponse(response =>
            new URL(response.url()).pathname === '/api/staff/orders/'+order));
          await search.fill(input);
          for (const reply of await Promise.all(replies)) assert.equal(reply.status(), 200);
          if (href) await suggestion.locator('a[href="'+href+'"]').waitFor();
          else await suggestion.getByText('No matching records.',{exact:true}).waitFor();
        }
        await search.fill('#'+order);
        const orderResult = suggestion.getByRole('link', {name:'Order #'+order,exact:true});
        await orderResult.waitFor();
        await search.press('Escape');
        await suggestion.waitFor({state:'hidden'});
        await search.fill('');
        await suggestion.waitFor({state:'hidden'});
        await search.fill('#'+order);
        await orderResult.click();
        await page.waitForURL(url => url.pathname === '/app/orders/'+order);
        await page.waitForFunction(() => document.querySelector('input[aria-label="Search business records"]')?.value === '');
        await page.goto(origin+'/admin',{waitUntil:'domcontentloaded'});
        record('input','Search business records','PASS',{
          endpoints:[...sources,'/api/staff/orders/{id}'],
          database:'Product and customer identifiers resolved independently from fixture PostgreSQL',
          actual:'Six parameterized searches, Escape, clear, and order result navigation verified'},true);
        await page.locator('.sidebar nav a[href]').first().waitFor();
        const links=await page.locator('.sidebar nav a[href]').evaluateAll(nodes=>nodes
          .filter(node=>node.getClientRects().length)
          .map(node=>({href:node.getAttribute('href'),label:node.getAttribute('aria-label') || node.textContent.trim()})));
        for (const link of links) {
          if (link.href==='/admin') continue;
          const expected=new URL(link.href,origin).pathname;
          const target=page.locator('.sidebar nav a[href]').filter({hasText:link.label}).first();
          if (!await target.count()) {
            record('link',link.label,'PARTIAL',{href:link.href,detail:'Link label requires a scoped selector'});
            continue;
          }
          await target.click();
          await page.waitForURL(url=>url.pathname===expected);
          await page.locator('main h1').first().waitFor();
          record('link',link.label,'PASS',{href:link.href,actual:new URL(page.url()).pathname},true);
          await page.goto(origin+'/admin',{waitUntil:'domcontentloaded'});
          await page.locator('.sidebar nav').waitFor();
        }
        await page.goto(origin+'/app/products',{waitUntil:'domcontentloaded'});
        const overviewNav = page.getByRole('navigation',{name:'Workspace navigation'}).getByRole('link',{name:'Overview',exact:true});
        const overviewLoad = page.waitForResponse(response => new URL(response.url()).pathname === overviewEndpoint);
        await overviewNav.click();
        assert.equal((await overviewLoad).status(),200);
        await page.getByRole('heading',{name:'Business overview',exact:true}).waitFor();
        assert.equal(await overviewNav.getAttribute('aria-current'),'page');
        record('link','Overview','PASS',{endpoint:overviewEndpoint,actual:'Returned from Products to live overview and became active'},true);
      }
      if (path==='/app/orders') {
        const search=page.getByLabel('Search orders',{exact:true});
        const initial=await get('/api/staff/order-lifecycle');
        if (process.env.RETAIL_AUDIT_EXPECTED_ORDERS) {
          assert.equal(initial.total,Number(process.env.RETAIL_AUDIT_EXPECTED_ORDERS));
          await page.locator('.lifecycle-result').filter({hasText:initial.total+' matching orders'}).waitFor();
          record('stat','Matching orders','PASS',{endpoint:'/api/staff/order-lifecycle',
            persistence:'UI and API match independent SELECT count(*) FROM customer_orders'},true);
        }
        const name=initial.items[0].customer_name;
        const testCases=[name,name.slice(0,3),String(order),name.toUpperCase(),name.toLowerCase(),' '+name+' ','%_!', '', 'NoSuchOrderAudit'];
        for (const value of testCases) {
          await search.fill(value);
          const [response]=await Promise.all([
            page.waitForResponse(res=>{
              const url=new URL(res.url());
              return url.pathname==='/api/staff/order-lifecycle' && (url.searchParams.get('search') || '')===value;
            }),
            page.getByRole('button',{name:'Apply filters'}).click(),
          ]);
          const rows=await response.json();
          record('search','Search orders',response.ok()?'PASS':'FAIL',{input:value,count:rows.total,endpoint:'/api/staff/order-lifecycle'});
        }
        const status=page.getByRole('combobox',{name:'Order status',exact:true});
        await page.getByRole('button',{name:'Reset filters'}).click();
        for (const value of ['delivered','cancelled','rescheduled','']) {
          const [response]=await Promise.all([page.waitForResponse(res=>{const url=new URL(res.url());return url.pathname==='/api/staff/order-lifecycle' && (url.searchParams.get('stage') || '')===value;}),status.selectOption(value)]);
          const json=await response.json();
          record('filter','Order status',response.ok()?'PASS':'FAIL',{input:value,count:json.total,endpoint:'/api/staff/order-lifecycle'});
        }
        await page.getByText('More filters',{exact:true}).click();
        record('toggle','More filters',await page.getByLabel('From (UTC)').isVisible()?'PASS':'FAIL');
        await page.getByText('Export orders',{exact:true}).click();
        for (const format of ['CSV','Excel']) {
          const [download]=await Promise.all([page.waitForEvent('download'),page.getByRole('button',{name:'Export '+format}).click()]);
          assert.equal(await download.failure(),null);
          const bytes=await readFile(await download.path());
          if (format==='CSV') {
            assert.match(bytes.toString('utf8'),/^order_id,customer_name,email,/);
            assert.ok(bytes.toString('utf8').split(/\r?\n/).length>2);
          } else {
            assert.equal(bytes.subarray(0,2).toString(),'PK');
            if (process.env.RETAIL_AUDIT_PYTHON) {
              const proof=spawnSync(process.env.RETAIL_AUDIT_PYTHON,['-c',
                'import io,sys; from openpyxl import load_workbook; w=load_workbook(io.BytesIO(sys.stdin.buffer.read()),read_only=True); rows=w.active.values; fields=next(rows); assert fields[:3]==("order_id","customer_name","email"); assert any(row[0] and row[1] for row in rows)'],
                {input:bytes,encoding:'utf8'});
              assert.equal(proof.status,0,proof.stderr);
            }
          }
          record('download','Export '+format,'PASS',{file:download.suggestedFilename(),endpoint:'/api/staff/order-lifecycle',
            contents:format==='CSV'?'Header and data rows checked':(process.env.RETAIL_AUDIT_PYTHON?'Workbook parsed; header and record checked':'Workbook file signature checked')});
        }
      }
      if (['/app/products','/app/customers','/app/invoices','/app/users'].includes(path)) {
        const resource=path.split('/').pop();
        const field=page.getByLabel('Search '+resource,{exact:true});
        for (const value of [{products:'Staging fixture',customers:'buyer',invoices:'10001',users:'staff@example.invalid'}[resource], ' %_! ', 'NoSuchRecordAudit','']) {
          await field.fill(value);
          const endpoint=resource==='users'?'/api/auth/accounts':'/api/'+resource;
          const [response]=await Promise.all([page.waitForResponse(res=>new URL(res.url()).pathname===endpoint),field.press('Enter')]);
          const data=await response.json();
          record('search','Search '+resource,response.ok()?'PASS':'FAIL',{input:value,count:data.total,endpoint});
        }
      }
      if (path==='/app/intelligence') {
        for (const [title,endpoint] of [['Sales forecasting','forecast'],['Customer segmentation','segments'],
          ['Recommendations','recommendations'],['Market basket','basket'],['Smart inventory','inventory'],
          ['ABC analysis','abc'],['Anomaly detection','anomalies'],['AI Model Performance','performance'],['Advanced reports','reports']]) {
          const button=page.getByRole('button',{name:title,exact:true});
          if (endpoint==='forecast') {
            await button.click();
            record('tab',title,'PARTIAL',{detail:'Default tab activated; endpoint may already have loaded'});
            continue;
          }
          const waiting=page.waitForResponse(res=>new URL(res.url()).pathname==='/api/bi/'+endpoint);
          await button.click();
          if (endpoint==='recommendations') {
            assert.ok(customers.items[0], 'Historical customer fixture required');
            await page.getByLabel('Historical customer ID').fill(String(customers.items[0].customer_id));
            await page.getByRole('button',{name:'Apply filters',exact:true}).click();
          }
          const response=await waiting;
          record('tab',title,response.ok()?'PASS':'FAIL',{endpoint:'/api/bi/'+endpoint,status:response.status()});
        }
      }
      if (path==='/logistics-manager/shipments') {
        const first=await get('/api/logistics/shipments');
        assert.equal(first.length,26);
        assert.ok(first.every(row=>!row.address.includes('Older fixture %_ marker')));

        const endpoint='/api/logistics/shipments';
        const search=page.getByRole('searchbox',{name:'Search shipments'});
        const testInput=['  staging courier  ','older fixture %_','%_!','NoSuchShipmentAudit'];
        for (const input of testInput) {
          const [response]=await Promise.all([page.waitForResponse(res=>{
            const url=new URL(res.url());return url.pathname===endpoint && url.searchParams.get('search')===input.trim();
          }),search.fill(input)]);
          const rows=await response.json();
          assert.equal(rows.length>0, /^(staging|older)/.test(input.trim()));
          if (input.startsWith('older')) {
            assert.equal(rows.length,1);
            assert.equal(rows[0].address,'Older fixture %_ marker');
            await page.getByText('Older fixture %_ marker',{exact:false}).first().waitFor();
          }
          record('search','Search shipments',response.ok()?'PASS':'FAIL',{input,count:rows.length,endpoint});
        }
      }
      if (path==='/app/expenses') {
        const description='Isolated browser audit expense';
        const endpoint='/api/finance/expenses';
        await page.getByRole('button',{name:'Add expense'}).click();
        await page.getByLabel('Category',{exact:true}).fill('Audit');
        await page.getByLabel('Description',{exact:true}).fill(description);
        await page.getByLabel('Amount (GBP)').fill('12.34');
        await page.getByLabel('Date',{exact:true}).fill('2025-11-12');
        const [created]=await Promise.all([page.waitForResponse(r=>r.request().method()==='POST'&&r.url().endsWith(endpoint)),
          page.getByRole('button',{name:'Save expense'}).click()]);
        assert.equal(created.status(),201);
        await page.reload({waitUntil:'domcontentloaded'});
        const row=page.getByRole('row').filter({hasText:description});
        await row.waitFor();
        record('workflow','Create expense form and reload','PASS',{endpoint,persistence:'Restored from PostgreSQL after reload'});
        await row.getByRole('button',{name:'Edit',exact:true}).click();
        await page.getByLabel('Amount (GBP)').fill('13.20');
        const [edited]=await Promise.all([page.waitForResponse(r=>r.request().method()==='PATCH'&&r.url().includes(endpoint)),
          page.getByRole('button',{name:'Save expense'}).click()]);
        assert.ok(edited.ok());
        await row.getByText(/13.20/).waitFor();
        record('workflow','Edit expense form','PASS',{endpoint:endpoint+'/{id}',persistence:'Updated API value and reloaded list'});
        await row.getByRole('button',{name:'Cancel expense'}).click();
        const [cancelled]=await Promise.all([page.waitForResponse(r=>r.request().method()==='DELETE'&&r.url().includes(endpoint)),
          page.getByRole('button',{name:'Confirm cancellation'}).click()]);
        assert.ok(cancelled.ok());
        assert.ok((await cancelled.json()).cancelled_at);
        record('workflow','Cancel expense confirmation','PASS',{endpoint:endpoint+'/{id}',persistence:'Cancelled timestamp returned from database'});
        mutations.push('expense-create-edit-cancel');
      }
      if (path==='/app/products' && process.env.RETAIL_AUDIT_FRAMEWORK==='1') {
        const sku='SA-AUDIT-'+Date.now();
        const endpoint='/api/products';
        const open=()=>page.getByRole('button',{name:'Create product',exact:true}).click();
        const dialog=page.getByRole('dialog',{name:'Create product',exact:true});
        const confirm=dialog.getByRole('button',{name:'Save product',exact:true});
        async function fill() {
          await dialog.getByLabel('Stock code').fill(sku);
          await dialog.getByLabel('Description').fill('Isolated product audit');
          await dialog.getByLabel('Current price (GBP)').fill('9.50');
        }
        async function save() {
          const [reply]=await Promise.all([page.waitForResponse(r=>new URL(r.url()).pathname===endpoint && r.request().method()==='POST'),confirm.click()]);
          return reply;
        }
        await open();
        assert.equal(await dialog.locator('form').evaluate(form=>form.checkValidity()),false);
        await fill();
        await dialog.getByRole('button',{name:'Close',exact:true}).click();
        assert.equal((await get(endpoint+'?search='+sku)).total,0);
        await open();
        await fill();
        const created=await save();
        assert.equal(created.status(),201);
        const item=await created.json();
        await page.reload({waitUntil:'domcontentloaded'});
        const stored=await get(endpoint+'/'+item.product_id);
        assert.equal(stored.stock_code,sku);
        assert.equal(Number(stored.current_price),9.5);
        assert.equal(stored.is_active,false);
        await open();
        await fill();
        const duplicate=await save();
        assert.equal(duplicate.status(),409);
        const duplicateError=dialog.getByRole('alert');
        await duplicateError.waitFor();
        assert.equal(await duplicateError.innerText(),'This stock code is already in use.');
        await dialog.getByRole('button',{name:'Close',exact:true}).click();
        assert.equal((await get(endpoint+'?search='+sku)).total,1);
        record('workflow','Create product','PASS',{endpoint,persistence:'Reloaded inactive SKU, price and a single matching record after duplicate',
          validation:'Required form, cancellation and duplicate HTTP 409 checked'});
        if (focus?.split(',').includes('/app/inventory')) {
          await page.getByLabel('Category',{exact:true}).fill('QA Lifecycle Category');
          await page.getByLabel('Minimum selling price').fill('0');
          await page.getByLabel('Maximum selling price').fill('100');
          const combined = page.waitForResponse(response => {
            const url = new URL(response.url());
            return url.pathname === endpoint && url.searchParams.get('category') === 'QA Lifecycle Category' &&
              url.searchParams.get('min_price') === '0' && url.searchParams.get('max_price') === '100';
          });
          await page.getByRole('button',{name:'Apply product filters'}).click();
          const filtered = await combined;
          assert.equal(filtered.status(),200);
          const catalog = await filtered.json();
          assert.equal(catalog.total,1);
          assert.equal(catalog.items[0].stock_code,'BI-QA');
          const productTable = page.locator('main table');
          await productTable.getByRole('row').filter({hasText:'BI-QA'}).waitFor();
          assert.equal(await productTable.locator('tbody tr').count(),1);
          const reset = page.waitForResponse(response => {
            const url = new URL(response.url());
            return url.pathname === endpoint && !url.searchParams.has('category');
          });
          await page.getByRole('button',{name:'Clear product filters'}).click();
          assert.ok((await (await reset).json()).total > 1);
          assert.equal(await page.getByLabel('Category',{exact:true}).inputValue(),'');
          record('button','Apply product filters','PARTIAL',{endpoint,actual:'Combined category and price bounds returned the one seeded PostgreSQL product'});
          record('button','Clear product filters','PASS',{endpoint,actual:'Cleared input, removed query filter, restored full matching set'},true);
          const productEndpoint = endpoint+'/'+item.product_id;
          await page.goto(origin+productEndpoint.replace('/api/','/app/'),{waitUntil:'domcontentloaded'});
          await page.getByRole('button',{name:'Edit product',exact:true}).click();
          const edit = page.getByRole('dialog',{name:'Edit product',exact:true});
          await edit.getByLabel('Description').fill('Isolated product audit updated');
          const saved = page.waitForResponse(response => new URL(response.url()).pathname === productEndpoint &&
            response.request().method() === 'PATCH');
          await edit.getByRole('button',{name:'Save product',exact:true}).click();
          assert.equal((await saved).status(),200);
          await page.getByRole('heading',{name:'Isolated product audit updated',exact:true}).waitFor();
          for (const [action, active] of [['Reactivate',true],['Deactivate',false]]) {
            const button = page.getByRole('button',{name:action+' product',exact:true});
            await button.click();
            const confirmation = page.getByRole('dialog',{name:action+' product?',exact:true});
            await confirmation.getByRole('button',{name:'Close',exact:true}).click();
            assert.equal((await get(productEndpoint)).is_active,!active);
            await button.click();
            const status = page.waitForResponse(response => new URL(response.url()).pathname === productEndpoint+'/status' &&
              response.request().method() === 'PATCH');
            await confirmation.getByRole('button',{name:'Confirm '+action.toLowerCase()}).click();
            assert.equal((await status).status(),200);
            await page.reload({waitUntil:'domcontentloaded'});
            assert.equal((await get(productEndpoint)).is_active,active);
            await page.getByRole('button',{name:(active?'Deactivate':'Reactivate')+' product',exact:true}).waitFor();
            record('workflow',action+' test product','PASS',{endpoint:productEndpoint+'/status',persistence:'Reloaded status; cancel left it unchanged'});
          }
          record('workflow','Edit test product','PASS',{endpoint:productEndpoint,persistence:'Updated heading rendered after the successful PATCH'});
          await page.goto(origin+path,{waitUntil:'domcontentloaded'});
        }
      }
      if (path==='/app/users' && process.env.RETAIL_AUDIT_FRAMEWORK==='1') {
        const endpoint = '/api/auth/accounts';
        const access = page.getByRole('combobox',{name:'Filter team role'});
        const status = page.getByRole('combobox',{name:'Filter account status'});
        const choices = await access.locator('option').evaluateAll(nodes=>nodes.map(option=>option.value));
        const choose = async (control, parameter, value) => {
          const response = page.waitForResponse(reply => {
            const url = new URL(reply.url());
            return url.pathname === endpoint && (url.searchParams.get(parameter) ?? 'all') === value;
          });
          await control.selectOption(value);
          const reply = await response;
          assert.equal(reply.status(),200);
          return reply.json();
        };
        for (const role of choices.filter(role=>role!=='all')) {
          const result = await choose(access,'role',role);
          assert.ok(result.items.every(account=>account.role===role));
          if (result.items.length) await page.getByRole('row').filter({hasText:result.items[0].email}).waitFor();
        }
        const all = await choose(access,'role','all');
        assert.ok(all.items.some(account=>account.role==='super_admin'));
        for (const state of ['inactive','active','all']) {
          const result = await choose(status,'status',state);
          if (state!=='all') assert.ok(result.items.every(account=>account.is_active===(state==='active')));
          if (result.items.length) await page.getByRole('row').filter({hasText:result.items[0].email}).waitFor();
        }
        record('filter','Filter team role','PASS',{endpoint,actual:'All available roles, visible records, and reset verified'},true);
        record('filter','Filter account status','PARTIAL',{endpoint,actual:'All options and response account states verified; combined role and status still pending'});
      }
      if (path==='/app/customers' && process.env.RETAIL_AUDIT_FRAMEWORK==='1') {
        const endpoint = '/api/customers';
        const sourceId = 'SA-CUSTOMER-'+Date.now();
        const open = () => page.getByRole('button',{name:'Create customer',exact:true}).click();
        const form = page.getByRole('dialog',{name:'Create customer',exact:true});
        const save = async () => {
          const response = page.waitForResponse(reply => new URL(reply.url()).pathname === endpoint &&
            reply.request().method() === 'POST');
          await form.getByRole('button',{name:'Save customer'}).click();
          return response;
        };
        const fill = async () => {
          await form.getByLabel('Source ID').fill(sourceId);
          await form.getByLabel('First name').fill('Functional');
          await form.getByLabel('Last name').fill('Audit');
        };
        await open();
        await form.getByLabel('First name').fill('Incomplete');
        assert.equal((await save()).status(),422);
        await form.getByRole('alert').waitFor();
        await fill();
        await form.getByRole('button',{name:'Close',exact:true}).click();
        assert.equal((await get(endpoint+'?search='+sourceId)).total,0);
        await open();
        await fill();
        const created = await save();
        assert.equal(created.status(),201);
        const customer = await created.json();
        await open();
        await fill();
        assert.equal((await save()).status(),409);
        assert.equal(await form.getByRole('alert').innerText(),'This source ID already exists.');
        await form.getByRole('button',{name:'Close',exact:true}).click();
        await page.goto(origin+'/app/customers/'+customer.customer_id,{waitUntil:'domcontentloaded'});
        await page.getByRole('heading',{name:'Functional Audit',exact:true}).waitFor();
        const history = await get(endpoint+'/'+customer.customer_id+'/history');
        assert.equal(history.order_count,0);
        assert.equal(history.invoices.total,0);
        await page.getByText('No linked invoices.',{exact:true}).waitFor();
        assert.equal((await get(endpoint+'?search='+sourceId)).total,1);
        record('workflow','Create customer','PASS',{endpoint,persistence:'One source ID survived the duplicate attempt; detail and empty purchase history rendered',
          validation:'Incomplete name returned 422, cancellation left no record, duplicate returned 409'});
      }
      if (path==='/app/inventory') {
        const row=page.getByRole('row').filter({hasText:'BI-QA'}).first();
        const sku=(await get('/api/inventory?search=BI-QA')).items[0];
        const endpoint='/api/inventory/'+sku.product_id+'/operations';
        await row.getByRole('button',{name:'Manage stock'}).click();
        const dialog=page.getByRole('dialog',{name:'Manage Inventory'});
        if (entry.discovery) entry.discovery.push(...await scanControls(page,'dialog'));
        await dialog.getByRole('combobox').selectOption('add');
        const quantity=dialog.getByLabel('Quantity',{exact:true});
        const save=dialog.getByRole('button',{name:'Save Changes'});
        entry.controls.push({kind:'input',label:'Manage Inventory / Quantity invalid',disabled:false},
          {kind:'button',label:'Manage Inventory / Save Changes',disabled:false});
        if (entry.discovery) entry.discovery.push(...await scanControls(page,'dialog'));
        await quantity.fill('0');
        assert.equal(await save.isDisabled(),true);
        record('input','Manage Inventory / Quantity invalid','PASS',{endpoint,actual:'Zero cannot be submitted'});
        await quantity.fill('3');
        await dialog.getByLabel('Reason for adjustment').fill('Isolated admin audit');
        const waiting=page.waitForResponse(r=>new URL(r.url()).pathname===endpoint && r.request().method()==='POST');
        await save.click();
        const response=await waiting;
        assert.ok(response.ok(),await response.text());
        const body=response.request().postDataJSON();
        const replay=await context.request.post(origin+endpoint,{headers:{Origin:origin},data:body});
        assert.ok(replay.ok(),await replay.text());
        assert.equal((await replay.json()).replayed,true);
        const unauthenticated=await browser.newContext();
        try {
          const denied=await unauthenticated.request.post(origin+endpoint,{headers:{Origin:origin},data:body});
          assert.equal(denied.status(),401);
        } finally {await unauthenticated.close();}
        await page.reload({waitUntil:'domcontentloaded'});
        const after=(await get('/api/inventory?search=BI-QA')).items[0];
        assert.equal(after.stock_quantity,sku.stock_quantity+3);
        record('workflow','Manage Inventory / Save Changes','PASS',{endpoint,persistence:'Fresh PostgreSQL-backed inventory read showed +3'});
        let expectedVersion=after.inventory_version;
        for (let i=0;i<21;i++) {
          const adjusted=await context.request.post(origin+endpoint,{headers:{Origin:origin},data:{
            expected_version:Number(expectedVersion),operation:'add',quantity:1,request_id:crypto.randomUUID()
          }});
          assert.ok(adjusted.ok(),await adjusted.text());
          expectedVersion=(await adjusted.json()).inventory_version;
        }
        await row.getByRole('button',{name:'Stock history'}).click();
        const history=page.locator('section[aria-label="Stock history"]');
        await history.waitFor();
        const next=history.getByRole('button',{name:'Next page'});
        entry.controls.push({kind:'button',label:'Stock history / Next page',disabled:!(await next.isEnabled())},
          {kind:'button',label:'Close history',disabled:false});
        if (await next.isEnabled()) {
          const [result]=await Promise.all([page.waitForResponse(response=>response.url().includes('/history?page=2')),next.click()]);
          assert.ok(result.ok());
          await history.getByText(/Page 2 of/).waitFor();
          record('button','Stock history / Next page','PASS',{endpoint:'/api/inventory/{id}/history?page=2'},true);
        } else record('button','Stock history / Next page','PARTIAL','The fixture did not produce a second page');
        await history.getByRole('button',{name:'Close history'}).click();
        assert.equal(await history.isVisible(),false);
        record('button','Close history','PASS',{actual:'History panel closed'},true);
      }
      if (path==='/operational-invoices/'+order) {
        const invoice=await get('/api/operational-invoices/'+order);
        const [download]=await Promise.all([page.waitForEvent('download'),page.getByRole('button',{name:'Download PDF'}).click()]);
        const bytes=await readFile(await download.path());
        assert.match(bytes.subarray(0,8).toString(),/^%PDF-/);
        assert.ok(bytes.toString('latin1').includes(invoice.invoice_no));
        record('download','Download PDF','PASS',{endpoint:'/api/operational-invoices/{id}/pdf',contents:'PDF signature and invoice number matched'},true);
      }
      if (path==='/notification-settings') {
        const boxes=page.getByRole('checkbox');
        const original=await Promise.all((await boxes.all()).map(box=>box.isChecked()));
        await boxes.first().setChecked(!original[0]);
        const [saved]=await Promise.all([page.waitForResponse(r=>r.request().method()==='PUT'&&r.url().endsWith('/notification-preferences')),page.getByRole('button',{name:'Save preferences'}).click()]);
        await page.reload({waitUntil:'domcontentloaded'});
        const checkbox=page.getByRole('checkbox').first();
        await checkbox.waitFor();
        assert.equal(await checkbox.isChecked(),!original[0]);
        record('workflow','Save notification preference and reload',saved.ok()?'PASS':'FAIL',{endpoint:'/api/auth/notification-preferences',persistence:'Fresh request after page reload'});
        mutations.push('notification-preference');
        await checkbox.setChecked(original[0]);
        await page.getByRole('button',{name:'Save preferences'}).click();
      }
      for (const width of [1440, 820, 390]) {
        await page.setViewportSize({width,height:900});
        const viewport=await page.evaluate(()=>{
          const overflow=document.documentElement.scrollWidth>innerWidth+1;
          const offenders=overflow ? Array.from(document.querySelectorAll('main,header,main *,header *'))
            .filter(node=>node.getBoundingClientRect().right>innerWidth+1 && !node.closest('.table-scroll,.lg-table-scroll'))
            .slice(0,8).map(node=>node.tagName+'.'+(typeof node.className==='string'?node.className:'')) : [];
          return {overflow,offenders};
        });
        entry.viewports.push({width,...viewport});
      }
      if (!entry.interactions.length) record('navigation',entry.title,entry.renderedPath===path?'PASS':'PARTIAL',{actual:entry.renderedPath});
    } catch (error) {
      record('check',entry.title || path,'FAIL',String(error).slice(0,500));
    }
  }
} finally {
  await writeFile(join(RETAIL_COMMS_OUTPUT,process.env.RETAIL_AUDIT_FRAMEWORK ? (process.env.RETAIL_AUDIT_FOCUS ? 'super-admin-framework-retest.json' : 'super-admin-framework.json') : process.env.RETAIL_AUDIT_BATCH ? 'super-admin-browser-batch.json' : process.env.RETAIL_AUDIT_FOCUS ? 'super-admin-browser-followup.json' : 'super-admin-browser-audit.json'),JSON.stringify({results,failures,mutations,actions,network},null,2)+'\n');
  await browser?.close();
  await vite.close();
  if (process.env.RETAIL_AUDIT_FRAMEWORK==='1' &&
      (results.some(entry=>entry.interactions.some(check=>check.status==='FAIL')) ||
       failures.some(failure=>failure.kind==='uncaught'))) process.exitCode=1;
}
