import React, { useState } from 'react';
import { Coins, Download, Receipt, Wallet } from 'lucide-react';
import { Bars, ResourceState, Stat } from '../components/UI';
import { useResource } from '../hooks/useResource';
import { useApp } from '../contexts/AppContext';
import { money } from '../services/policy';

const metrics = [
  ['order_value', 'Order value', 'Includes cancelled orders', Receipt],
  ['invoiced_amount', 'Invoiced amount', 'Gross issued, including void invoices', Receipt],
  ['collected_payments', 'Collected payments', 'Confirmed ledger payments', Wallet],
  ['outstanding_balance', 'Outstanding balance', 'Current balance of invoices issued in period', Wallet],
  ['refunds', 'Refunds', 'Recorded refund events', Coins],
  ['net_collections', 'Net collections', 'Collected payments minus refunds', Coins],
  ['cancellation_rate', 'Cancellation rate', 'Current status of orders placed in period', Receipt],
  ['expenses', 'Expenses (GBP)', 'Active expense records', Wallet],
];

function metricValue(key, value, currency) {
  if (value == null) return key === 'cancellation_rate' ? 'N/A' : 'Unavailable';
  return key === 'cancellation_rate' ? value + '%' : money(value, key === 'expenses' ? 'GBP' : currency);
}

export default function FinancialPerformance() {
  const { api } = useApp();
  const [range, setRange] = useState({ start:'', end:'', group:'month', currency:'GBP' });
  const [exporting, setExporting] = useState('');
  const [error, setError] = useState('');
  const state = useResource('finance/performance', range);
  const data = state.data;

  function apply(event) {
    event.preventDefault();
    setError('');
    setRange(Object.fromEntries(new FormData(event.currentTarget)));
  }

  async function exportFile(format) {
    setExporting(format);
    setError('');
    try {
      const filters = {start:data.start, end:data.end, group:data.group, currency:data.currency};
      const blob = await api.financialExport(format, filters);
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'retail-financial-' + data.currency + '.' + format;
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) {
      setError(err.message);
    } finally {
      setExporting('');
    }
  }

  return <>
    <form className="panel table-toolbar" onSubmit={apply}>
      <label>From<input name="start" type="date" min="1900-01-01" max="9998-12-31"/></label>
      <label>Through<input name="end" type="date" min="1900-01-01" max="9998-12-31"/></label>
      <label>Group by<select name="group" defaultValue="month"><option value="day">Day</option><option value="month">Month</option><option value="year">Year</option></select></label>
      <label>Currency<select name="currency"><option>GBP</option><option>EUR</option></select></label>
      <button className="button primary" type="submit">Apply filters</button>
    </form>
    <ResourceState state={state}>{data && <>
      <div className="panel table-toolbar">
        <p>{data.start} through {data.end} (UTC) · {data.currency}</p>
        <div className="button-group">
          {['csv', 'xlsx'].map(format => <button key={format} type="button" disabled={Boolean(exporting)}
            onClick={() => exportFile(format)}><Download size={16}/>{exporting === format ? 'Preparing…' : format === 'xlsx' ? 'Excel' : 'CSV'}</button>)}
        </div>
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="stats-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 190px), 1fr))", overflowWrap: "anywhere" }}>
        {metrics.map(([key, title, note, icon]) => <Stat key={key} title={title}
          value={metricValue(key, data.summary[key], data.currency)} icon={icon} note={note}/>)}
      </div>
      <p className="notice">{data.notes}</p>
      <section className="panel">
        <h2>Financial checks</h2>
        <p className="muted">Orders placed in this period ({data.currency}). Each check counts affected orders using their full payment history.</p>
        <ul>
          <li>Confirmed orders without an invoice: {data.quality.missing_invoices}</li>
          <li>Invoice total mismatches: {data.quality.total_mismatches}</li>
          <li>Payments above the invoice total: {data.quality.overpayments}</li>
          <li>Refunds above payments: {data.quality.excess_refunds}</li>
          <li>Order and invoice currency mismatches: {data.quality.currency_mismatches}</li>
        </ul>
      </section>
      <div className="chart-grid">
        {metrics.filter(([key]) => ['order_value','invoiced_amount','collected_payments','refunds'].includes(key))
          .map(([key,title]) => <Bars key={key} title={title + ' · ' + data.currency}
            values={data.rows.map(row => ({label:row.period.slice(0,{day:10,month:7,year:4}[data.group]), value:row[key]}))}
            currency={false} source="Database" scroll/>)}
      </div>
      <section className="panel">
        <h2>Financial performance by period</h2>
        <div className="table-scroll"><table>
          <thead><tr><th scope="col">Period</th><th scope="col">Orders</th><th scope="col">Cancelled</th>{metrics.map(([key,title]) => <th scope="col" key={key}>{title}</th>)}</tr></thead>
          <tbody>{data.rows.map(row => <tr key={row.period}><th scope="row">{row.period}</th>
            <td>{row.order_count}</td><td>{row.cancelled_order_count}</td>
            {metrics.map(([key]) => <td key={key}>{metricValue(key,row[key],data.currency)}</td>)}</tr>)}</tbody>
        </table></div>
      </section>
    </>}</ResourceState>
  </>;
}
