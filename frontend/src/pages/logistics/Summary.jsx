import React, { useEffect, useState } from 'react';
import { ChartNoAxesCombined, ClipboardList, Coins, Download, Package, Truck } from 'lucide-react';
import { Link } from 'react-router-dom';
import { money } from '../../services/policy';
import { Badge, EmptyState, Metric, Panel, Table, Timeline, stages } from './ui';

const cashTotal = (summary, key) => summary.payments_by_currency?.map(row => money(row[key], row.currency)).join(' · ') || '—';

export function CashSummary({ summary }) {
  return <div className="lg-metrics lg-metrics-two">
    <Metric title="Cash awaiting collection" value={cashTotal(summary, 'awaiting')} icon={Coins} accent="amber"/>
    <Metric title="Cash collected" value={cashTotal(summary, 'collected')} icon={Coins}/>
  </div>;
}

function exportSummary(summary) {
  const rows = [['Metric', 'Value', 'Currency'], ['New orders', summary.incoming.new_orders, ''],
    ['Awaiting assignment', summary.incoming.awaiting_assignment, ''],
    ...Object.entries(stages).map(([key, title]) => [title, summary.counts[key] ?? 0, '']),
    ...(summary.payments_by_currency ?? []).flatMap(row => [
      ['Cash collected', row.collected, row.currency], ['Cash awaiting collection', row.awaiting, row.currency],
    ])];
  const csv = rows.map(row => row.map(value => '"' + String(value).replaceAll('"', '""') + '"').join(',')).join('\r\n');
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'retail-studio-logistics-summary.csv';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function Summary({ summary, reports, api, revision }) {
  const [recent, setRecent] = useState({ loading: true });
  useEffect(() => {
    if (reports) return;
    const controller = new AbortController();
    api.logisticsList('shipments', { page: 1 }, controller.signal).then(rows => {
      if (!controller.signal.aborted) setRecent({ events: shipmentEvents(rows.slice(0, 25)).slice(0, 5) });
    }).catch(() => {
      if (!controller.signal.aborted) setRecent({ error: true });
    });
    return () => controller.abort();
  }, [api, reports, revision]);
  const max = Math.max(1, ...Object.values(summary.counts));
  const pending = Object.keys(stages).slice(0, 5).reduce((sum, key) => sum + Number(summary.counts[key] ?? 0), 0);
  return <>
    <div className="lg-metrics">
      <Metric title="New orders" value={summary.incoming.new_orders} icon={ClipboardList} to="/logistics-manager/orders"/>
      <Metric title="Awaiting courier assignment" value={summary.incoming.awaiting_assignment} icon={Truck} accent="blue" to="/logistics-manager/orders"/>
      <Metric title="Active shipments" value={pending} icon={Package} accent="amber" to="/logistics-manager/shipments"/>
      <Metric title="Cash collected" value={cashTotal(summary, 'collected')} icon={Coins} to="/logistics-manager/payments"/>
    </div>
    <div className={reports ? 'lg-stack' : 'lg-dashboard-grid'}>
      <Panel title="Shipment status" description="Current totals across all shipments" action={reports &&
        <button className="lg-button secondary" onClick={() => exportSummary(summary)}><Download size={16}/> Export CSV</button>}>
        <div className="lg-chart">{Object.entries(stages).map(([key, title]) => {
          const count = summary.counts[key] ?? 0;
          return <Link key={key} className="lg-bar-row" to={'/logistics-manager/shipments?status=' + key} aria-label={title + ', ' + count + ' shipments'}>
            <span>{title}</span><span className="lg-track"><i className={'tone-' + key} style={{ width: (100 * count / max) + '%' }}/></span><strong>{count}</strong>
          </Link>;
        })}</div>
      </Panel>
      {reports ? <Panel title="Cash collection by currency" description="All-time totals from the logistics summary">
        <Table caption="Cash collection by currency" columns={['Currency', 'Awaiting collection', 'Collected']} rows={summary.payments_by_currency ?? []}
          render={row => <tr key={row.currency}><td>{row.currency}</td><td>{money(row.awaiting, row.currency)}</td><td>{money(row.collected, row.currency)}</td></tr>}/>
      </Panel> : <Panel title="Recent activity" description="Latest events from the newest 25 shipment records"
        action={<Link className="lg-text-link" to="/logistics-manager/activity">View activity</Link>}>
        {recent.loading ? <p className="lg-muted" role="status">Loading recent activity…</p> : recent.error ?
          <p className="lg-muted" role="alert">Recent activity is unavailable.</p> : <Timeline events={recent.events}/>}
      </Panel>}
    </div>
    {reports && <Panel><EmptyState title="Historical reporting requires a reporting API" icon={ChartNoAxesCombined}>Date ranges and courier performance need server-side aggregates.</EmptyState></Panel>}
  </>;
}

export function shipmentEvents(rows) {
  return rows.flatMap(row => (row.history ?? []).map(event => ({ ...event, order_id: row.order_id })))
    .sort((a, b) => Date.parse(b.at) - Date.parse(a.at));
}

export function Activity({ rows, query, status }) {
  const events = shipmentEvents(rows).filter(event => (!status || event.status === status) &&
    [event.order_id, event.actor_id, event.notes, stages[event.status]].some(value => String(value ?? '').toLowerCase().includes(query)));
  return <Panel title="Shipment activity" description="Events ordered by time within the current shipment page"><Timeline events={events} notes/></Panel>;
}
