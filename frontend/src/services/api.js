const messages = {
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
export function createApi({ base = '/api', fetcher = (...args) => fetch(...args), onStream = () => {}, onExpired = () => {} } = {}) {
  // Same-origin API only; never accept arbitrary URLs or database settings.
  if (base !== '/api') throw new Error('Only the same-origin /api profile is supported.');
  async function request(path, { method = 'GET', body, signal, notifyOnUnauthorized = true, download = false,
    timeoutMs = 30000 } = {}) {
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
      if (path === '/auth/me' || path.endsWith('/login')) {
        onStream(response.headers?.get?.('X-Retail-Stream') === 'enabled');
      }
      if (response.status === 204) return null;
      if (download) return response.blob();
      try { return await response.json(); } catch { throw new ApiError(502); }
    } catch (error) {
      if (error instanceof ApiError || signal?.aborted) throw error;
      throw new ApiError(0);
    } finally { clearTimeout(timeout); signal?.removeEventListener('abort', abort); }
  }
  function customerPath(id) {
    if (!/^\d+$/.test(String(id))) throw new ApiError(404);
    return `/customers/${id}`;
  }
  function productPath(id) {
    if (!/^\d+$/.test(String(id))) throw new ApiError(404);
    return `/products/${id}`;
  }
  function teamPath(id) {
    if (!/^\d+$/.test(String(id))) throw new ApiError(404);
    return `/auth/accounts/${id}`;
  }
  return {
    readiness: () => request('/ready'),
    intelligence(module, filters, signal) {
      if (!['forecast', 'segments', 'recommendations', 'basket', 'inventory', 'abc', 'anomalies', 'reports', 'performance'].includes(module)) throw new ApiError(404);
      return request('/bi/' + module + '?' + new URLSearchParams(filters), { signal });
    },
    financialExport(format, filters) {
      if (!['csv', 'xlsx'].includes(format)) throw new ApiError(404);
      return request('/finance/performance?' + new URLSearchParams({...filters, format}), { download: true });
    },
    intelligenceExport(format, filters) {
      if (!['csv', 'xlsx', 'pdf'].includes(format)) throw new ApiError(404);
      return request('/bi/reports/export/' + format + '?' + new URLSearchParams(filters), { download: true });
    },
    communicationList: (view, params = {}, signal) => {
      if (!['staff', 'threads', 'notifications'].includes(view)) throw new ApiError(404);
      const query = new URLSearchParams(params).toString();
      return request('/communication/' + view + (query ? '?' + query : ''), { signal });
    },
    communicationThread: (id, action, { body, page, signal } = {}) => {
      if (!/^[\da-f-]{36}$/i.test(id)) throw new ApiError(404);
      const path = '/communication/threads/' + id;
      if (action === 'details') return request(path, { signal });
      if (action === 'list') return request(path + '/messages?page=' + page, { signal });
      if (action === 'reply') return request(path + '/messages', { method: 'POST', body });
      if (action === 'read') return request(path + '/read', { method: 'POST' });
      if (action === 'archive' || action === 'star') return request(path, { method: 'PATCH', body });
      throw new ApiError(404);
    },
    createConversation: body => request('/communication/threads', { method: 'POST', body }),
    markNotificationsRead: event_key => request('/communication/notifications/read', { method: 'POST', body: { event_key } }),
    favorites: signal => request('/my/wishlist/ids', { signal }),
    wishlist: (before, signal) => request('/my/wishlist' + (before ? '?before=' + encodeURIComponent(before) : ''), { signal }),
    setFavorite: (id, saved) => request('/my/wishlist/' + encodeURIComponent(id), { method: saved ? 'PUT' : 'DELETE' }),
    notificationPreferences: signal => request('/auth/notification-preferences', { signal }),
    saveNotificationPreferences: body => request('/auth/notification-preferences', { method:'PUT', body }),
    orderLifecycle: (id, signal) => request('/orders/' + encodeURIComponent(id) + '/lifecycle', {signal}),
    lifecycleList: (staff, params, signal) => request((staff ? '/staff' : '/my') + '/order-lifecycle?' + new URLSearchParams(params), {signal}),
    lifecycleExport: (format, params) => request('/staff/order-lifecycle?' + new URLSearchParams({...params, export:format}), {download:true}),
    orderTracking: (id, signal) => request('/orders/' + encodeURIComponent(id) + '/tracking', { signal }),
    shareLocation: (id, body) => request('/courier/deliveries/' + encodeURIComponent(id) + '/location', { method: 'PUT', body }),
    stopSharing: id => request('/courier/deliveries/' + encodeURIComponent(id) + '/location', { method: 'DELETE' }),
    saveEstimate: (id, body) => request('/logistics/shipments/' + encodeURIComponent(id) + '/estimate', { method: 'PUT', body }),
    me: () => request('/auth/me', { notifyOnUnauthorized: false }),
    activeSessions: signal => request('/auth/sessions', { signal }),
    securityAudit: signal => request('/auth/security-audit', { signal }),
    revokeOtherSessions: () => request('/auth/sessions/revoke-others', { method: 'POST' }),
    async login(email, password, rememberMe = false) {
      try {
        return await request('/auth/login', { method: 'POST', body: { email, password, ...(rememberMe ? { remember_me: true } : {}) }, notifyOnUnauthorized: false });
      } catch (error) {
        if (error.status === 401) error.message = 'Invalid email or password.';
        throw error;
      }
    },
    register: body => request('/auth/register', { method: 'POST', body }),
    carrierOptions: () => request('/my/carrier-options'),
    ratings: id => request('/public/ratings/' + id),
    rate: (id, stars) => request('/my/ratings/' + id, { method: 'POST', body: { stars } }),
    extras: () => request('/staff/extras'),
    saveCoupon: body => request('/staff/coupons', { method: 'POST', body }),
    coupon: code => request('/my/coupons/' + encodeURIComponent(code)),
    bestCoupon: signal => request('/my/best-coupon', { signal }),
    deliveredSales: (currency,ext) => request('/staff/delivered-sales/' + currency + '/' + ext, {download:true}),
    // Order creation may need a cold protected database connection. Keep a
    // bounded wait long enough for that transaction, then recover by request_id.
    placeOrder: body => request('/my/orders', { method: 'POST', body, timeoutMs: 45000 }),
    updateProfile: body => request('/auth/me', { method: 'PATCH', body }),
    eurQuote: (items, { signal, municipality, courier, discount } = {}) => request('/my/eur-quote', {
      method: 'POST', body: { items, ...(municipality ? { municipality } : {}),
        ...(courier ? { courier } : {}), ...(discount ? { discount } : {}) }, signal }),
    setEurPrice: (id, price) => request('/staff/products/' + encodeURIComponent(id) + '/eur-price', { method:'PUT', body:{price} }),
    courierAccounts: orderId => request('/staff/couriers?order_id=' + encodeURIComponent(orderId)),
    assignCourier: (id, user_id) => request('/staff/deliveries/' + encodeURIComponent(id) + '/courier', {method:'PUT',body:{user_id}}),
    courierDeliveries: (before, orderId, stage, signal) => {
      const query = new URLSearchParams({ ...(before && { before }), ...(orderId && { order_id: orderId }), ...(stage && { stage }) }).toString();
      return request('/courier/deliveries' + (query ? '?' + query : ''), {signal});
    },
    courierUpdate: (id, body) => request('/courier/deliveries/' + encodeURIComponent(id), {method:'PATCH',body}),
    operationalInvoices: before => request('/operational-invoices' + (before ? '?before=' + encodeURIComponent(before) : '')),
    operationalInvoice: id => request('/operational-invoices/' + encodeURIComponent(id)),
    operationalPdf: id => request('/operational-invoices/' + encodeURIComponent(id) + '/pdf', {download:true}),
    operationalPayment: (id, body) => request('/operational-invoices/' + encodeURIComponent(id) + '/payments',{method:'POST',body}),
    recordOrderReturn(id, body) {
      if (!/^\d+$/.test(String(id))) throw new ApiError(404);
      return request('/staff/orders/' + id + '/returns', { method: 'POST', body });
    },
    updateOrderStatus: (id, status, reason) => {
      if (!/^\d+$/.test(String(id))) throw new ApiError(404);
      return request(`/staff/orders/${id}/status`, { method: 'PATCH', body: { status, ...(reason && { reason }) } });
    },
    quoteOrder: items => request('/my/orders/quote', { method: 'POST', body: { items } }),
    orderByRequest(id, { signal } = {}) {
      if (!/^[0-9a-f-]{36}$/i.test(id)) throw new ApiError(404);
      return request(`/my/orders/requests/${id}`, { signal });
    },
    createAccount: body => request('/auth/accounts', { method: 'POST', body }),
    changeAccountRole: body => request('/auth/accounts/role', { method: 'PATCH', body }),
    updateTeamAccount: (id, body) => request(teamPath(id), { method: 'PATCH', body }),
    deactivateTeamAccount: id => request(teamPath(id), { method: 'DELETE' }),
    createExpense: body => request('/finance/expenses', { method: 'POST', body }),
    updateExpense: (id, body) => request(`/finance/expenses/${id}`, { method: 'PATCH', body }),
    cancelExpense: id => request(`/finance/expenses/${id}`, { method: 'DELETE' }),
    forgotPassword: email => request('/auth/forgot-password', { method: 'POST', body: { email } }),
    resetPassword: (token, new_password) => request('/auth/reset-password', { method: 'POST', body: { token, new_password } }),
    changePassword: (current_password, new_password) => request('/auth/change-password', { method: 'POST', body: { current_password, new_password } }),
    logisticsList: (resource, params, signal) => {
      if (!['overview', 'orders', 'couriers', 'shipments'].includes(resource)) throw new ApiError(404);
      const query = new URLSearchParams(params).toString();
      return request(`/logistics/${resource}${query ? '?' + query : ''}`, { signal });
    },
    logisticsOrder: (id, signal) => {
      if (!/^\d+$/.test(String(id))) throw new ApiError(404);
      return request(`/logistics/orders/${id}`, { signal });
    },
    logisticsCourierStaff: (courierId, signal) => {
      if (!/^\d+$/.test(String(courierId))) throw new ApiError(404);
      return request(`/logistics/couriers/${courierId}/staff`, { signal });
    },
    logisticsSave: (resource, body, id) => {
      if (['couriers', 'zones'].includes(resource)) return request(`/logistics/${resource}`, { method: 'POST', body });
      if (!/^\d+$/.test(String(id))) throw new ApiError(404);
      if (resource === 'confirm') return request(`/logistics/orders/${id}/confirm`, { method: 'POST' });
      if (resource === 'register' || resource === 'update') return request(`/logistics/shipments/${id}`, {
        method: resource === 'register' ? 'POST' : 'PATCH', body,
      });
      throw new ApiError(404);
    },
    logout: () => request('/auth/logout', { method: 'POST' }),
    createCustomer: body => request('/customers', { method: 'POST', body }),
    updateCustomer: (id, body) => request(customerPath(id), { method: 'PATCH', body }),
    customerHistory: (id, { orderPage, invoicePage, signal }) => {
      const params = new URLSearchParams({ order_page: String(orderPage), invoice_page: String(invoicePage) });
      return request(customerPath(id) + '/history?' + params, { signal });
    },
    profileActivity(entityType, entityId, params = {}, signal) {
      if (!['customer','customer_account','product','order'].includes(entityType) || !/^\d+$/.test(String(entityId))) throw new ApiError(404);
      const query = new URLSearchParams(Object.entries(params).filter(([, value]) => value !== '' && value != null));
      return request(`/profiles/${entityType}/${entityId}/activity${query.size ? '?' + query : ''}`, { signal });
    },
    entityProfile(userId, signal) {
      if (!/^\d+$/.test(String(userId))) throw new ApiError(404);
      return request(`/profiles/customer-accounts/${userId}`, { signal });
    },
    profileNotes(entityType, entityId, page = 1, signal) {
      if (!['customer','customer_account','product','order'].includes(entityType) || !/^\d+$/.test(String(entityId))) throw new ApiError(404);
      return request(`/profiles/${entityType}/${entityId}/notes?page=${page}`, { signal });
    },
    createProfileNote(entityType, entityId, body, requestId) {
      if (!['customer','customer_account','product','order'].includes(entityType) || !/^\d+$/.test(String(entityId))) throw new ApiError(404);
      return request(`/profiles/${entityType}/${entityId}/notes`, { method: 'POST', body: { body, request_id: requestId } });
    },
    updateProfileNote(noteId, body, expectedVersion) {
      if (!/^\d+$/.test(String(noteId))) throw new ApiError(404);
      return request(`/profiles/notes/${noteId}`, { method: 'PATCH', body: { body, expected_version: expectedVersion } });
    },
    profileNoteHistory(noteId, signal) {
      if (!/^\d+$/.test(String(noteId))) throw new ApiError(404);
      return request(`/profiles/notes/${noteId}/history`, { signal });
    },
    productSales(productId, signal) {
      if (!/^\d+$/.test(String(productId))) throw new ApiError(404);
      return request(`/profiles/products/${productId}/sales`, { signal });
    },
    createProduct: body => request('/products', { method: 'POST', body }),
    productSummary: signal => request('/products/summary', { signal }),
    productPricing: (id, signal) => request(productPath(id) + '/pricing', { signal }),
    saveProductPricing: (id, body) => request(productPath(id) + '/pricing', { method: 'PUT', body }),
    bulkProductPricing: body => request('/products/pricing/bulk', { method: 'POST', body }),
    updateProduct: (id, body) => request(productPath(id), { method: 'PATCH', body }),
    setProductStatus: (id, body) => request(productPath(id) + '/status', { method: 'PATCH', body }),
    inventoryOperation(id, body) {
      if (!/^\d+$/.test(String(id))) throw new ApiError(404);
      return request('/inventory/' + id + '/operations', { method: 'POST', body });
    },
    productMovements(filters, signal) {
      const query = new URLSearchParams(Object.entries(filters).filter(([, value]) => value !== '' && value != null));
      return request('/inventory-movements?' + query, {signal, download:Boolean(filters.export)});
    },
    inventoryHistory(id, page = 1, signal) {
      if (!/^\d+$/.test(String(id))) throw new ApiError(404);
      return request('/inventory/' + id + '/history?' + new URLSearchParams({ page }), { signal });
    },
    updateStock: (id, expectedQuantity, stockQuantity) => request(`/inventory/${id}`, {
      method: 'PATCH', body: { expected_quantity: expectedQuantity, stock_quantity: stockQuantity },
    }),
    salesSummary({ start, end, signal } = {}) {
      const params = new URLSearchParams();
      if (start) params.set('start', start);
      if (end) params.set('end', end);
      return request(`/reports/sales${params.size ? '?' + params : ''}`, { signal });
    },
    expenseList(filters, { signal } = {}) {
      return request(`/expenses?${new URLSearchParams(filters)}`, { signal });
    },
    expenseLookups: ({ signal } = {}) => request('/expenses/lookups', { signal }),
    expenseBudgets: ({ signal } = {}) => request('/expenses/budgets', { signal }),
    expenseAudit: ({ signal } = {}) => request('/expenses/audit', { signal }),
    expenseDetail: id => request(`/expenses/${Number(id)}`),
    saveExpense: (body, id) => request(id ? `/expenses/${Number(id)}` : '/expenses', { method: id ? 'PUT' : 'POST', body }),
    expenseAction(id, action, body) {
      if (!['archive', 'submit', 'decision', 'payment'].includes(action)) throw new ApiError(404);
      return request(`/expenses/${Number(id)}/${action}`, { method: 'POST', body });
    },
    addExpenseLookup(kind, name) {
      if (!['categories', 'suppliers'].includes(kind)) throw new ApiError(404);
      return request(`/expenses/lookups/${kind}`, { method: 'POST', body: { name } });
    },
    addExpenseBudget: body => request('/expenses/budgets', { method: 'POST', body }),
    lookupAccount: email => request('/auth/accounts/lookup', { method: 'POST', body: { email } }),
    list(resource, { page = 1, search = '', availableOnly = false, lowStock = false,
      catalogStatus, category, minPrice, maxPrice, country, year, orderStatus, status, role, start, end, group, currency, sort, direction, signal } = {}) {
      if (['finance/report','finance/performance'].includes(resource)) {
        const dates = new URLSearchParams();
        for (const [key, value] of Object.entries({start, end, group, currency})) if (value) dates.set(key, value);
        return request(`/${resource}?${dates}`, { signal });
      }
      if (!['products','catalog/products','public/products','customers','invoices','my/invoices','my/orders','staff/orders','users','finance/expenses','inventory'].includes(resource)) throw new ApiError(404);
      const params = new URLSearchParams({ page: String(page), page_size: '12' });
      if (search) params.set('search', search);
      if (availableOnly) params.set('available_only', 'true');
      if (lowStock) params.set('low_stock', 'true');
      if (catalogStatus) params.set('catalog_status', catalogStatus);
      if (category) params.set('category', category);
      if (minPrice !== undefined && minPrice !== '') params.set('min_price', minPrice);
      if (maxPrice !== undefined && maxPrice !== '') params.set('max_price', maxPrice);
      if (country) params.set('country', country);
      if (year) params.set('year', year);
      if (orderStatus) params.set('status', orderStatus);
      if (sort) params.set('sort', sort);
      if (direction) params.set('direction', direction);
      if (status && (status !== "all" || resource === "finance/expenses")) params.set("status", status);
      if (role && role !== "all") params.set("role", role);
      const path = resource === "users" ? "auth/accounts" : resource;
      return request(`/${path}?${params}`, { signal });
    },
    detail(resource, id, { signal } = {}) {
      if (!['products','catalog/products','public/products','customers','invoices','my/orders','staff/orders'].includes(resource) || !/^\d+$/.test(String(id))) throw new ApiError(404);
      return request(`/${resource}/${id}`, { signal });
    },
  };
}
