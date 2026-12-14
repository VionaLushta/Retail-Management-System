import React from 'react';
import { Link, Navigate, useNavigate } from 'react-router-dom';
import { Truck } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { useResource } from '../hooks/useResource';
import { Empty, Pagination, ResourceState } from '../components/UI';
import { invoiceMoney, statusLabel } from '../services/invoice-presentation';
import InvoiceDocuments from './InvoiceDocuments';
import './CourierDashboard.css';

function Deliveries() {
  const [page, setPage] = React.useState(1);
  const state = useResource('courier/deliveries', { page });
  return <section>
    <header className="courier-intro"><Truck size={26}/><div><h1>My deliveries</h1>
      <p>Delivery addresses, invoices and amounts to collect.</p></div></header>
    <ResourceState state={state}>{state.data && (state.data.items.length ? <>
      <div className="courier-grid">{state.data.items.map(row => <article className="panel courier-card" key={row.order_id}>
        <header><h2>Order #{row.order_id}</h2><span>{statusLabel(row.status.replaceAll('_', ' '))}</span></header>
        <address>{row.address}<br/>{[row.city,row.postal_code,row.country].filter(Boolean).join(', ')}</address>
        <dl><dt>Cash to collect</dt>
          <dd>{row.cash_due == null ? 'No cash to collect' : invoiceMoney(row.cash_due,row.currency)}</dd></dl>
        <Link className="button secondary" to={'/courier/invoices/' + row.order_id}>View invoice</Link>
      </article>)}</div>
      <Pagination page={page} total={state.data.total} onPage={setPage}/>
    </> : <Empty title="No deliveries assigned"/>)}</ResourceState>
  </section>;
}

export default function CourierDashboard({ invoice = false }) {
  const { user, demo, loading, logout } = useApp();
  const navigate = useNavigate();
  const [error, setError] = React.useState('');
  if (loading) return <p role="status">Checking your session…</p>;
  if (!user) return <Navigate to="/login/courier" replace/>;
  if (demo || user.role !== 'courier') return <Navigate to="/unauthorized" replace/>;
  return <div className="courier-shell">
    <header className="courier-header">
      <Link to="/courier" className="brand"><span className="brand-mark">r.</span>retail<span className="brand-light">studio</span></Link>
      <nav aria-label="Courier navigation"><Link to="/courier">My deliveries</Link>
        <button className="text-link" onClick={async () => {
          try { await logout(); navigate('/login/courier'); }
          catch { setError('Sign-out was not confirmed. Try again.'); }
        }}>Sign out</button></nav>
    </header>
    <main id="main-content" className="courier-main">
      {error && <p role="alert">{error}</p>}
      {invoice ? <InvoiceDocuments courier/> : <Deliveries/>}
    </main>
  </div>;
}
