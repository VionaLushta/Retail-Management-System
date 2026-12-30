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
const folder = join(tmpdir(), 'suela-review-integration', before ? 'suela-before' : 'suela-after');
await mkdir(folder, {recursive:true});
const outDir=folder+(demo?'/demo':'/dist');
await build({logLevel:'error',build:{outDir},
  configLoader:'runner',
  plugins: before ? [{name:'base-sources',enforce:'pre',load(id) {
    const path = id.split('?')[0].replaceAll('\\','/').split('/frontend/src/')[1];
    if (path && /\.(jsx|css)$/.test(path))
      return execFileSync('git',['show','a511490:frontend/src/'+path],{encoding:'utf8'});
  }}] : [],
});
const server=await preview({build:{outDir},preview:{proxy:{},host:'127.0.0.1',port:5287,strictPort:true}});
const origin = 'http://127.0.0.1:' + server.httpServer.address().port;
const browser = await chromium.launch({headless:true, ...(process.env.RETAIL_TEST_BROWSER
  ? {executablePath:process.env.RETAIL_TEST_BROWSER} : {channel:'msedge'})});
const errors = [];
const widths = [1440,1024,768,390,320];
const page = await browser.newPage({viewport:{width:1440,height:900},hasTouch:true});
page.setDefaultTimeout(18000);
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
  if(url.pathname==='/api/operational-invoices/2') return reply({},404);
  if(url.pathname==='/api/ready') return reply({status:'ready'});
  if(url.pathname==='/api/communication/threads') return reply([]);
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
async function invoices(){
  let invoice={...order,invoice_no:'QA-1',order_status:'delivered',payment_status:'paid',
    paid:'12.00',refunded:'0.00',outstanding:'0.00',payments:[],billing:null};
  let status=200, posts=[], readStatus=200, listStatus=200, accept=true;
  const prompts=[];
  page.on('dialog',async dialog=>{
    prompts.push(dialog.message());
    await (accept ? dialog.accept() : dialog.dismiss());
  });
  mock=async(req,url,reply)=>{
    if(url.pathname==='/api/operational-invoices/1/payments'){
      posts.push(req.postDataJSON());
      await new Promise(resolve=>setTimeout(resolve,150));
      return reply({...invoice,payment_status:'refunded',refunded:'12.00'},status);
    }
    if(url.pathname==='/api/operational-invoices/1') return reply(invoice,readStatus);
    if(url.pathname==='/api/operational-invoices') return reply({items:[invoice],next:url.search?'':'1'},listStatus);
  };
  const detail=async()=>{
    await go('/operational-invoices/1');
    await page.getByRole('heading',{name:'Invoice QA-1'}).waitFor();
  };
  const form=page.locator('form');
  const fill=async(amount,kind='refund')=>{
    await form.locator('[name=kind]').selectOption(kind);
    await form.locator('[name=amount]').fill(amount);
    await form.locator('[name=reference]').fill('LOCAL');
  };
  const submit=()=>button('Record event').click();
  await detail();
  if(before){
    status=409;
    await fill('99');
    await submit();
    await page.getByRole('alert').waitFor();
    await shot('FE-02');
    status=200;
    await fill('12');
    await submit();
    await page.getByRole('heading',{name:'refunded',exact:true}).waitFor();
    check(!await page.getByRole('alert').count(),'FE-02 stale error');
  } else {
    for(const amount of ['99','0']){
      await fill(amount);
      await submit();
      await form.getByRole('alert').waitFor();
      assert.equal(posts.length,0);
    }
    invoice={...invoice,refunded:'5.00'};
    await detail();
    await fill('7.01');
    await submit();
    await form.getByRole('alert').waitFor();
    assert.equal(posts.length,0);
    await shot('FE-02');
    await fill('7');
    accept=false;
    await submit();
    assert.equal(posts.length,0);
    assert.match(prompts.at(-1),/QA-1.*refund.*7 GBP/);
    accept=true;
    status=409;
    await submit();
    await page.getByRole('alert').waitFor();
    status=200;
    await form.evaluate(form=>{form.requestSubmit();form.requestSubmit()});
    await page.getByRole('heading',{name:'refunded',exact:true}).waitFor();
    assert.equal(posts.length,2);
    assert.equal(posts[0].request_id,posts[1].request_id);
    assert.equal(await page.getByRole('alert').count(),0);
    invoice={...invoice,currency:'EUR',payment_method:'cash',paid:'0.00',refunded:'0.00',outstanding:'12.00'};
    await detail();
    await fill('12','payment');
    await submit();
    await form.getByRole('alert').waitFor();
    assert.equal(posts.length,2);
    invoice={...invoice,collected_at:'2026-12-01T12:00:00Z'};
    await detail();
    await fill('12','payment');
    await submit();
    await page.getByRole('heading',{name:'refunded',exact:true}).waitFor();
    assert.match(prompts.at(-1),/payment.*12 EUR/);
    assert.equal(posts.length,3);
    console.log('PASS FE-02');
  }
  const count=posts.length;
  for(const actor of ['customer','courier','supervisor','payment_admin','super_admin']){
    role=actor;
    readStatus=503;
    await go('/operational-invoices/1');
    await page.getByRole('alert').waitFor();
    if(actor==='customer') await shot('FE-13');
    if(before){check(await button('Retry').count(),'FE-13 detail retry');break;}
    readStatus=200;
    await button('Retry').click();
    await page.getByRole('heading',{name:'Invoice QA-1'}).waitFor();
    assert.equal(await button('Record event').count(),actor==='super_admin'?1:0);
    if(actor==='customer') assert.equal(await page.getByText('Back to workspace').getAttribute('href'),'/store/orders');
    listStatus=503;
    await go('/operational-invoices');
    await page.getByRole('alert').waitFor();
    listStatus=200;
    await button('Retry').click();
    await page.getByText('QA-1',{exact:true}).waitFor();
    listStatus=503;
    await button('Older invoices').click();
    await page.getByRole('alert').waitFor();
    listStatus=200;
    await button('Retry').click();
    await button('Latest invoices').waitFor();
    assert.ok(requests.at(-1)[1].includes('before=1'));
  }
  if(!before){
    assert.equal(posts.length,count);
    await go('/operational-invoices');
    await page.getByText('QA-1',{exact:true}).waitFor();
    await page.route('**/api/operational-invoices/1',async route=>{
      await new Promise(resolve=>setTimeout(resolve,400));
      await route.fulfill({json:{...invoice,invoice_no:'STALE'}});
    });
    await page.getByText('QA-1',{exact:true}).click();
    await page.getByText('Loading invoice...').waitFor();
    await page.evaluate(()=>{
      history.pushState(null,'','/operational-invoices/2');
      dispatchEvent(new PopStateEvent('popstate'));
    });
    await page.getByRole('alert').waitFor();
    await page.waitForTimeout(450);
    assert.equal(await page.getByText('Invoice STALE').count(),0);
    await page.unroute('**/api/operational-invoices/1');
    for(const code of [404,403,401]){
      readStatus=code;
      await go('/operational-invoices/1');
      if(code===401) await page.waitForURL('**/login');
      else {
        await page.getByRole('alert').waitFor();
        assert.equal(await button('Retry').count(),0);
        if(code===404) await page.getByText('No invoice is available for this order.').waitFor();
      }
    }
    role='logistics_manager';
    await go('/operational-invoices/1');
    await page.waitForURL('**/unauthorized');
    console.log('PASS FE-13');
  }
  readStatus=200;
  for(const actor of ['customer','super_admin']){
    role=actor;
    await go(actor==='customer'?'/store/orders/1':'/app/orders/1');
    const tabs=page.getByRole('tab');
    await tabs.first().waitFor();
    assert.equal(await tabs.count(),actor==='customer'?7:8);
    for(const width of widths){
      await page.setViewportSize({width,height:900});
      await tabs.first().click();
      if(!before){
        await page.keyboard.press('Shift+Tab');
        await page.keyboard.press('Tab');
        assert.ok(await tabs.first().evaluate(el=>el===document.activeElement));
      }
      await tabs.first().press('ArrowRight');
      check(await tabs.nth(1).evaluate(el=>el===document.activeElement && el.getAttribute('aria-selected')==='true'),'FE-19 ArrowRight');
      if(before) break;
      for(const [key,index] of [['End',await tabs.count()-1],['Home',0],['ArrowLeft',await tabs.count()-1],['ArrowRight',0]]){
        await page.keyboard.press(key);
        const active=tabs.nth(index);
        await page.locator('[role=tab][aria-selected=true]').and(active).waitFor();
        assert.equal(await page.getByRole('tabpanel').getAttribute('aria-labelledby'),await active.getAttribute('id'));
        assert.ok(await active.evaluate(el=>el===document.activeElement && el.tabIndex===0));
      }
      assert.equal(await page.locator('[role=tab][tabindex="0"]').count(),1);
    }
    await shot('FE-19-'+actor);
    check(await page.getByText('1 line / 1 unit').count(),'FE-19 singular');
  }
  if(!before){
    order.items=[product,{...product,product_id:2,quantity:2}];
    await go('/app/orders/1');
    await page.getByText('2 lines / 3 units').waitFor();
    console.log('PASS FE-19');
  }
}
try {
  if(!demo) await invoices();
  role='super_admin';
  order.items=[product];
  await page.setViewportSize({width:1440,height:900});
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
    await page.waitForResponse(response => response.request().method() === 'GET' &&
      new URL(response.url()).pathname === '/api/communication/notifications', {timeout: 20000});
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
  async function keyboardHeader(){
    role='super_admin';
    await page.setViewportSize({width:390,height:900});
    await go('/admin');
    await header.waitFor();
    const menu=button('Open navigation');
    await menu.focus();
    await page.keyboard.press('Enter');
    await button('Close navigation').waitFor();
    await button('Close navigation').focus();
    await page.keyboard.press('Enter');
    await menu.focus();
    const controls=[
      page.getByLabel('Search business records'),header.getByLabel('Messages',{exact:true}),header.getByLabel('Notifications',{exact:true}),
      page.getByRole('link',{name:'Notification preferences'}),button('Use dark mode'),
      page.getByRole('link',{name:'Create account'}),page.getByRole('link',{name:'Account security'}),
      button('Sign out'),
    ];
    for(const control of controls){
      await page.keyboard.press('Tab');
      assert.ok(await control.evaluate(el=>el===document.activeElement),'Header focus order '+control+' actual '+await page.evaluate(()=>document.activeElement.outerHTML.slice(0,130)));
      if(control===controls[0]){
        await page.keyboard.type('QA');
        await page.keyboard.press('Escape');
      }
      if(control===controls[2]){
        await page.keyboard.press('Enter');
        await page.getByText('No notifications yet.').waitFor();
        await page.keyboard.press('Enter');
      }
      if(control===controls[4]){
        await page.keyboard.press('Space');
        await page.locator('.admin-dark').waitFor();
        await page.keyboard.press('Space');
        await button('Use dark mode').waitFor();
      }
    }
    for(const [name,path] of [['Messages','/admin/messages'],['Notification preferences','/notification-settings'],
      ['Create account','/app/users/create'],['Account security','/admin/security']]){
      await header.getByRole('link',{name,exact:true}).focus();
      await page.keyboard.press('Enter');
      await page.waitForURL('**'+path);
      await go('/admin');
      await header.waitFor();
    }
    await button('Sign out').focus();
    await page.keyboard.press('Enter');
    await page.waitForURL('**/login');
    console.log('PASS header keyboard');
  }
  if(!before) await keyboardHeader();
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
