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
      await quick.getByRole('link', { name: 'Manage team accounts' }).click();
      await page.getByLabel('Account email').fill('team@example.test');
      await page.getByRole('button', { name: 'Find account' }).click();
      await page.getByRole('link', { name: 'Change role for this account' }).click();
      assert.equal(await page.getByLabel('Account email').inputValue(), 'team@example.test');
      await page.goto(base + '/app/orders');
      await page.getByRole('link', { name: 'View order 9' }).click();
      await page.getByText('1 Test Street', { exact: true }).waitFor();
      await page.reload();
      await page.getByText('1 Test Street', { exact: true }).waitFor();
    }
    const forbidden = {
      super_admin: ['/store/catalog'],
      supervisor: ['/app/overview', '/app/users/create', '/app/users/change-role', '/app/inventory', '/app/orders/9', '/store/catalog'],
      customer: ['/app/overview', '/app/products', '/app/orders/9'],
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
} finally {
  await browser?.close();
  await server.close();
}
