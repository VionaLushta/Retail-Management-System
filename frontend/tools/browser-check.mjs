// Synthetic-only visual/interaction verification. Owns one loopback Vite server;
// closes only that server and its browser. Never launches or contacts FastAPI.
import { chromium } from 'playwright-core';
import { createServer } from 'vite';
import { mkdir, access } from 'node:fs/promises';
import assert from 'node:assert/strict';
process.env.VITE_DATA_MODE = 'demo';
const executable = process.env.RETAIL_TEST_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
await access(executable);
await mkdir('.test-build', { recursive: true });
const port = Number(process.env.RETAIL_TEST_PORT || 5174);
assert.ok(Number.isInteger(port) && port >= 1024 && port <= 65535);
const base = `http://127.0.0.1:${port}`;
const server = await createServer({ server: { host: '127.0.0.1', port, strictPort: true } });
let browser;
try {
  await server.listen();
  browser = await chromium.launch({ executablePath: executable, headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const errors = [];
  let apiRequests = 0;
  page.on('pageerror', error => errors.push(error.name));
  await page.route('**/api/**', route => {
    if (new URL(route.request().url()).pathname === '/api/auth/me') {
      return route.fulfill({ status: 401, json: {} });
    }
    apiRequests++;
    return route.abort();
  });
  await page.goto(base+'/app/overview');
  await page.getByRole('heading', { name: 'Business overview' }).waitFor();
  await page.screenshot({ path: '.test-build/admin-desktop.png', fullPage: true });
  for (const [role, heading] of [['Read-Only Admin','Business overview'],['Expense Manager','Expense overview'],['Customer','Little things. Lasting impressions.']]) {
    await page.goto(base+'/login');
    await page.getByRole('button', { name: role, exact: true }).click();
    await page.getByRole('heading', { name: heading, exact: true }).waitFor();
    assert.ok(await page.getByText('DEMO DATA', { exact: true }).count());
    console.log(`PASS: ${role} browser route`);
  }
  await page.locator('.product-card').first().scrollIntoViewIfNeeded();
  await page.waitForFunction(()=>[...document.querySelectorAll('.product-card img')].every(img=>img.complete && img.naturalWidth>0));
  await page.evaluate(async()=>{await Promise.all([...document.querySelectorAll('.product-card img')].map(img=>img.decode()));await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));});
  await page.screenshot({ path: '.test-build/store-desktop.png', fullPage: true });
  await page.getByRole('link',{name:'The collection',exact:true}).click();
  await page.waitForFunction(()=>document.querySelectorAll('a.product-card').length===12);
  await page.locator('.product-card').last().scrollIntoViewIfNeeded();
  await page.waitForFunction(()=>document.querySelectorAll('.product-card img').length===12 && [...document.querySelectorAll('.product-card img')].every(img=>img.complete && img.naturalWidth>0));
  await page.evaluate(async()=>Promise.all([...document.querySelectorAll('.product-card img')].map(img=>img.decode())));
  await page.getByRole('heading',{name:'Find your next favourite'}).click();
  await page.screenshot({path:'.test-build/catalog-desktop.png',fullPage:true});
  console.log('PASS: all first-page product images load in the catalog');
  await page.getByRole('button',{name:'Next page',exact:true}).click();
  await page.locator('a.product-card[href="/store/products/13"]').waitFor();
  assert.equal(await page.locator('a.product-card[href="/store/products/1"]').count(),0);
  await page.screenshot({path:'.test-build/catalog-page-2.png',fullPage:true});
  await page.getByRole('button',{name:'Previous page',exact:true}).click();
  await page.getByRole('link',{name:/85123A/}).waitFor();
  console.log('PASS: complete source catalog pagination reaches products beyond the original eight');
  await page.getByRole('link', { name: /85123A/ }).click();
  await page.getByText('Not provided by the dataset',{exact:true}).waitFor();
  await page.getByText(/first positive historical source row/).waitFor();
  await page.getByRole('button', { name: 'Add to preview bag' }).click();
  await page.getByRole('link', { name: 'View bag' }).click();
  await page.getByRole('button', { name: 'Increase WHITE HANGING HEART T-LIGHT HOLDER' }).click();
  assert.ok(await page.getByText('£5.10', { exact: true }).count());
  await page.getByRole('button', { name: 'Create account' }).click();
  await page.getByLabel('Confirm password').waitFor();
  for (const width of [1440, 390, 360]) {
    await page.setViewportSize({ width, height: 1000 });
    const fits = await page.getByRole('complementary', { name: 'Bag summary' }).evaluate(panel => {
      const frame = panel.getBoundingClientRect();
      return Array.from(panel.querySelectorAll('input, button')).every(element => {
        const bounds = element.getBoundingClientRect();
        return bounds.left >= frame.left && bounds.right <= frame.right;
      });
    });
    assert.ok(fits, `Bag account form overflows at ${width}px`);
  }
  assert.equal(await page.getByRole('button', { name: 'Place order' }).count(), 0);
  console.log('PASS: browser preview cart requires real sign-in for checkout');
  for (const width of [390,768]) {
    await page.setViewportSize({ width,height:900 });
    await page.goto(base+'/login');
    await page.getByRole('button',{name:'Customer',exact:true}).click();
    await page.getByRole('heading',{name:/Little things/}).waitFor();
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),true,`Store overflow at ${width}`);
    await page.locator('.product-card').first().scrollIntoViewIfNeeded();
    await page.waitForFunction(()=>[...document.querySelectorAll('.product-card img')].every(img=>img.complete && img.naturalWidth>0));
  await page.evaluate(async()=>{await Promise.all([...document.querySelectorAll('.product-card img')].map(img=>img.decode()));await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));});
    await page.screenshot({path:`.test-build/store-${width}.png`,fullPage:true});
    await page.goto(base+'/app/overview');
    await page.getByRole('heading',{name:'Business overview'}).waitFor();
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),true,`Admin overflow at ${width}`);
    if(width===390){
      await page.getByRole('button',{name:'Open navigation'}).click();
      await page.getByRole('link',{name:'Products',exact:true}).click();
      await page.getByRole('heading',{name:'Products',exact:true}).waitFor();
      await page.getByText('WHITE HANGING HEART T-LIGHT HOLDER',{exact:true}).waitFor();
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),true,'Mobile table container overflow');
    }
    await page.screenshot({path:`.test-build/admin-${width}.png`,fullPage:true});
    console.log(`PASS: ${width}px responsive layouts`);
  }
  assert.equal(apiRequests,0,'Demo must not request the real API');
  assert.deepEqual(errors,[],'Browser runtime errors');
  console.log('PASS: zero API requests and zero browser runtime errors');
} finally {
  await browser?.close();
  await server.close();
}
