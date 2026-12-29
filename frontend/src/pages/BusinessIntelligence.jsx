import React, { useEffect, useState } from 'react';
import { BarChart3, CalendarDays, Download } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useApp } from '../contexts/AppContext';
import { money } from '../services/policy';
import './business-intelligence.css';

const count = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 2 });
const modules = {
  forecast: ['Sales forecasting', 'Forecast gross purchase sales from the selected historical cutoff. Compare predictions with a weekly baseline on a later holdout.'],
  segments: ['Customer segmentation', 'Recency, purchase frequency and monetary value for customers with identified invoices. Segments are mutually exclusive.'],
  recommendations: ['Recommendations', 'Find products purchased by customers with similar purchase histories. Recommendations exclude products the selected customer already bought.'],
  basket: ['Market basket', 'Explore product pairs with at least three shared invoices. Confidence is directional. Lift above 1 indicates a pair occurred together more often than expected.'],
  inventory: ['Smart inventory', 'Project unit demand from the final 28 days in the selected period. Shortage estimates compare historical demand projections with available stock at query time.'],
  abc: ['ABC analysis', 'Rank products by gross purchase revenue. Class A covers the first 80%, B the next 15%, and C the remainder. A product crossing a threshold stays in the class it started in.'],
  anomalies: ['Anomaly detection', 'Review unusually high transaction value, unit count or product variety in the last part of the window. Scores use earlier invoices as a reference.'],
  performance: ['AI Model Performance', 'Compare model versions on historical holdouts and review where measured accuracy applies.'],
  reports: ['Advanced reports', 'Explore and export daily gross purchase sales, purchase invoice counts and units from the selected period.'],
};
const columns = {
  forecast: [['date','Date'], ['predicted_gbp','Predicted sales',money]],
  segments: [['segment','Segment'],['customers','Customers'],['avg_recency_days','Avg. recency (days)'],['avg_frequency','Avg. invoices'],['sales_gbp','Gross sales',money]],
  recommendations: [['stock_code','Stock code',String],['product','Recommended product'],['active','Catalog status',value => value ? 'Active' : 'Inactive'],['matching_past_products','Matched products'],['similar_buyers','Similar buyers'],['affinity_score','Affinity'],['explanation','Why this product']],
  basket: [['product','Product A'],['paired_product','Product B'],['together','Shared invoices'],['support','Support',percent],['confidence_a_to_b','A → B',percent],['confidence_b_to_a','B → A',percent],['lift','Lift']],
  inventory: [['stock_code','Stock code',String],['product','Product'],['stock','Current stock'],['predicted_units','Predicted units'],['shortage_units','Potential shortage']],
  abc: [['stock_code','Stock code',String],['product','Product'],['sales_gbp','Gross sales',money],['cumulative_pct','Cumulative revenue %'],['class','Class']],
  anomalies: [['invoice_no','Invoice',String],['invoice_date','Date',value => value.slice(0,10)],['sales_gbp','Gross sales',money],['units','Units'],['products','Products'],['score','Score'],['reasons','Review signals']],
  liveReports: [['date','Order date (UTC)'],['currency','Currency'],['order_value','Order value'],['invoices','Orders'],['units','Units'],['cancelled','Cancelled'],['returned_units','Returned units'],['restocked_units','Restocked units']],
  liveForecast: [['date','Date (UTC)'],['predicted_orders','Predicted orders']],
  reports: [['date','Date'],['sales_gbp','Gross sales',money],['invoices','Purchase invoices'],['units','Units']],
};

function percent(value) { return count.format(Number(value)*100) + '%'; }
function display(value) {
  if (value == null) return 'Unavailable';
  return typeof value === 'number' || /^\d+(\.\d+)?$/.test(value) ? count.format(Number(value)) : value;
}

function groupSales(rows, key, byMonth) {
  const groups = new Map();
  for (const row of rows) {
    const period = byMonth ? row.date.slice(0,7) : row.date;
    groups.set(period, (groups.get(period) || 0) + Number(row[key]));
  }
  return [...groups].map(([label, value]) => ({ label, value }));
}

function Chart({ module, data }) {
  const [group, setGroup] = useState('month');
  const [metric, setMetric] = useState('sales_gbp');
  const [active, setActive] = useState(-1);
  const prediction = module === 'forecast';
  const sales = prediction || module === 'reports';
  const bars = sales
    ? groupSales(prediction ? data.rows : group === 'day' ? data.rows.slice(-31) : data.rows,
      prediction ? 'predicted_gbp' : metric, !prediction && group === 'month')
    : data.rows.slice(0,8).map(row => ({ label: row.segment || row.stock_code, value: Number(row.customers ?? row.sales_gbp) }));
  const peak = Math.max(1, ...bars.map(bar => bar.value));
  const renderValue = prediction || module === 'abc' || (module === 'reports' && metric === 'sales_gbp') ? money : display;
  const selected = bars[active];
  const heading = prediction ? 'Predicted daily sales' : {reports: { sales_gbp: 'Historical gross sales', invoices: 'Historical purchase invoices', units: 'Historical units sold' }[metric], segments: 'Customers by segment', abc: 'Highest revenue products'}[module];
  return <section className="bi-panel bi-chart" aria-label={heading}>
    <div className="bi-panel-title"><h3>{heading}</h3>
      {module === 'reports' && <div className="bi-chart-options">
        <label>Metric <select value={metric} onChange={e => { setMetric(e.target.value); setActive(-1); }}><option value="sales_gbp">Sales</option><option value="invoices">Invoices</option><option value="units">Units</option></select></label>
        <label>Group <select value={group} onChange={e => { setGroup(e.target.value); setActive(-1); }}><option value="month">By month</option><option value="day">Last 31 days</option></select></label>
      </div>}
    </div>
    <div className="bi-plot" data-prediction={prediction}>
      {bars.map((bar, index) => <button key={bar.label} type="button" title={bar.label + ' · ' + renderValue(bar.value)}
        aria-label={bar.label + ', ' + renderValue(bar.value)} aria-pressed={active === index}
        onMouseEnter={() => setActive(index)} onFocus={() => setActive(index)} onClick={() => setActive(index)}
        style={{ '--bar-height': Math.max(1, bar.value/peak*100) + '%' }}><span/></button>)}
    </div>
    <div className="bi-chart-scale"><span>{bars[0]?.label}</span><output>{selected ? selected.label + ' · ' + renderValue(selected.value) : 'Select a bar to inspect its value'}</output><span>{bars.at(-1)?.label}</span></div>
  </section>;
}

function Evaluation({ module, data, live }) {
  if (!data.evaluation) return null;
  const result = data.evaluation;
  const forecast = module === 'forecast';
  const error = forecast ? result.model : result;
  return <section className="bi-panel bi-evaluation">
    <div><h3>Historical backtest</h3><p>{result.start} to {result.end}</p></div>
    <dl>
      {forecast && <div><dt>Selected model</dt><dd>{data.model}</dd></div>}
      <div><dt>Mean absolute error</dt><dd>{forecast ? (live ? count.format(error.mae) + ' orders / day' : money(error.mae)) : count.format(error.mae) + ' units / SKU'}</dd></div>
      <div><dt>Weighted absolute percentage error</dt><dd>{error.wape_pct == null ? 'Unavailable' : count.format(error.wape_pct) + '%'}</dd></div>
      {forecast && <div><dt>Weekly baseline error</dt><dd>{result.baseline.wape_pct == null ? 'Unavailable' : count.format(result.baseline.wape_pct) + '%'}</dd></div>}
    </dl>
  </section>;
}

function ResultsTable({ columns: fields, rows, caption }) {
  return <div className="bi-panel bi-table" tabIndex={0} role="region" aria-label={caption}>
    <table><caption>{caption}</caption><thead><tr>{fields.map(([key,label]) => <th scope="col" key={key}>{label}</th>)}</tr></thead>
      <tbody>{rows.map((row, index) => <tr key={(row.date && row.date + (row.currency || '')) || row.invoice_no || row.segment || index}>{fields.map(([key,,format = display]) =>
        <td key={key}>{format(row[key])}</td>)}</tr>)}</tbody>
    </table>
  </div>;
}

function ModelPerformance({ data }) {
  const rows = data.rows.map(row => ({
    ...row, earlier: (row.evaluation.prior_phase ?? row.evaluation.previous)?.wape_pct,
    current: (row.target === 'Sales' ? row.evaluation.model : row.evaluation).wape_pct,
    folds: row.evaluation.selection_folds,
    holdout: [row.evaluation.start,row.evaluation.end],
    coverage: row.target === 'Sales' ? row.horizon + ' daily observations' : row.evaluation.products + ' SKUs',
  }));
  const ranking = data.recommendation_evaluation;
  const readiness = data.live_readiness;
  return <>
    <p className="bi-note">{data.days ?? 0} calendar days of Online Retail data. Forecasts are historical simulations.
      WAPE is total absolute error divided by total observed volume.</p>
    <p className="bi-note">{data.evaluated_at ? 'Forecast evaluation updated ' + data.evaluated_at.slice(0,10) + ' UTC. ' : 'Historical evaluation unavailable. '}
      Live shortage accuracy and supervised anomaly accuracy are unavailable.</p>
    {rows.length > 0 && <ResultsTable columns={[['target','Target'],['horizon','Horizon (days)'],['model','Selected model'],
      ['earlier','Previous WAPE %'],['current','Current WAPE %'],['folds','Selection folds'],
      ['coverage','Holdout coverage'],['holdout','Holdout dates',([start,end]) => <>{start}<br/>{end}</>]]} rows={rows} caption="Forecast model comparison"/>}
    {readiness && <section className="bi-panel">
      <h3>Live data readiness</h3>
      <p>Orders {readiness.orders_available ? 'available' : 'unavailable'} · Stock {readiness.stock_available ? 'available' : 'unavailable'} · Returns {readiness.returns_available ? 'available' : 'unavailable'}</p>
      {readiness.checks && <p>{display(readiness.checks.orders)} orders checked · {display(readiness.checks.invalid_item_arrays + readiness.checks.invalid_totals + readiness.checks.invalid_status)} failed data checks</p>}
      {readiness.evaluations.map(row => <p key={row.horizon}>{row.horizon}-day forecast · {row.calendar_days} observed days · {row.ready ? 'Candidate evaluation ready' : 'More history or nonzero holdout demand required'}</p>)}
    </section>}
    {ranking && <>
      <p className="bi-note">{ranking.selected_model} selected before the final holdout. Evaluation {ranking.evaluated_on} · {ranking.eligible} eligible customers of {ranking.sample} · {ranking.start} to {ranking.end}</p>
      <ResultsTable columns={[['model','Ranking model'],['precision','Precision@25 %'],['recall','Recall@25 %']]}
        rows={ranking.rows} caption="Recommendation model comparison"/>
    </>}
  </>;
}

export default function BusinessIntelligence() {
  const { api, stream } = useApp();
  const [module, setModule] = useState('forecast');
  const [draft, setDraft] = useState({ start: '', end: '', horizon: '30', customer_id: '', segment: '', abc_class: '', source: 'historical', strategy: 'peers' });
  const [applied, setApplied] = useState(draft);
  const [result, setResult] = useState({ key: '', data: null, error: '' });
  const [exporting, setExporting] = useState('');
  const [exportError, setExportError] = useState('');
  const needsCustomer = module === 'recommendations';
  const forecasts = module === 'forecast' || module === 'inventory';
  const supportsLive = forecasts || module === 'reports';
  const live = supportsLive && applied.source === 'live';
  const filters = Object.fromEntries(Object.entries(applied).filter(([key, value]) => value &&
    (key !== 'customer_id' || needsCustomer) && (key !== 'horizon' || forecasts) && (key !== 'segment' || module === 'segments') && (key !== 'abc_class' || module === 'abc') && (key !== 'source' || supportsLive) && (key !== 'strategy' || needsCustomer)));
  const query = module === 'performance' ? '' : new URLSearchParams(filters).toString();
  const requestKey = module + '?' + query;
  const data = result.key === requestKey ? result.data : null;
  const error = result.key === requestKey ? result.error : '';
  const waitingForCustomer = needsCustomer && !applied.customer_id;
  useEffect(() => {
    if (waitingForCustomer) return;
    const controller = new AbortController();
    api.intelligence(module, new URLSearchParams(query), controller.signal)
      .then(data => { if (!controller.signal.aborted) setResult({ key: requestKey, data, error: '' }); })
      .catch(error => { if (!controller.signal.aborted) setResult({ key: requestKey, data: null, error: error.message }); });
    return () => controller.abort();
  }, [api, module, query, requestKey, waitingForCustomer]);

  async function exportFile(format) {
    setExporting(format);
    setExportError('');
    try {
      const blob = await api.intelligenceExport(format, filters);
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'retail-studio-sales.' + format;
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) { setExportError(error.message); }
    finally { setExporting(''); }
  }

  const total = data?.rows.reduce((sum, row) => sum+Number(row.predicted_orders ?? row.predicted_gbp ?? row.sales_gbp ?? 0), 0);
  const hasRows = Boolean(data?.rows.length);
  const note = live ? {reports: 'Order values stay in their original currencies. Cancelled orders are counted separately.', inventory: data?.explanation, forecast: data?.explanation}[module] : {

    forecast: 'Historical simulation. Forecasts begin after the selected cutoff. ' + (data?.explanation || ''),
    inventory: 'Historical demand simulation with current available stock shown separately. ' + (data?.explanation || ''),
    segments: 'Inactive: over 90 days since last purchase. New: one purchase in the last 30 days. High value: top spend tier. Loyal: at least three invoices and a purchase within 60 days. Remaining customers are grouped as Other.',
    basket: data?.coverage && count.format(data.coverage.eligible) + ' invoices included · ' + count.format(data.coverage.excluded) + ' excluded for containing over 30 distinct products.',
    abc: 'Product rows show up to 100 results ranked by revenue. Choose a class to inspect its highest-revenue products.',
    anomalies: 'A robust score of at least 3.5 flags unusually high value, units or variety against earlier invoices. Each row shows which signals crossed the threshold.',
  }[module];

  return <div className="bi-workspace">
    <div className="bi-heading"><div><h1>AI &amp; Business Intelligence</h1><p>Online Retail invoice intelligence for merchandising and planning.</p></div><span><BarChart3 size={16}/> {live ? 'PostgreSQL · Retail Studio orders' : 'PostgreSQL · Online Retail'}</span></div>
    <Link className="button secondary" to="/app/intelligence/live">Real-Time Analytics</Link>
    {!stream?.enabled ? <small role="status">Unavailable · Stream reader is not configured on this server.</small>
      : stream.connection !== 'Live' && <small role="status">Offline · Waiting for the stream services.</small>}
    <nav className="bi-modules" aria-label="Intelligence modules">{Object.entries(modules).map(([key,[label]]) =>
      <button key={key} type="button" aria-current={module === key ? 'page' : undefined} onClick={() => { setModule(key); setExportError(''); }}>{label}</button>)}</nav>
    <section className="bi-module">
      <header className="bi-module-heading"><div><h2>{modules[module][0]}</h2><p>{live ? (module === 'reports' ? 'Orders recorded through Retail Studio, grouped by order date and currency.' : module === 'forecast' ? 'Predict daily order counts from completed UTC days. Monetary amounts remain in the reports workspace.' : 'Recent demand from Retail Studio orders and current available stock.') : modules[module][1]}</p></div>
        {data?.period && <div className="bi-period"><CalendarDays size={16}/> {data.period.start} to {data.period.end}</div>}</header>
      {module !== 'performance' && <form className="bi-filters" onSubmit={e => { e.preventDefault(); setApplied(draft); }}>
        {supportsLive && <label>Data source <select value={draft.source} onChange={e => setDraft({ ...draft, source: e.target.value, start: '', end: '' })}>
          <option value="historical">Historical invoices</option><option value="live">Live Retail Studio orders</option>
        </select></label>}
        <label>From <input type="date" value={draft.start} onChange={e => setDraft({ ...draft, start: e.target.value })} max={draft.end || undefined}/></label>
        <label>Through <input type="date" value={draft.end} onChange={e => setDraft({ ...draft, end: e.target.value })} min={draft.start || undefined}/></label>
        {forecasts && <label>Forecast horizon <select value={draft.horizon} onChange={e => setDraft({ ...draft, horizon: e.target.value })}>
          {[7,30,90].map(value => <option key={value} value={value}>{value} days</option>)}</select></label>}
        {needsCustomer && <label>Historical customer ID <input inputMode="numeric" pattern="[1-9][0-9]{0,18}" required value={draft.customer_id} onChange={e => setDraft({ ...draft, customer_id: e.target.value })}/></label>}
        {needsCustomer && <label>Recommendation model <select value={draft.strategy} onChange={e => setDraft({ ...draft, strategy: e.target.value })}>
          <option value="peers">Similar customers</option><option value="items">Similar products</option>
          <option value="popularity">Popularity</option><option value="hybrid">Hybrid</option>
        </select></label>}
        {module === 'segments' && <label>Customer segment  <select value={draft.segment} onChange={e => setDraft({ ...draft, segment: e.target.value })}>
          <option value="">All segments</option>{['Loyal','New','Inactive','High value','Other'].map(value => <option key={value}>{value}</option>)}
        </select></label>}
        {module === 'abc' && <label>Revenue class <select value={draft.abc_class} onChange={e => setDraft({ ...draft, abc_class: e.target.value })}>
          <option value="">All classes</option>{['A','B','C'].map(value => <option key={value}>{value}</option>)}
        </select></label>}
        <button type="submit" className="bi-primary">Apply filters</button>
      </form>}
      {waitingForCustomer && <p className="bi-panel bi-status">Enter a customer record ID from the Customers workspace to view suggestions.</p>}
      {!waitingForCustomer && !data && !error && <p className="bi-panel bi-status" role="status">{live ? 'Reading live order data…' : 'Reading historical invoice data…'}</p>}
      {error && <p className="bi-panel bi-status" role="alert">{error}</p>}
      {note && <p className="bi-note">{note}</p>}
      {data && !hasRows && module !== 'performance' && <p className="bi-panel bi-status">{data.available === false ? 'Live order access is unavailable in this database profile.' : 'No results for this selection. Try a broader date range or another customer.'}</p>}
      {module === 'performance' && data && <ModelPerformance data={data}/>}
      {hasRows && module !== 'performance' && <>
        {(module === 'forecast' || module === 'reports' && !live) && <div className="bi-summary">
          <div><span>{live ? 'Predicted orders' : forecasts ? 'Predicted gross sales' : 'Historical gross sales'}</span><strong>{live ? display(total) : money(total)}</strong></div>
          <div><span>{forecasts ? 'Forecast days' : 'Days in report'}</span><strong>{display(data.rows.length)}</strong></div>
          {module === 'reports' && <div><span>Purchase invoices</span><strong>{display(data.rows.reduce((sum,row) => sum+Number(row.invoices),0))}</strong></div>}
        </div>}
        {module === 'abc' && <div className="bi-summary">{data.classes?.map(row => <div key={row.class}><span>Class {row.class} · {display(row.products)} products</span><strong>{money(row.sales_gbp)}</strong></div>)}</div>}
        {['forecast','reports','abc','segments'].includes(module) && !live && <Chart key={module} module={module} data={data}/>}
        <Evaluation module={module} data={data} live={live}/>
        {module === 'reports' && <div className="bi-actions">
          {['pdf','xlsx','csv'].map(format => <button type="button" key={format} disabled={Boolean(exporting)} onClick={() => exportFile(format)}><Download size={16}/>{exporting === format ? 'Preparing…' : format === 'xlsx' ? 'Excel' : format.toUpperCase()}</button>)}
        </div>}
        {exportError && <p role="alert">{exportError}</p>}
        <ResultsTable columns={live && module === 'inventory'
          ? [...columns.inventory, ['observation_days','Observed days'],['shortage_date','Projected shortage (UTC)'],
             ['reserved_orders','Order reservations'],['reserved_manual','Manual reservations'],['incoming','Expected receipt units'],['expected','Expected receipt date'],['shortage_with_incoming','Shortage if receipt arrives'],['action','Suggested action']]
          : columns[live && module === 'forecast' ? 'liveForecast' : live && module === 'reports' ? 'liveReports' : module]} rows={data.rows} caption={module === 'reports' ? (live ? 'Daily live orders' : 'Daily historical results') : modules[module][0] + ' results'}/>
        {module === 'segments' && (data.members?.length ? <ResultsTable rows={data.members} caption="Matching customers · up to 100 by gross sales"
          columns={[["customer_id","Customer ID",id => <Link to={'/app/customers/' + id}>{id}</Link>],['segment','Segment'],['recency_days','Days since purchase'],['frequency','Purchase invoices'],['monetary_gbp','Gross sales',money]]}/>
          : <p className="bi-note">No customers in the selected segment.</p>)}
      </>}
    </section>
  </div>;
}
