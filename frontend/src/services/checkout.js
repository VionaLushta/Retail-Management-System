const storageKey = userId => `retail-checkout:${userId}`;

export function pendingCheckout(userId) {
  try {
    const value = JSON.parse(window.sessionStorage.getItem(storageKey(userId)));
    return value && /^[0-9a-f-]{36}$/i.test(value.id) && Array.isArray(value.cart) ? value : null;
  } catch {
    return null;
  }
}

export async function checkoutFingerprint(payload) {
  const data = new TextEncoder().encode(JSON.stringify(payload));
  const hash = await crypto.subtle.digest('SHA-256', data);
  return Array.from(new Uint8Array(hash), value => value.toString(16).padStart(2, '0')).join('');
}

export function rememberCheckout(userId, attempt) {
  // Keep identifiers and catalog data only. Delivery fields stay in the form.
  window.sessionStorage.setItem(storageKey(userId), JSON.stringify(attempt));
}

export function forgetCheckout(userId) {
  window.sessionStorage.removeItem(storageKey(userId));
}

export function applyQuote(cart, quote) {
  const prices = new Map(quote.map(item => [item.product_id, item]));
  const updated = [], changes = [];
  for (const row of cart) {
    const current = prices.get(row.product.product_id);
    const title = row.product.description || row.product.stock_code;
    if (!current?.available) {
      changes.push({ title, removed: true });
    } else {
      if (String(row.product.current_price) !== String(current.unit_price)) {
        changes.push({ title, before: row.product.current_price, after: current.unit_price });
      }
      updated.push({ ...row, product: { ...row.product, current_price: current.unit_price } });
    }
  }
  return { updated, changes };
}
