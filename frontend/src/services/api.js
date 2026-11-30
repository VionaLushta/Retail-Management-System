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
export function createApi({ base = '/api', fetcher = (...args) => fetch(...args), onExpired = () => {} } = {}) {
  // Same-origin API only; never accept arbitrary URLs or database settings.
  if (base !== '/api') throw new Error('Only the same-origin /api profile is supported.');
  async function request(path, { method = 'GET', body, signal, notifyOnUnauthorized = true } = {}) {
    const controller = new AbortController();
    const abort = () => controller.abort();
    signal?.addEventListener('abort', abort, { once: true });
    if (signal?.aborted) controller.abort();
    const timeout = setTimeout(abort, 12000);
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
      try { return await response.json(); } catch { throw new ApiError(502); }
    } catch (error) {
      if (error instanceof ApiError || signal?.aborted) throw error;
      throw new ApiError(0);
    } finally { clearTimeout(timeout); signal?.removeEventListener('abort', abort); }
  }
  return {
    me: () => request('/auth/me', { notifyOnUnauthorized: false }),
    async login(email, password, rememberMe = false) {
      try {
        return await request('/auth/login', { method: 'POST', body: { email, password, ...(rememberMe ? { remember_me: true } : {}) }, notifyOnUnauthorized: false });
      } catch (error) {
        if (error.status === 401) error.message = 'Invalid email or password.';
        throw error;
      }
    },
    register: body => request('/auth/register', { method: 'POST', body }),
    placeOrder: body => request('/my/orders', { method: 'POST', body }),
    logisticsList: (resource, params, signal) => {
      if (!['overview', 'orders', 'couriers', 'shipments'].includes(resource)) throw new ApiError(404);
      const query = new URLSearchParams(params).toString();
      return request(`/logistics/${resource}${query ? '?' + query : ''}`, { signal });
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
    accountOverview: ({ signal } = {}) => request('/my/orders/overview', { signal }),
    askAssistant: (message, signal) => request('/my/account/assistant', { method: 'POST', body: { message }, signal }),
    accountPreferences: ({ signal } = {}) => request('/my/account', { signal }),
    updatePreferences: body => request('/my/account/preferences', { method: 'PUT', body }),
    saveAddress: (id, body) => request(id ? `/my/account/addresses/${encodeURIComponent(id)}` : '/my/account/addresses',
      { method: id ? 'PUT' : 'POST', body }),
    deleteAddress: id => request(`/my/account/addresses/${encodeURIComponent(id)}`, { method: 'DELETE' }),
    wishlist: ({ signal } = {}) => request('/my/account/wishlist', { signal }),
    recentlyViewed: ({ signal } = {}) => request('/my/account/recent', { signal }),
    clearRecentlyViewed: () => request('/my/account/recent', { method: 'DELETE' }),
    removeRecentlyViewed: id => {
      if (!/^\d+$/.test(String(id))) throw new ApiError(404);
      return request(`/my/account/recent/${id}`, { method: 'DELETE' });
    },
    purchaseReviews: ({ signal } = {}) => request('/my/account/reviews', { signal }),
    submitReview: (orderId, productId, body) => {
      if (![orderId, productId].every(id => /^\d+$/.test(String(id)))) throw new ApiError(404);
      return request(`/my/account/reviews/${orderId}/${productId}`, { method: 'POST', body });
    },
    changeReview: (orderId, productId, body) => {
      if (![orderId, productId].every(id => /^\d+$/.test(String(id)))) throw new ApiError(404);
      return request(`/my/account/reviews/${orderId}/${productId}`, { method: body ? 'PUT' : 'DELETE', body });
    },
    productReviews: (id, sort, page, signal) => {
      if (!/^\d+$/.test(String(id))) throw new ApiError(404);
      return request(`/public/products/${id}/reviews?${new URLSearchParams({ sort, page })}`, { signal });
    },
    accountNotifications: ({ signal } = {}) => request('/my/account/notifications', { signal }),
    markNotificationsRead: id => {
      if (id != null && !/^\d+$/.test(String(id))) throw new ApiError(404);
      return request(id == null ? '/my/account/notifications/read' : `/my/account/notifications/${id}/read`, { method: 'PUT' });
    },
    recordProductView: id => {
      if (!/^\d+$/.test(String(id))) throw new ApiError(404);
      return request(`/my/account/recent/${id}`, { method: 'PUT' });
    },
    setWishlistProduct: (id, saved) => {
      if (!/^\d+$/.test(String(id))) throw new ApiError(404);
      return request(`/my/account/wishlist/${id}`, { method: saved ? 'PUT' : 'DELETE' });
    },
    cancelOrder: id => {
      if (!/^\d+$/.test(String(id))) throw new ApiError(404);
      return request(`/my/orders/${id}/cancel`, { method: 'POST' });
    },
    reorderProduct: (id, productId) => {
      if (![id, productId].every(value => /^\d+$/.test(String(value)))) throw new ApiError(404);
      return request(`/my/orders/${id}/products/${productId}`);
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
    list(resource, { page = 1, search = '', filters, signal } = {}) {
      if (!['products','catalog/products','public/products','customers','invoices','my/invoices','my/orders','my/orders/purchases','staff/orders'].includes(resource)) throw new ApiError(404);
      const params = new URLSearchParams({ page: String(page), page_size: '12' });
      if (search) params.set('search', search);
      if (filters && ['catalog/products', 'public/products'].includes(resource)) {
        for (const key of ['sort', 'min_price', 'max_price', 'availability']) {
          if (filters[key]) params.set(key, filters[key]);
        }
      }
      if (filters && ['my/orders', 'my/orders/purchases'].includes(resource)) {
        for (const key of ['search', 'order_number', 'status', 'payment_method', 'from_date', 'to_date', 'sort']) {
          if (filters[key]) params.set(key, filters[key]);
        }
      }
      return request(`/${resource}?${params}`, { signal });
    },
    detail(resource, id, { signal } = {}) {
      if (!['products','catalog/products','public/products','customers','invoices','my/orders'].includes(resource) || !/^\d+$/.test(String(id))) throw new ApiError(404);
      return request(`/${resource}/${id}`, { signal });
    },
  };
}
