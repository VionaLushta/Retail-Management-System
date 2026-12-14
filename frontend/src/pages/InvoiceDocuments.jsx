import React, { useState } from 'react';
import { flushSync } from 'react-dom';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { Download, Printer } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { useResource } from '../hooks/useResource';
import { Empty, PageHeading, Pagination, ResourceState } from '../components/UI';
import { invoiceMoney, invoicePresentation, statusLabel } from '../services/invoice-presentation';
import './InvoiceDocuments.css';

const pageSize = 12;
const sortOptions = [
  ['invoice_date', 'Date'], ['invoice_no', 'Invoice number'], ['order_id', 'Order number'],
  ['customer_name', 'Customer'], ['total', 'Total'], ['currency', 'Currency'], ['order_status', 'Order status'],
];

function InvoiceList({ own }) {
  const { user } = useApp();
  const [query] = useSearchParams();
  const [page, setPage] = useState(1);
  const [filters, setFilters] = useState({});
  const orderId = own ? query.get('order') ?? '' : '';
  const state = useResource(own ? 'my/invoice-documents' : 'invoice-documents', { page, ...filters, orderId });
  const restricted = user?.role === 'payment_admin';
  function apply(event) {
    event.preventDefault();
    setFilters(Object.fromEntries(new FormData(event.currentTarget)));
    setPage(1);
  }
  return <section className={own ? 'store-section' : 'invoice-workspace'}>
    <PageHeading title={own ? 'My invoices' : 'Invoices'} action={orderId && <Link to="/store/invoices">View all invoices</Link>}/>
    {!own && <form className="panel invoice-filters" onSubmit={apply}>
      <label>Search<input type="search" name="search" maxLength={120}
        placeholder={restricted ? 'Invoice or order number' : 'Invoice, order or customer'}/></label>
      <label>From<input type="date" name="start"/></label>
      <label>Through<input type="date" name="end"/></label>
      <label>Order status<select name="orderStatus">
        <option value="">All statuses</option>
        {['pending','confirmed','processing','shipped','delivered','cancelled'].map(status =>
          <option key={status} value={status}>{statusLabel(status)}</option>)}
      </select></label>
      <label>Sort by<select name="sort">
        {sortOptions.filter(([key]) => !restricted || key !== 'customer_name').map(([key,label]) =>
          <option key={key} value={key}>{label}</option>)}
      </select></label>
      <label>Direction<select name="direction"><option value="desc">Descending</option><option value="asc">Ascending</option></select></label>
      <button className="button primary">Apply filters</button>
    </form>}
    <ResourceState state={state}>{state.data && (state.data.items.length ? <>
      <div className="panel invoice-scroll" tabIndex={0} role="region" aria-label="Invoice results">
        <table className="invoice-table">
          <thead><tr><th>Invoice</th><th>Order</th>{!own && !restricted && <th>Customer</th>}
            <th>Date</th><th>Total</th><th>Currency</th><th>Order status</th><th>Payment status</th><th>Actions</th></tr></thead>
          <tbody>{state.data.items.map(row => <tr key={row.invoice_id}>
            <th scope="row">{row.invoice_no}</th><td>{row.order_id ? '#' + row.order_id : '—'}</td>
            {!own && !restricted && <td>{row.customer_name || '—'}</td>}
            <td>{row.invoice_date.slice(0, 10)}</td><td>{invoiceMoney(row.total, row.currency)}</td><td>{row.currency}</td>
            <td>{statusLabel(row.order_status, 'Unavailable')}</td><td>{statusLabel(row.payment_status)}</td>
            <td><Link className="text-link" to={(own ? '/store/invoices/' : '/app/invoices/') + row.invoice_id}>View invoice</Link></td>
          </tr>)}</tbody>
        </table>
      </div>
      <Pagination page={page} total={state.data.total} size={pageSize} onPage={setPage}/>
    </> : <Empty title={orderId ? 'No invoice for this order' : 'No invoices found'}/>)}</ResourceState>
  </section>;
}

export function InvoiceSheet({ document }) {
  return <article className="invoice-sheet" aria-label="Billing document">
    <header className="invoice-heading">
      <div className="brand"><span className="brand-mark">r.</span>retail<span className="brand-light">studio</span></div>
      <h1>Invoice {document.number}</h1>
    </header>
    <dl className="invoice-meta">{document.metadata.map(([label,value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    {document.billing.length > 0 && <section className="invoice-billing"><h2>Bill to</h2>
      {document.billing.map((line,index) => <div key={index}>{line}</div>)}</section>}
    <div className="invoice-scroll">
      <table className="invoice-table invoice-lines">
        <thead><tr>{document.columns.map(label => <th scope="col" key={label}>{label}</th>)}</tr></thead>
        <tbody>{document.lines.map(({id,cells}) => <tr key={id}>{cells.map((value,index) => <td key={index}>{value}</td>)}</tr>)}</tbody>
      </table>
    </div>
    <div className="invoice-total"><span>Total</span><strong>{document.total}</strong></div>
    <p className="invoice-footnote">{document.notice}</p>
  </article>;
}

function InvoiceView({ own, courier, id }) {
  const { api } = useApp();
  const resource = courier ? 'courier/invoice' : own ? 'my/invoice-documents' : 'invoice-documents';
  const state = useResource(resource, { id });
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState('');
  const [refreshed, setRefreshed] = useState(null);
  const [accessLost, setAccessLost] = useState(false);
  const source = refreshed ?? state.data;
  const model = !accessLost && source && invoicePresentation(source);
  async function currentDocument() {
    try {
      const latest = await api.detail(resource, id);
      return latest;
    } catch (failure) {
      if ([401,403,404].includes(failure.status)) setAccessLost(true);
      throw failure;
    }
  }
  async function download() {
    setDownloading(true);
    setError('');
    try {
      const latest = await currentDocument();
      const { downloadInvoice } = await import('../services/invoice-pdf');
      await downloadInvoice(invoicePresentation(latest));
    } catch (failure) {
      setError(failure.status ? failure.message : 'The PDF could not be generated. Please try again.');
    } finally {
      setDownloading(false);
    }
  }
  async function print() {
    setError('');
    try {
      const latest = await currentDocument();
      flushSync(() => setRefreshed(latest));
      window.print();
    } catch (failure) {
      setError(failure.message);
    }
  }
  return <section className={own ? 'store-section invoice-detail' : 'invoice-detail'}>
    <nav className="invoice-actions" aria-label="Invoice actions">
      <Link to={courier ? '/courier' : own ? '/store/invoices' : '/app/invoices'}>{courier ? 'Back to deliveries' : 'Back to invoices'}</Link>
      {model && <>
        <button className="button secondary" disabled={downloading} onClick={download}><Download size={16}/> Download PDF</button>
        <button className="button secondary" onClick={print}><Printer size={16}/> Print invoice</button>
      </>}
    </nav>
    {error && <p role="alert">{error}</p>}
    <ResourceState state={state}>{model && <InvoiceSheet document={model}/>}</ResourceState>
  </section>;
}

export default function InvoiceDocuments({ own = false, courier = false }) {
  const { id } = useParams();
  const { demo } = useApp();
  if (demo) return <Empty title="Invoices require a live session"/>;
  return id ? <InvoiceView key={id} own={own} courier={courier} id={id}/> : <InvoiceList own={own}/>;
}
