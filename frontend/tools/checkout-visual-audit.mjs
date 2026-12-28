import assert from 'node:assert/strict';
import { mkdir } from 'node:fs/promises';
import { chromium } from 'playwright-core';
const base='http://127.0.0.1:5175';
const browser=await chromium.launch({executablePath:process.env.RETAIL_TEST_BROWSER,headless:true});
const context=await browser.newContext({viewport:{width:1440,height:1100}});
const product={product_id:901,stock_code:'85123A',description:'WHITE HANGING HEART T-LIGHT HOLDER',current_price:'2.55',regular_price:'2.55',is_active:true,stock_quantity:10,catalog_metadata:{name:'WHITE HANGING HEART T-LIGHT HOLDER',images:[]}};
const orders=[];
await context.addInitScript(({product})=>sessionStorage.setItem('retail-bag:customer:100',JSON.stringify([{product,quantity:2}])),{product});
await context.route('**/api/**',async route=>{const path=new URL(route.request().url()).pathname;
 if(path==='/api/auth/me')return route.fulfill({json:{role:'customer',user_id:100,is_active:true,first_name:'Test',last_name:'Customer',email:'test@example.invalid'}});
 if(path==='/api/ready')return route.fulfill({json:{status:'ready'}});
 if(path==='/api/my/orders'&&route.request().method()==='POST'){orders.push(route.request().postDataJSON());return route.fulfill({json:{order_id:991,total:'5.10',currency:'GBP',payment_method:orders.at(-1).payment_method,courier:orders.at(-1).delivery.courier}})}
 if(path==='/api/my/orders')return route.fulfill({json:{items:[],total:0,page:1,page_size:12}});
 if(path==='/api/my/orders/undefined')return route.fulfill({json:{items:[],total:0,page:1,page_size:12}});
 if(path.includes('carrier-options'))return route.fulfill({json:{enabled:false}});
 return route.fulfill({json:{items:[product],total:1,page:1,page_size:12}});
});
const page=await context.newPage(); page.on('console', msg => console.log('BROWSER', msg.type(), msg.text())); page.on('pageerror', err => console.log('PAGEERROR', err.message)); const response=await page.goto(base+'/store/cart',{waitUntil:'domcontentloaded'}); console.log('HTTP',response?.status()); await page.waitForTimeout(2500); console.log('BODY',(await page.locator('body').innerText()).slice(0,500));
await mkdir('artifacts/checkout',{recursive:true});
for(const width of [1920,1440,1024,768,390]) {await page.setViewportSize({width,height:1100}); await page.waitForTimeout(150); const m=await page.evaluate(()=>{const layout=document.querySelector('.checkout-layout'), left=layout?.children[0],right=layout?.children[1];const rect=e=>{const r=e.getBoundingClientRect();return{x:r.x,y:r.y,width:r.width,height:r.height,right:r.right,bottom:r.bottom}};return{viewport:innerWidth,docWidth:document.documentElement.scrollWidth,headings:[...document.querySelectorAll('.checkout-page h1')].map(e=>e.textContent.trim()),products:document.querySelectorAll('.checkout-bag-items .cart-row').length,layout:rect(layout),left:rect(left),right:rect(right),columns:getComputedStyle(layout).gridTemplateColumns,overflow:[...document.querySelectorAll('.checkout-page input,.checkout-page select,.checkout-page button')].filter(e=>e.getBoundingClientRect().right>innerWidth+1||e.getBoundingClientRect().left<0).map(e=>e.outerHTML.slice(0,100))}}); console.log(JSON.stringify(m)); assert.equal(m.docWidth<=width,true); assert.equal(m.products,1);assert.equal(m.headings.length,1); assert.equal(m.overflow.length,0); if(width>=1024)assert.equal(m.left.y,m.right.y); await page.screenshot({path:`artifacts/checkout/cart-${width}.png`,fullPage:true});}
await page.setViewportSize({width:1440,height:1100});
for(const [label,value] of [['Phone number','+383 44123456'],['Country','Kosovo'],['Street address','1 Test Street'],['City','Pristina'],['Postal code','10000']]) await page.getByLabel(label).fill(value);
await page.getByLabel('Delivery courier (test)').selectOption('lumi');
await page.locator('.payment-card input[value="card"]').check();
await page.getByLabel('Use this delivery address').check();
await page.getByRole('button',{name:/Place order/}).click();
await page.getByRole('heading',{name:'Order placed'}).waitFor();
assert.equal(orders.length,1); assert.equal(orders[0].payment_method,'card'); console.log('CHECKOUT_SUBMIT',JSON.stringify({order:orders[0].items,payment:orders[0].payment_method}));
await browser.close();


