import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Package, PoundSterling, Receipt, Users } from 'lucide-react';
import { Empty, ResourceState, Stat } from '../components/UI';
import { useApp } from '../contexts/AppContext';
import { money, workspacePath } from '../services/policy';

function SalesChart({ title, rows }) {
  const [selectedLabel, setSelectedLabel] = useState('');
  const selected = rows.find(row => row.label === selectedLabel);
  const max = Math.max(1, ...rows.map(row => Math.abs(Number(row.total))));
  return <section className="panel"><h2>{title}</h2>
    {selected && <p role="status">{selected.label} · {money(selected.total)}</p>}
    {!rows.length && <p>No transactions in this range.</p>}
    {rows.map(row => <div className="sales-chart-row" key={row.label}>
      <button type="button" aria-pressed={selectedLabel === row.label} onClick={() => setSelectedLabel(row.label)}>{row.label}</button>
      <meter min={0} max={max} value={Math.abs(Number(row.total))} aria-label={`${row.label} sales magnitude`}/>
      <span>{money(row.total)}</span>
    </div>)}
  </section>;
}

export default function SalesSummary() {
  const { api, user } = useApp();
  const [range, setRange] = useState({ start: '', end: '' });
  const [revision, setRevision] = useState(0);
  const [state, setState] = useState({ loading: true });
  useEffect(() => {
    const controller = new AbortController();
    setState({ loading: true });
    Promise.resolve().then(() => api.salesSummary({ ...range, signal: controller.signal }))
      .then(data => { if (!controller.signal.aborted) setState({ data }); })
      .catch(error => { if (!controller.signal.aborted) setState({ error: error.message }); });
    return () => controller.abort();
  }, [api, range, revision]);
  const data = state.data;
  return <>
    <form className="panel sales-filters" onSubmit={event => {
      event.preventDefault();
      const form = new FormData(event.currentTarget);
      setRange({ start: form.get('start'), end: form.get('end') });
    }}>
      <label>From <input name="start" type="date"/></label>
      <label>Through <input name="end" type="date"/></label>
      <button className="button primary">Apply dates</button>
    </form>
    <ResourceState state={{ ...state, retry: () => setRevision(value => value + 1) }}>
      {data && <>
        <div className="stats-grid">
          <Stat title="Gross sales" value={money(data.gross_sales)} icon={PoundSterling}/>
          <Stat title="Returns and cancellations" value={money(data.returns)} icon={PoundSterling}/>
          <Stat title="Net historical sales" value={money(data.net_sales)} icon={PoundSterling}/>
          <Stat title="Invoices" value={data.invoice_count.toLocaleString()} icon={Receipt} note={`${data.cancellation_count.toLocaleString()} cancellations`}/>
          <Stat title="Products" value={data.total_products.toLocaleString()} icon={Package} note="Entire catalog"/>
          <Stat title="Customers" value={data.total_customers.toLocaleString()} icon={Users} note="All customer records"/>
        </div>
        <div className="chart-grid">
          <SalesChart title="Monthly net sales" rows={data.monthly}/>
          <SalesChart title="Net sales by country" rows={data.countries}/>
          <section className="panel"><h2>Best-selling products</h2>
            {!data.top_products.length && <p>No qualifying sales in this range.</p>}
            {data.top_products.map(row => <div className="rank-row" key={row.product_id}>
              <Link to={workspacePath(user.role, `products/${row.product_id}`)}>{row.description || row.stock_code}</Link>
              <span>{row.units.toLocaleString()} units</span>
            </div>)}
          </section>
          <section className="panel"><h2>Recent transactions</h2>
            {!data.recent.length && <p>No invoices in this range.</p>}
            {data.recent.map(row => <div className="rank-row" key={row.invoice_id}>
              <Link to={workspacePath(user.role, `invoices/${row.invoice_id}`)}>{row.invoice_no}</Link>
              <span>{row.country || 'Unknown'} · {row.invoice_date.slice(0, 10)}</span><strong>{money(row.total)}</strong>
            </div>)}
          </section>
        </div>
        <Empty title="Operating expenses unavailable">The historical sales dataset contains no verified operating expenses or purchasing costs.</Empty>
      </>}
    </ResourceState>
  </>;
}
