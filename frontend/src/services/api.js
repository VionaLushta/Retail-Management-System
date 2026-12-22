const messages = {
  0: 'The connection was interrupted. Check your network and try again.',
  504: 'The server took too long to respond. Please try again.',
  401: 'Your session has expired. Please sign in again.',
  403: 'Your account does not have permission to view this resource.',
  404: 'This record could not be found.', 422: 'Please check the supplied information.',
  400: 'The password or reset link was not accepted.',
  409: 'An account could not be created with these details.',
  429: 'Too many requests. Please wait before trying again.',
  503: 'The data service is temporarily unavailable.',
};
export class ApiError extends Error {
  constructor(status) { super(messages[status] || 'Unable to complete the request.'); this.status = status; }
}
function inventoryFilters({ search, stockStatus, sort, direction, productId, operationalStatus }) {
  const params = new URLSearchParams();
  if (search?.trim()) params.set('search', search.trim());
  if (stockStatus) params.set('stock_status', stockStatus);
  if (operationalStatus) params.set('operational_status', operationalStatus);
  if (productId) params.set('product_id', productId);
  if (sort) {
    params.set('sort', sort);
    if (direction) params.set('direction', direction);
  }
  return params;
}

export function createApi({ base = '/api', fetcher = (...args) => fetch(...args), onExpired = () => {} } = {}) {
  // Same-origin API only; never accept arbitrary URLs or database settings.
  if (base !== '/api') throw new Error('Only the same-origin /api profile is supported.');
  async function request(path, { method = 'GET', body, signal, notifyOnUnauthorized = true, download = false, timeoutMs = 12000 } = {}) {
    const controller = new AbortController();
    const abort = () => controller.abort();
    signal?.addEventListener('abort', abort, { once: true });
    if (signal?.aborted) controller.abort();
    const timeout = setTimeout(abort, timeoutMs);
    try {
      const response = await fetcher(base + path, { method, credentials: 'same-origin',
        cache: 'no-store', redirect: 'error', signal: controller.signal,
        headers: body ? { 'Content-Type': 'application/json' } : {},
        ...(body ? { body: JSON.stringify(body) } : {}) });
      if (!response.ok) {
        if (response.status === 401 && notifyOnUnauthorized) onExpired();
        throw new ApiError(response.status);
      }
      if (response.status === 204) return null;
      if (download) return await response.blob();
      try { return await response.json(); } catch { throw new ApiError(502); }
    } catch (error) {
      if (error instanceof ApiError || signal?.aborted) throw error;
      throw new ApiError(controller.signal.aborted ? 504 : 0);
    } finally { clearTimeout(timeout); signal?.removeEventListener('abort', abort); }
  }
  function orderAction(scope, id, action) {
    if (!/^[1-9]\d*$/.test(String(id))) throw new ApiError(404);
    return request(`/${scope}/orders/${id}/${action}`, { method: 'POST', timeoutMs: 25000 });
  }
  return {
    me: () => request('/auth/me', { notifyOnUnauthorized: false }),
    async login(email, password) {
      try {
        return await request('/auth/login', { method: 'POST', body: { email, password }, notifyOnUnauthorized: false });
      } catch (error) {
        if (error.status === 401) error.message = 'Invalid email or password.';
        throw error;
      }
    },
    register: body => request('/auth/register', { method: 'POST', body }),
    cancelOrder: id => orderAction('my', id, 'cancel'),
    collectPayment: id => orderAction('staff', id, 'collect'),
    saveProduct: body => request('/staff/catalog', { method: 'POST', body }),
    ratings: id => request('/public/ratings/' + id),
    rate: (id, stars) => request('/my/ratings/' + id, { method: 'POST', body: { stars } }),
    extras: () => request('/staff/extras'),
    saveCoupon: body => request('/staff/coupons', { method: 'POST', body }),
    coupon: code => request('/my/coupons/' + encodeURIComponent(code)),
    salesFile: ext => request('/staff/overview/' + ext, { download: true, timeoutMs: 30000 }),
    overview: signal => request('/staff/overview', { signal, timeoutMs: 25000 }),
    placeOrder: body => request('/my/orders', { method: 'POST', body }),
    dispatchOrder: (id, body) => {
      if (!/^\d+$/.test(String(id))) throw new ApiError(404);
      return request(`/staff/orders/${id}/dispatch`, { method: 'POST', body });
    },
    updateProfile: body => request('/auth/me', { method: 'PATCH', body }),
    updateOrderStatus: (id, status) => {
      if (!/^\d+$/.test(String(id))) throw new ApiError(404);
      return request(`/staff/orders/${id}/status`, { method: 'PATCH', body: { status } });
    },
    createAccount: body => request('/auth/accounts', { method: 'POST', body }),
    changeAccountRole: body => request('/auth/accounts/role', { method: 'PATCH', body }),
    forgotPassword: email => request('/auth/forgot-password', { method: 'POST', body: { email } }),
    resetPassword: (token, new_password) => request('/auth/reset-password', { method: 'POST', body: { token, new_password } }),
    changePassword: (current_password, new_password) => request('/auth/change-password', { method: 'POST', body: { current_password, new_password } }),
    logout: () => request('/auth/logout', { method: 'POST' }),
    updateStock: (id, expectedQuantity, stockQuantity, reason) => request(`/inventory/${id}`, {
      method: 'PATCH', body: { expected_quantity: expectedQuantity, stock_quantity: stockQuantity, reason },
    }),
    updateStockBulk: items => request('/inventory/bulk', { method: 'PATCH', body: { items } }),
    inventoryHistory(id, page, signal, search) {
      const params = new URLSearchParams({ page });
      if (search) params.set('search', search);
      return request(`/inventory/${id}/history?${params}`, { signal });
    },
    manageInventory: (id, body) => request(`/inventory/${id}/operations`, { method: 'POST', body }),
    exportInventory(filters) {
      const params = inventoryFilters(filters);
      return request(`/inventory/export?${params}`, { download: true });
    },
    lookupAccount: email => request('/auth/accounts/lookup', { method: 'POST', body: { email } }),
    searchAccounts: (search, { page = 1, pageSize = 6, signal } = {}) => request('/auth/accounts/suggestions', {
      method: 'POST', body: { search, page, page_size: pageSize }, signal,
    }),
    list(resource, { page = 1, pageSize = 12, search = '', availableOnly = false, category, minPrice, maxPrice, lowStock = false, stockStatus,
      catalogStatus, country, year, orderStatus, sort, direction, productId, operationalStatus, signal } = {}) {
      if (!['products','catalog/products','public/products','customers','invoices','my/invoices','my/orders','staff/orders','inventory'].includes(resource)) throw new ApiError(404);
      if (resource === 'inventory') {
        const params = inventoryFilters({ search, stockStatus, sort, direction, productId, operationalStatus });
        params.set('page', String(page));
        params.set('page_size', String(pageSize));
        if (lowStock) params.set('low_stock', 'true');
        return request(`/inventory?${params}`, { signal });
      }
      const params = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
      if (search) params.set('search', search);
      if (category) params.set('category', category);
      if (minPrice) params.set('min_price', minPrice);
      if (maxPrice) params.set('max_price', maxPrice);
      if (availableOnly) params.set('available_only', 'true');
      if (catalogStatus) params.set('catalog_status', catalogStatus);
      if (country) params.set('country', country);
      if (year) params.set('year', year);
      if (orderStatus) params.set('status', orderStatus);
      if (sort) params.set('sort', sort);
      if (direction) params.set('direction', direction);
      return request(`/${resource}?${params}`, { signal });
    },
    detail(resource, id, { signal } = {}) {
      if (!['products','catalog/products','public/products','customers','invoices','my/orders','staff/orders'].includes(resource) || !/^\d+$/.test(String(id))) throw new ApiError(404);
      // A cold database connection can take longer than the usual request timeout.
      const read = () => request(`/${resource}/${id}`, { signal, timeoutMs: 20000 });
      return read().catch(error => {
        if (signal?.aborted || ![0, 502, 503, 504].includes(error.status)) throw error;
        return read();
      });
    },
  };
}
