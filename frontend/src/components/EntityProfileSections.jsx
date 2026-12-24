import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../contexts/AppContext';
import { Badge, Pagination } from './UI';
import './entity-profiles.css';

const categories = ['profile','order','delivery','return','payment','communication','notification','security','pricing','inventory','invoice'];
const stamp = value => value ? new Date(value).toLocaleString() : 'Time unavailable';
const errorText = error => error?.status === 403 ? 'You do not have permission to view this history.' : error?.message || 'Unable to load this section.';

export function ActivityTimeline({ entityType, entityId }) {
  const { api, user } = useApp();
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState('');
  const [start, setStart] = useState('');
  const [end, setEnd] = useState('');
  const [sort, setSort] = useState('newest');
  const [page, setPage] = useState(1);
  const [state, setState] = useState({ loading: true });
  const [expanded, setExpanded] = useState({});
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setState({ loading: true });
    api.profileActivity(entityType, entityId, { search, category, start, end, sort, page, page_size: 20 }, controller.signal)
      .then(data => setState({ data }), error => { if (!controller.signal.aborted) setState({ error }); });
    return () => controller.abort();
  }, [api, entityType, entityId, search, category, start, end, sort, page, revision]);
  function apply(event) {
    event.preventDefault();
    setPage(1);
    setSearch(query);
  }
  return <section className="panel entity-activity" aria-labelledby="entity-activity-heading">
    <div className="panel-heading"><h2 id="entity-activity-heading">Activity history</h2>{state.data && <span>{state.data.total} events</span>}</div>
    <form className="entity-activity-filters" onSubmit={apply}>
      <label>Search history<input value={query} maxLength={120} onChange={event => setQuery(event.target.value)} placeholder="Search events"/></label>
      <label>Category<select value={category} onChange={event => { setPage(1); setCategory(event.target.value); }}><option value="">All categories</option>{categories.map(item => <option key={item} value={item}>{item[0].toUpperCase()+item.slice(1)}</option>)}</select></label>
      <label>From<input type="date" value={start} onChange={event => { setPage(1); setStart(event.target.value); }}/></label>
      <label>To<input type="date" value={end} onChange={event => { setPage(1); setEnd(event.target.value); }}/></label>
      <label>Order<select value={sort} onChange={event => { setPage(1); setSort(event.target.value); }}><option value="newest">Newest first</option><option value="oldest">Oldest first</option></select></label>
      <button className="button secondary" type="submit">Search history</button>
    </form>
    {state.loading && <p role="status">Loading activity…</p>}
    {state.error && <p role="alert">{errorText(state.error)} <button type="button" onClick={() => setRevision(value => value + 1)}>Retry</button></p>}
    {state.data && !state.data.items.length && <p className="muted">No recorded activity matches these filters.</p>}
    {state.data?.items.map(item => <article className="entity-activity-item" key={item.event_id}>
      <div className="entity-activity-marker" aria-hidden="true"/>
      <div className="entity-activity-content">
        <div className="panel-heading"><strong>{item.description}</strong><Badge>{item.category}</Badge></div>
        <p className="muted">{stamp(item.created_at)}{item.actor_role && ` · ${item.actor_role}`}{item.actor_id && ` · Account #${item.actor_id}`}</p>
        {item.metadata?.sender_name && <p>{item.metadata.direction === 'received' ? 'Received from' : 'Sent to'} {item.metadata.sender_name}</p>}
        {item.metadata?.read === false && <Badge tone="amber">Unread</Badge>}
        {item.reason && <p>Reason: {item.reason}</p>}
        {item.related_entity_type && item.related_entity_id && (() => {
          const customer = user?.role === 'customer';
          const target = item.related_entity_type === 'order' ? `${customer ? '/store' : '/app'}/orders/${item.related_entity_id}`
            : item.related_entity_type === 'product' ? `${customer ? '/store' : '/app'}/products/${item.related_entity_id}`
            : item.related_entity_type === 'customer' ? `/app/customers/${item.related_entity_id}`
            : `/app/customer-accounts/${item.related_entity_id}`;
          return <p><Link to={target}>Open related {item.related_entity_type} #{item.related_entity_id}</Link></p>;
        })()}
        {item.metadata?.customer_account_id && <p><Link to={`/app/customer-accounts/${item.metadata.customer_account_id}`}>Open customer account #{item.metadata.customer_account_id}</Link></p>}
        {item.metadata?.thread_id && <p><Link to={`${user?.role === 'customer' ? '/store/account/support' : user?.role === 'courier' ? '/courier/messages' : '/admin/messages'}?thread=${encodeURIComponent(item.metadata.thread_id)}`}>Open conversation{item.metadata.has_attachment ? ' · attachment available in thread' : ''}</Link></p>}
        {(Object.keys(item.previous_values || {}).length || Object.keys(item.new_values || {}).length) && <button className="text-link" type="button" aria-expanded={Boolean(expanded[item.event_id])} onClick={() => setExpanded(value => ({ ...value, [item.event_id]: !value[item.event_id] }))}>{expanded[item.event_id] ? 'Hide changes' : 'Show changes'}</button>}
        {expanded[item.event_id] && <dl className="entity-activity-changes"><dt>Previous</dt><dd><pre>{JSON.stringify(item.previous_values, null, 2)}</pre></dd><dt>New</dt><dd><pre>{JSON.stringify(item.new_values, null, 2)}</pre></dd></dl>}
      </div>
    </article>)}
    {state.data && <Pagination page={page} total={state.data.total} onPage={setPage}/>}
  </section>;
}

export function InternalAdminNotes({ entityType, entityId }) {
  const { api, user } = useApp();
  const [state, setState] = useState({ loading: true });
  const [body, setBody] = useState('');
  const [editing, setEditing] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [page, setPage] = useState(1);
  const [history, setHistory] = useState({});
  function load() {
    if (user?.role !== 'super_admin') return;
    setState({ loading: true });
    api.profileNotes(entityType, entityId, page).then(data => setState({ data }), failure => setState({ error: failure }));
  }
  useEffect(() => { load(); }, [api, entityType, entityId, user?.role, page]);
  if (user?.role !== 'super_admin') return null;
  async function submit(event) {
    event.preventDefault();
    setBusy(true); setError('');
    try {
      if (editing) await api.updateProfileNote(editing.note_id, body.trim(), editing.version);
      else await api.createProfileNote(entityType, entityId, body.trim(), crypto.randomUUID());
      setBody(''); setEditing(null); load();
    } catch (failure) { setError(failure.status === 409 ? 'This note changed in another session. Refresh the notes and try again.' : errorText(failure)); }
    finally { setBusy(false); }
  }
  async function showHistory(noteId) {
    try { const data = await api.profileNoteHistory(noteId); setHistory(value => ({ ...value, [noteId]: data.items })); }
    catch (failure) { setError(errorText(failure)); }
  }
  return <section className="panel entity-notes" aria-labelledby="entity-notes-heading">
    <div className="panel-heading"><h2 id="entity-notes-heading">Internal admin notes</h2><Badge>Super Admin only</Badge></div>
    <form onSubmit={submit}>
      <label htmlFor={`note-${entityType}-${entityId}`}>{editing ? 'Edit note' : 'Add internal note'}</label>
      <textarea id={`note-${entityType}-${entityId}`} value={body} maxLength={4000} required onChange={event => setBody(event.target.value)}/>
      {error && <p role="alert">{error}</p>}
      <div className="button-group"><button className="button primary" disabled={busy || !body.trim()}>{busy ? 'Saving…' : editing ? 'Save note' : 'Add note'}</button>{editing && <button type="button" className="button secondary" onClick={() => { setEditing(null); setBody(''); }}>Cancel</button>}</div>
    </form>
    {state.loading && <p role="status">Loading notes…</p>}
    {state.error && <p role="alert">{errorText(state.error)} <button type="button" onClick={load}>Retry</button></p>}
    {state.data && !state.data.items.length && <p className="muted">No internal notes have been recorded.</p>}
    {state.data?.items.map(note => <article className="entity-note" key={note.note_id}>
      <p>{note.body}</p><small>Created by {note.created_by_name} · {stamp(note.created_at)}{note.version > 1 && ` · edited ${note.version - 1} time(s)`}</small>
      <div className="button-group"><button type="button" className="text-link" onClick={() => { setEditing(note); setBody(note.body); }}>Edit</button><button type="button" className="text-link" onClick={() => showHistory(note.note_id)}>Revision history</button></div>
      {history[note.note_id] && <ol>{history[note.note_id].map(revision => <li key={revision.revision_id}>{stamp(revision.edited_at)} · {revision.editor}: {revision.body}</li>)}</ol>}
    </article>)}
    {state.data && <Pagination page={page} total={state.data.total} onPage={setPage}/>}
  </section>;
}

export function InternalAdminNotesPreview({ entityType, entityId, onOpen }) {
  const { api, user } = useApp();
  const [state, setState] = useState({ loading: true });
  useEffect(() => {
    if (user?.role !== 'super_admin') return;
    const controller = new AbortController();
    api.profileNotes(entityType, entityId, 1, controller.signal)
      .then(data => { if (!controller.signal.aborted) setState({ data }); },
        error => { if (!controller.signal.aborted) setState({ error }); });
    return () => controller.abort();
  }, [api, entityType, entityId, user?.role]);
  if (user?.role !== 'super_admin') return null;
  const note = state.data?.items?.[0];
  return <section className="panel order-notes-preview" aria-labelledby="order-notes-preview-heading">
    <div className="panel-heading"><h2 id="order-notes-preview-heading">Internal notes</h2><Badge>Private</Badge></div>
    {state.loading && <p role="status">Loading notes…</p>}
    {state.error && <p role="alert">Internal notes are unavailable in this database.</p>}
    {state.data && !note && <p className="muted">No internal notes recorded.</p>}
    {note && <article><p>{note.body}</p><small>{note.created_by_name} · {stamp(note.created_at)}</small></article>}
    <button className="text-link" type="button" onClick={onOpen}>{note ? 'View notes' : 'Add note'}</button>
  </section>;
}

export function ProductSalesSummary({ productId }) {
  const { api } = useApp();
  const [state, setState] = useState({ loading: true });
  useEffect(() => { const controller = new AbortController(); api.productSales(productId, controller.signal).then(data => setState({ data }), error => { if (!controller.signal.aborted) setState({ error }); }); return () => controller.abort(); }, [api, productId]);
  return <section className="panel"><h2>Sales history</h2>{state.loading && <p role="status">Loading recorded sales…</p>}{state.error && <p role="alert">{errorText(state.error)}</p>}{state.data && <><p>Historical Online Retail source: {state.data.historical_source.signed_units} signed units, {state.data.historical_source.invoices} invoices, £{state.data.historical_source.recorded_gbp_value} recorded value (GBP).</p>{state.data.live_orders_by_currency.map(row => <p key={row.currency}>Operational orders: {row.orders} orders · {row.recorded_units} units · {row.currency} {row.recorded_order_value} recorded order value.</p>)}<p className="muted">{state.data.explanation}</p></>}</section>;
}

export function ProductInventorySummary({ productId }) {
  const { api } = useApp();
  const [state, setState] = useState({ loading: true });
  useEffect(() => {
    const controller = new AbortController();
    api.productMovements({ product_id: productId, view: 'current', page: 1 }, controller.signal)
      .then(data => setState({ data }), error => { if (!controller.signal.aborted) setState({ error }); });
    return () => controller.abort();
  }, [api, productId]);
  return <section className="panel"><h2>Current inventory position</h2>
    {state.loading && <p role="status">Loading current inventory…</p>}
    {state.error && <p role="alert">{errorText(state.error)}</p>}
    {state.data?.balance && <dl>
      <dt>Available</dt><dd>{state.data.balance.available}</dd>
      <dt>Reserved for orders</dt><dd>{state.data.balance.order_reserved}</dd>
      <dt>Manually reserved</dt><dd>{state.data.balance.manual_reserved}</dd>
      <dt>Physical quantity on hand</dt><dd>{state.data.balance.physical_total}</dd>
      <dt>Incoming replenishment</dt><dd>{state.data.balance.incoming}</dd>
    </dl>}
  </section>;
}

export function CustomerAccountOverview({ userId }) {
  const { api } = useApp();
  const [state, setState] = useState({ loading: true });
  useEffect(() => { const controller = new AbortController(); api.entityProfile(userId, controller.signal).then(data => setState({ data }), error => { if (!controller.signal.aborted) setState({ error }); }); return () => controller.abort(); }, [api, userId]);
  if (state.loading) return <p role="status">Loading customer account…</p>;
  if (state.error) return <p role="alert">{errorText(state.error)}</p>;
  const data = state.data;
  return <section className="panel"><h2>{data.first_name} {data.last_name}</h2><dl><dt>Customer ID</dt><dd>{data.customer_record?.customer_id ?? 'No linked customer record'}</dd><dt>Email</dt><dd>{data.email}</dd><dt>Phone</dt><dd>{data.customer_record?.phone || 'Not provided'}</dd><dt>Delivery address</dt><dd>{[data.customer_record?.address,data.customer_record?.city,data.customer_record?.country].filter(Boolean).join(', ') || 'Not provided'}</dd><dt>Account status</dt><dd>{data.is_active ? 'Active' : 'Inactive'}</dd><dt>Created</dt><dd>{stamp(data.created_at)}</dd><dt>Last login</dt><dd>{data.last_login_at ? stamp(data.last_login_at) : 'No recorded login'}</dd><dt>Last recorded profile activity</dt><dd>{data.last_activity_at ? stamp(data.last_activity_at) : 'No recorded profile activity'}</dd></dl><h3>Orders by currency</h3>{!data.orders_by_currency.length ? <p>No orders recorded.</p> : data.orders_by_currency.map(row => <p key={row.currency}>{row.currency}: {row.order_count} orders; recorded order value {row.recorded_order_value}; average {row.average_order_value}; delivered {row.delivered}; cancelled {row.cancelled}; returned {row.returned}; failed deliveries {row.failed_deliveries}; pending {row.pending}.</p>)}</section>;
}
