import React, { useEffect, useState } from 'react';
import { Link, NavLink, Navigate, Outlet, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { ArrowRight, MapPin, Truck } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { Empty, PageHeading, ResourceState } from '../components/UI';
import municipalities from '../services/kosovo-municipalities.json';
import { money } from '../services/policy';

const sections = {
  overview: 'Overview', orders: 'Incoming Orders', shipments: 'All Shipments', couriers: 'Courier Companies',
  zones: 'Coverage Zones', map: 'Delivery Map', payments: 'Payment Collection', failed: 'Failed Deliveries',
  returns: 'Returns', reports: 'Reports', activity: 'Activity Log', settings: 'Account Settings',
};
const stages = {
  registered: 'Registered with courier', ready: 'Awaiting pickup', picked_up: 'Picked up',
  in_transit: 'In transit', out_for_delivery: 'Out for delivery', delivered: 'Delivered',
  failed: 'Failed delivery', returned: 'Returned',
};
const transitions = {
  registered: ['ready'], ready: ['picked_up'], picked_up: ['in_transit'],
  in_transit: ['out_for_delivery', 'failed'], out_for_delivery: ['delivered', 'failed'],
  failed: ['out_for_delivery', 'returned'], delivered: ['returned'], returned: [],
};

export function LogisticsLayout() {
  const { user, loading, logout } = useApp();
  const navigate = useNavigate();
  const [error, setError] = useState('');
  if (loading) return <p className="loading" role="status">Checking your session…</p>;
  if (!user) return <Navigate to="/login/logistics-manager" replace/>;
  if (!['logistics_manager', 'super_admin'].includes(user.role)) return <Navigate to="/unauthorized" replace/>;
  return <div className="checkout-review"><div className="store-section account-layout">
    <details className="review-card account-menu-frame" open>
      <summary>Logistics navigation</summary>
      <nav className="account-menu" aria-label="Logistics workspace">
        <strong><Truck size={18} aria-hidden="true"/> Retail Studio Logistics</strong>
        <div>{Object.entries(sections).map(([id, label]) => <NavLink key={id} end
          to={id === 'overview' ? '/logistics-manager' : `/logistics-manager/${id}`}>{label}</NavLink>)}</div>
        <button className="text-link" onClick={async () => {
          try { await logout(); navigate('/login', { replace: true }); }
          catch { setError('Unable to sign out. Try again.'); }
        }}>Sign out</button>
        {error && <p role="alert">{error}</p>}
      </nav>
    </details>
    <main id="main-content" className="review-stack account-content"><Outlet/></main>
  </div></div>;
}

export function LogisticsPage() {
  const { section = 'overview' } = useParams();
  if (!Object.hasOwn(sections, section)) return <Navigate to="/logistics-manager" replace/>;
  return <LogisticsSection key={section} section={section}/>;
}

function LogisticsSection({ section }) {
  const { api, user } = useApp();
  const [page, setPage] = useState(1);
  const [query, setQuery] = useSearchParams();
  const filter = Object.hasOwn(stages, query.get('status')) ? query.get('status') : '';
  const [state, setState] = useState({ loading: true });
  const [revision, refresh] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const resource = {
    overview: 'overview', reports: 'overview', orders: 'orders', couriers: 'couriers', zones: 'couriers',
  }[section] ?? 'shipments';
  const status = section === 'failed' ? 'failed' : section === 'returns' ? 'returned' : filter;

  useEffect(() => {
    if (section === 'settings') return;
    const controller = new AbortController();
    const params = ['orders', 'shipments'].includes(resource) ? { page } : {};
    if (resource === 'shipments' && status) params.status = status;
    setState({ loading: true });
    api.logisticsList(resource, params, controller.signal).then(data => {
      if (!controller.signal.aborted) setState({ data });
    }).catch(failure => {
      if (!controller.signal.aborted) setState({ error: failure.status === 503
        ? 'Logistics storage is unavailable. Check migration 009 and the local API connection.' : failure.message });
    });
    return () => controller.abort();
  }, [api, page, resource, revision, section, status]);

  const [couriers, setCouriers] = useState([]);
  useEffect(() => {
    if (section !== 'orders') return;
    const controller = new AbortController();
    api.logisticsList('couriers', {}, controller.signal).then(data => setCouriers(data.couriers)).catch(() => {});
    return () => controller.abort();
  }, [api, section]);

  async function save(operation, body, id) {
    setBusy(true);
    setError('');
    setMessage('');
    try {
      await api.logisticsSave(operation, body, id);
      setMessage('Changes saved.');
      refresh(value => value + 1);
    } catch (failure) {
      setError(failure.status === 409 ? 'This change conflicts with the order status or courier coverage. Refresh and verify the details.' : failure.message);
    } finally {
      setBusy(false);
    }
  }

  const data = state.data;
  const rows = Array.isArray(data) ? data.slice(0, 25) : [];
  return <>
    <PageHeading title={sections[section]}/>
    {error && <p className="field-error" role="alert">{error}</p>}
    {message && <p className="success-box" role="status">{message}</p>}
    {section === 'settings' ? <section className="review-card">
      <h2>{user.first_name} {user.last_name}</h2><p>{user.email}</p>
      <Link className="button secondary" to="/change-password">Change password</Link>
    </section> : <ResourceState state={{ ...state, retry: () => refresh(value => value + 1) }}>
      {resource === 'overview' && data && <section className="review-card account-status-grid">
        <Link to="/logistics-manager/orders"><strong>{data.incoming.new_orders}</strong>New orders</Link>
        <Link to="/logistics-manager/orders"><strong>{data.incoming.awaiting_assignment}</strong>Awaiting courier assignment</Link>
        {Object.entries(stages).map(([key, label]) => <Link key={key} to={`/logistics-manager/shipments?status=${key}`}>
          <strong>{data.counts[key] ?? 0}</strong>{label}</Link>)}
        <Link to="/logistics-manager/payments"><strong>{(data.payments_by_currency ?? []).map(row => money(row.awaiting, row.currency)).join(' / ') || money(0, 'EUR')}</strong>Cash awaiting collection</Link>
        <Link to="/logistics-manager/payments"><strong>{(data.payments_by_currency ?? []).map(row => money(row.collected, row.currency)).join(' / ') || money(0, 'EUR')}</strong>Cash collected</Link>
      </section>}
      {resource === 'couriers' && data && <section className="review-card">
        <form className="form-grid" onSubmit={event => {
          event.preventDefault();
          const fields = Object.fromEntries(new FormData(event.currentTarget));
          if (section === 'zones') fields.courier_id = Number(fields.courier_id);
          void save(section, fields);
        }}>
          {section === 'couriers' ? <label>Company name<input name="name" maxLength={120} required/></label> : <>
            <CourierSelect couriers={data.couriers}/>
            <label>Country<input value="Kosovo" readOnly/></label>
            <label>Municipality<select name="city" required defaultValue=""><option value="">Choose a municipality</option>
              {municipalities.map(name => <option key={name}>{name}</option>)}</select></label>
          </>}
          <button className="button primary" disabled={busy || (section === 'zones' && !data.couriers.length)}>
            {section === 'zones' ? 'Add coverage zone' : 'Add courier company'}
          </button>
        </form>
        <ul className="account-event-list">{(section === 'zones' ? data.zones : data.couriers).map(row =>
          <li key={row.zone_id ?? row.courier_id}>{row.name}{row.city && ` · ${row.city}, ${row.country}`}</li>)}</ul>
        {section === 'zones' && !data.couriers.length && <Link to="/logistics-manager/couriers">Add a courier first</Link>}
      </section>}
      {resource === 'orders' && rows.map(order => <article className="review-card" key={order.order_id}>
        <h2>Order #{order.order_id}</h2><p>{order.city}, {order.country} · {order.status} · {money(order.total, order.currency)}</p>
        {order.status !== 'pending' && !order.eligible_couriers?.length && <p>No configured courier covers this municipality.</p>}
        {order.status === 'pending' ? <button className="button secondary" disabled={busy}
          onClick={() => save('confirm', undefined, order.order_id)}>Confirm order</button> : <form className="history-actions"
          onSubmit={event => {
            event.preventDefault();
            void save('register', { courier_id: Number(new FormData(event.currentTarget).get('courier_id')) }, order.order_id);
          }}>
          <CourierSelect couriers={order.eligible_couriers ?? couriers} recommended={order.recommended_courier}/><button className="button primary" disabled={busy || !(order.eligible_couriers ?? couriers).length}>Register shipment</button>
        </form>}
      </article>)}
      {resource === 'shipments' && <>
        {section === 'shipments' && <label>Shipment status<select value={filter} onChange={event => { setQuery(event.target.value ? { status: event.target.value } : {}); setPage(1); }}>
          <option value="">All shipments</option>{Object.entries(stages).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select></label>}
        {rows.map(shipment => <ShipmentCard key={shipment.order_id} shipment={shipment} section={section} busy={busy} save={save}/>)}
      </>}
      {Array.isArray(data) && <>
        {!rows.length && <Empty title="No records found"/>}
        <div className="history-actions">
          <button className="button secondary" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</button>
          <button className="button secondary" disabled={data.length <= 25} onClick={() => setPage(page + 1)}>Next</button>
        </div>
      </>}
    </ResourceState>}
  </>;
}

function CourierSelect({ couriers, recommended }) {
  return <label>Courier<select name="courier_id" required defaultValue={recommended ?? ""}>
    <option value="" disabled>Choose a company</option>
    {couriers.map(courier => <option key={courier.courier_id} value={courier.courier_id}>{courier.name}{courier.courier_id === recommended ? " (covers destination)" : ""}</option>)}
  </select></label>;
}

function ShipmentCard({ shipment, section, busy, save }) {
  const [target, setTarget] = useState('');
  const { delivery_latitude: lat, delivery_longitude: lon } = shipment;
  const cash = shipment.payment_method === 'cash';
  const address = [shipment.address, shipment.city, shipment.postal_code, shipment.country].join(', ');
  const map = lat != null && lon != null ? `https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=16/${lat}/${lon}` : null;
  return <article className="review-card">
    <h2>Order #{shipment.order_id}</h2>
    <p><strong>{stages[shipment.status]}</strong> · {shipment.courier}</p>
    <p>Tracking code <code>{shipment.tracking_code}</code></p>
    <p>{shipment.recipient_first_name} {shipment.recipient_last_name}<br/>{address}<br/>{shipment.phone}</p>
    {map && <a className="button secondary" href={map} target="_blank" rel="noreferrer"><MapPin size={16}/> Open delivery pin</a>}
    <p>{cash ? `Cash on delivery · ${money(shipment.total, shipment.currency)} · ${shipment.collection_status}`
      : 'Card on delivery · No online payment recorded'}</p>
    {shipment.collected_at && <p>Collected {new Date(shipment.collected_at).toLocaleString()}</p>}
    {section === 'activity' && <ol className="history-timeline">{shipment.history.map((event, index) =>
      <li key={index}><strong>{stages[event.status]}</strong><time dateTime={event.at}>{new Date(event.at).toLocaleString()}</time>
        <span>Staff #{event.actor_id}{event.notes && ` · ${event.notes}`}</span></li>)}</ol>}
    {['shipments', 'payments', 'failed', 'returns'].includes(section) && transitions[shipment.status].length > 0 &&
      <form className="history-actions" onSubmit={event => {
        event.preventDefault();
        const fields = new FormData(event.currentTarget);
        const collection = cash && target === 'delivered' ? 'collected' : fields.has('collection_failed') ? 'failed' : null;
        void save('update', { status: target, notes: fields.get('notes'), collection }, shipment.order_id);
      }}>
        <label>Next status<select required value={target} onChange={event => setTarget(event.target.value)}>
          <option value="" disabled>Choose a status</option>
          {transitions[shipment.status].map(status => <option key={status} value={status}>{stages[status]}</option>)}
        </select></label>
        <label>Delivery notes<input name="notes" maxLength={500}/></label>
        {cash && target === 'delivered' && <label className="checkout-address-confirm">
          <input type="checkbox" required/> I collected {money(shipment.total, shipment.currency)} in cash</label>}
        {cash && target === 'failed' && <label className="checkout-address-confirm">
          <input type="checkbox" name="collection_failed"/> Cash collection failed</label>}
        <button className="button primary" disabled={busy || !target}>Update shipment <ArrowRight size={16}/></button>
      </form>}
  </article>;
}
