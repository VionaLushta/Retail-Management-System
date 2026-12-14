import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { Package, PoundSterling, Receipt, Users } from 'lucide-react';
import { Badge, Bars, Empty, ResourceState, Stat } from '../components/UI';
import { useResource } from '../hooks/useResource';
import { money } from '../services/policy';

const caption = { day: 10, month: 7, year: 4 };

function FinanceChart({ title, rows, field, group, currency = true }) {
  if (rows === null) return <section className="panel"><h2>{title}</h2><p>Expense records are unavailable.</p></section>;
  if (!rows.length) return <section className="panel"><h2>{title}</h2><p>No records for the selected period.</p></section>;
  const values = rows.map(row => ({ label: row.period.slice(0, caption[group]), value: row[field] }));
  return <Bars title={title} values={values} currency={currency} source="Database" scroll/>;
}

export default function LiveFinance({ filters = false }) {
  const [range, setRange] = useState({ start:'', end:'', group:'month', currency:'GBP' });
  const state = useResource('finance/report', range);
  const data = state.data;
  function applyRange(event) {
    event.preventDefault();
    const dates = Object.fromEntries(new FormData(event.currentTarget));
    setRange(current => ({ ...current, ...dates }));
  }
  return <>
    {filters && <form className="panel table-toolbar" onSubmit={applyRange}>
      <label>From<input type="date" name="start" min="1900-01-01" max="9998-12-31"/></label>
      <label>Through<input type="date" name="end" min="1900-01-01" max="9998-12-31"/></label>
      <label>Group by<select name="group" defaultValue="month">
        <option value="day">Day</option><option value="month">Month</option><option value="year">Year</option>
      </select></label>
      <button type="submit" className="button primary">Apply dates</button>
    </form>}
    <label>Order currency<select value={range.currency}
      onChange={event => setRange(current => ({ ...current, currency: event.target.value }))}>
      <option value="GBP">GBP</option><option value="EUR">EUR</option>
    </select></label>
    <ResourceState state={state}>{data && <>
      <p className="table-note">{data.start} through {data.end} inclusive (UTC). Orders are grouped by creation date.</p>
      <div className="stats-grid">
        <Stat title="Recorded orders" value={data.order_count.toLocaleString()} icon={Receipt}/>
        <Stat title="Recorded order value" value={money(data.order_value, data.currency)} icon={PoundSterling} note="Includes cancelled orders"/>
        <Stat title="Cancelled orders" value={data.cancelled_order_count?.toLocaleString() ?? 'Unavailable'} icon={Receipt}/>
        <Stat title="Cancelled order value" value={data.cancelled_order_value == null ? 'Unavailable' : money(data.cancelled_order_value, data.currency)} icon={PoundSterling}/>
        <Stat title="Customer accounts" value={data.customer_count.toLocaleString()} icon={Users} note="All time"/>
        <Stat title="Products" value={data.product_count.toLocaleString()} icon={Package} note="All catalog statuses"/>
      </div>
      <p className="notice">Recorded orders include all statuses, including cancellations. Realized revenue and profit are unavailable because verified payments and complete costs are unavailable.</p>
      <div className="chart-grid">
        <FinanceChart title="Order value by period" rows={data.orders} field="order_value" group={data.group} currency={data.currency || "GBP"}/>
        <FinanceChart title="Orders by period" rows={data.orders} field="order_count" group={data.group} currency={false}/>
        {filters && data.currency !== 'EUR' && <FinanceChart title={data.expense_total === null ? 'Recorded expenses' : `Recorded expenses · ${money(data.expense_total)}`}
          rows={data.expenses} field="amount" group={data.group}/>}
        <section className="panel">
          <div className="panel-heading"><h2>Most ordered products</h2><Badge>Recorded units</Badge></div>
          <p className="muted">Quantities include items from cancelled orders.</p>
          {data.top_products.length ? data.top_products.map(row => <div className="rank-row" key={row.product_id}>
            <div><Link to={`/app/products/${row.product_id}`}>{row.description || row.stock_code}</Link>
              <small>{row.stock_code}</small></div><strong>{row.quantity} units</strong>
          </div>) : <Empty title="No products ordered in this period"/>}
        </section>
      </div>
    </>}</ResourceState>
  </>;
}
