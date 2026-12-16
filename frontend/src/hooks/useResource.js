import { useEffect, useState } from 'react';
import { useApp } from '../contexts/AppContext';
export function useResource(resource, { id, page = 1, pageSize = 12, search = '', availableOnly = false, category, minPrice, maxPrice, lowStock = false, stockStatus,
  catalogStatus, country, year, orderStatus, sort, direction, productId, operationalStatus, enabled = true } = {}) {
  const { api, user } = useApp();
  const [state, setState] = useState({ loading: true, data: null, error: null });
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    setState({ loading: enabled, data: null, error: null });
    if (!enabled) return () => controller.abort();
    const { signal } = controller;
    const task = Promise.resolve().then(() => {
      if (resource === 'inventoryHistory') return api.inventoryHistory(id, page, signal, search);
      if (resource === 'accounts') return api.searchAccounts(search, { page, pageSize, signal });
      if (id) return api.detail(resource, id, { signal });
      return api.list(resource, { page, pageSize, search, availableOnly, category, minPrice, maxPrice, lowStock, stockStatus, catalogStatus,
        country, year, orderStatus, sort, direction, productId, operationalStatus, signal });
    });
    task.then(data => { if (active) setState({ loading: false, data, error: null }); })
      .catch(error => {
        if (active) setState({ loading: false, data: null, error: error.message, errorStatus: error.status });
      });
    return () => { active = false; controller.abort(); };
  }, [api, resource, id, page, pageSize, search, availableOnly, category, minPrice, maxPrice, lowStock, stockStatus, catalogStatus, country, year,
    orderStatus, sort, direction, productId, operationalStatus, revision, enabled, user]);
  return { ...state, retry: () => setRevision(value => value + 1) };
}
