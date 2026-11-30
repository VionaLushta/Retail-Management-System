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
  ['Logistics Manager', 'logistics_manager', '/logistics-manager'],
  ['Customer', 'customer', '/store'],
];
const account = role => ({
  role, is_active: true, first_name: 'Test', last_name: 'User', email: 'test@example.invalid',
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
    const hasSession = signedInRole && (await request.headerValue('cookie'))?.includes('retail_test=session');
    if (path === '/api/public/products' || (hasSession && path === '/api/catalog/products')) {
      return route.fulfill({ json: { items: [product], total: 1, page: 1, page_size: 12 } });
    }
    if (!hasSession) return route.fulfill({ status: 401, json: {} });
    if (path === '/api/auth/me') return route.fulfill({ json: account(signedInRole) });
    if (path === '/api/logistics/overview') return route.fulfill({ json: {
      incoming: { new_orders: 1, awaiting_assignment: 0 },
      counts: { ready: 2 }, payments: { awaiting: '8.29', collected: '0' },
    } });
    if (path === '/api/my/orders' && request.method() === 'POST') {
      const order = request.postDataJSON();
      assert.deepEqual(order.items, [{ product_id: 1, unit_price: '2.55', quantity: 1 }]);
      assert.equal(order.payment_method, 'card');
      return route.fulfill({ status: 201, json: {
        order_id: '42', customer_id: '1', total: '2.55', payment_method: 'card', courier: 'mali',
      } });
    }
    if (path === '/api/my/orders/overview') return route.fulfill({ json: {
      member_since: '2024-01-01T12:00:00Z', counts: { pending: 1 }, recent_orders: [historyOrder],
    } });
    if (path === '/api/my/account') return route.fulfill({ json: { enabled: false, profile: {}, addresses: [] } });
    if (path === '/api/my/account/wishlist') return route.fulfill({ json: [] });
    if (path === '/api/my/orders') return route.fulfill({ json: historyPage([historyOrder]) });
    if (path === '/api/my/orders/42') return route.fulfill({ json: historyOrder });
    if (path === '/api/my/orders/purchases') return route.fulfill({ json: historyPage([
      { order_id: '42', created_at: historyOrder.created_at, product: historyItem },
    ]) });
    if (path === '/api/my/orders/42/products/1') return route.fulfill({ json: { ...product, current_price: '3.70' } });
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
    await page.reload();
    if (role === 'logistics_manager') {
      await page.getByRole('navigation', { name: 'Logistics workspace' }).waitFor();
      await page.getByRole('link', { name: '1 New orders' }).waitFor();
    }
    if (role === 'customer') {
      await page.getByRole('button', { name: 'Add WHITE HANGING HEART T-LIGHT HOLDER to bag' }).click();
      await page.getByRole('link', { name: 'View bag' }).click();
      await page.getByRole('link', { name: 'Proceed to checkout' }).click();
      await page.getByLabel('Phone number').fill('+383 44 123456');
      await page.getByLabel('Street address').fill('1 Test Street');
      await page.getByLabel('City or village').fill('Pristina');
      await page.getByLabel('Postal code').fill('10000');
      await page.getByLabel('Municipality').selectOption('Prishtinë');
      await page.getByLabel('House or building number').fill('1');
      await page.getByLabel('Use this delivery address').check();
      await page.getByLabel('Delivery courier (test)').selectOption('mali');
      await page.getByRole('button', { name: 'Continue to payment' }).click();
      assert.equal(await page.getByRole('radio', { name: /Cash on Delivery/ }).isChecked(), true);
      await page.getByRole('button', { name: 'Review Order' }).click();
      await page.getByText('Pay when your order arrives.', { exact: false }).waitFor();
      await page.getByRole('button', { name: 'Edit payment method' }).click();
      await page.getByRole('radio', { name: /Credit or Debit Card/ }).check();
      assert.equal(await page.getByRole('button', { name: 'Review Order' }).isDisabled(), true);
      await page.getByRole('button', { name: 'Use sample card' }).click();
      for (const width of [320, 390, 768, 1440]) {
        await page.setViewportSize({ width, height: 900 });
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      }
      await page.getByRole('button', { name: 'Review Order' }).click();
      await page.getByRole('heading', { name: 'Review your order' }).waitFor();
      for (const width of [320, 390, 768, 1440]) {
        await page.setViewportSize({ width, height: 900 });
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      }
      await page.getByRole('button', { name: 'Edit payment method' }).click();
      assert.equal(await page.getByRole('radio', { name: /Credit or Debit Card/ }).isChecked(), true);
      await page.getByRole('button', { name: 'Review Order' }).click();
      await page.getByRole('button', { name: 'Place order' }).click();
      await page.getByRole('heading', { name: 'Thank you for your order!' }).waitFor();
      assert.equal(await page.getByRole('link', { name: 'View my order' }).getAttribute('href'), '/store/orders');
      for (const width of [320, 390, 768, 1440]) {
        await page.setViewportSize({ width, height: 900 });
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      }
      await page.getByRole('link', { name: 'View my order' }).click();
      await page.getByRole('link', { name: 'View order', exact: true }).click();
      await page.getByRole('heading', { name: 'Purchased items' }).waitFor();
      await page.getByRole('list', { name: 'Order tracking' }).getByText('Order placed').waitFor();
      await page.getByRole('link', { name: 'Back to my orders' }).click();
      await page.getByRole('navigation', { name: 'Order history' }).getByRole('link', { name: 'Purchase history' }).click();
      await page.getByRole('heading', { name: 'Purchase history' }).waitFor();
      for (const width of [320, 768, 1440]) {
        await page.setViewportSize({ width, height: 900 });
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      }
      await page.getByRole('button', { name: 'Buy again' }).click();
      await page.getByRole('link', { name: 'Added. View bag' }).waitFor();
      await page.getByRole('link', { name: 'Open my account' }).click();
      await page.getByRole('heading', { name: 'Welcome back, Test' }).waitFor();
      await page.getByRole('heading', { name: 'Recent orders' }).waitFor();
      for (const width of [320, 768, 1440]) {
        await page.setViewportSize({ width, height: 900 });
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      }
      await page.getByRole('link', { name: 'Discover', exact: true }).click();
      await page.waitForURL(base + '/store');
    }
    const signOut = (role === 'customer' ? page.getByRole('contentinfo') : page)
      .getByRole('button', { name: 'Sign out' });
    await signOut.click();
    await page.waitForURL(base + '/login');
    await page.goto(base + home);
    if (role === 'customer') await page.getByRole('link', { name: /WHITE HANGING HEART T-LIGHT HOLDER/ }).first().waitFor();
    else if (role === 'logistics_manager') {
      await page.waitForURL(base + '/login/logistics-manager');
      await page.getByRole('link', { name: 'Change role' }).click();
    }
    else await page.waitForURL(base + '/login');
    console.log(`PASS: ${title} login, reload and logout`);
  }
  assert.equal(logins, roles.length);
} finally {
  await browser?.close();
  await server.close();
}
