import { AdminExtras } from './StoreExtras';
import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../contexts/AppContext';
import { money } from '../services/policy';
import { Modal } from './UI';
import './StoreManagement.css';

export function SalesOverview() {
  const { api } = useApp();
  const [data, setData] = useState(null);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState('');
  async function download(ext) {
    setExporting(true);
    setExportError('');
    try {
      const url = URL.createObjectURL(await api.salesFile(ext));
      const link = document.createElement('a');
      link.href = url;
      link.download = 'delivered-sales.' + ext;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    } catch {
      setExportError('Download failed. Please try again.');
    } finally { setExporting(false); }
  }
  const [notification, setNotification] = useState('');
  const [error, setError] = useState('');
  useEffect(() => {
    if (!api.overview) return;
    const controller = new AbortController();
    let pending = false;
    let previous;
    async function refresh() {
      if (pending || document.hidden) return;
      pending = true;
      try {
        const report = await api.overview(controller.signal);
        if (controller.signal.aborted) return;
        const updates = [];
        if (previous && report.newest_order > previous.newest_order) updates.push('New order #' + report.newest_order);
        if (previous && report.low > previous.low) updates.push('Low stock count increased to ' + report.low);
        if (updates.length) setNotification(updates.join(' · '));
        previous = report;
        setData(report);
        setError('');
      } catch (failure) {
        if (!controller.signal.aborted) setError(failure.message);
      } finally { pending = false; }
    }
    refresh();
    const timer = setInterval(refresh, 60000);
    document.addEventListener('visibilitychange', refresh);
    return () => {
      controller.abort();
      clearInterval(timer);
      document.removeEventListener('visibilitychange', refresh);
    };
  }, [api]);
  if (!data?.months) return error ? <p role="alert">Sales report unavailable. {error}</p> : null;
  const largest = Math.max(1, ...data.months.map(item => Number(item.sales)));
  return <section className="panel sales-report">
    <AdminExtras/>
    <h2>Delivered sales · {money(data.sales)}</h2>
    {api.salesFile && <div className="sales-alerts">
      <button className="button secondary" disabled={exporting} onClick={() => download('xlsx')}>Export Excel</button>
      <button className="button secondary" disabled={exporting} onClick={() => download('pdf')}>Export PDF</button>
    </div>}
    {exportError && <p role="alert">{exportError}</p>}
    <p>{data.delivered} delivered orders overall. Chart by order month, excluding pending and cancelled orders.</p>
    {error && <p role="alert">Last refresh failed. Showing earlier totals.</p>}
    <div className="sales-months">{data.months.map(item => <div key={item.month}>
      <span>{item.month}</span><meter min="0" max={largest} value={item.sales} aria-label={item.month}/>
      <strong>{money(item.sales)}</strong></div>)}</div>
    {notification && <p className="notice" role="status">{notification} <button className="text-link"
      onClick={() => setNotification('')}>Dismiss</button></p>}
    <div className="sales-alerts" aria-live="polite">
      <Link to="/app/orders" state={{status:'pending'}}>{data.pending} pending orders</Link>
      <Link to="/app/inventory" state={{stockStatus:'low_stock'}}>{data.low} low stock</Link>
      <Link to="/app/inventory" state={{stockStatus:'out_of_stock'}}>{data.empty} out of stock</Link>
    </div>
  </section>;
}

export function ProductEditor({ product, onSaved, onClose }) {
  const { api } = useApp();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function save(event) {
    event.preventDefault();
    if (busy) return;
    const form = new FormData(event.currentTarget);
    setBusy(true);
    try {
      const result = await api.saveProduct({
        product_id: product.product_id, stock_code: product.stock_code || form.get('sku').trim(),
        description: form.get('description').trim(), price: form.get('price'), active: form.has('active'),
        old_description: product.description, old_price: product.current_price, old_active: product.is_active,
      });
      onSaved(result.product_id);
    } catch (failure) {
      setError(failure.status === 409 ? 'Check the SKU, discontinued status or recent edits. Refresh before retrying.'
        : failure.status === 503 ? 'Catalog changes are unavailable. Check database migration 010.' : failure.message);
      setBusy(false);
    }
  }
  return <Modal title={product.product_id ? 'Edit product' : 'Add product'} onClose={busy ? () => {} : onClose}>
    <form onSubmit={save}><fieldset disabled={busy}>
      <label>SKU<input name="sku" readOnly={!!product.product_id} defaultValue={product.stock_code} maxLength={60} required/></label>
      <label>Product name<input name="description" defaultValue={product.description || ''} maxLength={500} required/></label>
      <label>Price (GBP)<input name="price" type="number" min="0.01" step="0.01" defaultValue={product.current_price} required/></label>
      <label className="verify-product"><input name="active" type="checkbox" defaultChecked={product.is_active}/>
        Verified and active in the store</label>
      <p>New products start at zero stock. Add units from Inventory.</p>
      {error && <p role="alert">{error}</p>}
      <button className="button primary">Save product</button>
    </fieldset></form>
  </Modal>;
}
