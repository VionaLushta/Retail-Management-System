import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { chromium } from 'playwright-core';
import { createServer } from 'vite';

process.env.VITE_DATA_MODE = 'live';

const apiPort = Number(process.env.RETAIL_COMMS_API_PORT);
const port = Number(process.env.RETAIL_COMMS_FRONT_PORT);
const password = process.env.RETAIL_COMMS_PASSWORD;
const output = process.env.RETAIL_COMMS_OUTPUT;
assert.ok(apiPort && port && password && output, 'Run through the disposable communication audit');
const origin = 'http://127.0.0.1:' + port;
const api = '/api/communication';
const image = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aRu0AAAAASUVORK5CYII=', 'base64');
const vite = await createServer({
  configLoader: 'runner',
  server: { port, host: '127.0.0.1', strictPort: true,
    proxy: { '/api': { target: 'http://127.0.0.1:' + apiPort, changeOrigin: false } } },
});

let browser;
try {
  await vite.listen();
  browser = await chromium.launch({ headless: true, ...(process.env.RETAIL_TEST_BROWSER
    ? { executablePath: process.env.RETAIL_TEST_BROWSER } : { channel: 'chrome' }) });
  async function login(context, alias) {
    const result = await context.request.post(origin + '/api/auth/login', {
      headers: { Origin: origin },
      data: { email: alias + '@example.invalid', password },
    });
    assert.equal(result.status(), 200, 'Real login for ' + alias);
    assert.ok((await context.cookies()).some(cookie => cookie.name === 'retail_session'));
  }
  async function workspace(alias, path) {
    const context = await browser.newContext({ viewport: { width: 1360, height: 960 } });
    await login(context, alias);
    const page = await context.newPage();
    await page.goto(origin + path);
    if (alias !== 'other' && alias !== 'supervisor') {
      await page.getByRole('button', { name: 'New Message' }).waitFor();
    }
    return { context, page };
  }
  const admin = await workspace('admin', '/admin/messages');
  const customer = await workspace('customer', '/store/account/support');
  const courier = await workspace('courier', '/courier/messages');
  const logistics = await workspace('logistics', '/logistics-manager/messages');
  const other = await browser.newContext();
  await login(other, 'other');
  const supervisor = await browser.newContext();
  await login(supervisor, 'supervisor');
  assert.equal((await supervisor.request.get(origin + api + '/threads')).status(), 403);
  const sent = [
    { name: 'Audit Customer', title: 'Confirm the delivery address', order: '501', recipient: customer },
    { name: 'Audit Courier', title: 'Pickup instructions', order: '501', recipient: courier },
    { name: 'Audit Logistics', title: 'Dispatch coordination', recipient: logistics },
  ];
  for (const [index, item] of sent.entries()) {
    const sender = admin.page;
    const receiver = item.recipient.page;
    await sender.getByRole('button', { name: 'New Message' }).click();
    const composer = sender.getByRole('dialog', { name: 'New Message' });
    await composer.getByLabel('Find recipient').fill(item.name);
    const choice = composer.getByRole('option', { name: new RegExp(item.name) });
    await choice.waitFor({ state: 'attached' });
    await composer.getByLabel('Recipient', { exact: true }).selectOption(await choice.getAttribute('value'));
    await composer.getByLabel('Subject').fill(item.title);
    if (item.order) await composer.getByLabel('Order number (optional)').fill(item.order);
    await composer.getByLabel('Message', { exact: true }).fill('Please confirm: ' + item.title);
    if (index === 0) await composer.getByLabel(/Attachment/).setInputFiles({
      name: 'audit-attachment.png', mimeType: 'image/png', buffer: image,
    });
    assert.equal(await composer.locator('.comm-compose').evaluate(form =>
      [...form.elements].filter(element => !element.validity.valid)
        .map(element => element.name || element.getAttribute('aria-label')).join(',')), '',
      'Compose form is valid before submission');
    if (index === 0) await sender.screenshot({ path: join(output, 'new-message-modal.png'), fullPage: true });
    const opened = sender.waitForResponse(response => response.url() === origin + api + '/threads'
      && response.request().method() === 'POST');
    const [response] = await Promise.all([opened, composer.getByRole('button', { name: 'Send message' }).click()])
      .catch(async error => {
        console.error('Compose status:', await composer.locator('.comm-compose').innerText().catch(() => 'unavailable'));
        throw error;
      });
    assert.equal(response.status(), 201);
    const id = (await response.json()).id;

    const privatePath = origin + api + '/threads/' + id;
    for (const path of [privatePath, privatePath + '/messages']) {
      assert.equal((await other.request.get(path)).status(), 404);
    }
    assert.equal((await other.request.post(privatePath + '/messages', {
      headers: { Origin: origin },
      data: { id: crypto.randomUUID(), body: 'Unauthorized reply' },
    })).status(), 404);

    await sender.getByRole('button', { name: 'Sent', exact: true }).click();
    await sender.getByRole('button', { name: new RegExp(item.title) }).waitFor();
    if (index === 0) {
      const row = sender.locator('.comm-list-row').filter({ has: sender.getByRole('button', { name: item.title, exact: true }) });
      await row.getByRole('button', { name: 'Star conversation' }).click();
      await row.getByRole('button', { name: 'Remove star' }).waitFor();
      await sender.reload();
      await sender.getByRole('button', { name: 'Starred', exact: true }).click();
      await sender.getByRole('button', { name: item.title, exact: true }).waitFor();
      await sender.screenshot({ path: join(output, 'super-admin-starred.png'), fullPage: true });
      await sender.getByRole('button', { name: 'Sent', exact: true }).click();
    }

    const bell = receiver.locator('summary[aria-label="Notifications"]');
    await bell.getByText('1', { exact: true }).waitFor({ timeout: 22000 });
    await receiver.getByRole('button', { name: 'Unread', exact: true }).click();
    await receiver.getByRole('button', { name: item.title, exact: true }).waitFor();
    await bell.click();
    const notification = receiver.getByRole('link', { name: /New (support|staff) message/ });
    await notification.waitFor();
    if (index === 0) await receiver.screenshot({ path: join(output, 'customer-notification.png'), fullPage: true });
    await notification.click();
    await receiver.getByRole('heading', { name: item.title }).waitFor();
    await receiver.getByText('Please confirm: ' + item.title, { exact: true }).waitFor();
    if (item.order) await receiver.getByText('Order #' + item.order, { exact: true }).waitFor();
    if (index === 0) {
      const attachment = receiver.getByRole('link', { name: 'Download attachment' });
      const href = await attachment.getAttribute('href');
      assert.equal((await other.request.get(new URL(href, origin).href)).status(), 404);
      const [download] = await Promise.all([receiver.waitForEvent('download'), attachment.click()]);
      assert.equal(download.suggestedFilename(), 'attachment.png');
      assert.deepEqual(await readFile(await download.path()), image);
    }
    await receiver.getByRole('button', { name: 'Inbox', exact: true }).click();
    await receiver.getByRole('button', { name: new RegExp(item.title) }).click();
    const reply = ['Customer confirmed the delivery address.', 'Courier confirmed the pickup.', 'Logistics confirmed dispatch.'][index];
    await receiver.locator('.comm-timeline').getByRole('button', { name: 'Reply', exact: true }).first().click();
    await receiver.locator('.comm-compose .comm-quote').getByText('Please confirm: ' + item.title, { exact: true }).waitFor();
    await receiver.getByLabel('Message', { exact: true }).fill(reply);
    await receiver.getByRole('button', { name: 'Send message' }).click();
    await receiver.locator('.comm-timeline article > p').filter({ hasText: reply }).waitFor();

    if (index === 0) {
      const conversationUrl = receiver.url();
      await receiver.reload();
      await receiver.locator('.comm-timeline article > p').filter({ hasText: reply }).waitFor();
      const logout = await customer.context.request.post(origin + '/api/auth/logout', { headers: { Origin: origin } });
      assert.equal(logout.status(), 204);
      assert.equal((await customer.context.request.get(privatePath + '/messages')).status(), 401);
      await login(customer.context, 'customer');
      await receiver.goto(conversationUrl);
      await receiver.locator('.comm-timeline article > p').filter({ hasText: reply }).waitFor();
    }
    await receiver.screenshot({ path: join(output, ['customer-inbox-history','courier-conversation','logistics-conversation'][index] + '.png'), fullPage: true });
    await sender.getByRole('button', { name: new RegExp(item.title) }).click();
    await sender.locator('.comm-timeline article > p').filter({ hasText: reply }).waitFor();
  }
  await admin.page.screenshot({ path: join(output, 'super-admin-received-reply.png'), fullPage: true });
  await admin.page.getByRole('button', { name: 'Archive', exact: true }).click();
  await admin.page.getByRole('button', { name: 'Archived', exact: true }).click();
  await admin.page.getByRole('button', { name: 'Dispatch coordination', exact: true }).click();
  await admin.page.getByRole('button', { name: 'Reopen', exact: true }).waitFor();
  await customer.page.setViewportSize({ width: 390, height: 844 });
  await customer.page.getByRole('button', { name: 'Back to folders' }).click();
  assert.ok(await customer.page.getByRole('navigation', { name: 'Mailbox' }).isVisible());
  await customer.page.getByRole('button', { name: 'Confirm the delivery address', exact: true }).click();
  await customer.page.getByRole('link', { name: 'Order #501' }).waitFor();
  await customer.page.locator('.comm-timeline article > p').filter({ hasText: 'Customer confirmed the delivery address.' }).waitFor();
  assert.ok(await customer.page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  await customer.page.screenshot({ path: join(output, 'customer-mobile-thread.png'), fullPage: true });
  console.log('PASS: real authenticated sessions, recipient search, Inbox/Sent, notification polling, order links, secure attachment, isolation, reload and re-login.');
} finally {
  await browser?.close();
  await vite.close();
}
