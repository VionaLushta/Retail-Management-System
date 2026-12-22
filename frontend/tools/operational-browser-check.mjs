import assert from 'node:assert/strict';
import { mkdir } from 'node:fs/promises';
import { join } from 'node:path';
import { chromium } from 'playwright-core';
import { createServer } from 'vite';

const port=Number(process.env.RETAIL_TEST_PORT || 5178);
const base='http://127.0.0.1:'+port;
const server=await createServer({configLoader:'runner',server:{host:'127.0.0.1',port,strictPort:true}});
const dir=process.env.RETAIL_TEST_SCREENSHOTS;
let browser;
try {
  await server.listen();
  browser=await chromium.launch({headless:true,...(process.env.RETAIL_TEST_BROWSER ?
    {executablePath:process.env.RETAIL_TEST_BROWSER}:{channel:'chrome'})});
  if (dir) await mkdir(dir,{recursive:true});
  const page=await browser.newPage({viewport:{width:1220,height:920}});
  const shot=label=>dir && page.screenshot({path:join(dir,label+'.png')});
  async function checkAccessibility() {
    await page.setViewportSize({width:390,height:844});
    const main=page.getByRole('main');
    assert.equal(await main.count(),1,'One main landmark');
    assert.equal(await main.getAttribute('id'),'main-content','Skip link target');
    const skip=page.getByRole('link',{name:'Skip to content'});
    await skip.focus();
    await page.keyboard.press('Enter');
    assert.equal(new URL(page.url()).hash,'#main-content');
    const inputs=main.locator('input:not([type=hidden]),select,textarea');
    for (const input of await inputs.all()) {
      if (!await input.isVisible()) continue;
      assert.ok(await input.evaluate(element =>
        element.labels?.length || element.getAttribute('aria-label') ||
        element.getAttribute('aria-labelledby')), 'Each visible input has a label');
    }
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      'Page fits a 390px viewport');
    await page.setViewportSize({width:1220,height:920});
  }

  let role='customer', checkout, status='out_for_delivery', created=0, invoiceAllowed=true;
  const product={product_id:7,stock_code:'STAGE',description:'Staging item',current_price:'9.99',is_active:true};
  const invoice={invoice_no:'RS-42',total:'12.30',currency:'EUR',outstanding:'12.30',paid:'0',refunded:'0',
    order_status:'delivered',payment_status:'outstanding',payment_method:'card',payments:[],order_id:'42',
    issued_at:'2026-12-17T12:00:00Z',delivery_fee:'2.30',items:[{product_id:7,stock_code:'STAGE',description:'Staging item',quantity:1,unit_price:'10.00'}]};
  const shipment={order_id:'42',status,history:[],collection_status:'pending',address:'1 Test Street',
    city:'Prishtin\u00eb',postal_code:'10000',phone:'',currency:'EUR',total:'12.30',payment_method:'cash',invoice_no:'RS-42'};
  await page.route('**/api/**',async route=>{
    const request=route.request();
    const path=new URL(request.url()).pathname;
    if (path==='/api/auth/me') return route.fulfill({json:{user_id:1,first_name:'Fixture',last_name:'Account',role,is_active:true}});
    if (path==='/api/catalog/products/7') return route.fulfill({json:product});
    if (path==='/api/my/eur-quote') {
      assert.equal(request.postDataJSON().items[0].quantity,1);
      return route.fulfill({json:{currency:'EUR',items:[{product_id:7,quantity:1,regular_eur:'12.50',unit_price:'10.00'}],
        delivery_fee:'2.30',total:'12.30'}});
    }
    if (path==='/api/my/orders' && request.method()==='POST') {
      checkout=request.postDataJSON(); created++;
      return route.fulfill({json:{order_id:'42',customer_id:'1',payment_method:'card',total:'12.30',currency:'EUR'}});
    }
    if (path==='/api/courier/deliveries') return route.fulfill({json:{items:[{...shipment,status}],next:null}});
    if (path==='/api/courier/deliveries/42') {
      const payload=request.postDataJSON();
      assert.equal(payload.status,'failed');
      assert.equal(payload.notes,'Road closure');
      status='failed';
      return route.fulfill({json:{status}});
    }
    if (path==='/api/operational-invoices/42') return role==='courier' && !invoiceAllowed
      ? route.fulfill({status:404,json:{error:{code:'not_found',message:'Operational invoice not found.'}}})
      : route.fulfill({json:invoice});
    if (path==='/api/operational-invoices/42/payments') {
      const payload=request.postDataJSON();
      assert.equal(payload.reference,'STAGING-TERMINAL');
      assert.match(payload.request_id,/^[a-f0-9-]{36}$/);
      return route.fulfill({json:{...invoice,payment_status:'paid',paid:'12.30',outstanding:'0',
        payments:[{kind:'payment',amount:'12.30',recorded_at:'2026-12-17T14:00:00Z'}]}});
    }
    return route.fulfill({json:{items:[],total:0}});
  });
  await page.goto(base+'/store/products/7');
  await page.getByRole('button',{name:'Add to bag'}).click();
  await page.goto(base+'/store/checkout');
  const fields={'First name':'Test','Last name':'Buyer','Street address':'1 Test Street',
    City:'Prishtin\u00eb','Postal code':'10000',Country:'Kosovo','Phone number':'+383 44123456'};
  for (const [name,value] of Object.entries(fields)) await page.getByLabel(name,{exact:true}).fill(value);
  await page.getByLabel('Delivery courier (test)').selectOption('mali');
  await page.getByLabel('Payment on delivery').selectOption('card');
  await page.getByLabel('Checkout currency').selectOption('EUR');
  await page.getByLabel('Municipality').selectOption('Prishtin\u00eb');
  await page.getByLabel('House number').fill('7');
  await page.getByLabel('Use this delivery address').check();
  await page.getByRole('button',{name:'Review EUR total'}).click();
  await page.getByRole('region',{name:'EUR quote'}).getByText(/12\.30/).waitFor();
  assert.equal(created,0);
  await checkAccessibility();
  await shot('eur-quote');
  await page.getByRole('button',{name:'Place order'}).click();
  await page.getByRole('heading',{name:'Order placed'}).waitFor();
  assert.equal(checkout.currency,'EUR');
  assert.equal(checkout.items[0].unit_price,'10.00');
  assert.equal(checkout.expected_delivery_fee,'2.30');
  assert.equal(checkout.address_details.house_number,'7');
  role='courier';
  await page.goto(base+'/courier');
  await page.getByRole('heading',{name:'Delivery #42'}).waitFor();
  await page.getByRole('link',{name:'View invoice'}).click();
  await page.getByRole('article',{name:'Billing document'}).getByRole('cell',{name:/Staging item/}).waitFor();
  await page.evaluate(()=>{window.print=()=>{window.invoicePrintCount=(window.invoicePrintCount || 0)+1;window.invoicePrintAuthorized=!!document.querySelector('.invoice-sheet.print-authorized')}});
  await page.getByRole('button',{name:'Print invoice'}).click();
  await page.waitForFunction(()=>window.invoicePrintAuthorized===true);
  invoiceAllowed=false;
  await page.getByRole('button',{name:'Print invoice'}).click();
  await page.getByRole('alert').waitFor();
  assert.equal(await page.getByRole('article',{name:'Billing document'}).count(),0);
  assert.equal(await page.evaluate(()=>window.invoicePrintCount),1);
  invoiceAllowed=true;
  await page.goto(base+'/courier');
  await page.getByRole('heading',{name:'Delivery #42'}).waitFor();
  await page.getByLabel('Update status').selectOption('failed');
  await page.getByLabel('Failure reason').fill('Road closure');
  await checkAccessibility();
  await shot('courier-delivery');
  await page.getByRole('button',{name:'Update delivery'}).click();
  await page.getByText(/failed.*12\.30/).waitFor();
  role='super_admin';
  await page.goto(base+'/operational-invoices/42');
  await page.getByRole('heading',{name:'Invoice RS-42'}).waitFor();
  await page.getByLabel(/Amount/).fill('12.30');
  await page.getByLabel('Receipt or refund reference').fill('STAGING-TERMINAL');
  await page.getByRole('button',{name:'Record event'}).click();
  await page.getByRole('heading',{name:'paid',exact:true}).waitFor();
  await checkAccessibility();
  await shot('invoice-payment');
  console.log('PASS: EUR quote and checkout, courier failure reason, invoice payment interface.');
} finally { await browser?.close(); await server.close(); }
