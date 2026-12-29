import assert from 'node:assert/strict';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { mkdir } from 'node:fs/promises';
import { execFileSync } from 'node:child_process';
import { chromium } from 'playwright-core';
import { build, preview } from 'vite';

const demo = process.argv.includes('--demo');
if (demo) process.env.VITE_DATA_MODE='demo';
const before = process.argv.includes('--before');
const folder = join(tmpdir(), 'suela-review-b', before ? 'suela-before' : 'suela-after');
await mkdir(folder, {recursive:true});
const outDir=folder+(demo?'/demo':'/dist');
await build({logLevel:'error',build:{outDir},
  configLoader:'runner',
  plugins: before ? [{name:'base-sources',enforce:'pre',load(id) {
    const path = id.split('?')[0].replaceAll('\\','/').split('/frontend/src/')[1];
    if (path && /\.(jsx|css)$/.test(path))
      return execFileSync('git',['show','HEAD:frontend/src/'+path],{encoding:'utf8'});
  }}] : [],
});
const server=await preview({build:{outDir},preview:{proxy:{},host:'127.0.0.1',port:5287,strictPort:true}});
const origin = 'http://127.0.0.1:' + server.httpServer.address().port;
const browser = await chromium.launch({headless:true, ...(process.env.RETAIL_TEST_BROWSER
  ? {executablePath:process.env.RETAIL_TEST_BROWSER} : {channel:'msedge'})});
const errors = [];
const widths = [1440,1024,768,390,320];
const page = await browser.newPage({viewport:{width:1440,height:900},hasTouch:true});
page.setDefaultTimeout(9000);
page.on('pageerror', error=>errors.push(error.message));
let role = 'super_admin';
let requests = [];
let mock;
const user = () => ({role,user_id:100,is_active:true,first_name:'Test',last_name:'User',email:'test@example.invalid'});
const product = {product_id:1,stock_code:'QA',description:'Test product',quantity:1,unit_price:'12.00',current_price:'12.00',is_active:true};
const order = {order_id:'1',user_id:'100',status:'delivered',created_at:'2026-12-01T12:00:00Z',currency:'GBP',
  payment_method:'card',total:'12.00',items:[product],threads:[],returns:[],status_history:[],shipment_history:[]};
await page.route('**/*', async route=>{
  const req=route.request();
  const url=new URL(req.url());
  if(url.origin!==origin) return route.abort();
  if(!url.pathname.startsWith('/api/')) return req.method()==='GET' ? route.continue() : route.abort();
  requests.push([req.method(),url.pathname+url.search]);
  const reply=async(json,status=200)=>{await route.fulfill({json,status}); return true;};
  if(url.pathname==='/api/auth/me') return reply(user());
  if(url.pathname==='/api/ready') return reply({status:'ready'});
  if(url.pathname==='/api/communication/notifications') return reply({items:[],unread:0});
  if(url.pathname==='/api/auth/logout') return route.fulfill({status:204});
  if(url.pathname.endsWith('/lifecycle') || /\/(staff|my)\/orders\/1$/.test(url.pathname)) return reply(order);
  if(await mock?.(req,url,reply)) return;
  if(req.method()!=='GET') return route.abort();
  return reply({items:[],total:0,page:1,page_size:12,rows:[]});
});
const go = path=>page.goto(origin+path,{waitUntil:'domcontentloaded'});
const button = name=>page.getByRole('button',{name,exact:true});
const shot = name=>page.screenshot({path:folder+'/'+name+'.png',animations:'disabled'});
const check = (condition, description)=>{
  if(before) console.log(description,condition?'PASS':'REPRODUCED');
  else assert.ok(condition,description);
};
try {
  if(demo){
    await go('/admin');
    await page.getByText('DEMO DATA',{exact:true}).first().waitFor();
    await page.locator('.demo-banner').waitFor();
    await go('/app/logistics');
    await page.getByRole('table',{name:'Logistics demo sample'}).waitFor();
    assert.ok(!requests.some(([,url])=>url.startsWith('/api/communication/notifications')));
    await shot('FE-12-demo');
    console.log('PASS demo');
  } else {
  let total=1;
  mock=async(req,url,reply)=>{
    if(url.pathname==='/api/products') return reply({items:total?[product]:[],total,page:1,page_size:12});
    if(url.pathname==='/api/finance/report') return reply({start:'2026-12-01',end:'2026-12-31',group:'month',
      order_count:0,order_value:0,cancelled_order_count:0,cancelled_order_value:0,product_count:0,
      customer_count:0,orders:[],top_products:[],expenses:null,expense_total:null});
    if(url.pathname==='/api/logistics/overview') return reply({incoming:{new_orders:1,awaiting_assignment:0},counts:{ready:2},payments_by_currency:[]});
    if(url.pathname.startsWith('/api/logistics/')) return reply([]);
  };
  const header=page.locator('.admin-workspace-header');
  const breadcrumb=page.locator('.admin-breadcrumb');
  for(const path of ['/admin','/app/orders/1']){
    await go(path);
    await header.waitFor();
    for(const width of widths){
      await page.setViewportSize({width,height:900});
      const clear=await page.evaluate(()=>{
        const header=document.querySelector('.admin-workspace-header');
        const end=Math.max(...[...header.querySelectorAll('button,a,input,summary')].filter(el=>el.getClientRects().length && !el.closest('.comm-bell-panel')).map(el=>el.getBoundingClientRect().bottom));
        const top=document.querySelector('.admin-breadcrumb').getBoundingClientRect().top;
        return {end,top};
      });
      check(clear.end<=clear.top,'FE-03 '+path+' '+width+' '+JSON.stringify(clear));
      if(width<=390) await shot('FE-03-'+width+'-'+(path==='/admin'?'home':'order'));
    }
    check(await header.getByRole('button',{name:/dark mode/i}).count()===1,'FE-03 theme count');
    check(!await page.getByText(/Development workspace/).count(),'FE-12 footer');
  }
  if(!before){
    await button('Open navigation').focus();
    await page.keyboard.press('Tab');
    assert.ok(await page.locator('.admin-search input').evaluate(el=>el===document.activeElement));
    await button('Open navigation').tap();
    await button('Close navigation').tap({position:{x:300,y:450}});
    const search=page.getByLabel('Search business records');
    await search.tap();
    await search.fill('QA');
    await search.press('Escape');
    await button('Use dark mode').tap();
    await page.locator('.admin-dark').waitFor();
    await shot('FE-03-dark');
    await button('Use light mode').tap();
    await header.getByLabel('Notifications',{exact:true}).tap();
    await page.getByText('No notifications yet.').waitFor();
    await header.getByLabel('Notifications',{exact:true}).tap();
    await page.getByRole('link',{name:'Create account'}).tap();
    await page.waitForURL('**/app/users/create');
    await button('Sign out').tap();
    await page.waitForURL('**/login');
    console.log('PASS FE-03 actions');
  }
  for(const path of ['/admin','/app','/app/overview','/app/logistics']){
    requests=[];
    await go(path);
    await page.waitForURL('**'+(path.endsWith('logistics')?'/logistics-manager':'/admin'));
    await page.locator('header [aria-label="Notifications"]').first().waitFor();
    await page.waitForTimeout(350);
    const calls=requests.filter(([method,url])=>method==='GET' && url==='/api/communication/notifications');
    check(calls.length===1,'FE-05 '+path+' GET count '+calls.length);
  }
  if(!before){
    await page.waitForFunction(()=>document.querySelector('header [aria-label="Notifications"]'));
    await page.waitForTimeout(8200);
    assert.ok(requests.filter(([method,url])=>method==='GET' && url==='/api/communication/notifications').length>=2);
    console.log('PASS polling');
  }
  role='supervisor';
  await go('/app/overview');
  await page.getByRole('heading',{name:'Business overview'}).waitFor();
  await go('/app/logistics');
  await page.waitForURL('**/unauthorized');
  console.log('supervisor access checked');
  role='logistics_manager';
  for(const width of [320,390]){
    await page.setViewportSize({width,height:900});
    await go('/logistics-manager');
    const search=page.locator('.lg-global input');
    await search.waitFor();
    console.log("logistics",page.url(),await search.count());
    const fits=await search.evaluate(el=>{
      const ctx=document.createElement('canvas').getContext('2d');
      ctx.font=getComputedStyle(el).font;
      return ctx.measureText(el.placeholder).width<=el.clientWidth;
    });
    check(fits,'FE-11 '+width);
    await shot('FE-11-'+width);
    await search.tap();
    await search.fill('Account settings');
    await page.locator('.lg-search-results a').first().tap();
    await page.waitForURL('**/logistics-manager/settings');
    await search.fill('orders');
    await search.press('Escape');
    check(await page.locator('.lg-search-results').count()===0,'FE-11 Escape');
  }
  for(const actor of ['super_admin','supervisor']){
    role=actor;
    for(total of [0,1,2,1000]){
      await go('/app/products');
      const pagination=page.locator('.pagination');
      if(!total){
        await page.getByText(/No matching|No products|No records/).first().waitFor();
        assert.equal(await pagination.count(),0);
        continue;
      }
      await pagination.waitFor();
      const number=total.toLocaleString()+' '+(total===1?'record':'records')+' · Page 1 of ';
      check((await pagination.innerText()).startsWith(number),'FE-08 '+actor+' '+total);
      assert.ok(await button('Previous page').isDisabled());
      assert.equal(await button('Next page').isDisabled(),total<=12);
      if(total===1) await shot('FE-08-'+actor);
    }
  }
  role='payment_admin';
  await go('/app/invoices');
  await page.locator('.app-footer').waitFor();
  check(!await page.getByText(/Development workspace/).count(),'FE-12 Finance');
  await shot('FE-12');
  }
  assert.deepEqual(errors, []);
  console.log('PASS browser checks');
} catch(error) {
  console.log(page.url(),(await page.locator('body').innerText()).slice(0,300),errors);
  throw error;
} finally {
  await browser.close();
  await server.close();
}
