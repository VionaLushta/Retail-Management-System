import React, { useEffect, useState } from 'react';
import { ArrowRight, Bell, LockKeyhole, MessageSquare, RefreshCw, UserRound } from 'lucide-react';
import { Link, useSearchParams } from 'react-router-dom';
import { useApp } from '../../contexts/AppContext';
import { Activity, CashSummary, Summary } from './Summary';
import { DeliveryMap, Network } from './Network';
import { Orders, Shipments } from './Records';
import { destination, EmptyState, Filters, Pager, Panel, recipient, stages, State } from './ui';

export const sections = {
  overview: ['Overview', 'Monitor order intake, dispatch, delivery and cash collection.'],
  orders: ['Incoming Orders', 'Review orders and assign couriers with Kosovo coverage.'],
  shipments: ['All Shipments', 'Track shipment status, view delivery details and manage dispatch.'],
  couriers: ['Courier Companies', 'Manage the registered companies in your delivery network.'],
  zones: ['Coverage Zones', 'Review courier coverage across all 38 municipalities of Kosovo.'],
  map: ['Delivery Map', 'Review saved delivery destinations and find municipality coverage.'],
  payments: ['Payment Collection', 'Reconcile cash on delivery and review card-on-delivery shipments.'],
  failed: ['Failed Deliveries', 'Review delivery problems and return failed shipments to the delivery queue.'],
  returns: ['Returns', 'Review returned shipments and their recorded reasons.'],
  reports: ['Reports', 'Explore and export the current logistics summary.'],
  activity: ['Activity Log', 'Review the status history recorded on shipments.'],
  messages: ['Messages', 'Internal conversations between logistics and administration.'],
  settings: ['Account Settings', 'Review your profile and manage account security.'],
};

const resources = {
  overview: 'overview', reports: 'overview', orders: 'orders', couriers: 'couriers', zones: 'couriers',
  shipments: 'shipments', map: 'shipments', payments: 'shipments', failed: 'shipments', returns: 'shipments', activity: 'shipments',
};

const dateValue = row => Date.parse(row.created_at || row.history?.[0]?.at || '') || 0;
const sorters = {
  default: () => 0,
  oldest: (a, b) => dateValue(a) - dateValue(b),
  newest: (a, b) => dateValue(b) - dateValue(a),
  destination: (a, b) => (a.municipality || a.city || '').localeCompare(b.municipality || b.city || ''),
};

export default function LogisticsSection({ section }) {
  const { api, user } = useApp();
  const [page, setPage] = useState(1);
  const [params, setParams] = useSearchParams();
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState('default');
  const [localFilter, setLocalFilter] = useState('');
  const [state, setState] = useState({ loading: true });
  const [revision, refresh] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const resource = resources[section];
  const paginated = ['orders', 'shipments'].includes(resource);
  const activeStatus = Object.hasOwn(stages, params.get('status')) ? params.get('status') : '';
  const status = ({ failed: 'failed', returns: 'returned', shipments: activeStatus })[section] || '';
  const reload = () => refresh(value => value + 1);
  useEffect(() => {
    if (!resource) return;
    const controller = new AbortController();
    const options = paginated ? { page } : {};
    if (status) options.status = status;
    setState(previous => ({ ...previous, loading: true, error: '' }));
    Promise.all([
      api.logisticsList(resource, options, controller.signal),
      section === 'payments' ? api.logisticsList('overview', {}, controller.signal).catch(() => null) : null,
      section === 'map' ? api.logisticsList('couriers', {}, controller.signal).catch(() => null) : null,
    ]).then(([data, summary, coverage]) => {
      if (!controller.signal.aborted) setState({ data, summary, coverage });
    }).catch(failure => {
      if (!controller.signal.aborted) setState({ error: failure.status === 503
        ? 'The logistics service is unavailable. Try again or ask your administrator to verify the logistics database.' : failure.message });
    });
    return () => controller.abort();
  }, [api, page, paginated, resource, revision, section, status]);

  useEffect(() => {
    if (!message) return;
    const timer = setTimeout(() => setMessage(''), 5000);
    return () => clearTimeout(timer);
  }, [message]);

  async function mutate(operation, body, id, onSuccess) {
    if (busy) return;
    setBusy(true);
    setError('');
    setMessage('');
    try {
      await api.logisticsSave(operation, body, id);
      onSuccess?.();
      setMessage({ couriers: 'Courier company added.', zones: 'Coverage zone added.', confirm: 'Order confirmed.',
        register: 'Shipment registered.', update: 'Shipment updated.' }[operation]);
      reload();
    } catch (failure) {
      setError(failure.status === 409 ? 'This change conflicts with an existing record, order status, or courier coverage. Verify the details and try again.' : failure.message);
    } finally {
      setBusy(false);
    }
  }

  const [title, description] = sections[section];
  const term = query.trim().toLowerCase();
  const pageRows = paginated ? state.data?.slice(0, 25) ?? [] : [];
  const rows = pageRows.filter(row => {
    if (section === 'activity') return true;
    if (localFilter && section === 'orders' && row.status !== localFilter) return false;
    if (localFilter && section === 'payments' && (['cash', 'card'].includes(localFilter) ? row.payment_method !== localFilter : row.payment_method !== 'cash' || row.collection_status !== localFilter)) return false;
    return [row.order_id, row.tracking_code, row.municipality, destination(row), recipient(row), row.courier].some(value =>
      String(value ?? '').toLowerCase().includes(term));
  }).sort(sorters[sort]);

  return <div className="lg-stack">
    <div className="lg-page-head"><div><h1>{title}</h1><p>{description}</p></div>{resource &&
      <button className="lg-button secondary" onClick={reload} disabled={state.loading || busy}><RefreshCw size={16}/> Refresh</button>}</div>
    {error && <p className="lg-error" role="alert">{error}</p>}
    {message && <div className="lg-toast" role="status">{message}<button className="lg-button secondary compact" onClick={() => setMessage('')}>Dismiss</button></div>}
    {section === 'settings' && <div className="lg-dashboard-grid">
      <Panel title="Profile"><div className="lg-settings-row"><UserRound size={20}/><div><strong>{user.first_name} {user.last_name}</strong><p>{user.email}</p></div></div></Panel>
      <Panel title="Security"><div className="lg-settings-row"><LockKeyhole size={20}/><Link className="lg-text-link" to="/change-password">Change password <ArrowRight size={15}/></Link></div></Panel>
      <Panel title="Notification preferences"><EmptyState title="Preferences unavailable" icon={Bell}>Staff notification preferences require a backend integration.</EmptyState></Panel>
    </div>}
    {section === 'messages' && <Panel><EmptyState title="Internal messaging is unavailable" icon={MessageSquare}>A staff conversation service is required for messages and unread counts. Customer delivery notifications use a separate integration.</EmptyState></Panel>}
    {resource && <State state={state} retry={reload}>
      {(section === 'overview' || section === 'reports') && state.data && <Summary summary={state.data} reports={section === 'reports'} api={api} revision={revision}/>}
      {resource === 'couriers' && state.data && <Network data={state.data} section={section} busy={busy} mutate={mutate} query={query} setQuery={setQuery}/>}
      {paginated && <>
        {section === 'payments' && (state.summary ? <CashSummary summary={state.summary}/> : <p className="lg-muted">Cash totals are temporarily unavailable.</p>)}
        <Filters query={query} onQuery={setQuery} placeholder={section === 'activity' ? 'Search events on this page' : 'Search this page'}>
          {section === 'shipments' && <label>Status<select aria-label="Status" value={activeStatus} onChange={event => { setParams(event.target.value ? { status: event.target.value } : {}); setPage(1); }}>
            <option value="">All statuses</option>{Object.entries(stages).map(([key, name]) => <option value={key} key={key}>{name}</option>)}</select></label>}
          {['orders', 'payments', 'activity'].includes(section) && <label>{section === 'payments' ? 'Collection' : 'Status'}<select aria-label={section === 'payments' ? 'Collection' : 'Status'} value={localFilter} onChange={event => setLocalFilter(event.target.value)}>
            <option value="">All</option>{Object.entries(section === 'orders' ? { pending: 'Pending', confirmed: 'Confirmed', processing: 'Processing' } :
              section === 'payments' ? { cash: 'Cash on delivery', card: 'Card on delivery', collected: 'Cash collected', pending: 'Cash pending', failed: 'Collection failed' } : stages).map(([key, name]) =>
              <option value={key} key={key}>{name}</option>)}</select></label>}
          {section !== 'activity' && <label>Sort<select value={sort} onChange={event => setSort(event.target.value)}><option value="default">API order</option><option value="newest">Newest on page</option><option value="oldest">Oldest on page</option><option value="destination">Destination A–Z</option></select></label>}
        </Filters>
        {section === 'map' ? <DeliveryMap rows={rows} coverage={state.coverage}/> : section === 'activity' ? <Activity rows={rows} query={term} status={localFilter}/> :
          <Panel>{section === 'orders' ? <Orders rows={rows} busy={busy} mutate={mutate} error={error}/> : <Shipments rows={rows} section={section} busy={busy} mutate={mutate} error={error}/>}</Panel>}
        <Pager page={page} hasNext={(state.data?.length ?? 0) > 25 && page < 100000} onPage={setPage} count={rows.length}/>
        {section === 'orders' && <p className="lg-muted">Recipient and street details become available in the shipment record.</p>}
        {section === 'failed' && <p className="lg-muted">Use “Out for delivery” to retry a shipment. Scheduled delivery appointments require a scheduling service.</p>}
        {section === 'returns' && <p className="lg-muted">This view shows shipments marked returned. Customer return requests and approvals require a returns service.</p>}
      </>}
    </State>}
  </div>;
}
