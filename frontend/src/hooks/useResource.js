import { useEffect, useState } from 'react';
import { useApp } from '../contexts/AppContext';
export function useResource(resource, { id, page = 1, search = '', availableOnly = false, lowStock = false,
  catalogStatus, category, minPrice, maxPrice, country, year, orderStatus, status, role, start, end, group, currency, sort, direction, poll = 0, enabled = true } = {}) {
  const { api, demo, user } = useApp();
  const [state, setState] = useState({ loading: true, data: null, error: null });
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    setState({ loading: enabled, data: null, error: null });
    if (!enabled) return () => controller.abort();
    let pending = false;
    async function load() {
      if (pending) return;
      pending = true;
      try {
        const data = await (id ? api.detail(resource, id, { signal: controller.signal }) :
          api.list(resource, { page, search, availableOnly, lowStock, catalogStatus, category, minPrice, maxPrice, country, year,
            orderStatus, status, role, start, end, group, currency, sort, direction, signal: controller.signal }));
        if (active) setState({ loading: false, data, error: null });
      } catch (error) {
        if (active) setState(previous => ({ ...previous, loading:false, error:error.message }));
      } finally { pending = false; }
    }
    load();
    const timer = poll && !demo ? setInterval(load,poll) : null;
    return () => { active = false; controller.abort(); clearInterval(timer); };
  }, [api, resource, id, page, search, availableOnly, lowStock, catalogStatus, category, minPrice, maxPrice, country, year,
    orderStatus, status, role, start, end, group, currency, sort, direction, revision, poll, enabled, demo, user]);
  return { ...state, retry: () => setRevision(value => value + 1) };
}
