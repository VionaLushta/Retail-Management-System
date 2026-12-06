import React, { useEffect, useState } from 'react';
import { ClipboardList, Package, TriangleAlert, Truck } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useApp } from '../contexts/AppContext';
import { Stat } from '../components/UI';

const metrics = [
  ['Orders awaiting confirmation', ClipboardList, '/logistics-manager/orders', data => data.incoming?.new_orders],
  ['Orders awaiting courier', Truck, '/logistics-manager/orders', data => data.incoming?.awaiting_assignment],
  ['Shipments currently failed', TriangleAlert, '/logistics-manager/failed', data => data.counts?.failed ?? (data.counts ? 0 : undefined)],
  ['Shipments currently returned', Package, '/logistics-manager/returns', data => data.counts?.returned ?? (data.counts ? 0 : undefined)],
];

export default function OperationsOverview() {
  const { api } = useApp();
  const [state, setState] = useState({ loading: true });
  const [revision, refresh] = useState(0);
  useEffect(() => {
    if (!api.logisticsList) return;
    const controller = new AbortController();
    setState({ loading: true });
    api.logisticsList('overview', {}, controller.signal).then(data => {
      if (!controller.signal.aborted) setState({ data });
    }).catch(() => {
      if (!controller.signal.aborted) setState({ error: true });
    });
    return () => controller.abort();
  }, [api, revision]);
  if (!api.logisticsList) return null;
  return <section className="admin-operations" aria-labelledby="operational-overview">
    <header className="panel-heading"><div><h2 id="operational-overview">Fulfillment queues</h2>
      <p className="muted">Current storefront orders and shipments</p></div>
      <Link to="/logistics-manager">Open Logistics</Link></header>
    {state.loading ? <div className="admin-kpi-skeleton" role="status" aria-label="Loading fulfillment queues">
      {metrics.map(([title]) => <span key={title}/>)}
    </div> : state.error ? <div className="error-box" role="alert">Fulfillment counts are temporarily unavailable.
      <button className="button secondary" onClick={() => refresh(value => value + 1)}>Retry fulfillment counts</button>
    </div> : <div className="stats-grid">
      {metrics.map(([title, icon, href, count]) => <Link key={title} to={href}>
        <Stat title={title} value={count(state.data) ?? 'Unavailable'} icon={icon}/>
      </Link>)}
    </div>}
  </section>;
}
