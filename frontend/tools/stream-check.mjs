// Isolated PostgreSQL/Kafka test harness. Never use a real browser profile.
import {chromium} from 'playwright-core';
import {createInterface} from 'node:readline';
import assert from 'node:assert/strict';
const input=createInterface({input:process.stdin});
const lines=input[Symbol.asyncIterator]();
const token=(await lines.next()).value;
const present=process.argv.includes('--present');
const browser=await chromium.launch({channel:'chrome',headless:!present});
try {
  const context=await browser.newContext();
  const page=await context.newPage();
  await page.addInitScript(()=>{
    window.WebSocket=class extends WebSocket {
      constructor(...args){super(...args);window.testSocket=this;}
    };
  });
  const url='http://127.0.0.1:58122';
  await page.context().addCookies([{name:'retail_lab_session',value:token,url:url+'/api/',httpOnly:true}]);
  const updates=new Set();
  page.on('websocket',socket=>socket.on('framereceived',({payload})=>{
    const frame=JSON.parse(payload);
    if (frame.type==='changes') for(const event of frame.events) updates.add(event.id);
  }));
  page.on('pageerror',e=>console.error(e.name));
  await page.goto(url+'/app/intelligence/live');
  await page.getByText('orders.created',{exact:true}).first().waitFor({timeout:15000});
  await page.getByText('WebSocket',{exact:false}).first().waitFor();
  await page.locator('.rt-metrics section').filter({hasText:'WebSocket'}).getByText('Live').waitFor({timeout:10000});
  await page.locator('.rt-metrics section').filter({hasText:'Producer'}).getByText('Live').waitFor({timeout:20000});
  await page.locator('.rt-status[data-state="Live"]').waitFor({timeout:20000});
  console.error('PASS Producer and overall status Live');
  assert.ok((await page.locator('.rt-metrics').first().innerText()).includes('10.30'));
  let navigations=0;
  page.on('framenavigated',frame=>{if(frame===page.mainFrame()) navigations++;});
  const metric=page.locator('.rt-metrics section').filter({hasText:'Events Processed'}).locator('strong');
  const before=Number(await metric.innerText());
  console.log('READY');
  const {value:eventId}=await lines.next();
  // The HTTP refresh may render before PostgreSQL NOTIFY reaches the socket.
  // Match the same event on both channels, including frames received before stdin.
  const deadline=Date.now()+20000;
  while(!updates.has(eventId) && Date.now()<deadline && !page.isClosed()){
    await new Promise(resolve=>setTimeout(resolve,100));
  }
  if(!present) assert.ok(updates.has(eventId),'Missing inventory.low WebSocket event');
  if(present){
    const inventory=await context.newPage();
    await inventory.goto(url+'/app/inventory');
    await inventory.getByRole('spinbutton',{name:'Stock quantity for ABC'}).waitFor({timeout:15000});
    console.error('Inventory ready. Change stock with Save. Keep the dashboard tab open.');
    console.error(updates.has(eventId)
      ? 'WebSocket confirmed inventory.low. Stock changed from 7 to 3.'
      : 'WebSocket delayed. Check the feed after automatic refresh or click Refresh.');
    console.error('Close the dashboard tab to finish.');
    if(!page.isClosed()) await page.waitForEvent('close',{timeout:0});
  }else{
  await page.getByText(eventId,{exact:true}).waitFor({timeout:15000});
  assert.equal(navigations,0);
  assert.equal(Number(await metric.innerText()),before+2);
  assert.equal(await page.getByText(eventId,{exact:true}).count(),1);
  console.log('PASS matching WebSocket event, feed and +2 processed without navigation');
  const inventory=await page.context().newPage();
  await inventory.goto(url+'/app/inventory');
  const quantity=inventory.getByRole('spinbutton',{name:'Stock quantity for ABC'});
  await quantity.waitFor({timeout:12000});
  assert.equal(await quantity.inputValue(),'3');
  await quantity.fill('0');
  await inventory.getByRole('button',{name:'Save',exact:true}).click();
  await inventory.getByText('Stock saved for ABC.').waitFor({timeout:10000});
  await page.getByText('inventory.out',{exact:true}).nth(1).waitFor({timeout:12000});
  await inventory.reload();
  assert.equal(await quantity.inputValue(),'0');
  await inventory.getByRole('link',{name:'Overview',exact:true}).click();
  await inventory.getByRole('heading',{name:'Business overview'}).waitFor();
  await inventory.getByText('Live Revenue').waitFor();
  await inventory.reload();
  await inventory.getByText('Live Revenue').waitFor();
  await inventory.getByRole('link',{name:'Real-Time Analytics',exact:true}).click();
  await inventory.getByRole('heading',{name:'Live Event Feed'}).waitFor();
  console.log('PASS laboratory overview, reload and analytics navigation');
  await inventory.close();
  console.log('PASS Inventory load, save, Kafka notification and reload');
  await page.setViewportSize({width:390,height:820});
  await page.getByRole('searchbox',{name:'Search',exact:true}).fill('inventory.low');
  await page.waitForFunction(()=>document.querySelectorAll('.rt-feed tbody tr').length===2);
  const previous=page.locator('.rt-metrics section').filter({hasText:'WebSocket'});
  await page.evaluate(()=>window.testSocket.close());
  await previous.getByText('Disconnected').waitFor({timeout:5000});
  await previous.getByText('Live').waitFor({timeout:10000});
  console.log('PASS React snapshot, WS refresh, mobile filter, reconnect');
  }
}finally{input.close(); await browser.close();}
