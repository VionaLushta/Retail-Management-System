import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../contexts/AppContext';
import { PageHeading, Pagination, ResourceState } from '../components/UI';
import { useResource } from '../hooks/useResource';

export default function CourierAssignments() {
  const { api, user } = useApp();
  const [page, setPage] = useState(1);
  const state = useResource('logistics/courier-assignments', { page });
  const roster = useResource('logistics/courier-accounts');
  const [companies, setCompanies] = useState([]);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (user.role !== 'super_admin') return;
    const controller = new AbortController();
    api.logisticsList('couriers', {}, controller.signal)
      .then(data => setCompanies(data.couriers))
      .catch(() => { if (!controller.signal.aborted) setError('Unable to load courier companies.'); });
    return () => controller.abort();
  }, [api,user]);
  async function save(event, request) {
    event.preventDefault();
    setBusy(true); setError(''); setMessage('');
    try {
      await request(new FormData(event.currentTarget));
      setMessage('Assignment settings saved.');
      roster.retry(); state.retry();
    } catch (failure) {
      setError(failure.status === 409 ? 'Check the account, company and existing shipment assignments.' : failure.message);
    } finally { setBusy(false); }
  }
  return <section>
    <PageHeading title="Individual courier assignments" action={<Link to="/logistics-manager/shipments">Back to shipments</Link>}/>
    {message && <p role="status">{message}</p>}
    {error && <p role="alert">{error}</p>}
    <ResourceState state={roster}>
      {user.role === 'super_admin' && roster.data?.items.length > 0 && <section className="panel">
        <h2>Bind account to company</h2>
        <form className="invoice-filters" onSubmit={event => save(event, data => api.bindCourierCompany(data.get('user'),data.get('company')))}>
          <label>Courier account<select name="user" required defaultValue=""><option value="" disabled>Select a courier</option>
            {roster.data.items.map(row => <option key={row.user_id} value={row.user_id}>
              {row.first_name} {row.last_name} · {row.company || 'Unbound'}</option>)}
          </select></label>
          <label>Company<select name="company" required defaultValue=""><option value="" disabled>Select a company</option>
            {companies.map(row => <option key={row.courier_id} value={row.courier_id}>{row.name}</option>)}
          </select></label>
          <button className="button primary" disabled={busy}>Save company</button>
        </form>
      </section>}
    </ResourceState>
    <ResourceState state={state}>{state.data && <section className="panel">
      <h2>Shipments</h2>
      {state.data.items.map(row => <form className="invoice-filters" key={row.order_id + ':' + row.assigned_courier_user_id}
        onSubmit={event => save(event, data => api.assignIndividualCourier(row.order_id,data.get('courier') || null))}>
        <strong>#{row.order_id} · {row.company}</strong>
        <label>Courier for order #{row.order_id}
          <select name="courier" defaultValue={row.assigned_courier_user_id || ''}>
            <option value="">Unassigned</option>
            {(roster.data?.items ?? []).filter(account => account.courier_id === row.courier_id &&
              (!['delivered','returned'].includes(row.status) || account.user_id === row.assigned_courier_user_id))
              .map(account => <option key={account.user_id} value={account.user_id}>{account.first_name} {account.last_name}</option>)}
          </select>
        </label>
        <button className="button secondary" disabled={busy || !roster.data}>Save assignment</button>
      </form>)}
      {!state.data.items.length && <p>No shipments available.</p>}
      <Pagination page={page} total={state.data.total} onPage={setPage}/>
    </section>}</ResourceState>
  </section>;
}
