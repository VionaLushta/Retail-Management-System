import React, { useEffect, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, Download, History, Minus, Package, Plus, XCircle } from 'lucide-react';
import { useLocation } from 'react-router-dom';
import { useApp } from '../contexts/AppContext';
import { useResource } from '../hooks/useResource';
import { Badge, Empty, Modal, PageHeading, Pagination, ResourceState } from '../components/UI';
import { SearchForm } from '../components/SearchAutocomplete';

import InventoryManagementDialog, { operationalBadges, operationalLabels, operationLabel } from './InventoryManagementDialog';

const MAX_QUANTITY = 1_000_000_000;
const statuses = {
  in_stock: { label: 'In Stock', icon: CheckCircle2 },
  low_stock: { label: 'Low Stock', icon: AlertTriangle },
  out_of_stock: { label: 'Out of Stock', icon: XCircle },
};
const overview = [['total', 'Total Products', Package],
  ...Object.entries(statuses).map(([key, { label, icon }]) => [key, label, icon])];

function validQuantity(value) {
  return /^\d+$/.test(value) && Number(value) <= MAX_QUANTITY;
}

function displayTime(value) {
  return value ? new Date(value).toLocaleString() : '—';
}

function productName(product) {
  return product.description || product.stock_code;
}

function InventoryLoadState({ state, filtered, children }) {
  if (state.loading) return <div className="inventory-loading" role="status">
    <p>Loading records…</p>
    <div aria-hidden="true">
      {[0, 1, 2, 3].map(row => <div className="inventory-skeleton-row" key={row}>
        <span/><span/><span/><span/>
      </div>)}
    </div>
  </div>;
  if (state.error) {
    const messages = {
      400: 'The inventory service rejected this request.',
      422: filtered
        ? 'The inventory service rejected these filters (HTTP 422). Clear the filters or try again.'
        : 'The inventory service rejected the default request (HTTP 422). Try again.',
      500: 'The inventory service could not complete the request. Try again in a moment.',
      503: 'The inventory database is temporarily unavailable. Try again in a moment.',
      0: 'The inventory service did not respond. Check the local connection and try again.',
    };
    return <div className="error-box inventory-load-error" role="alert">
      <AlertTriangle aria-hidden="true"/><div>
        <strong>Couldn’t load inventory</strong>
        <p>{messages[state.errorStatus] || state.error}</p>
        <button type="button" className="button secondary" onClick={state.retry}>Try again</button>
      </div>
    </div>;
  }
  return children;
}

function QuantityInput({ label, value, onChange, disabled }) {
  const usable = validQuantity(value);
  const current = usable ? Number(value) : 0;
  return <div className="inventory-stepper">
    <button type="button" aria-label={`Decrease ${label}`} disabled={disabled || current === 0}
      onClick={() => onChange(String(current - 1))}><Minus size={15}/></button>
    <input type="text" inputMode="numeric" aria-label={label} aria-invalid={value !== '' && !usable}
      value={value} disabled={disabled} onChange={event => onChange(event.target.value)}/>
    <button type="button" aria-label={`Increase ${label}`} disabled={disabled || current >= MAX_QUANTITY}
      onClick={() => onChange(String(current + 1))}><Plus size={15}/></button>
  </div>;
}

function StockRow({ product, selected, onSelect, save, busy, saving, historyAvailable, showHistory, manage }) {
  const [draft, setDraft] = useState(String(product.stock_quantity ?? ''));
  const [reason, setReason] = useState('');
  const tracked = product.stock_quantity != null;
  const changed = validQuantity(draft) && Number(draft) !== product.stock_quantity;
  const status = statuses[product.stock_status];
  const label = `Stock quantity for ${product.stock_code}`;
  const formId = `inventory-stock-${product.product_id}`;
  return <tr>
    <td><input type="checkbox" aria-label={`Select ${product.stock_code}`} checked={selected}
      disabled={busy || !tracked || !historyAvailable} onChange={onSelect}/></td>
    <td className="inventory-product"><strong>{productName(product)}</strong><small>{product.stock_code}</small>
      {operationalBadges(product).map(flag => <small key={flag}>{operationalLabels[flag]}</small>)}
      {product.inventory_version != null && <button type="button" className="text-link" disabled={busy}
        onClick={() => manage(product)}>Manage stock</button>}</td>
    <td className="inventory-quantity">{product.stock_quantity?.toLocaleString() ?? '—'}</td>
    <td><Badge tone={`inventory-status ${product.stock_status ?? 'untracked'}`}>{status?.label ?? 'Tracking unavailable'}</Badge></td>
    <td>{tracked && <form id={formId} onSubmit={event => {
      event.preventDefault();
      if (changed) save(product, Number(draft), reason.trim() || undefined);
    }}><QuantityInput label={label} value={draft} onChange={setDraft} disabled={busy}/>
      {changed && historyAvailable && <details className="inventory-row-reason">
        <summary>Add reason</summary>
        <input aria-label={`Reason for ${product.stock_code}`} maxLength={500} value={reason}
          disabled={busy} onChange={event => setReason(event.target.value)}/>
      </details>}
    </form>}</td>
    <td><time dateTime={product.stock_updated_at ?? undefined}>{displayTime(product.stock_updated_at)}</time></td>
    <td><div className="inventory-row-actions">
      {tracked && <button type="submit" form={formId} className="button secondary"
        disabled={busy || !changed}>
        {saving ? 'Saving…' : 'Save'}
      </button>}
      <button type="button" className="button secondary" disabled={!historyAvailable}
        aria-label={`History for ${product.stock_code}`} onClick={() => showHistory(product)}><History size={16}/></button>
    </div></td>
  </tr>;
}

function HistoryDialog({ product, onClose }) {
  const [page, setPage] = useState(1);
  const state = useResource('inventoryHistory', { id: product.product_id, page });
  return <Modal title="Inventory history" onClose={onClose}>
    <p>{productName(product)} · {product.stock_code}</p>
    <ResourceState state={state}>{state.data && <>
      {state.data.items.length ? <ol className="inventory-history">{state.data.items.map(entry => <li key={entry.adjustment_id}>
        <strong>{entry.description} · {entry.stock_code}</strong>
        <strong>{operationLabel(entry.operation || 'set')}</strong> <span>{entry.previous_quantity} → {entry.new_quantity} ({entry.quantity_difference > 0 ? '+' : ''}{entry.quantity_difference})</span>
        <small>{entry.administrator} · <time dateTime={entry.changed_at}>{displayTime(entry.changed_at)}</time></small>
        {entry.reason && <p>{entry.reason}</p>}
      </li>)}</ol> : <Empty title="No stock adjustments recorded"/>}
      <Pagination page={page} total={state.data.total} size={10} onPage={setPage}/>
    </>}</ResourceState>
  </Modal>;
}

function BulkDialog({ products, saving, feedback, onClose, onSave }) {
  const [quantity, setQuantity] = useState('');
  const [reason, setReason] = useState('');
  const changed = validQuantity(quantity) ? products.filter(product => product.stock_quantity !== Number(quantity)) : [];
  return <Modal title="Confirm bulk adjustment" onClose={saving ? () => {} : onClose}>
    <form onSubmit={event => {
      event.preventDefault();
      if (changed.length) onSave(changed.map(product => ({
        product_id: product.product_id, expected_quantity: product.stock_quantity,
        stock_quantity: Number(quantity), reason: reason.trim() || undefined,
      })));
    }}>
      <p>Set the available quantity for {products.length} selected products.</p>
      <ul className="inventory-bulk-products">{products.map(product => <li key={product.product_id}>
        {productName(product)} · {product.stock_code} ({product.stock_quantity})
      </li>)}</ul>
      <p className="inventory-input-label">New quantity</p>
      <QuantityInput label="New quantity" value={quantity} onChange={setQuantity} disabled={saving}/>
      <label className="inventory-reason">Reason (optional)
        <textarea rows="2" maxLength={500} value={reason} disabled={saving}
          onChange={event => setReason(event.target.value)}/>
      </label>
      {feedback?.error && <p className="field-error" role="alert">{feedback.message}</p>}
      <div className="modal-actions">
        <button type="button" className="button secondary" onClick={onClose} disabled={saving}>Cancel</button>
        <button className="button primary" disabled={saving || !changed.length}>{saving ? 'Saving…' : 'Apply changes'}</button>
      </div>
    </form>
  </Modal>;
}

export default function Inventory() {
  const { api } = useApp();
  const initial = useLocation().state;
  const [query, setQuery] = useState(initial?.product ? productName(initial.product) : '');
  const [search, setSearch] = useState('');
  const [selectedProduct, setSelectedProduct] = useState(initial?.product || null);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [managed, setManaged] = useState(null);
  const [operationalStatus, setOperationalStatus] = useState('');
  const [stockStatus, setStockStatus] = useState(initial?.stockStatus || '');
  const [ordering, setOrdering] = useState('');
  const [selected, setSelected] = useState([]);
  const [bulkProducts, setBulkProducts] = useState(null);
  const [historyProduct, setHistoryProduct] = useState(null);
  const [feedback, setFeedback] = useState(null);
  const [saving, setSaving] = useState(null);
  const [exporting, setExporting] = useState(false);
  const pendingWrite = useRef(false);
  const selectAll = useRef(null);
  const [sort, direction] = ordering.split(':');
  const [summary, setSummary] = useState(null);
  const state = useResource('inventory', {
    page, pageSize, search, stockStatus, operationalStatus, sort, direction, productId: selectedProduct?.product_id,
  });
  const incompatible = state.data && (
    !overview.every(([key]) => Number.isInteger(state.data.summary?.[key])) ||
    state.data.items.some(row => row.stock_quantity != null && !Object.hasOwn(statuses, row.stock_status))
  );
  const data = incompatible ? null : state.data;
  const rows = data?.items ?? [];
  const eligible = data?.history_available ? rows.filter(row => row.stock_quantity != null) : [];
  const selectedProducts = eligible.filter(row => selected.includes(row.product_id));
  const allSelected = eligible.length > 0 && selectedProducts.length === eligible.length;
  const busy = saving !== null;

  useEffect(() => {
    if (data) setSummary(data.summary);
  }, [data]);

  useEffect(() => {
    if (selectAll.current) selectAll.current.indeterminate = !allSelected && selectedProducts.length > 0;
  }, [allSelected, selectedProducts.length, data]);

  useEffect(() => {
    if (!data || page <= Math.max(1, Math.ceil(data.total / pageSize))) return;
    setPage(Math.max(1, Math.ceil(data.total / pageSize)));
    setSelected([]);
  }, [data, page, pageSize]);

  useEffect(() => {
    if (!feedback || feedback.error) return;
    const timeout = setTimeout(() => setFeedback(null), 4500);
    return () => clearTimeout(timeout);
  }, [feedback]);

  function resetPage() {
    setPage(1);
    setSelected([]);
  }

  function applySearch(value) {
    setSearch(value.trim());
    setSelectedProduct(null);
    resetPage();
  }

  async function persist(key, operation, successMessage) {
    if (pendingWrite.current) return;
    pendingWrite.current = true;
    setSaving(key);
    setFeedback(null);
    try {
      const result = await operation();
      setBulkProducts(null);
      setManaged(null);
      setSelected([]);
      setFeedback({ message: successMessage(result) });
      state.retry();
    } catch (error) {
      setFeedback({ error: true, message: error.status === 409
        ? 'Stock changed since you opened this page. Review the refreshed quantities and try again.'
        : error.status === 503 ? 'Stock updates are currently unavailable. Contact your administrator if this continues.'
          : error.message });
      if (error.status === 409) {
        setManaged(null);
        setBulkProducts(null);
        setSelected([]);
        state.retry();
      }
    } finally {
      pendingWrite.current = false;
      setSaving(null);
    }
  }

  async function exportCsv() {
    setExporting(true);
    setFeedback(null);
    try {
      const blob = await api.exportInventory({ search, stockStatus, operationalStatus, sort, direction, productId: selectedProduct?.product_id });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'inventory.csv';
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      setFeedback({ error: true, message: error.message });
    } finally {
      setExporting(false);
    }
  }

  const showFeedback = feedback && (!(bulkProducts || managed) || !feedback.error);
  return <div className="inventory-page">
    <PageHeading title="Inventory" description="Monitor stock levels and adjust available quantities."
      action={<button type="button" className="button secondary" onClick={exportCsv}
        disabled={exporting || !data || query.trim() !== (selectedProduct ? productName(selectedProduct).trim() : search)}><Download size={16}/>
        {exporting ? 'Exporting…' : 'Export CSV'}</button>}/>
    <section className="inventory-overview" aria-label="Inventory overview">
      {overview.map(([key, label, Icon]) => <article key={key} className="panel inventory-stat">
        <span className={`inventory-stat-icon ${key}`}><Icon size={21}/></span>
        <div><p>{label}</p>{state.loading && !summary ? <span className="inventory-skeleton-value" aria-hidden="true"/>
          : <strong className={data || summary ? undefined : 'inventory-unavailable'}>
            {(data?.summary ?? summary)?.[key]?.toLocaleString() ?? 'Unavailable'}
          </strong>}</div>
      </article>)}
    </section>
    <section className="panel records-panel">
      <div className="inventory-toolbar">
        <SearchForm className="inventory-search" resource="inventory" label="Search by product name or SKU"
            placeholder="Search product name, SKU or ID" value={query} stockStatus={stockStatus} operationalStatus={operationalStatus}
            onChange={setQuery} onViewAll={applySearch} onSelect={product => {
              setQuery(productName(product));
              setSearch('');
              setSelectedProduct(product);
              resetPage();
            }} getMeta={product => product.stock_quantity == null ? 'Tracking unavailable'
              : `${product.stock_quantity.toLocaleString()} available · ${statuses[product.stock_status]?.label ?? 'Status unavailable'}`}/>
        <select aria-label="Stock status" value={stockStatus} onChange={event => {
          setStockStatus(event.target.value);
          resetPage();
        }}>
          <option value="">All Products</option>
          {Object.entries(statuses).map(([key, status]) => <option key={key} value={key}>{status.label}</option>)}
        </select>
        <select aria-label="Inventory activity" value={operationalStatus} onChange={event => {
          setOperationalStatus(event.target.value); resetPage();
        }}>
          <option value="">All activity</option>
          {Object.entries(operationalLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
        <select aria-label="Sort inventory" value={ordering} onChange={event => {
          setOrdering(event.target.value);
          resetPage();
        }}>
          <option value="">Catalog order</option>
          <option value="description:asc">Product name</option>
          <option value="stock_quantity:asc">Quantity: low to high</option>
          <option value="stock_quantity:desc">Quantity: high to low</option>
        </select>
        <button type="button" className="button secondary" disabled={!query && !search && !selectedProduct && !stockStatus && !operationalStatus && !ordering}
          onClick={() => {
            setQuery('');
            applySearch('');
            setStockStatus(''); setOperationalStatus('');
            setOrdering('');
          }}>Clear filters</button>
      </div>
      <InventoryLoadState state={incompatible
        ? { ...state, error: 'Inventory status and totals could not be loaded. Contact your administrator if retrying doesn’t help.' }
        : state} filtered={Boolean(search || selectedProduct || stockStatus || operationalStatus || ordering)}>{data && <>
        <div className="inventory-result-bar">
          <span>{data.total.toLocaleString()} {data.total === 1 ? 'product' : 'products'}</span>
          {data.history_available ? <button type="button" className="button secondary"
            disabled={busy || !selectedProducts.length} onClick={() => {
              setFeedback(null);
              setBulkProducts(selectedProducts);
            }}>Bulk update{selectedProducts.length ? ` (${selectedProducts.length})` : ''}</button>
            : <small>Bulk updates and adjustment history are currently unavailable.</small>}
        </div>
        {rows.length ? <div className="table-scroll inventory-table-scroll" role="region" aria-label="Inventory table" tabIndex={0}>
          <table aria-label="Inventory stock">
            <thead><tr>
              <th scope="col"><input type="checkbox" ref={selectAll} aria-label="Select all products on this page"
                checked={allSelected} disabled={busy || !eligible.length}
                onChange={() => setSelected(allSelected ? [] : eligible.map(row => row.product_id))}/></th>
              <th scope="col">Product / SKU</th><th scope="col">Available qty.</th><th scope="col">Stock status</th>
              <th scope="col">Adjust quantity</th><th scope="col">Last updated</th><th scope="col">Actions</th>
            </tr></thead>
            <tbody>{rows.map(product => <StockRow key={`${product.product_id}:${product.stock_quantity}`}
              product={product} selected={selected.includes(product.product_id)} busy={busy}
              saving={saving === product.product_id} historyAvailable={data.history_available}
              manage={product => { setFeedback(null); setManaged(product); }} showHistory={setHistoryProduct} onSelect={() => setSelected(current => current.includes(product.product_id)
                ? current.filter(id => id !== product.product_id) : [...current, product.product_id])}
              save={(row, quantity, reason) => persist(row.product_id,
                () => api.updateStock(row.product_id, row.stock_quantity, quantity, reason),
                () => `Stock saved for ${row.stock_code}.`)}/>)}</tbody>
          </table>
        </div> : data.summary?.total === 0
          ? <Empty title="Inventory is empty">There are no products in the catalog yet.</Empty>
          : <Empty title="No matching products">Try a different search or clear the filters.</Empty>}
        <div className="inventory-footer">
          <label>Rows per page <select value={pageSize} onChange={event => {
            setPageSize(Number(event.target.value));
            resetPage();
          }}>{[10, 25, 50].map(size => <option key={size} value={size}>{size}</option>)}</select></label>
          <Pagination page={page} total={data.total} size={pageSize} onPage={next => {
            setSelected([]);
            setPage(next);
          }}/>
        </div>
      </>}</InventoryLoadState>
    </section>
    {showFeedback && <div className={`inventory-toast ${feedback.error ? 'is-error' : ''}`}
      role={feedback.error ? 'alert' : 'status'}>
      {feedback.message}<button type="button" onClick={() => setFeedback(null)} aria-label="Dismiss notification">×</button>
    </div>}
    {managed && <InventoryManagementDialog product={managed} writesAvailable={data?.stock_writes_available}
      availability={statuses[managed.stock_status]?.label} busy={busy} feedback={feedback}
      onClose={() => { setManaged(null); setFeedback(null); }}
      onSave={body => persist('manage', () => api.manageInventory(managed.product_id, body),
        () => `Inventory updated for ${managed.stock_code}.`)}/>}
    {historyProduct && <HistoryDialog product={historyProduct} onClose={() => setHistoryProduct(null)}/>}
    {bulkProducts && <BulkDialog products={bulkProducts} saving={saving === 'bulk'} feedback={feedback}
      onClose={() => { setBulkProducts(null); setFeedback(null); }}
      onSave={items => persist('bulk', () => api.updateStockBulk(items),
        result => `Stock saved for ${result.updated} products.`)}/>}
  </div>;
}
