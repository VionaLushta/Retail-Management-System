import React, { useEffect, useState } from 'react';
import { ArrowRight, Bell, CheckCircle2, ClipboardList, LockKeyhole, PackageCheck, RefreshCw, UserRound } from 'lucide-react';
import { Link, useSearchParams } from 'react-router-dom';
import { useApp } from '../../contexts/AppContext';
import { Activity, CashSummary, Summary } from './Summary';
import { DeliveryMap, Network } from './Network';
import { ShipmentReceipt, Orders, Shipments } from './Records';
import { EmptyState, Filters, Pager, Panel, stages, State } from './ui';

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
  messages: ['Messages'],
  notifications: ['Notifications'],
  settings: ['Account Settings', 'Review your profile and manage account security.'],
};

const resources = {
  overview: 'overview', reports: 'overview', orders: 'orders', couriers: 'couriers', zones: 'couriers',
  shipments: 'shipments', map: 'shipments', payments: 'shipments', failed: 'shipments', returns: 'shipments', activity: 'shipments',
};

export default function LogisticsSection({ section }) {
  const { api, user } = useApp();
  const [page, setPage] = useState(1);
  const [params, setParams] = useSearchParams();
  const [query, setQuery] = useState(() => params.get('order') || '');
  const [sort, setSort] = useState('newest');
  const [localFilter, setLocalFilter] = useState('');
  const [state, setState] = useState({ loading: true });
  const [revision, refresh] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState(null);
  const [message, setMessage] = useState('');
  const resource = resources[section];
  const paginated = ['orders', 'shipments'].includes(resource);
  const activeStatus = Object.hasOwn(stages, params.get('status')) ? params.get('status') : '';
  const status = ({ failed: 'failed', returns: 'returned', shipments: activeStatus, orders:localFilter })[section] || '';
  const [delayedSearch,setDelayedSearch]=useState('');
  useEffect(()=>{
    if (!paginated || section==='activity') return;
    const timer=setTimeout(()=>setDelayedSearch(query.trim()),250);
    return ()=>clearTimeout(timer);
  },[query,paginated,section]);
  const search=paginated && section!=='activity' ? delayedSearch : '';
  const collection=section==='payments' ? localFilter : '';
  const reload = () => refresh(value => value + 1);
  useEffect(() => {
    if (!resource) return;
    const controller = new AbortController();
    const options = paginated ? { page } : {};
    if (status) options.status = status;
    if (search) options.search = search;
    if (collection) options.collection = collection;
    if (paginated && section!=='activity' && sort!=='default') options.sort=sort;
    setState(previous => ({ ...previous, loading: true, error: '' }));
    let pending=false;
    const load=()=>{
      if (pending) return;
      pending=true;
      Promise.all([
      api.logisticsList(resource, options, controller.signal),
      ['payments','orders'].includes(section) ? api.logisticsList('overview', {}, controller.signal).catch(() => null) : null,
      section === 'map' ? api.logisticsList('couriers', {}, controller.signal).catch(() => null) : null,
    ]).then(([data, summary, coverage]) => {
      if (!controller.signal.aborted) setState({ data, summary, coverage });
    }).catch(failure => {
      if (!controller.signal.aborted) setState({ error: failure.status === 503
        ? 'The logistics service is unavailable. Try again or ask your administrator to verify the logistics database.' : failure.message });
      }).finally(()=>{pending=false;});
    };
    load();
    const timer=paginated ? setInterval(load,10000) : null;
    return () => {controller.abort();clearInterval(timer);};
  }, [api, page, paginated, resource, revision, section, status, search, collection, sort]);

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
      const result = await api.logisticsSave(operation, body, id);
      onSuccess?.(result);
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
  const rows = paginated ? state.data?.slice(0,25) ?? [] : [];

  return <div className="lg-stack">
    <div className="lg-page-head"><div><h1>{title}</h1><p>{description}</p></div>{resource &&
      <button className="lg-button secondary" onClick={reload} disabled={state.loading || busy}><RefreshCw size={16}/> Refresh</button>}</div>
    {error && <p className="lg-error" role="alert">{error}</p>}
    {message && <div className="lg-toast" role="status">{message}<button className="lg-button secondary compact" onClick={() => setMessage('')}>Dismiss</button></div>}
    {section === 'settings' && <div className="lg-dashboard-grid">
      <Panel title="Profile"><div className="lg-settings-row"><UserRound size={20}/><div><strong>{user.first_name} {user.last_name}</strong><p>{user.email}</p></div></div></Panel>
      <Panel title="Security"><div className="lg-settings-row"><LockKeyhole size={20}/><Link className="lg-text-link" to="/change-password">Change password <ArrowRight size={15}/></Link></div></Panel>
      <Panel title="Notification preferences"><Link className="lg-text-link" to="/notification-settings">Manage notification preferences</Link></Panel>
    </div>}
    {section === 'orders' && success && <ShipmentReceipt success={success} setSuccess={setSuccess}/>}
    {resource && <State state={state} retry={reload}>
      {(section === 'overview' || section === 'reports') && state.data && <Summary summary={state.data} reports={section === 'reports'} api={api} revision={revision}/>}
      {resource === 'couriers' && state.data && <Network data={state.data} section={section} busy={busy} mutate={mutate} query={query} setQuery={setQuery}/>}
      {section === 'orders' && state.summary?.incoming && <section className="lg-metrics lg-order-kpis" aria-label="Incoming order summary">
        <div className="lg-metric"><div className="lg-metric-top"><span className="lg-metric-icon"><ClipboardList size={20}/></span></div><strong>{state.summary.incoming.total}</strong><span>Total incoming orders</span></div>
        <div className="lg-metric"><div className="lg-metric-top"><span className="lg-metric-icon amber"><Bell size={20}/></span></div><strong>{state.summary.incoming.pending_confirmation}</strong><span>Pending confirmation</span></div>
        <div className="lg-metric"><div className="lg-metric-top"><span className="lg-metric-icon blue"><CheckCircle2 size={20}/></span></div><strong>{state.summary.incoming.confirmed}</strong><span>Confirmed</span></div>
        <div className="lg-metric"><div className="lg-metric-top"><span className="lg-metric-icon"><PackageCheck size={20}/></span></div><strong>{state.summary.incoming.dispatched}</strong><span>Dispatched</span></div>
      </section>}
      {paginated && <>
        {section === 'payments' && (state.summary ? <CashSummary summary={state.summary}/> : <p className="lg-muted">Cash totals are temporarily unavailable.</p>)}
        {section === 'orders' && <nav className="lg-order-tabs" aria-label="Incoming order status">
          {[['','All'],['pending','Pending'],['confirmed','Confirmed'],['assigned','Assigned'],['dispatched','Dispatched']].map(([value,title]) =>
            <button type="button" key={value || 'all'} aria-current={localFilter === value ? 'page' : undefined}
              onClick={() => {setLocalFilter(value);setPage(1);}}>{title}</button>)}
        </nav>}
        <Filters query={query} onQuery={value=>{setQuery(value);if(section!=='activity')setPage(1);}}
          placeholder={section === 'activity' ? 'Search events on this page' : section==='orders' ? 'Search incoming orders' : 'Search shipments'}>
          {section === 'shipments' && <label>Status<select aria-label="Status" value={activeStatus} onChange={event => { setParams(event.target.value ? { status: event.target.value } : {}); setPage(1); }}>
            <option value="">All statuses</option>{Object.entries(stages).map(([key, name]) => <option value={key} key={key}>{name}</option>)}</select></label>}
          {['payments', 'activity'].includes(section) && <label>{section === 'payments' ? 'Collection' : 'Status'}<select aria-label={section === 'payments' ? 'Collection' : 'Status'} value={localFilter} onChange={event => {setLocalFilter(event.target.value);setPage(1);}}>
            <option value="">All</option>{Object.entries(section === 'payments' ?
              { cash: 'Cash on delivery', card: 'Card on delivery', collected: 'Cash collected', pending: 'Cash pending', failed: 'Collection failed' } : stages).map(([key, name]) =>
              <option value={key} key={key}>{name}</option>)}</select></label>}
          {section !== 'activity' && <label>Sort<select value={sort} onChange={event => {setSort(event.target.value);setPage(1);}}><option value="newest">Newest first</option><option value="oldest">Oldest first</option><option value="destination">Destination A–Z</option></select></label>}
        </Filters>
        {section === 'map' ? <DeliveryMap rows={rows} coverage={state.coverage}/> : section === 'activity' ? <Activity rows={rows} query={term} status={localFilter}/> :
          <Panel>{section === 'orders' ? <Orders setSuccess={setSuccess} rows={rows} busy={busy} mutate={mutate} error={error} api={api} canViewInvoice={user.role === 'super_admin'}/> : <Shipments rows={rows} section={section} busy={busy} mutate={mutate} error={error}/>}</Panel>}
        <Pager page={page} hasNext={(state.data?.length ?? 0) > 25 && page < 100000} onPage={setPage} count={rows.length}/>
        {section === 'failed' && <p className="lg-muted">Use “Out for delivery” to retry a shipment. Open a shipment to reschedule it.</p>}
        {section === 'returns' && <p className="lg-muted">This view shows shipments marked returned. Customer return requests and approvals require a returns service.</p>}
      </>}
    </State>}
  </div>;
}
