import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Modal } from '../components/UI';
import { useApp } from '../contexts/AppContext';
import { money, pence } from '../services/policy';
import ProductDialog from './ProductDialog';
import './product-management.css';

const localDate = value => {
  if (!value) return '';
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
};
const dateInput = value => value ? new Date(value).toISOString() : null;

function PricingFields({ data, api, id, onSaved }) {
  const { product, history } = data;
  const [kind, setKind] = useState(product.promotion_kind ?? '');
  const [regular, setRegular] = useState(String(product.unit_price));
  const [value, setValue] = useState(product.promotion_value ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  let final;
  if (/^\d+(\.\d{1,2})?$/.test(regular) && (!kind || /^\d+(\.\d{1,2})?$/.test(String(value)))) {
    const price = BigInt(pence(regular));
    const amount = BigInt(kind ? pence(value) : 0);
    final = kind === 'percent' ? (price * (10000n - amount) + 5000n) / 10000n
      : kind === 'fixed' ? price - amount : kind === 'price' ? amount : price;
    if (final <= 0n || (kind && final >= price)) final = undefined;
  }
  async function submit(event) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const metadata = {
      name: fields.get('name'), category: fields.get('category'), subcategory: fields.get('subcategory'),
      visibility: fields.get('visibility'), featured: fields.has('featured'), promotion_enabled: fields.has('promotionEnabled'),
      low_stock_threshold: Number(fields.get('threshold')),
      scheduled_price: fields.get('scheduledPrice') || null, price_starts_at: dateInput(fields.get('priceStarts')),
      images: fields.get('images').split(/\r?\n/).map(url => url.trim()).filter(Boolean),
    };
    setError(''); setBusy(true);
    try {
      await api.saveProductPricing(id, { expected_revision: product.catalog_revision, regular_price: regular,
        promotion: kind ? { kind, value, starts_at: dateInput(fields.get('starts')), ends_at: dateInput(fields.get('ends')) } : null,
        reason: fields.get('reason'), metadata, details: fields.get('sku')
          ? { stock_code: fields.get('sku'), description: fields.get('description') } : null });
      onSaved('Pricing saved.');
    } catch (failure) {
      setError(failure.status === 412 ? 'Another administrator changed this product. Reopen this form to reload the price.' : failure.message);
    } finally { setBusy(false); }
  }
  return <>
    <form onSubmit={submit}>
      <fieldset disabled={busy}>
        <details><summary>Catalog details and visibility</summary>
          <div className="form-grid">
            {product.stock_code && <label>Stock code / SKU<input name="sku" maxLength={60} required defaultValue={product.stock_code}/></label>}
            {product.stock_code && <label>Description<textarea name="description" maxLength={500} required defaultValue={product.description || ''}/></label>}
            <label>Product name<input name="name" maxLength={100} defaultValue={product.catalog_metadata?.name}/></label>
            <label>Category<input name="category" maxLength={100} defaultValue={product.catalog_metadata?.category}/></label>
            <label>Subcategory<input name="subcategory" maxLength={100} defaultValue={product.catalog_metadata?.subcategory}/></label>
            <label>Catalog visibility<select name="visibility" defaultValue={product.is_active ? 'active' :
              (['draft','archived'].includes(product.catalog_metadata?.visibility) ? product.catalog_metadata.visibility : 'inactive')}>
              <option value="active">Active</option><option value="inactive">Inactive</option><option value="draft">Draft</option><option value="archived">Archived</option>
            </select></label>
            <label>Low-stock threshold<input name="threshold" type="number" min="0" max="1000000" step="1" required defaultValue={product.catalog_metadata?.low_stock_threshold ?? 5}/></label>
            <label><input type="checkbox" name="featured" defaultChecked={product.catalog_metadata?.featured}/> Featured product</label>
          </div>
          <div className="form-grid">
            <label>Future regular price (GBP)<input name="scheduledPrice" type="number" min="0.01" max="9999999999.99" step="0.01" defaultValue={product.catalog_metadata?.scheduled_price}/></label>
            <label>Future price starts (local time)<input name="priceStarts" type="datetime-local" defaultValue={localDate(product.catalog_metadata?.price_starts_at)}/></label>
          </div>
          <label>HTTPS image URLs, one per line<textarea name="images" maxLength={3010} defaultValue={product.catalog_metadata?.images?.join('\n')}/></label>
        </details>
        <label>Regular price (GBP)<input type="number" min="0.01" max="9999999999.99" step="0.01" required value={regular} onChange={event => setRegular(event.target.value)}/></label>
        <label>Promotion type<select value={kind} onChange={event => setKind(event.target.value)}><option value="">No promotion</option><option value="percent">Percentage</option><option value="fixed">Fixed amount</option><option value="price">Custom sale price</option></select></label>
        <label><input type="checkbox" name="promotionEnabled" defaultChecked={product.catalog_metadata?.promotion_enabled !== false}/> Enable promotion</label>
        {kind && <div className="form-grid"><label>{kind === 'percent' ? 'Discount percent' : 'Amount (GBP)'}<input type="number" min="0.01" max={kind === 'percent' ? '99.99' : '9999999999.99'} step="0.01" required value={value} onChange={event => setValue(event.target.value)}/></label>
          <label>Starts (local time)<input type="datetime-local" name="starts" defaultValue={localDate(product.promotion_starts_at)}/></label>
          <label>Ends (local time)<input type="datetime-local" name="ends" defaultValue={localDate(product.promotion_ends_at)}/></label></div>}
        <p>Price during promotion <strong>{final === undefined ? 'Enter a valid price and discount' : money(Number(final) / 100)}</strong></p>
        <label>Reason<textarea name="reason" maxLength={300} required/></label>
        <button className="button primary" disabled={final === undefined}>Save pricing</button>
      </fieldset>
    </form>
    {error && <p role="alert" className="field-error">{error}</p>}
    <details><summary>Price history</summary>{history.length ? <ul>{history.map(entry => <li key={entry.id}>
      <strong>{entry.reason}</strong><br/>
      <small>{entry.actor_id ? 'Staff #' + entry.actor_id : 'Database'} ? {new Date(entry.changed_at).toLocaleString()}</small>
      <details><summary>Changed fields</summary><dl>{Object.entries(entry.current)
        .filter(([key, value]) => JSON.stringify(entry.previous[key]) !== JSON.stringify(value))
        .map(([key,value]) => <div key={key}><dt>{key.replaceAll('_',' ')}</dt>
          <dd>{JSON.stringify(entry.previous[key] ?? null)} ? {JSON.stringify(value)}</dd></div>)}</dl></details>
      {entry.previous.unit_price != null && <button type="button" className="text-link" onClick={() => setRegular(String(entry.previous.unit_price))}>Use previous regular price</button>}
    </li>)}</ul> : <p>No pricing changes recorded yet.</p>}</details>
  </>;
}

export function PricingDialog({ id, onClose, onSaved }) {
  const { api } = useApp();
  const [state, setState] = useState({});
  useEffect(() => {
    const controller = new AbortController();
    api.productPricing(id, controller.signal).then(data => { if (!controller.signal.aborted) setState({ data }); })
      .catch(error => { if (!controller.signal.aborted) setState({ error: error.status === 503 || error.status === 404 ? 'Pricing management requires migration 013 and the updated API.' : error.message }); });
    return () => controller.abort();
  }, [api, id]);
  return <Modal title="Price and promotion" onClose={onClose}>
    {state.error ? <p role="alert">{state.error}</p> : state.data ? <PricingFields data={state.data} api={api} id={id} onSaved={onSaved}/> : <p role="status">Loading pricing…</p>}
  </Modal>;
}

function ProductStockDialog({ row, onClose, onSaved }) {
  const { api } = useApp();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function submit(event) {
    event.preventDefault();
    const quantity = Number(new FormData(event.currentTarget).get('quantity'));
    setBusy(true); setError('');
    try {
      await api.updateStock(row.product_id, row.stock_quantity, quantity);
      onSaved('Stock updated.');
    } catch (failure) {
      setError(failure.status === 409 ? 'Stock changed. Reopen this form to refresh the quantity.' : failure.message);
    } finally { setBusy(false); }
  }
  return <Modal title={'Manage stock for ' + row.stock_code} onClose={onClose}>
    <form onSubmit={submit}><fieldset disabled={busy}>
      <label>Available stock<input name="quantity" type="number" min="0" max="1000000" step="1" required defaultValue={row.stock_quantity}/></label>
      {error && <p role="alert">{error}</p>}
      <button className="button primary">Save stock</button>
    </fieldset></form>
  </Modal>;
}

export function ProductActions({ row, onSaved }) {
  const { api } = useApp();
  const [dialog, setDialog] = useState(null);
  const [error, setError] = useState('');
  async function open(mode) {
    setError('');
    if (mode === 'pricing' || mode === 'stock') { setDialog({ mode }); return; }
    try { setDialog({ mode, product: await api.detail('products', row.product_id) }); }
    catch (failure) { setError(failure.message); }
  }
  const close = () => setDialog(null);
  const saved = message => { close(); onSaved(message); };
  return <>
    <details className="product-actions"><summary aria-label={'Actions for ' + row.stock_code}>Actions</summary>
      <div><Link to={'/app/products/' + row.product_id}>View product</Link>
      <button type="button" onClick={() => open('edit')}>Edit product</button>
      <button type="button" onClick={() => open('pricing')}>Price and promotion</button>
      <button type="button" onClick={() => open('status')}>{row.is_active ? 'Deactivate' : 'Activate'}</button>
      {row.stock_quantity == null ? <Link to={'/app/inventory?search=' + encodeURIComponent(row.stock_code)}>Manage stock</Link>
        : <button type="button" onClick={() => open('stock')}>Manage stock</button>}
      {row.is_active && <Link to={'/app/products/' + row.product_id + '/preview'} target="_blank" rel="noreferrer">Storefront preview</Link>}</div>
    </details>
    {error && <p role="alert">{error}</p>}
    {dialog?.mode === 'stock' && <ProductStockDialog row={row} onClose={close} onSaved={saved}/>}
    {dialog?.mode === 'pricing' && <PricingDialog id={row.product_id} onClose={close} onSaved={saved}/>}
    {dialog?.product && <ProductDialog mode={dialog.mode} product={dialog.product} onClose={close} onSaved={(_, message) => saved(message)}/>}
  </>;
}

export function BulkPromotions({ selected, close, onSaved }) {
  const { api } = useApp();
  const [mode, setMode] = useState('apply');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function submit(event) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    setBusy(true); setError('');
    try {
      const products = await Promise.all(selected.map(async id => {
        const current = await api.detail('products', id);
        return { product_id: id, expected_revision: current.catalog_revision };
      }));
      const result = await api.bulkProductPricing({ products, selection_category: fields.get('selectionCategory') || '', percent: mode === 'apply' ? fields.get('percent') : null, action: ['apply','remove'].includes(mode) ? 'promotion' : mode, category: fields.get('category') || '', reason: fields.get('reason') });
      onSaved(result.updated + ' products updated.');
    } catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  const selectionTitle = selected.length ? 'Confirm changes for ' + selected.length + ' products' : 'Confirm category promotion change';
  return <Modal title={selectionTitle} onClose={close}>
    <form onSubmit={submit}><fieldset disabled={busy}>
      {!selected.length && <label>Target category<input name="selectionCategory" required maxLength={100}/></label>}
      <label>Action<select value={mode} onChange={event => setMode(event.target.value)}><option value="apply">Apply percentage discount</option><option value="remove">Remove discounts</option>{selected.length > 0 && <><option value="active">Activate or restore</option><option value="inactive">Deactivate</option><option value="archived">Archive</option><option value="category">Change category</option></>}</select></label>
      {mode === 'apply' && <label>Discount percent<input name="percent" type="number" required min="0.01" max="99.99" step="0.01"/></label>}
      {mode === 'category' && <label>Category<input name="category" maxLength={100} required/></label>}
      <label>Reason<textarea name="reason" required maxLength={300}/></label>
      {error && <p role="alert">{error}</p>}
      <button className="button primary">Confirm changes</button>
    </fieldset></form>
  </Modal>;
}


export function ProductSummary({ revision }) {
  const { api } = useApp();
  const [state, setState] = useState({});
  useEffect(() => {
    if (!api.productSummary) return;
    const controller = new AbortController();
    api.productSummary(controller.signal).then(data => {
      if (!controller.signal.aborted) setState({ data });
    }).catch(error => {
      if (!controller.signal.aborted) setState({ error: error.message });
    });
    return () => controller.abort();
  }, [api, revision]);
  if (!api.productSummary) return null;
  if (state.error) return <p role="alert">Product totals are unavailable.</p>;
  if (!Object.hasOwn(state.data ?? {}, 'total')) return <p role="status">Loading product totals?</p>;
  return <dl className="product-summary">
    {Object.entries({ total: 'All products', active: 'Active', inactive: 'Inactive', sale: 'On sale', low_stock: 'Low stock', out_of_stock: 'Out of stock' }).map(([key, label]) =>
      <div key={key}><dt>{label}</dt><dd>{state.data[key]}</dd></div>)}
  </dl>;
}


export async function exportSelectedProducts(api, selected, visibleRows) {
  const rows = await Promise.all(selected.map(id => visibleRows.find(row => row.product_id === id) ??
    api.detail('products', id)));
  const csvCell = value => {
    const text = String(value ?? '');
    return '"' + (/^\s*[=+@-]|^[\t\r\n]/.test(text) ? "'" + text : text).replaceAll('"', '""') + '"';
  };
  const data = [['Stock code','Product','Category','Regular price','Active'],
    ...rows.map(row => [row.stock_code, row.catalog_metadata?.name || row.description, row.catalog_metadata?.category,
      row.regular_price ?? row.current_price, row.is_active])];
  const url = URL.createObjectURL(new Blob([data.map(row => row.map(csvCell).join(',')).join('\r\n')], { type: 'text/csv;charset=utf-8' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'retail-products.csv';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
