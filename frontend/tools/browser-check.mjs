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
  ['Logistics Manager', 'logistics_manager', '/logistics-manager'],
  ['Customer', 'customer', '/store'],
];
const account = role => ({
  role, user_id: 100, is_active: true, first_name: 'Test', last_name: 'User', email: 'test@example.invalid',
});
const product = {
  product_id: 1, stock_code: '85123A', description: 'WHITE HANGING HEART T-LIGHT HOLDER',
  current_price: '2.55', is_active: true,
};
const historyItem = { product_id: 1, stock_code: product.stock_code, description: product.description,
  unit_price: '2.55', quantity: 1 };
const historyOrder = {
  order_id: '42', user_id: '1', status: 'pending', created_at: '2026-11-29T12:00:00Z',
  payment_method: 'card', total: '2.55', items: [historyItem], courier: 'mali',
  address: '1 Test Street', city: 'Pristina', postal_code: '10000', country: 'Kosovo', phone: '+383 44 123456',
  status_history: [{ status: 'pending', occurred_at: '2026-11-29T12:00:00Z' }],
};
const historyPage = items => ({ items, total: items.length, page: 1, page_size: 12 });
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
    if (path === '/api/ready') return route.fulfill({ json: { status: 'ready' } });
    const hasSession = signedInRole && (await request.headerValue('cookie'))?.includes('retail_test=session');
    if (path === '/api/public/products' || (hasSession && path === '/api/catalog/products')) {
      return route.fulfill({ json: { items: [product], total: 1, page: 1, page_size: 12 } });
    }
    if (!hasSession) return route.fulfill({ status: 401, json: {} });
    if (path === '/api/products') {
      return route.fulfill({ json: { items: [product], total: 1, page: 1, page_size: 12 } });
    }
    if (path === '/api/products/1') return route.fulfill({ json: product });
    if (path === '/api/auth/accounts/lookup' && signedInRole === 'super_admin') {
      return route.fulfill({ json: { ...account('supervisor'), email: request.postDataJSON().email } });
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
    if (path === '/api/logistics/overview') return route.fulfill({ json: {
      incoming: { new_orders: 1, awaiting_assignment: 0 },
      counts: { ready: 2 }, payments_by_currency: [{ currency: 'EUR', awaiting: '8.29', collected: '0' }],
    } });
    if (path.startsWith('/api/logistics/') && request.method() !== 'GET') {
      const expected = {
        '/api/logistics/orders/42/confirm': ['POST', null],
        '/api/logistics/shipments/43': ['POST', { courier_id: 1 }],
        '/api/logistics/shipments/44': ['PATCH', { status: 'out_for_delivery', notes: 'Retry requested', collection: null }],
        '/api/logistics/couriers': ['POST', { name: 'Second Courier' }],
        '/api/logistics/zones': ['POST', { courier_id: 1, country: 'Kosovo', city: 'Prishtin\u00eb' }],
      }[path];
      assert.equal(request.method(), expected[0]);
      if (expected[1]) assert.deepEqual(request.postDataJSON(), expected[1]);
      return route.fulfill({ status: 204 });
    }
    if (path === '/api/logistics/couriers') return route.fulfill({ json: {
      couriers: [{ courier_id: '1', name: 'Test Courier' }],
      zones: [{ zone_id: '1', courier_id: '1', name: 'Test Courier', country: 'Kosovo', city: 'Prishtin\u00eb' }],
    } });
    if (path === '/api/logistics/orders') return route.fulfill({ json: [
      { ...historyOrder, currency: 'EUR' },
      { ...historyOrder, order_id: '43', currency: 'EUR', status: 'confirmed',
        eligible_couriers: [{ courier_id: '1', name: 'Test Courier' }], recommended_courier: '1' },
    ] });
    if (path === '/api/logistics/shipments') {
      const status = new URL(request.url()).searchParams.get('status') || 'failed';
      return route.fulfill({ json: [{ ...historyOrder, order_id: '44', currency: 'EUR', status,
        courier: 'Test Courier', tracking_code: 'test-tracking-44', recipient_first_name: 'Test',
        recipient_last_name: 'Recipient', delivery_latitude: 42.66, delivery_longitude: 21.16,
        payment_method: 'cash', collection_status: 'pending',
        history: [{ status, actor_id: '1', at: historyOrder.created_at, notes: 'Test shipment event' }],
      }] });
    }
    if (path === '/api/finance/report') return route.fulfill({ json: {
      start: '2026-01-01', end: '2026-11-28', group: 'month', order_count: 0,
      order_value: '0.00', customer_count: 0, product_count: 1, orders: [],
      expense_total: null, expenses: null, top_products: [],
    } });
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
    const restored = page.waitForResponse(response => new URL(response.url()).pathname === '/api/auth/me' && response.ok());
    if (selected !== title) {
      await page.getByRole('status').filter({ hasText: `You're signed in as ${title}.` }).waitFor();
    }
    await page.reload();
    await restored;
    if (role === 'supervisor') {
      await page.getByText('Records Explorer', { exact: true }).waitFor();
      await page.locator('.records-profile summary').click();
    }
    if (role === 'logistics_manager') {
      const nav = page.getByRole('navigation', { name: 'Logistics workspace' });
      await page.getByRole('heading', { name: 'Overview', exact: true }).waitFor();
      await page.getByRole('link', { name: '1 New orders' }).waitFor();
      const sections = ['Incoming Orders', 'All Shipments', 'Courier Companies', 'Coverage Zones',
        'Delivery Map', 'Payment Collection', 'Failed Deliveries', 'Returns', 'Reports',
        'Activity Log', 'Messages', 'Account Settings', 'Overview'];
      for (const viewport of [{ width: 320, height: 844 }, { width: 768, height: 1024 }, { width: 1440, height: 920 }]) {
        await page.setViewportSize(viewport);
        for (const section of sections) {
          if (viewport.width < 850) await page.getByRole('button', { name: 'Open menu' }).click();
          await nav.getByRole('link', { name: section, exact: true }).click();
          await page.getByRole('heading', { name: section, exact: true }).waitFor();
          await page.getByRole('status', { name: 'Loading logistics data' }).waitFor({ state: 'hidden' });
          assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, section);
        }
      }
      await page.getByRole('link', { name: 'Awaiting pickup, 2 shipments' }).click();
      await page.waitForURL(base + '/logistics-manager/shipments?status=ready');
      assert.equal(await page.getByLabel('Status', { exact: true }).inputValue(), 'ready');
      await page.getByLabel('Status', { exact: true }).selectOption('');
      await page.getByLabel('Search this page').fill('does not match');
      await page.getByRole('heading', { name: 'No records match this view' }).waitFor();
      await page.getByLabel('Search this page').clear();
      await page.getByRole('button', { name: 'Refresh' }).click();
      await page.getByRole('button', { name: 'View details' }).waitFor();
      await nav.getByRole('link', { name: 'Payment Collection' }).click();
      await page.getByLabel('Collection', { exact: true }).selectOption('cash');
      await page.getByText('Cash on delivery', { exact: true }).last().waitFor();
      await page.getByRole('button', { name: 'Collapse sidebar' }).click();
      await page.getByRole('button', { name: 'Expand sidebar' }).click();
      await page.getByRole('button', { name: 'Notifications' }).click();
      await page.getByText('A notification feed requires a connected service.').waitFor();
      await page.getByRole('button', { name: 'Account menu' }).click();
      await page.getByRole('link', { name: 'Account settings' }).last().waitFor();
      await page.getByLabel('Search logistics pages').fill('incoming');
      await page.getByLabel('Search logistics pages').press('Enter');
      await page.getByRole('button', { name: 'Confirm order' }).click();
      await page.getByRole('dialog').getByRole('button', { name: 'Confirm order' }).click();
      await page.getByText('Order confirmed.').waitFor();
      await page.getByRole('button', { name: 'Assign courier' }).click();
      await page.getByRole('dialog').getByRole('button', { name: 'Register shipment' }).click();
      await page.getByText('Shipment registered.').waitFor();
      await nav.getByRole('link', { name: 'Courier Companies' }).click();
      await page.getByRole('button', { name: 'Add company' }).click();
      await page.getByLabel('Company name').fill('Second Courier');
      await page.getByRole('button', { name: 'Save company' }).click();
      await page.getByText('Courier company added.').waitFor();
      await nav.getByRole('link', { name: 'Coverage Zones' }).click();
      const coverageMap = page.getByRole('group', { name: 'Municipality coverage map' });
      await coverageMap.waitFor();
      assert.equal(await coverageMap.getByRole('button').count(), 38);
      await coverageMap.getByRole('button', { name: 'Prishtin\u00eb, covered' }).press('Enter');
      await page.getByLabel('Courier company').selectOption('1');
      await page.getByRole('button', { name: 'Add coverage zone' }).click();
      await page.getByText('Coverage zone added.').waitFor();
      await nav.getByRole('link', { name: 'Delivery Map' }).click();
      await page.getByRole('button', { name: 'Destination for order 44' }).press('Enter');
      await page.getByRole('link', { name: 'Open in OpenStreetMap' }).waitFor();
      await nav.getByRole('link', { name: 'Failed Deliveries' }).click();
      await page.getByRole('button', { name: 'View details' }).click();
      await page.getByLabel('Next status').selectOption('out_for_delivery');
      await page.getByLabel('Delivery notes').fill('Retry requested');
      await page.getByRole('button', { name: 'Review shipment update' }).click();
      await page.getByRole('button', { name: 'Confirm update' }).click();
      await page.getByText('Shipment updated.').waitFor();
      await nav.getByRole('link', { name: 'Reports' }).click();
      const [download] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'Export CSV' }).click()]);
      assert.equal(download.suggestedFilename(), 'retail-studio-logistics-summary.csv');
      await page.setViewportSize({ width: 390, height: 844 });
      console.log('PASS: all logistics routes at mobile, tablet and desktop widths, with dispatch, coverage, shipment and CSV interactions');
    }
    if (role === 'logistics_manager') await page.getByRole('button', { name: 'Account menu' }).click();
    const signOut = page.getByRole('button', { name: 'Sign out' });
    await signOut.click();
    await page.waitForURL(base + '/login');
    await page.goto(base + home);
    if (role === 'customer') await page.getByRole('link', { name: /85123A/ }).waitFor();
    else if (role === 'logistics_manager') {
      await page.waitForURL(base + '/login/logistics-manager');
      await page.getByRole('link', { name: 'Change role' }).click();
    } else await page.waitForURL(base + '/login');
    console.log(`PASS: ${title} login, reload and logout`);
  }
  assert.equal(logins, roles.length);
} finally {
  await browser?.close();
  await server.close();
}
