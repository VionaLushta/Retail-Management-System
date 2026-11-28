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
  function teamPath(id) {
    if (!/^\d+$/.test(String(id))) throw new ApiError(404);
    return `/auth/accounts/${id}`;
  }
  return {
    readiness: () => request('/ready'),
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
    placeOrder: body => request('/my/orders', { method: 'POST', body }),
    updateProfile: body => request('/auth/me', { method: 'PATCH', body }),
    updateOrderStatus: (id, status) => {
      if (!/^\d+$/.test(String(id))) throw new ApiError(404);
      return request(`/staff/orders/${id}/status`, { method: 'PATCH', body: { status } });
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
    logout: () => request('/auth/logout', { method: 'POST' }),
    list(resource, { page = 1, search = '', sort, direction, status, role, start, end, group, signal } = {}) {
      if (resource === 'finance/report') {
        const dates = new URLSearchParams();
        for (const [key, value] of Object.entries({start, end, group})) if (value) dates.set(key, value);
        return request(`/finance/report?${dates}`, { signal });
      }
      if (!['products','catalog/products','public/products','customers','invoices','my/invoices','my/orders','staff/orders','users','finance/expenses'].includes(resource)) throw new ApiError(404);
      const params = new URLSearchParams({ page: String(page), page_size: '12' });
      if (search) params.set('search', search);
      if (sort) { params.set('sort', sort); params.set('direction', direction || 'asc'); }
      if (status && (status !== 'all' || resource === 'finance/expenses')) params.set('status', status);
      if (role && role !== 'all') params.set('role', role);
      const path = resource === 'users' ? 'auth/accounts' : resource;
      return request(`/${path}?${params}`, { signal });
    },
    detail(resource, id, { signal } = {}) {
      if (!['products','catalog/products','public/products','customers','invoices','my/orders'].includes(resource) || !/^\d+$/.test(String(id))) throw new ApiError(404);
      return request(`/${resource}/${id}`, { signal });
    },
  };
}
