import { useEffect, useState } from 'react';
import { useApp } from '../contexts/AppContext';
export function useResource(resource, { id, page = 1, search = '', availableOnly = false, lowStock = false,
  catalogStatus, category, minPrice, maxPrice, country, year, orderStatus, status, role, start, end, group, currency, sort, direction, enabled = true } = {}) {
  const { api, demo, user } = useApp();
  const [state, setState] = useState({ loading: true, data: null, error: null });
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    setState({ loading: enabled, data: null, error: null });
    if (!enabled) return () => controller.abort();
    const task = Promise.resolve().then(() => id ? api.detail(resource, id, { signal: controller.signal }) :
      api.list(resource, { page, search, availableOnly, lowStock, catalogStatus, category, minPrice, maxPrice, country, year,
        orderStatus, status, role, start, end, group, currency, sort, direction, signal: controller.signal }));
    task.then(data => { if (active) setState({ loading: false, data, error: null }); })
      .catch(error => { if (active) setState({ loading: false, data: null, error: error.message }); });
    return () => { active = false; controller.abort(); };
  }, [api, resource, id, page, search, availableOnly, lowStock, catalogStatus, category, minPrice, maxPrice, country, year,
    orderStatus, status, role, start, end, group, currency, sort, direction, revision, enabled, demo, user]);
  return { ...state, retry: () => setRevision(value => value + 1) };
}
