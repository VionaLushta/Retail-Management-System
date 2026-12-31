import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import { mkdir } from 'node:fs/promises';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { chromium } from 'playwright-core';
import { build, createServer, preview } from 'vite';

process.env.VITE_DATA_MODE = 'live';
const port = Number(process.env.RETAIL_PROFILE_TEST_PORT || 5176);
let base = `http://127.0.0.1:${port}`;
const screenshotDir = process.env.RETAIL_PROFILE_SCREENSHOTS || join(tmpdir(), 'retail-viona-review');
await mkdir(screenshotDir, { recursive: true });
const server = await createServer({ configLoader: 'runner', server: { host: '127.0.0.1', port, strictPort: true } });
const executablePath = process.env.RETAIL_TEST_BROWSER || [
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
].find(path => existsSync(path));
const browser = await chromium.launch({ ...(executablePath ? { executablePath } : { channel: 'chrome' }), headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
let productionPreview;
let activeRole = null;
let eurMode = 'failure';
let carrierMode = '503';
let carrierRequests = [];
let carrierResolvers = [];
let emptyCheckoutReads = [];
let emptyBagReadSnapshot = [];
let orderHistoryRequests = 0;
let orderDetailRequests = 0;
let orderRequestRecoveryRequests = 0;
let historyMode = 'empty';
let recoveryMode = '503';
let productListDelay = 0;
let profileMode = '503';
let profileActivitySearches = [];
let externalWritesBlocked = 0;
let mockedApiWritesBlocked = 0;
const image = Buffer.from('<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12"/>');
const products = [
  { product_id: 1, stock_code: 'P12', description: 'Price Twelve', current_price: '12.00', regular_price: '12.00', stock_quantity: 8, is_active: true, catalog_metadata: { name: 'Price Twelve' } },
  { product_id: 2, stock_code: 'P3', description: 'Price Three', current_price: '3.00', regular_price: '3.00', stock_quantity: 8, is_active: true, catalog_metadata: { name: 'Price Three' } },
  { product_id: 3, stock_code: 'PNONE', description: 'Price Missing', current_price: null, regular_price: null, stock_quantity: 8, is_active: true, catalog_metadata: { name: 'Price Missing' } },
];
const user = role => ({ user_id: 100, role, first_name: 'Test', last_name: 'Customer', email: 'test@example.invalid', is_active: true });
const product = { ...products[0], current_price: '2.10', regular_price: '2.10', stock_code: '85123A', description: 'WHITE HANGING HEART T-LIGHT HOLDER', catalog_metadata: { name: 'WHITE HANGING HEART T-LIGHT HOLDER' } };
const response = (route, status, body) => route.fulfill({ status, json: body });

await server.listen();
await context.route('**/*', async route => {
  const request = route.request();
  const url = new URL(request.url());
  if (url.origin !== base) {
    if (!['GET', 'HEAD'].includes(request.method())) externalWritesBlocked++;
    return route.abort();
  }
  if (url.pathname.startsWith('/images/')) return route.fulfill({ status: 200, contentType: 'image/svg+xml', body: image });
  if (!url.pathname.startsWith('/api/')) return route.continue();
  const path = url.pathname.slice('/api'.length);
  if (!['GET', 'HEAD'].includes(request.method()) && path !== '/my/eur-quote') {
    mockedApiWritesBlocked++;
    return route.abort();
  }
  if (path === '/ready') return response(route, 200, { status: 'ready' });
  if (path === '/auth/me') {
    return activeRole ? response(route, 200, user(activeRole)) : response(route, 401, {});
  }
  if (path === '/public/products' || path === '/catalog/products' || path === '/products') {
    const page = Number(url.searchParams.get('page') || 1);
    if (path === '/products') return response(route, 200, { items: [
      { ...products[0], stock_quantity: null }, { ...products[1], stock_quantity: 0 },
      { ...products[2], stock_quantity: 1 }, { ...products[0], product_id: 4, stock_code: 'P8', stock_quantity: 8 },
    ], total: 4, page, page_size: 12 });
    if (productListDelay) await new Promise(resolve => setTimeout(resolve, productListDelay));
    if (url.searchParams.get('search') === 'none') return response(route, 200, { items: [], total: 0, page, page_size: 12 });
    const rows = page === 1 ? products : [
      { ...products[0], product_id: 4, stock_code: 'P9', description: 'Price Nine', current_price: '9.00', catalog_metadata: { name: 'Price Nine' } },
      { ...products[2], product_id: 5, stock_code: 'PNONE2', description: 'Price Missing Page Two', catalog_metadata: { name: 'Price Missing Page Two' } },
    ];
    return response(route, 200, { items: rows, total: 13, page, page_size: 12 });
  }
  if (path === '/my/orders' && request.method() === 'GET') {
    orderHistoryRequests++;
    emptyCheckoutReads.push(path);
    return response(route, 200, { items: historyMode === 'saved' ? [{ order_id: 7 }] : [], total: historyMode === 'saved' ? 1 : 0, page: 1, page_size: 12 });
  }
  if (path === '/my/orders/7') {
    orderDetailRequests++;
    return response(route, 200, { order_id: 7, address: '7 Test Street', city: 'Prishtina', postal_code: '10000', country: 'Kosovo', phone: '+38344123456',
      delivery_address_details: { municipality: 'Prishtinë', house_number: '7' } });
  }
  if (path.startsWith('/my/orders/requests/')) {
    orderRequestRecoveryRequests++;
    if (recoveryMode === '503') return response(route, 503, { detail: 'fixture recovery unavailable' });
    if (recoveryMode === '404') return response(route, 404, { detail: 'fixture order was not found' });
    return response(route, 200, { order_id: 77, order_reference: 'ORD-DEV-000077', status: 'pending', total: '2.10', currency: 'GBP', items: [{ ...product, quantity: 1, unit_price: '2.10' }] });
  }
  if (path === '/my/wishlist/ids') return response(route, 200, []);
  if (path === '/my/carrier-options') {
    carrierRequests.push({ method: request.method(), mode: carrierMode });
    if (carrierMode === 'deferred') return new Promise(resolve => carrierResolvers.push(() => resolve(response(route, 200, { enabled: true, carriers: [] }))));
    if (carrierMode === '503') return response(route, 503, { detail: 'fixture carrier options unavailable' });
    return response(route, 200, { enabled: carrierMode === 'enabled', carriers: [] });
  }
  if (path === '/my/best-coupon') { emptyCheckoutReads.push(path); return response(route, 200, { coupon: null }); }
  if (path === '/my/eur-quote') {
    emptyCheckoutReads.push(path);
    if (eurMode === 'failure') return response(route, 503, { detail: 'fixture quote unavailable' });
    const requestedItems = request.postDataJSON().items || [];
    const quotedItems = requestedItems.map(item => ({ product_id: item.product_id, quantity: item.quantity,
      original_unit_price: item.unit_price, unit_price: item.unit_price == null ? null : (Number(item.unit_price) * 1.17).toFixed(2) }));
    const subtotal = quotedItems.reduce((sum, item) => sum + (item.unit_price == null ? 0 : Number(item.unit_price) * item.quantity), 0);
    const delivery = request.postDataJSON().municipality ? 1 : 0;
    if (eurMode === 'incomplete') return response(route, 200, { quote_complete: false, exchange_rate: '1.17', exchange_rate_date: '2026-12-29',
      items: quotedItems, subtotal: subtotal.toFixed(2), discount: '0.00', delivery_fee: null, total: null });
    return response(route, 200, { quote_complete: true, exchange_rate: '1.17', exchange_rate_date: '2026-12-29',
      items: quotedItems, subtotal: subtotal.toFixed(2), discount: '0.00', delivery_fee: delivery.toFixed(2), total: (subtotal + delivery).toFixed(2) });
  }
  if (path.startsWith('/profiles/')) {
    const search = url.searchParams.get('search') || '';
    if (search) profileActivitySearches.push(search);
    if (profileMode === '503') return response(route, 503, { detail: 'fixture profile activity unavailable' });
    return response(route, 200, { items: search ? [{ event_id: 1, description: 'Order dispatched', category: 'delivery', created_at: '2026-12-29T12:00:00Z' }] : [], total: search ? 1 : 0, page: 1, page_size: 20 });
  }
  if (path === '/orders/42/lifecycle') return response(route, 503, { detail: 'fixture order lifecycle unavailable' });
  if (path === '/staff/orders/42') return response(route, 200, { order_id: 42, status: 'confirmed', total: '5.10', currency: 'GBP', items: [{ ...product, quantity: 1, unit_price: '5.10' }] });
  if (path === '/inventory') return response(route, 200, { items: [], total: 0 });
  if (path === '/finance/report') return response(route, 200, { start: '2026-01-01', end: '2026-12-30', group: 'month', currency: 'GBP',
    order_count: 0, order_value: '0.00', cancelled_order_count: 0, cancelled_order_value: '0.00', customer_count: 0,
    product_count: 3, orders: [], expenses: [], expense_total: '0.00', top_products: [] });
  if (path === '/logistics/overview') return response(route, 200, { incoming: { new_orders: 0, awaiting_assignment: 0 }, counts: {} });
  if (path === '/communication/notifications') return response(route, 200, { unread: 0, items: [] });
  if (path === '/products/1') return response(route, 200, { ...products[0], catalog_revision: 1 });
  if (path === '/customer-accounts/1') return response(route, 200, { user_id: 1, first_name: 'Test', last_name: 'Customer', email: 'customer@example.invalid', role: 'customer', is_active: true });
  return response(route, 200, {});
});

const page = await context.newPage();
page.setDefaultTimeout(8000);
const screenshots = [];
async function capture(name) {
  if (!screenshotDir) return;
  await page.evaluate(() => document.activeElement?.blur());
  const path = join(screenshotDir, `${name}.png`);
  await page.screenshot({ path, fullPage: true });
  screenshots.push(path);
}
async function noHorizontalOverflow(label) {
  const sizes = await page.evaluate(() => ({ viewport: innerWidth, document: document.documentElement.scrollWidth, body: document.body.scrollWidth }));
  assert.ok(sizes.document <= sizes.viewport, `${label}: document overflow ${JSON.stringify(sizes)}`);
  assert.ok(sizes.body <= sizes.viewport, `${label}: body overflow ${JSON.stringify(sizes)}`);
}
async function waitForProductNames(expected) {
  await page.waitForFunction(names => {
    const current = JSON.stringify([...document.querySelectorAll('.product-card h3')].map(node => node.textContent.trim()));
    if (current !== JSON.stringify(names)) { delete window.__vionaNamesStableAt; return false; }
    window.__vionaNamesStableAt ??= performance.now();
    return performance.now() - window.__vionaNamesStableAt >= 60;
  }, expected, { polling: 20 });
}

try {
  const widths = [1440, 1024, 768, 390, 320];
  for (const width of widths) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`${base}/register`, { waitUntil: 'domcontentloaded' });
    await page.getByRole('heading', { name: 'Create an account' }).waitFor();
    if (width === 320) {
      const reproducedPriorSelector = await page.addStyleTag({ content: '.auth-panel--registration button:not([name]) { width: 100% !important; }' });
      await capture('fe01-register-before-reproduced-overflow-320');
      await reproducedPriorSelector.evaluate(node => node.remove());
    }
    await noHorizontalOverflow(`FE-01 registration at ${width}`);
    const panel = await page.locator('.auth-panel').boundingBox();
    const lastName = await page.locator('input[name="last_name"]').boundingBox();
    assert.ok(panel && lastName && lastName.x + lastName.width <= panel.x + panel.width + 1, `FE-01 last name clipped at ${width}`);
    await page.locator('input[name="first_name"]').focus();
    const tabbed = [];
    for (let i = 0; i < 12; i++) {
      await page.keyboard.press('Tab');
      tabbed.push(await page.evaluate(() => ({ tag: document.activeElement?.tagName, name: document.activeElement?.getAttribute('name'), text: document.activeElement?.textContent?.trim() })));
    }
    assert.ok(tabbed.some(item => item.name === 'last_name'), `FE-01 keyboard missed last name at ${width}`);
    assert.ok(tabbed.some(item => item.tag === 'BUTTON' && /Create an account/.test(item.text)), `FE-01 keyboard missed submit at ${width}`);
    assert.equal(await page.locator(':focus-visible').count(), 1, `FE-01 lost visible keyboard focus at ${width}`);
    if (width === 320) {
      const theme = page.getByRole('button', { name: 'Dark mode' });
      assert.equal(await theme.getAttribute('aria-pressed'), 'false');
      await theme.click();
      assert.equal(await page.locator('html').getAttribute('data-theme'), 'dark');
      assert.equal(await page.getByRole('button', { name: 'Dark mode' }).getAttribute('aria-pressed'), 'true');
      await capture('fe01-register-dark-320');
      await page.getByRole('button', { name: 'Dark mode' }).click();
      await page.waitForFunction(() => document.documentElement.dataset.theme === 'light');
    }
    await capture(`fe01-register-${width}`);

    await page.goto(`${base}/login`, { waitUntil: 'domcontentloaded' });
    await page.getByRole('heading', { name: 'Choose your role' }).waitFor();
    const roles = page.locator('.auth-role');
    assert.equal(await roles.count(), 7, `login role count at ${width}`);
    await noHorizontalOverflow(`login roles at ${width}`);
    await capture(`login-roles-${width}`);
    for (const [index, name] of ['Super Admin', 'Read-Only Admin', 'Finance workspace', 'Expense Manager', 'Courier', 'Logistics Manager', 'Customer'].entries()) {
      await page.locator('.auth-role').nth(index).click();
      await page.getByRole('heading', { name: `${name} sign in` }).waitFor();
      assert.equal(await page.getByLabel('Email address').count(), 1, `login email field missing for ${name}`);
      assert.equal(await page.getByLabel('Password').count(), 1, `login password field missing for ${name}`);
      await noHorizontalOverflow(`FE-01 ${name} login at ${width}`);
      await page.getByRole('link', { name: /Change role/ }).click();
      await page.getByRole('heading', { name: 'Choose your role' }).waitFor();
    }
  }

  // FE-04 and FE-10: preserve local filter state on translation changes and sort only the returned page.
  activeRole = null;
  await page.setViewportSize({ width: 1024, height: 900 });
  await page.addInitScript(() => {
    localStorage.removeItem('retail.language');
    sessionStorage.setItem('retail-bag:guest', JSON.stringify([{ product: { product_id: 1, stock_code: 'P12', description: 'Price Twelve', current_price: '12.00', is_active: true }, quantity: 1 }]));
  });
  await page.goto(`${base}/store/catalog`, { waitUntil: 'domcontentloaded' });
  await page.getByLabel('Search collection').waitFor();
  await page.getByLabel('Search collection').fill('price');
  await page.getByRole('button', { name: 'Search', exact: true }).click();
  await waitForProductNames(['Price Twelve', 'Price Three', 'Price Missing']);
  const sort = page.getByLabel('Sort this page');
  await sort.selectOption('low');
  await waitForProductNames(['Price Three', 'Price Twelve', 'Price Missing']);
  await sort.selectOption('high');
  await waitForProductNames(['Price Twelve', 'Price Three', 'Price Missing']);
  await page.getByRole('button', { name: 'Next page' }).click();
  await page.getByText('Page 2 of 2').waitFor();
  await waitForProductNames(['Price Nine', 'Price Missing Page Two']);
  await page.getByLabel('Sort this page').selectOption('low');
  await waitForProductNames(['Price Nine', 'Price Missing Page Two']);
  await page.getByLabel('Sort this page').selectOption('high');
  await waitForProductNames(['Price Nine', 'Price Missing Page Two']);
  await page.getByRole('button', { name: 'Shqip' }).click();
  await page.getByLabel('Kërko në koleksion').waitFor();
  await page.getByRole('link', { name: 'Zbulo', exact: true }).waitFor();
  await page.getByRole('link', { name: 'Koleksioni', exact: true }).waitFor();
  await page.getByRole('button', { name: 'Kërko', exact: true }).waitFor();
  assert.equal(await page.getByLabel('Kërko në koleksion').inputValue(), 'price');
  assert.equal(await page.getByLabel('Rendit këtë faqe').inputValue(), 'high');
  await page.getByText(/Renditja zbatohet për faqen e shfaqur/).waitFor();
  await page.getByText('Page 2 of 2').waitFor();
  assert.match(await page.locator('.cart-link').getAttribute('aria-label'), /1/);
  await page.screenshot({ path: screenshotDir ? join(screenshotDir, 'fe04-fe10-catalog-sq-page2.png') : '/tmp/retail-store-profiles-catalog.png', fullPage: true });
  await page.getByRole('button', { name: 'English' }).click();
  await page.getByLabel('Search collection').waitFor();
  assert.equal(await page.getByLabel('Search collection').inputValue(), 'price');
  assert.equal(await page.getByLabel('Sort this page').inputValue(), 'high');
  await page.getByText('Page 2 of 2').waitFor();
  await page.getByLabel('Search collection').fill('none');
  await page.getByRole('button', { name: 'Search', exact: true }).click();
  await page.getByRole('heading', { name: 'No products found' }).waitFor();
  await page.getByRole('button', { name: 'Shqip' }).click();
  await page.getByRole('heading', { name: 'Nuk u gjet asnjë produkt' }).waitFor();
  await page.getByRole('button', { name: 'English' }).click();

  // FE-04 demo availability filter and catalog state also survive EN -> SQ -> EN.
  await page.goto(`${base}/login`, { waitUntil: 'domcontentloaded' });
  await page.getByText('Explore the isolated demo').click();
  await page.getByRole('button', { name: 'Customer', exact: true }).click();
  await page.waitForURL(`${base}/store`);
  await page.getByRole('link', { name: 'The collection', exact: true }).click();
  const available = page.getByLabel('Available to order');
  await available.check();
  await page.getByLabel('Search collection').fill('heart');
  await page.getByRole('button', { name: 'Search', exact: true }).click();
  await page.getByLabel('Sort this page').selectOption('low');
  await page.getByRole('button', { name: 'Shqip' }).click();
  await page.getByLabel('Në dispozicion për porosi').waitFor();
  assert.equal(await page.getByLabel('Në dispozicion për porosi').isChecked(), true);
  assert.equal(await page.getByLabel('Kërko në koleksion').inputValue(), 'heart');
  assert.equal(await page.getByLabel('Rendit këtë faqe').inputValue(), 'low');
  await page.getByRole('button', { name: 'English' }).click();
  assert.equal(await page.getByLabel('Available to order').isChecked(), true);
  assert.equal(await page.getByLabel('Search collection').inputValue(), 'heart');
  assert.equal(await page.getByLabel('Sort this page').inputValue(), 'low');

  // FE-14: empty /store/cart and /store/checkout never fetch order history or order detail.
  activeRole = 'customer';
  eurMode = 'success';
  historyMode = 'empty';
  emptyCheckoutReads = [];
  orderHistoryRequests = 0;
  orderDetailRequests = 0;
  carrierRequests = [];
  await page.evaluate(() => { sessionStorage.setItem('retail-workspace-mode', 'live'); sessionStorage.removeItem('retail-checkout:100'); localStorage.removeItem('retail-bag:customer:100'); });
  for (const path of ['/store/cart', '/store/checkout']) {
    await page.goto(base + path, { waitUntil: 'domcontentloaded' });
    await page.getByText('Your bag is empty').waitFor();
    await page.waitForTimeout(250);
    assert.equal(orderHistoryRequests, 0, `FE-14 ${path} read order history with empty bag`);
    assert.equal(orderDetailRequests, 0, `FE-14 ${path} read latest order detail with empty bag`);
    assert.equal(carrierRequests.length, 0, `FE-14 ${path} read carrier options with empty bag`);
  }
  // EUR recommendation prices are a storefront read, not checkout/order history data.
  assert.equal(emptyCheckoutReads.includes('/my/best-coupon'), false);
  emptyBagReadSnapshot = [...emptyCheckoutReads];
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  await capture('fe14-empty-cart');

  // Adding the first product enables history and latest-order prefill.
  historyMode = 'saved';
  await page.goto(`${base}/store/catalog`, { waitUntil: 'domcontentloaded' });
  await page.getByRole('button', { name: /to bag$/ }).first().click();
  await page.goto(`${base}/store/cart`, { waitUntil: 'domcontentloaded' });
  await page.getByRole('heading', { name: 'Your shopping bag & checkout' }).waitFor();
  await page.getByLabel('Use this delivery address').waitFor();
  await page.waitForFunction(() => document.querySelector('[name="address"]')?.value === '7 Test Street');
  assert.equal(await page.getByLabel('Municipality').inputValue(), 'Prishtinë');
  assert.equal(await page.getByLabel('Postal code').inputValue(), '10000');
  assert.equal(await page.getByLabel('Use this delivery address').isChecked(), true);
  assert.ok(orderHistoryRequests > 0, 'FE-14 first product did not enable order history');
  assert.ok(orderDetailRequests > 0, 'FE-14 first product did not enable latest-order address prefill');

  // A saved pending checkout suppresses history reads, survives a 503 and is resolved on reload.
  const requestId = '11111111-1111-4111-8111-111111111111';
  const savedPending = { id: requestId, currency: 'GBP', cart: [{ product, quantity: 1 }] };
  await page.evaluate(value => { sessionStorage.setItem('retail-checkout:100', JSON.stringify(value)); localStorage.removeItem('retail-bag:customer:100'); }, savedPending);
  orderHistoryRequests = 0;
  orderDetailRequests = 0;
  orderRequestRecoveryRequests = 0;
  recoveryMode = '503';
  await page.goto(`${base}/store/cart`, { waitUntil: 'domcontentloaded' });
  await page.getByText('Order status could not be checked right now').waitFor();
  assert.equal(orderHistoryRequests, 0, 'FE-14 pending recovery fetched order history');
  assert.equal(orderDetailRequests, 0, 'FE-14 pending recovery fetched latest order detail');
  assert.equal(await page.locator('.cart-row').count(), 1, 'FE-14 pending recovery did not restore the bag');
  const pendingBeforeReload = orderRequestRecoveryRequests;
  assert.ok(pendingBeforeReload > 0, 'FE-14 pending recovery did not query the saved request reference');
  recoveryMode = 'success';
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.getByRole('heading', { name: 'Order placed' }).waitFor();
  await page.getByText('ORD-DEV-000077').waitFor();
  assert.ok(orderRequestRecoveryRequests > pendingBeforeReload, 'FE-14 pending checkout was not retried after reload');
  assert.equal(orderHistoryRequests, 0);
  assert.equal(orderDetailRequests, 0);
  assert.equal(await page.locator('.cart-row').count(), 0, 'FE-14 recovered checkout did not clear the bag');

  // FE-06 DEV mocks cover enabled, disabled and 503/retry, with no alternatives beyond existing fallback options.
  await page.evaluate(() => sessionStorage.removeItem('retail-checkout:100'));
  historyMode = 'empty';
  carrierMode = 'enabled';
  await page.goto(`${base}/store/catalog`, { waitUntil: 'domcontentloaded' });
  await page.getByRole('button', { name: /to bag$/ }).first().click();
  await page.getByRole('heading', { name: 'Your shopping bag & checkout' }).waitFor();
  await page.getByLabel('Delivery courier preference').waitFor();
  await page.getByLabel('Currency').selectOption('EUR');
  let courierValues = await page.getByLabel('Delivery courier preference').locator('option').evaluateAll(options => options.map(option => option.value));
  assert.deepEqual(courierValues, ['', 'lumi', 'mali'], 'FE-06 EUR should show only existing supported Kosovo carriers');

  carrierMode = 'disabled';
  await page.goto(`${base}/store`, { waitUntil: 'domcontentloaded' });
  await page.goto(`${base}/store/checkout`, { waitUntil: 'domcontentloaded' });
  await page.getByLabel('Delivery courier (test)').waitFor();
  await page.getByLabel('Currency').selectOption('GBP');
  courierValues = await page.getByLabel('Delivery courier (test)').locator('option').evaluateAll(options => options.map(option => option.value));
  assert.deepEqual(courierValues, ['', 'lumi', 'mali', 'ylli'], 'FE-06 disabled API should keep only the existing fallback list');

  carrierMode = '503';
  await page.goto(`${base}/store`, { waitUntil: 'domcontentloaded' });
  await page.goto(`${base}/store/cart`, { waitUntil: 'domcontentloaded' });
  await page.getByText('Courier options are unavailable. Existing checkout options remain available.').waitFor();
  await page.getByLabel('Currency').selectOption('GBP');
  await page.getByLabel('First name').fill('Test');
  await page.getByLabel('Last name').fill('Customer');
  await page.getByLabel('Phone number').fill('+38344123456');
  await page.getByLabel('Country').fill('Kosovo');
  await page.getByLabel('Street address').fill('11 Retry Street');
  await page.getByLabel('City').fill('Prishtina');
  await page.getByLabel('Postal code').fill('10000');
  await page.getByLabel('Delivery courier (test)').selectOption('mali');
  carrierMode = 'enabled';
  await page.getByRole('button', { name: 'Retry courier options' }).click();
  await page.getByLabel('Delivery courier preference').waitFor();
  assert.equal(await page.getByLabel('Street address').inputValue(), '11 Retry Street', 'FE-06 lost address during retry');
  assert.equal(await page.getByLabel('City').inputValue(), 'Prishtina');
  assert.equal(await page.getByLabel('Delivery courier preference').inputValue(), 'mali');

  // A stale carrier response after the cart empties is ignored.
  carrierMode = 'deferred';
  const staleCarrierStart = carrierRequests.length;
  await page.goto(`${base}/store`, { waitUntil: 'domcontentloaded' });
  await page.goto(`${base}/store/checkout`, { waitUntil: 'domcontentloaded' });
  await page.getByText('Loading courier options…').waitFor();
  assert.ok(carrierRequests.length > staleCarrierStart, 'FE-06 stale-response scenario did not start a request');
  await page.getByRole('button', { name: /Remove / }).click();
  await page.getByText('Your bag is empty').waitFor();
  carrierMode = 'disabled';
  await page.goto(`${base}/store/catalog`, { waitUntil: 'domcontentloaded' });
  await page.getByRole('button', { name: /to bag$/ }).first().click();
  await page.getByLabel('Delivery courier (test)').waitFor();
  for (const resolve of carrierResolvers.splice(0)) resolve();
  await page.waitForTimeout(100);
  await page.getByLabel('Delivery courier (test)').waitFor();
  assert.equal(await page.getByLabel('Delivery courier preference').count(), 0, 'FE-06 stale enabled response replaced the latest disabled response');
  await page.getByRole('button', { name: /Remove / }).click();
  await page.getByText('Your bag is empty').waitFor();

  // FE-16 quote failure, retry/incomplete-quote prevention and currency switching.
  eurMode = 'failure';
  carrierMode = 'enabled';
  await page.goto(`${base}/store/catalog`, { waitUntil: 'domcontentloaded' });
  await page.getByRole('button', { name: /to bag$/ }).first().click();
  await page.getByRole('heading', { name: 'Your shopping bag & checkout' }).waitFor();
  assert.ok(carrierRequests.some(request => request.method === 'GET' && request.mode === 'enabled'), 'FE-06 GET carrier options was not reproduced');
  await page.getByLabel('Currency').selectOption('EUR');
  await page.getByLabel('Street address').fill('1 Test Street');
  await page.getByLabel('Municipality').selectOption({ label: 'Prishtinë' });
  await page.getByLabel('Postal code').fill('10000');
  await page.getByLabel('House number').fill('1');
  await page.getByLabel('Delivery courier preference').selectOption('lumi');
  await page.getByLabel('Phone number').fill('+38344123456');
  await page.getByLabel('Use this delivery address').check();
  await page.getByRole('alert').getByText('Delivery pricing for this courier is not configured').waitFor();
  assert.equal(await page.getByRole('button', { name: /Place order/ }).isDisabled(), true, 'FE-16 allowed submission without quote');
  assert.match(await page.locator('.summary-total').innerText(), /Quote unavailable/);
  assert.match(await page.locator('.summary-lines').innerText(), /Unavailable/);
  await capture('fe16-eur-503-blocked');
  await page.getByLabel('Currency').selectOption('GBP');
  await page.locator('.summary-state[role="alert"]').waitFor({ state: 'detached' });
  assert.match(await page.locator('.summary-total').innerText(), /£/);
  await page.getByLabel('Currency').selectOption('EUR');
  await page.getByRole('alert').getByText('Delivery pricing for this courier is not configured').waitFor();
  eurMode = 'incomplete';
  await page.getByLabel('Delivery courier preference').selectOption('mali');
  await page.getByText('Waiting for delivery quote').waitFor();
  assert.equal(await page.getByRole('button', { name: /Place order/ }).isDisabled(), true, 'FE-16 allowed incomplete quote submission');
  eurMode = 'success';
  await page.getByLabel('Delivery courier preference').selectOption('lumi');
  await page.getByRole('button', { name: /Place order · €15.04/ }).waitFor();
  assert.equal(await page.getByRole('button', { name: /Place order · €15.04/ }).isDisabled(), false);
  await page.getByLabel('Currency').selectOption('GBP');
  await page.getByText('Quote unavailable').waitFor({ state: 'detached' });
  assert.match(await page.locator('.summary-total').innerText(), /£/);
  await page.getByLabel('Currency').selectOption('EUR');
  await page.getByRole('button', { name: /Place order · €15.04/ }).waitFor();
  if (!(await page.getByLabel('Use this delivery address').isChecked())) await page.getByLabel('Use this delivery address').check();
  await capture('fe16-eur-retry-ready');

  // FE-15: product/customer profiles plus Order 360 error remain within the viewport with nav open/closed.
  activeRole = 'super_admin';
  for (const width of widths) {
    await page.setViewportSize({ width, height: 900 });
    for (const [path, heading] of [['/app/products/1', 'Price Twelve'], ['/app/customer-accounts/1', 'Customer account #1'], ['/app/orders/42', 'Order #42']]) {
      profileMode = '503';
      await page.goto(base + path, { waitUntil: 'domcontentloaded' });
      await page.getByRole('heading', { name: heading }).waitFor();
      const mobileButton = page.getByRole('button', { name: 'Open navigation' });
      if (await mobileButton.count()) await mobileButton.click();
      else await page.getByRole('button', { name: 'Toggle compact sidebar' }).click();
      await noHorizontalOverflow(`FE-15 ${path} sidebar-open at ${width}`);
      const activity = page.locator('.entity-activity-filters').first();
      if (await activity.count()) {
        const box = await activity.boundingBox();
        assert.ok(box && box.x >= 0 && box.x + box.width <= width + 1, `FE-15 activity filters overflow ${path} ${width}`);
        if (path !== '/app/orders/42') {
          await page.locator('.entity-activity').getByRole('alert').waitFor();
          if (width === 1440 && path === '/app/products/1') {
            await page.getByLabel('Search history').fill('dispatch');
            await page.locator('.entity-activity').getByRole('button', { name: 'Search history' }).click();
            await page.locator('.entity-activity').getByRole('alert').waitFor();
            assert.ok(profileActivitySearches.includes('dispatch'), 'FE-15 Search history did not send its filter');
            await capture('fe15-profile-history-before-retry-503');
            profileMode = 'ready';
            await page.locator('.entity-activity').getByRole('button', { name: 'Retry' }).click();
            await page.getByText('Order dispatched', { exact: true }).waitFor();
            await capture('fe15-profile-history-after-retry');
          }
        }
      }
      if (path === '/app/orders/42') await page.locator('.order-profile-error').getByRole('alert').waitFor();
      if (width > 700) await page.getByRole('button', { name: 'Toggle compact sidebar' }).click();
      else await page.mouse.click(width - 8, 120);
      await noHorizontalOverflow(`FE-15 ${path} sidebar-closed at ${width}`);
      if (path === '/app/products/1') {
        const art = page.locator('.detail-panel .product-art').first();
        if (await art.count()) {
          const box = await art.boundingBox();
          assert.ok(box && box.x >= 0 && box.x + box.width <= width + 1, `FE-15 product art overflow at ${width}`);
        }
      }
      if (width === 320) await capture(`fe15-${path.split('/').at(-1)}-${path.includes('orders') ? 'order360' : path.includes('products') ? 'product' : 'customer'}-${width}`);
    }
  }

  // FE-17 and FE-18 in live roles. A demo route is covered by the full suite and the synthetic badge is asserted here.
  activeRole = 'super_admin';
  await page.goto(`${base}/admin`, { waitUntil: 'domcontentloaded' });
  await page.locator('#main-content').getByText('Super Admin', { exact: true }).waitFor();
  assert.equal(await page.getByText('Read-only access', { exact: true }).count(), 0);
  activeRole = 'supervisor';
  await page.goto(`${base}/app/overview`, { waitUntil: 'domcontentloaded' });
  await page.getByRole('heading', { name: 'Business overview' }).waitFor();
  assert.equal((await page.locator('.page-heading .badge').innerText()).trim(), 'Read-Only Admin');
  assert.equal(await page.getByText('Read-only access', { exact: true }).count(), 0);
  activeRole = null;
  await page.goto(`${base}/login`, { waitUntil: 'domcontentloaded' });
  await page.getByText('Explore the isolated demo').click();
  await page.getByRole('button', { name: 'Super Admin' }).click();
  await page.getByText('Synthetic workspace', { exact: true }).waitFor();
  activeRole = 'super_admin';
  await page.goto(`${base}/app/products`, { waitUntil: 'domcontentloaded' });
  await page.getByRole('columnheader', { name: 'Stock', exact: true }).waitFor();
  await page.getByText('Unavailable', { exact: true }).waitFor();
  await page.getByText('0 available · Out of stock', { exact: true }).waitFor();
  await page.getByText('1 available · Low stock', { exact: true }).waitFor();
  await page.getByText('8 available · In stock', { exact: true }).waitFor();
  const stockEightRow = page.locator('tbody tr').filter({ hasText: 'P8' });
  assert.equal(await stockEightRow.count(), 1, 'FE-18 exact stock 8 fixture row is missing');
  assert.doesNotMatch(await stockEightRow.innerText(), /\?/, 'FE-18 stock 8 rendering contains a broken question mark');
  await capture('fe18-stock-missing');

  // Production artifact check: same-origin API is fixture-only; carrier-options GET must be absent.
  const configFile = join(process.cwd(), 'vite.config.js');
  await build({ configFile });
  productionPreview = await preview({ configFile, preview: { host: '127.0.0.1', port: port + 1, strictPort: true } });
  const productionBase = 'http://127.0.0.1:' + (port + 1);
  const productionContext = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  let productionCarrierGets = 0;
  await productionContext.route('**/*', async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin !== productionBase) return route.abort();
    if (url.pathname.startsWith('/images/')) return route.fulfill({ status: 200, contentType: 'image/svg+xml', body: image });
    if (!url.pathname.startsWith('/api/')) return route.continue();
    const path = url.pathname.slice('/api'.length);
    if (path === '/ready') return response(route, 200, { status: 'ready' });
    if (path === '/auth/me') return response(route, 200, user('customer'));
    if (path === '/my/carrier-options' && request.method() === 'GET') {
      productionCarrierGets++;
      return response(route, 503, { detail: 'production should not request DEV carrier options' });
    }
    if (path === '/catalog/products') return response(route, 200, { items: [], total: 0, page: 1, page_size: 12 });
    if (path === '/my/orders') return response(route, 200, { items: [], total: 0, page: 1, page_size: 12 });
    if (path === '/my/wishlist/ids') return response(route, 200, []);
    if (path === '/my/best-coupon') return response(route, 200, { coupon: null });
    if (path === '/my/eur-quote') return response(route, 200, { quote_complete: true, items: [], subtotal: '0.00', discount: '0.00', delivery_fee: '0.00', total: '0.00' });
    if (!['GET', 'HEAD'].includes(request.method())) return route.abort();
    return response(route, 200, {});
  });
  const productionPage = await productionContext.newPage();
  await productionPage.addInitScript(item => localStorage.setItem('retail-bag:customer:100', JSON.stringify([{ product: item, quantity: 1 }])), product);
  await productionPage.goto(productionBase + '/store/cart', { waitUntil: 'domcontentloaded' });
  await productionPage.getByRole('heading', { name: 'Your shopping bag & checkout' }).waitFor();
  await productionPage.waitForTimeout(300);
  assert.equal(productionCarrierGets, 0, 'production build requested DEV carrier-options');
  await productionPage.screenshot({ path: join(screenshotDir, 'fe06-production-no-carrier-get.png'), fullPage: true });
  await productionContext.close();

  console.log(JSON.stringify({ result: 'PASS', viewports: widths, loginRoles: 7,
    carrierOptionsDev: carrierRequests, emptyCartNetworkReads: emptyBagReadSnapshot,
    pendingRecoveryRequests: orderRequestRecoveryRequests, historyRequests: orderHistoryRequests,
    orderDetailRequests, productionCarrierGets, externalWritesBlocked,
    mockedApiWritesBlocked,
    screenshots }, null, 2));
} finally {
  await browser.close();
  await server.close();
  if (productionPreview) productionPreview.httpServer.close();
}
