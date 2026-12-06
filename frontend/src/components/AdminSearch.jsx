import React, { useEffect, useState } from 'react';
import { Search } from 'lucide-react';
import { Link, useLocation } from 'react-router-dom';
import { useApp } from '../contexts/AppContext';

const sources = [
  ['products', 'Products', 'product_id', row => row.description || row.stock_code],
  ['customers', 'Customers', 'customer_id', row => [row.first_name, row.last_name].filter(Boolean).join(' ') || 'Customer #' + row.customer_id],
  ['invoices', 'Invoices', 'invoice_id', row => row.invoice_no || 'Invoice #' + row.invoice_id],
];

export default function AdminSearch() {
  const { api, demo } = useApp();
  const { pathname } = useLocation();
  const [term, setTerm] = useState('');
  const [open, setOpen] = useState(false);
  const [results, setResults] = useState(null);
  const query = term.trim();
  useEffect(() => { setOpen(false); setTerm(''); }, [pathname]);
  useEffect(() => {
    setResults(null);
    if (!open || !query) return;
    const controller = new AbortController();
    const { signal } = controller;
    const timer = setTimeout(async () => {
      const requests = sources.map(async ([resource, title, id, name]) => {
        const response = await api.list(resource, { search: query, signal });
        return { title, rows: response.items.slice(0, 4).map(row => ({
          href: '/app/' + resource + '/' + row[id], name: name(row),
        })) };
      });
      const orderId = query.replace(/^#/, '');
      if (!demo && /^\d{1,19}$/.test(orderId)) requests.push((async () => {
        try {
          const row = await api.detail('staff/orders', orderId, { signal });
          return { title: 'Orders', rows: [{ href: '/app/orders/' + row.order_id, name: 'Order #' + row.order_id }] };
        } catch (error) {
          if (error.status === 404 || error.status === 422) return { title: 'Orders', rows: [] };
          throw error;
        }
      })());
      const response = await Promise.allSettled(requests);
      if (!signal.aborted) setResults(response);
    }, 250);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [api, demo, open, query]);

  const groups = results?.filter(result => result.status === 'fulfilled' && result.value.rows.length).map(result => result.value) ?? [];
  return <div className="admin-search" onKeyDown={event => { if (event.key === 'Escape') setOpen(false); }}
    onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false); }}>
    <form role="search" onSubmit={event => { event.preventDefault(); setOpen(true); }}>
      <Search size={18} aria-hidden="true"/>
      <input type="search" aria-label="Search business records" placeholder="Search records or order #" maxLength={100}
        value={term} onChange={event => { setResults(null); setTerm(event.target.value); setOpen(true); }} onFocus={() => setOpen(true)}/>
    </form>
    {open && query && <div className="admin-search-results">
      {!results && <p role="status">Searching…</p>}
      {results?.some(result => result.status === 'rejected') && <p role="status">Some records could not be searched.</p>}
      {results?.every(result => result.status === 'fulfilled') && !groups.length && <p role="status">No matching records.</p>}
      {groups.map(group => <section key={group.title} aria-label={group.title}><strong>{group.title}</strong>
        {group.rows.map(row => <Link key={row.href} to={row.href} onClick={() => setOpen(false)}>{row.name}</Link>)}
      </section>)}
    </div>}
  </div>;
}
