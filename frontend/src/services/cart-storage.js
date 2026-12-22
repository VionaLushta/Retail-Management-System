import { cartTotal } from './policy';

const storageKey = scope => `retail-bag:${scope}`;

export function readBag(scope) {
  try {
    const rows = JSON.parse(window.sessionStorage.getItem(storageKey(scope)));
    if (!Array.isArray(rows) || rows.length > 100) return [];
    const ids = new Set();
    for (const { product, preview } of rows) {
      if (!Number.isSafeInteger(product?.product_id) || product.product_id < 1 ||
          ids.has(product.product_id) || typeof product.stock_code !== 'string' ||
          (product.description != null && typeof product.description !== 'string') ||
          (preview !== undefined && preview !== true)) return [];
      ids.add(product.product_id);
    }
    cartTotal(rows);
    return rows;
  } catch {
    return [];
  }
}

export function saveBag(scope, rows) {
  try {
    if (rows.length) window.sessionStorage.setItem(storageKey(scope), JSON.stringify(rows));
    else window.sessionStorage.removeItem(storageKey(scope));
  } catch {
    // The in-memory bag still works if browser storage is blocked or full.
  }
}

export function mergeGuestBag(account, guest) {
  const rows = new Map(account.map(row => [row.product.product_id, row]));
  for (const row of guest) {
    const id = row.product.product_id;
    const existing = rows.get(id);
    if (existing || rows.size < 100) {
      rows.set(id, { ...row, preview: true, quantity: Math.min(99, (existing?.quantity ?? 0) + row.quantity) });
    }
  }
  return [...rows.values()];
}
