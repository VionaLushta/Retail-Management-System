import assert from 'node:assert/strict';
import { chromium } from 'playwright-core';
import { createServer } from 'vite';

const port = Number(process.env.RETAIL_TEST_PORT || 5174);
const base = `http://127.0.0.1:${port}`;
const server = await createServer({
  configLoader: 'runner',
  server: { host: '127.0.0.1', port, strictPort: true },
});
const roles = [
  ['Super Admin', 'super_admin', '/app/overview'],
  ['Read-Only Admin', 'supervisor', '/app/products'],
  ['Customer', 'customer', '/store'],
];
const account = role => ({
  role, is_active: true, first_name: 'Test', last_name: 'User', email: 'test@example.invalid',
});
const product = {
  product_id: 1, stock_code: '85123A', description: 'WHITE HANGING HEART T-LIGHT HOLDER',
  current_price: '2.55', is_active: true,
};
const syntheticCookie = 'retail_test=session; HttpOnly; SameSite=Strict; Path=/api';
let browser;
try {
  await server.listen();
  browser = await chromium.launch({
    ...(process.env.RETAIL_TEST_BROWSER
      ? { executablePath: process.env.RETAIL_TEST_BROWSER } : { channel: 'chrome' }),
    headless: true,
  });
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  let signedInRole;
  let expectedRole;
  let logins = 0;
  let inventoryQuantity = 0;
  let inventoryReadFailure;
  let inventoryEmpty = false;
  let inventoryReadGate;
  let productReads = 0;
  await page.route('**/api/**', async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === '/api/auth/login') {
      if (request.postDataJSON().password === 'invalid-password') {
        return route.fulfill({ status: 401, json: {} });
      }
      assert.deepEqual(request.postDataJSON(), {
        email: 'test@example.invalid', password: 'synthetic-password',
      });
      logins++;
      signedInRole = expectedRole;
      return route.fulfill({ json: account(signedInRole), headers: { 'set-cookie': syntheticCookie } });
    }
    const hasSession = signedInRole && (await request.headerValue('cookie'))?.includes('retail_test=session');
    if (path === '/api/public/ratings/1') return route.fulfill({json:{votes:2,score:4.5}});
    if (path === '/api/staff/extras') return route.fulfill({json:{coupons:[], activity:[]}});
    if (path === '/api/my/coupons/SAVE') return route.fulfill({json:{code:'SAVE',percent:10}});
    if (path === '/api/public/products/1' || (hasSession && path === '/api/catalog/products/1')) return route.fulfill({ json: product });
    if (path === '/api/public/products' || (hasSession && path === '/api/catalog/products')) {
      return route.fulfill({ json: { items: [product], total: 1, page: 1, page_size: 12 } });
    }
    if (!hasSession) return route.fulfill({ status: 401, json: {} });
    if (path === '/api/staff/overview') return route.fulfill({ json: {
      pending: 1, delivered: 2, sales: 25, low: 3, empty: 4, months: [{ month: '2026-01', sales: 25 }],
    } });
    if (path === '/api/products') {
      return route.fulfill({ json: { items: [product], total: 1, page: 1, page_size: 12 } });
    }
    if (path === '/api/products/1') return route.fulfill({ json: product });
    if (path === '/api/products/12') {
      if (++productReads === 1) return route.fulfill({ status: 503, json: {} });
      return route.fulfill({ json: { ...product, product_id: 12, description: 'ALARM CLOCK BAKELIKE RED' } });
    }
    if (path === '/api/customers') return route.fulfill({ json: {
      items: [{ customer_id: 11, first_name: 'Synthetic', last_name: 'Customer',
        original_customer_id: 'SOURCE11', email: 'customer@example.invalid' }], total: 1,
    } });
    if (path === '/api/invoices/1') return route.fulfill({ json: {
      invoice_id: 1, invoice_no: '536365', invoice_date: '2010-12-01T08:26:00', total: '139.12', items: [],
    } });
    if (path === '/api/invoices' || path === '/api/my/invoices') return route.fulfill({ json: {
      items: [{ invoice_id: 12, invoice_no: 'TEST12', invoice_date: '2026-01-01T00:00:00Z', total: '10.00' }], total: 1,
    } });
    if (path === '/api/my/orders' && signedInRole === 'customer') return route.fulfill({ json: {
      items: [{ order_id: '9', user_id: '12', status: 'pending', total: '5.10', created_at: '2026-01-01T00:00:00Z' }],
      total: 1,
    } });
    if (path === '/api/inventory' && signedInRole === 'super_admin') {
      await inventoryReadGate?.promise;
      if (inventoryReadFailure) return route.fulfill({ status: inventoryReadFailure, json: {} });
      if (inventoryEmpty) return route.fulfill({ json: {
        items: [], total: 0, summary: { total: 0, in_stock: 0, low_stock: 0, out_of_stock: 0 },
        history_available: true, stock_writes_available: true,
      } });
      const params = new URL(request.url()).searchParams;
      const stockStatus = inventoryQuantity > 5 ? 'in_stock' : inventoryQuantity > 0 ? 'low_stock' : 'out_of_stock';
      const term = params.get('search')?.toLowerCase();
      const matches = (!term || product.stock_code.toLowerCase().includes(term))
        && (!params.get('stock_status') || params.get('stock_status') === stockStatus);
      return route.fulfill({ json: {
        items: matches ? [{ ...product, stock_quantity: inventoryQuantity, stock_status: stockStatus,
          inventory_version: 1, inventory_manual_reserved: 0, inventory_order_reserved: 0, inventory_incoming: 0 }] : [],
        total: matches ? 1 : 0, summary: { total: 1, in_stock: Number(stockStatus === 'in_stock'),
          low_stock: Number(stockStatus === 'low_stock'), out_of_stock: Number(stockStatus === 'out_of_stock') },
        history_available: true, stock_writes_available: true,
      } });
    }
    if (path === '/api/inventory/export' && signedInRole === 'super_admin') {
      assert.equal(new URL(request.url()).searchParams.get('stock_status'), 'out_of_stock');
      return route.fulfill({ body: 'SKU\r\n85123A\r\n', contentType: 'text/csv' });
    }
    if (path === '/api/inventory/1' && request.method() === 'PATCH' && signedInRole === 'super_admin') {
      const { expected_quantity, stock_quantity, reason } = request.postDataJSON();
      assert.equal(expected_quantity, inventoryQuantity);
      assert.equal(reason, 'Restock');
      if (stock_quantity === 9) return route.fulfill({ status: 409, json: {} });
      inventoryQuantity = stock_quantity;
      return route.fulfill({ json: { stock_quantity } });
    }
    if (path === '/api/inventory/bulk' && signedInRole === 'super_admin') {
      assert.deepEqual(request.postDataJSON().items, [{ product_id: 1, expected_quantity: 6, stock_quantity: 5 }]);
      inventoryQuantity = 5;
      return route.fulfill({ json: { updated: 1 } });
    }
    if (path === '/api/inventory/1/history' && signedInRole === 'super_admin') {
      return route.fulfill({ json: { items: [{ adjustment_id: 1, description: product.description,
        stock_code: product.stock_code, previous_quantity: 0, new_quantity: 6,
        quantity_difference: 6, administrator: 'test@example.invalid', reason: 'Restock',
        changed_at: '2026-01-01T00:00:00Z' }], total: 1 } });
    }
    if (path === '/api/auth/accounts/lookup' && signedInRole === 'super_admin') {
      return route.fulfill({ json: { ...account('supervisor'), email: request.postDataJSON().email } });
    }
    if (path === '/api/auth/accounts/suggestions' && signedInRole === 'super_admin') {
      return route.fulfill({ json: { items: [{ ...account('supervisor'), user_id: 12, email: 'team@example.test' }], total: 1 } });
    }
    if (path === '/api/staff/orders' && signedInRole === 'super_admin') {
      return route.fulfill({ json: { items: [{ order_id: '9', user_id: '12', status: 'pending',
        total: '5.10', created_at: '2026-11-28T12:00:00Z' }], total: 1 } });
    }
    if (path === '/api/staff/orders/9' && signedInRole === 'super_admin') {
      return route.fulfill({ json: { order_id: '9', status: 'pending', total: '5.10',
        created_at: '2026-11-28T12:00:00Z', payment_method: 'cash',
        address: '1 Test Street', items: [{ ...product, quantity: 2, unit_price: '2.55' }] } });
    }
    if (path === '/api/auth/me') return route.fulfill({ json: account(signedInRole) });
    if (path === '/api/auth/logout') {
      signedInRole = null;
      return route.fulfill({ status: 204, headers: { 'set-cookie': `${syntheticCookie}; Max-Age=0` } });
    }
    return route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 12 } });
  });

  for (const path of ['/app/overview', '/app/expenses', '/app/invoices']) {
    await page.goto(base + path + '?demo=true');
    await page.waitForURL(base + '/login');
    await page.getByRole('heading', { name: 'Choose your role' }).waitFor();
  }
  await page.goto(base + '/store?demo=true');
  await page.locator('.product-card').first().scrollIntoViewIfNeeded();
  await page.waitForFunction(() => document.querySelector('.product-card img')?.naturalWidth > 0);
  assert.equal(logins, 0);
  await page.goto(base + '/login');
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);

  for (const [width, columns] of [[1440, 2], [390, 1]]) {
    await page.setViewportSize({ width, height: 900 });
    assert.equal(await page.locator('.auth-role-grid').evaluate(grid =>
      getComputedStyle(grid).gridTemplateColumns.split(' ').length), columns);
    const customer = page.getByRole('link', { name: 'Customer', exact: true });
    await customer.focus();
    assert.equal(await customer.evaluate(card => getComputedStyle(card).outlineStyle), 'solid');
    await customer.click();
    await page.getByLabel('Email address').fill('test@example.invalid');
    await page.getByLabel('Password', { exact: true }).fill('invalid-password');
    await page.getByRole('button', { name: 'Sign in securely' }).click();
    await page.getByRole('alert').getByText('Invalid email or password.').waitFor();
    await page.getByRole('link', { name: 'Create an account' }).click();
    await page.locator('.auth-panel').getByRole('heading', { name: 'Create an account' }).waitFor();
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await page.getByRole('link', { name: 'Back to sign-in' }).click();
  }
  assert.equal((await page.request.get(base + '/images/store-aisle.jpg')).status(), 200);
  await page.getByRole('link', { name: 'Super Admin', exact: true }).click();
  await page.getByRole('heading', { name: 'Super Admin sign in' }).waitFor();
  await page.getByRole('button', { name: 'Sign up' }).click();
  await page.getByText(/Ask your Retail Studio administrator/).waitFor();
  await page.getByRole('link', { name: 'Change role' }).click();

  for (const [index, [title, role, home]] of roles.entries()) {
    expectedRole = role;
    // Pick a different title for the first account to exercise backend-role routing.
    const selected = index === 0 ? 'Customer' : title;
    await page.getByRole('link', { name: selected, exact: true }).click();
    await page.getByRole('heading', { name: `${selected} sign in` }).waitFor();
    await page.getByRole('link', { name: 'Forgot password?' }).waitFor();
    if (selected === 'Customer') {
      assert.equal(await page.getByRole('link', { name: 'Create an account' }).getAttribute('href'), '/register');
    } else {
      await page.getByRole('button', { name: 'Sign up' }).click();
      await page.getByText(/Ask your Retail Studio administrator/).waitFor();
    }
    await page.getByLabel('Email address').fill('test@example.invalid');
    await page.getByLabel('Password', { exact: true }).fill('synthetic-password');
    await page.getByRole('button', { name: 'Sign in securely' }).click();
    await page.waitForURL(base + home);
    if (selected !== title) {
      await page.getByRole('status').filter({ hasText: `You're signed in as ${title}.` }).waitFor();
    }
    await page.reload();
    await page.getByRole('heading', { name: {
      super_admin: 'Business overview', supervisor: 'Products', customer: /Little things.*Lasting impressions/,
    }[role] }).waitFor();
    if (role === 'supervisor') {
      await page.getByText('Records Explorer', { exact: true }).waitFor();
      const tabs = page.getByRole('navigation', { name: 'Records navigation' });
      assert.deepEqual(await tabs.getByRole('link').allTextContents(), ['Products', 'Customers', 'Invoices']);
      assert.equal(await page.locator('.sidebar').count(), 0);
      await page.getByRole('row').filter({ hasText: product.stock_code }).waitFor();
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      const displayName = page.getByRole('link', { name: /View record WHITE HANGING HEART/ });
      await displayName.click();
      await page.waitForURL(base + '/app/products/1');
      const detail = page.getByRole('complementary', { name: 'Record details' });
      await detail.getByRole('heading', { name: product.description }).waitFor();
      await page.reload();
      await detail.getByRole('heading', { name: product.description }).waitFor();
      assert.equal(await detail.getByRole('link', { name: 'Manage stock' }).count(), 0);
      await detail.getByRole('link', { name: 'Close record details' }).click();
      await page.waitForURL(base + home);
    }
    if (role === 'super_admin') {
      await page.getByRole('button', { name: 'Open navigation' }).click();
      const sidebar = page.getByRole('navigation', { name: 'Workspace navigation' });
      await sidebar.getByText('Business Records', { exact: true }).waitFor();
      await page.getByRole('button', { name: 'Close navigation' }).click();
      const quick = page.getByRole('region', { name: 'Quick Actions' });
      assert.equal(await quick.getByRole('link', { name: 'Manage team accounts' }).getAttribute('href'), '/app/users');
      assert.equal(await quick.getByRole('link', { name: 'View inventory' }).getAttribute('href'), '/app/inventory');
      assert.equal(await quick.getByRole('link', { name: 'Manage orders' }).getAttribute('href'), '/app/orders');
      await page.getByRole('heading', {name:/Delivered sales/}).waitFor();
      await page.getByText('Coupons and admin activity').click();
      await page.getByLabel('New coupon').waitFor();
      await page.goto(base + '/app/products');
      await page.getByRole('button', {name: 'Add product'}).click();
      await page.getByRole('dialog').getByLabel('SKU').waitFor();
      await page.getByRole('button', {name:'Close dialog'}).click();
      await page.getByRole('button', {name:'Edit 85123A'}).click();
      assert.equal(await page.getByLabel('Product name', {exact:true}).inputValue(), product.description);
      await page.getByRole('button', {name:'Close dialog'}).click();
      console.log('PASS: Live report layout and product editing controls');
      await page.goto(base + '/app/products/12');
      await page.getByRole('heading', { name: 'ALARM CLOCK BAKELIKE RED' }).waitFor();
      assert.equal(productReads, 2);
      console.log('PASS: Product 12 opens after a temporary service failure');
      await page.goto(base + '/app/invoices/1');
      await page.getByText('Paid (demo)', { exact: true }).waitFor();
      await page.reload();
      await page.getByText('Paid (demo)', { exact: true }).waitFor();
      console.log('PASS: Invoice 1 shows a stable, labeled demo payment');
      await page.goto(base + '/app/inventory');
      const inventoryTable = page.getByRole('table', { name: 'Inventory stock' });
      const overview = page.getByRole('region', { name: 'Inventory overview' });
      await inventoryTable.getByRole('button', {name:'Manage stock'}).click();
      await page.getByLabel('Adjustment type').selectOption('restock');
      await page.getByRole('dialog').getByRole('button', {name:'Cancel'}).click();
      console.log('PASS: Inventory management and restock form');
      await inventoryTable.getByText('Out of Stock', { exact: true }).waitFor();
      for (const [width, columns] of [[1440, 4], [850, 2], [390, 2]]) {
        await page.setViewportSize({ width, height: 844 });
        assert.equal(await overview.evaluate(grid => getComputedStyle(grid).gridTemplateColumns.split(' ').length), columns);
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      }
      await page.getByLabel('Rows per page').selectOption('10');
      const searchInventory = page.getByRole('combobox', { name: 'Search by product name or SKU' });
      await searchInventory.fill('85');
      await searchInventory.fill('85123a');
      const inventoryOption = page.getByRole('option', { name: /85123A.*0 available.*Out of Stock/ });
      await inventoryOption.waitFor();
      await searchInventory.press('ArrowDown');
      assert.equal(await inventoryOption.getAttribute('aria-selected'), 'true');
      const selectedStock = page.waitForRequest(request => new URL(request.url()).searchParams.get('product_id') === '1');
      await searchInventory.press('Enter');
      await selectedStock;
      await inventoryTable.getByText('Out of Stock', { exact: true }).waitFor();
      await searchInventory.fill('no matches');
      await page.getByRole('status').filter({ hasText: 'No results found' }).waitFor();
      await page.getByRole('option', { name: 'View all matching results' }).click();
      await page.getByRole('heading', { name: 'No matching products' }).waitFor();
      await page.getByRole('button', { name: 'Clear filters' }).click();
      await page.getByLabel('Stock status', { exact: true }).selectOption('out_of_stock');
      const download = page.waitForEvent('download');
      await page.getByRole('button', { name: 'Export CSV' }).click();
      assert.equal((await download).suggestedFilename(), 'inventory.csv');
      await page.getByRole('button', { name: 'Clear filters' }).click();
      const quantity = page.getByRole('textbox', { name: 'Stock quantity for 85123A', exact: true });
      const save = inventoryTable.getByRole('button', { name: 'Save', exact: true });
      assert.equal(await save.isDisabled(), true);
      await quantity.fill('-1');
      assert.equal(await save.isDisabled(), true);
      await quantity.fill('1.5');
      assert.equal(await save.isDisabled(), true);
      await quantity.fill('5');
      await page.getByRole('button', { name: 'Increase Stock quantity for 85123A' }).click();
      await page.getByText('Add reason', { exact: true }).click();
      await page.getByLabel('Reason for 85123A').fill('Restock');
      await save.click();
      await page.getByRole('status').filter({ hasText: 'Stock saved for 85123A.' }).waitFor();
      await inventoryTable.getByText('In Stock', { exact: true }).waitFor();
      assert.match(await overview.getByRole('article').filter({ hasText: 'In Stock' }).innerText(), /1/);
      await page.getByRole('button', { name: 'History for 85123A' }).click();
      await page.getByRole('dialog').getByText('Restock', { exact: true }).waitFor();
      await page.getByRole('button', { name: 'Close dialog' }).click();
      await quantity.fill('9');
      await page.getByText('Add reason', { exact: true }).click();
      await page.getByLabel('Reason for 85123A').fill('Restock');
      await save.click();
      await page.getByRole('alert').filter({ hasText: 'Stock changed' }).waitFor();
      await page.getByLabel('Select all products on this page').check();
      await page.getByRole('button', { name: 'Bulk update (1)' }).click();
      await page.getByRole('dialog').getByRole('textbox', { name: 'New quantity', exact: true }).fill('5');
      await page.getByRole('button', { name: 'Apply changes' }).click();
      await inventoryTable.getByText('Low Stock', { exact: true }).waitFor();
      inventoryReadFailure = 422;
      await page.reload();
      await page.getByRole('alert').getByText(/default request \(HTTP 422\)/).waitFor();
      await page.getByRole('button', { name: 'Try again' }).waitFor();
      inventoryReadFailure = undefined;
      inventoryReadGate = Promise.withResolvers();
      await page.getByRole('button', { name: 'Try again' }).click();
      await page.getByRole('status').filter({ hasText: 'Loading records' }).waitFor();
      inventoryReadGate.resolve();
      inventoryReadGate = undefined;
      await inventoryTable.getByText('Low Stock', { exact: true }).waitFor();
      inventoryEmpty = true;
      await page.reload();
      await page.getByRole('heading', { name: 'Inventory is empty' }).waitFor();
      inventoryEmpty = false;
      console.log('PASS: Inventory filters, updates, CSV, history and responsive layouts');
      await page.goto(base + '/app/overview');
      await quick.getByRole('link', { name: 'Manage team accounts' }).click();
      await page.getByRole('combobox', { name: 'Account email' }).fill('TEA');
      await page.getByRole('option', { name: /team@example.test/ }).click();
      await page.getByRole('link', { name: 'Change role for this account' }).waitFor();
      await page.getByLabel('Account email').fill('team@example.test');
      await page.getByRole('button', { name: 'Find account' }).click();
      await page.getByRole('link', { name: 'Change role for this account' }).click();
      assert.equal(await page.getByLabel('Account email').inputValue(), 'team@example.test');
      await page.getByRole('combobox', { name: 'Account email' }).fill('TEAM');
      await page.getByRole('option', { name: /team@example.test/ }).click();
      assert.equal(await page.getByLabel('Account email').inputValue(), 'team@example.test');
      await page.goto(base + '/app/orders');
      await page.getByRole('combobox', { name: 'Search orders' }).fill('pe');
      await page.getByRole('option', { name: /Order #9/ }).waitFor();
      await page.getByRole('combobox', { name: 'Search orders' }).press('Escape');
      await page.getByRole('option', { name: /Order #9/ }).waitFor({ state: 'hidden' });
      await page.getByRole('link', { name: 'View order 9' }).click();
      await page.getByText('1 Test Street', { exact: true }).waitFor();
      await page.reload();
      await page.getByText('1 Test Street', { exact: true }).waitFor();
      for (const [resource, term, option] of [
        ['products', '851', /85123A/], ['customers', 'synt', /Synthetic Customer/], ['invoices', 'test', /TEST12/],
      ]) {
        await page.goto(base + '/app/' + resource);
        await page.getByRole('combobox', { name: `Search ${resource}` }).fill(term);
        await page.getByRole('option', { name: option }).waitFor();
        await page.getByRole('heading', { name: new RegExp(resource, 'i') }).click();
        await page.getByRole('option', { name: option }).waitFor({ state: 'hidden' });
      }
    }
    if (role === 'customer') {
      for (const [path, label, term, option] of [
        ['/store', 'Search collection', '851', /85123A/],
        ['/store/catalog', 'Search collection', '851', /85123A/],
        ['/store/orders', 'Search my orders', 'pe', /Order #9/],
        ['/store/invoices', 'Search my invoices', 'test', /TEST12/],
      ]) {
        await page.goto(base + path);
        await page.getByRole('combobox', { name: label }).fill(term);
        await page.getByRole('option', { name: option }).waitFor();
      }
    }
    const forbidden = {
      super_admin: ['/store/catalog'],
      supervisor: ['/app/overview', '/app/users/create', '/app/users/change-role', '/app/inventory', '/app/orders/9', '/store/catalog'],
      customer: ['/app/overview', '/app/products', '/app/inventory', '/app/orders/9'],
    }[role];
    for (const path of forbidden) {
      await page.goto(base + path);
      await page.waitForURL(base + '/unauthorized');
    }
    await page.goto(base + home);
    if (role === 'supervisor') {
      await page.locator('.records-profile summary').click();
      await page.getByRole('link', { name: 'Change password' }).waitFor();
    }
    const signOut = page.getByRole('button', { name: 'Sign out' });
    await signOut.click();
    await page.waitForURL(base + '/login');
    await page.goto(base + home);
    if (role === 'customer') await page.getByRole('link', { name: /85123A/ }).waitFor();
    else await page.waitForURL(base + '/login');
    console.log(`PASS: ${title} login, reload and logout`);
  }
  assert.equal(logins, roles.length);
  await page.goto(base + '/');
  await page.getByRole('button', {name: 'Shqip'}).click();
  await page.getByRole('button', {name: 'Pamja e errët'}).click();
  await page.reload();
  await page.locator('html[lang="sq"][data-theme="dark"]').waitFor();
  await page.getByRole('heading', {name: /Gjëra të vogla/}).waitFor();
  await page.getByRole('button', {name: 'English'}).click();
  await page.getByRole('button', {name: 'Dark mode'}).click();
  console.log('PASS: Albanian and dark mode survive reload');
  await page.getByRole('heading', { name: /Little things/ }).waitFor();
  await page.getByRole('link',{name:/Explore the collection/}).click();
  await page.getByLabel('Category').selectOption('lighting');
  await page.getByLabel('Max GBP').fill('10');
  const filtered = page.waitForRequest(req => req.url().includes('category=lighting') && req.url().includes('max_price=10'));
  await page.getByRole('button',{name:'Apply filters'}).click();
  await filtered;
  await page.locator('.product-card').first().click();
  await page.getByRole('button', { name: 'Add to bag' }).click();
  await page.getByText('★ 4.5 / 5 (2)').waitFor();
  await page.getByRole('button', { name: 'Save to wishlist' }).click();
  await page.getByRole('link', { name: 'View bag' }).click();
  await page.reload();
  await page.getByRole('link', { name:'Wishlist' }).click();
  await page.getByRole('button', { name:'Remove' }).click();
  await page.getByRole('link', { name:/Shopping bag, 1/ }).click();
  console.log('PASS: Bag and wishlist survive reload');
  await page.getByRole('link', { name: 'Checkout' }).click();
  await page.waitForURL(base + '/login');
  await page.getByRole('link', { name: 'Customer', exact: true }).click();
  await page.getByLabel('Email address').fill('test@example.invalid');
  await page.getByLabel('Password', { exact: true }).fill('synthetic-password');
  await page.getByRole('button', { name: 'Sign in securely' }).click();
  await page.getByRole('heading', { name: 'Checkout' }).waitFor();
  await page.getByRole('link', { name: /WHITE HANGING HEART/ }).waitFor();
  await page.getByLabel('Coupon code').fill('save');
  await page.getByRole('button', {name:'Apply coupon'}).click();
  await page.getByText(/SAVE −10%/).waitFor();
  console.log('PASS: Public homepage, guest bag, sign-in and checkout review');
} finally {
  await browser?.close();
  await server.close();
}
