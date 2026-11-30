import { useEffect, useState } from 'react';
import { useApp } from '../contexts/AppContext';
export function useResource(resource, { id, page = 1, search = '', filters, enabled = true } = {}) {
  const { api, user, wishlistRevision } = useApp();
  const sharedRevision = resource === 'account/wishlist' ? wishlistRevision : 0;
  const [state, setState] = useState({ loading: true, data: null, error: null });
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    setState({ loading: enabled, data: null, error: null });
    if (!enabled) return () => controller.abort();
    const signal = controller.signal;
    const task = Promise.resolve().then(() => {
      if (resource === 'account/overview') return api.accountOverview({ signal });
      if (resource === 'account/preferences') return api.accountPreferences({ signal });
      if (resource === 'account/wishlist') return api.wishlist({ signal });
      if (resource === 'account/recent') return api.recentlyViewed({ signal });
      if (resource === 'account/reviews') return api.purchaseReviews({ signal });
      if (resource === 'account/notifications') return api.accountNotifications({ signal });
      if (resource === 'product/reviews') return api.productReviews(id, search, page, signal);
      if (id) return api.detail(resource, id, { signal });
      return api.list(resource, { page, search, filters, signal });
    });
    task.then(data => { if (active) setState({ loading: false, data, error: null }); })
      .catch(error => { if (active) setState({ loading: false, data: null, error: error.message }); });
    return () => { active = false; controller.abort(); };
  }, [api, resource, id, page, search, filters, revision, sharedRevision, enabled, user]);
  return { ...state, retry: () => setRevision(value => value + 1) };
}
