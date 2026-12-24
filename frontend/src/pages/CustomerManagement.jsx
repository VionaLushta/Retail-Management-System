import React, { useEffect, useId, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Badge, Modal, Pagination, ResourceState } from '../components/UI';
import { useApp } from '../contexts/AppContext';
import { money } from '../services/policy';

const fields = [
  ['first_name', 'First name', 100], ['last_name', 'Last name', 100],
  ['email', 'Email', 255, 'email'], ['phone', 'Phone', 30, 'tel'],
  ['country', 'Country', 100], ['city', 'City', 120], ['address', 'Address', 500],
];

export function CustomerDialog({ customer, onClose, onSaved }) {
  const { api } = useApp();
  const prefix = useId();
  const saving = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const inputs = customer ? fields : [['original_customer_id', 'Source ID', 40], ...fields];

  async function submit(event) {
    event.preventDefault();
    if (saving.current) return;
    const values = Object.fromEntries([...new FormData(event.currentTarget)].map(([key, value]) =>
      [key, value.trim() || null]));
    saving.current = true;
    setBusy(true);
    setError('');
    try {
      const saved = customer ? await api.updateCustomer(customer.customer_id, {
        ...values, expected_revision: customer.customer_revision,
      }) : await api.createCustomer(values);
      onSaved(saved);
    } catch (failure) {
      setError({
        409: 'This source ID already exists.',
        412: 'Another update changed this customer. Close and reopen before trying again.',
        422: 'Check the field formats. Provide both names or leave both blank.',
        503: 'Customer management is temporarily unavailable.',
      }[failure.status] || failure.message);
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }

  return <Modal title={customer ? 'Edit customer' : 'Create customer'}
    onClose={() => { if (!saving.current) onClose(); }}>
    <form onSubmit={submit}>
      <fieldset disabled={busy}>
        {!customer && <p>Provide both names or a source ID. This record will start without a linked account.</p>}
        {inputs.map(([name, label, length, type]) => <label key={name} htmlFor={prefix+name}>{label}
          <input id={prefix+name} name={name} type={type || 'text'} maxLength={length}
            defaultValue={customer?.[name] ?? ''}/>
        </label>)}
        <div className="modal-actions">
          <button type="button" className="button secondary" onClick={onClose}>Close</button>
          <button className="button primary">{busy ? 'Saving...' : 'Save customer'}</button>
        </div>
      </fieldset>
      {error && <p className="field-error" role="alert">{error}</p>}
    </form>
  </Modal>;
}

export function CustomerHistory({ id }) {
  const { api } = useApp();
  const [orderPage, setOrderPage] = useState(1);
  const [invoicePage, setInvoicePage] = useState(1);
  const [state, setState] = useState({ loading:true, data:null, error:null });
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setState({ loading:true, data:null, error:null });
    Promise.resolve().then(() => api.customerHistory(id, { orderPage, invoicePage, signal:controller.signal }))
      .then(data => { if (!controller.signal.aborted) setState({ loading:false, data, error:null }); })
      .catch(error => { if (!controller.signal.aborted) setState({ loading:false, data:null, error:error.message }); });
    return () => controller.abort();
  }, [api,id,orderPage,invoicePage,revision]);
  const { data } = state;
  return <section className="panel">
    <h2>Purchase history</h2>
    <ResourceState state={{ ...state, retry: () => setRevision(n => n+1) }}>{data && <>
      <dl>
        <dt>Recorded orders</dt><dd>{data.order_count}</dd>
        <dt>Recorded order value</dt><dd>{data.order_values_by_currency ? Object.entries(data.order_values_by_currency).map(([currency,value])=>money(value,currency)).join(' / ') || 'No orders' : money(data.recorded_order_value)}</dd>
        <dt>Last order</dt><dd>{data.last_order_at ? new Date(data.last_order_at).toLocaleString() : 'No orders'}</dd>
      </dl>
      <p className="muted">Recorded value includes all order statuses and does not indicate payment.</p>
      <h3>Orders</h3>
      {data.orders.items.length ? <ul>{data.orders.items.map(order => <li key={order.order_id}>
        <Link to={`/app/orders/${order.order_id}`}>Order #{order.order_id}</Link> · {new Date(order.created_at).toLocaleDateString()} · {money(order.total,order.currency)} · <Badge>{order.status}</Badge> · {order.payment_method}
        {order.items?.length > 0 && <ul>{order.items.map((item,index) => <li key={`${order.order_id}-${item.product_id ?? index}`}>
          {item.product_id ? <Link to={`/app/products/${item.product_id}`}>{item.description || item.stock_code || `Product #${item.product_id}`}</Link> : item.description || item.stock_code || 'Historical item'}
          {' · '}{item.quantity} × {money(item.unit_price,order.currency)}
        </li>)}</ul>}
      </li>)}</ul> : <p>No recorded orders.</p>}
      <Pagination page={orderPage} total={data.orders.total} onPage={setOrderPage}/>
      <h3>Invoices</h3>
      {data.invoices.items.length ? <ul>{data.invoices.items.map(invoice => <li key={invoice.invoice_id}>
        <Link to={`/app/invoices/${invoice.invoice_id}`}>{invoice.invoice_no}</Link>
        {' ? '}{new Date(invoice.invoice_date).toLocaleDateString()}{' ? '}{money(invoice.total)}
      </li>)}</ul> : <p>No linked invoices.</p>}
      <Pagination page={invoicePage} total={data.invoices.total} onPage={setInvoicePage}/>
    </>}</ResourceState>
  </section>;
}
