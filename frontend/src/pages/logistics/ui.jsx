import React from 'react';
import { ArrowDownRight, ArrowRight, ChevronLeft, ChevronRight, Inbox, RefreshCw, Search } from 'lucide-react';
import { Link } from 'react-router-dom';
import { money } from '../../services/policy';

export const stages = {
  registered: 'Registered', ready: 'Awaiting pickup', accepted:'Courier accepted', picked_up: 'Picked up',
  in_transit: 'In transit', out_for_delivery: 'Out for delivery', delivered: 'Delivered',
  failed: 'Failed delivery', rescheduled:'Rescheduled', returned: 'Returned',
};
export const transitions = {
  registered: ['ready'], ready: ['accepted','picked_up'], accepted:['picked_up'], picked_up: ['in_transit'],
  in_transit: ['out_for_delivery', 'failed'], out_for_delivery: ['delivered', 'failed'],
  failed: ['out_for_delivery', 'rescheduled','returned'], rescheduled:['out_for_delivery','returned','rescheduled'], delivered: ['returned'], returned: [],
};
export const label = status => stages[status] || ({
  cancelled: 'Cancelled', pending: 'Pending', confirmed: 'Confirmed', processing: 'Processing', assigned: 'Assigned',
  dispatched: 'Dispatched', collected: 'Collected',
})[status] || status || '—';
export const amount = row => money(row.total, row.currency);
export const date = value => value ? new Date(value).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '—';
export const destination = row => [row.address, row.city, row.postal_code, row.country].filter(Boolean).join(', ');
export const recipient = row => [row.recipient_first_name, row.recipient_last_name].filter(Boolean).join(' ');
export const location = row => row.delivery_latitude != null && row.delivery_longitude != null &&
  Number.isFinite(Number(row.delivery_latitude)) && Number.isFinite(Number(row.delivery_longitude));
export const mapLink = row => {
  const lat = Number(row.delivery_latitude), lon = Number(row.delivery_longitude);
  return 'https://www.openstreetmap.org/?mlat=' + lat + '&mlon=' + lon + '#map=16/' + lat + '/' + lon;
};

export function Panel({ title, description, action, children }) {
  return <section className="lg-panel">
    {title && <div className="lg-panel-head"><div><h2>{title}</h2>{description && <p>{description}</p>}</div>{action}</div>}
    {children}
  </section>;
}
export function EmptyState({ title, children, icon: Icon = Inbox }) {
  return <div className="lg-empty"><span><Icon size={23}/></span><h2>{title}</h2>{children && <p>{children}</p>}</div>;
}
export function State({ state, retry, children }) {
  if (state.loading) return <div className="lg-loading" role="status" aria-label="Loading logistics data">
    {[0, 1, 2, 3].map(index => <div key={index}/>)}
  </div>;
  if (state.error) return <Panel><EmptyState title="Unable to load workspace">{state.error}</EmptyState>
    <div className="lg-center"><button className="lg-button secondary" onClick={retry}><RefreshCw size={16}/> Try again</button></div>
  </Panel>;
  return children;
}
export function Badge({ status, children }) {
  return <span className={'lg-badge tone-' + status}><i/>{children || label(status)}</span>;
}
export function Metric({ title, value, icon: Icon, to, accent = 'green' }) {
  const inner = <><div className="lg-metric-top"><span className={'lg-metric-icon ' + accent}><Icon size={20}/></span>{to && <ArrowDownRight size={16}/>}</div><strong>{value}</strong><span>{title}</span></>;
  return to ? <Link className="lg-metric" to={to}>{inner}</Link> : <div className="lg-metric">{inner}</div>;
}
export function Table({ columns, rows, render, empty = 'No records match this view', caption }) {
  if (!rows.length) return <EmptyState title={empty}/>;
  return <div className="lg-table-scroll" tabIndex={0} role="region" aria-label={caption}>
    <table className="lg-table"><caption className="lg-visually-hidden">{caption}</caption><thead><tr>
      {columns.map(column => <th key={column} scope="col">{column}</th>)}
    </tr></thead><tbody>{rows.map(render)}</tbody></table>
  </div>;
}
export function Filters({ query, onQuery, placeholder, children }) {
  return <div className="lg-filters"><label className="lg-filter-search"><Search size={17}/><input type="search" aria-label={placeholder} placeholder={placeholder} value={query} onChange={event => onQuery(event.target.value)}/></label>{children}</div>;
}
export function Pager({ page, hasNext, onPage, count }) {
  return <div className="lg-pager"><span>Page {page} · {count} shown</span><div>
    <button className="lg-button secondary" onClick={() => onPage(page - 1)} disabled={page === 1}><ChevronLeft size={16}/> Previous</button>
    <button className="lg-button secondary" onClick={() => onPage(page + 1)} disabled={!hasNext}>Next <ChevronRight size={16}/></button>
  </div></div>;
}
export function RowAction({ children, onClick, disabled }) {
  return <button className="lg-button secondary compact" onClick={onClick} disabled={disabled}>{children}<ArrowRight size={15}/></button>;
}
export function Timeline({ events, notes = false }) {
  if (!events.length) return <EmptyState title="No shipment events available"/>;
  return <ol className="lg-timeline">{events.map((event, index) => <li key={(event.order_id || '') + event.at + index}>
    <span className="lg-timeline-dot"/><div><strong>{label(event.status)}</strong>
      <p>{event.order_id && 'Order #' + event.order_id + ' · '}Staff #{event.actor_id}{notes && event.notes && ' · ' + event.notes}</p></div>
    <time dateTime={event.at}>{date(event.at)}</time>
  </li>)}</ol>;
}
