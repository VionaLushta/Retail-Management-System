import React, { useEffect, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowUpRight, Package, Users, Receipt, PoundSterling, Plus, Search, Download, Pencil, Trash2, ArrowLeft, ShieldCheck, X } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { useResource } from '../hooks/useResource';
import { Badge, Bars, DataTable, Empty, Modal, PageHeading, Pagination, ProductArt, ResourceState, Stat } from '../components/UI';
import { money, pence, roles, unavailable, workspacePath } from '../services/policy';
import { provenance } from '../services/product-images';
import { products, customers, invoices, expenses } from '../demo/fixtures';
import TeamAccountDialog, { teamRoles } from './TeamAccountDialog';
import LiveFinance from './LiveFinance';
import FinancialPerformance from './FinancialPerformance';
import SalesSummary from './SalesSummary';
import { AdminExtras } from '../components/StoreExtras';
import OperationsOverview from '../components/OperationsOverview';
import ProductDialog from './ProductDialog';
import { BulkPromotions, ProductActions, ProductSummary, PricingDialog, exportSelectedProducts } from './ProductPricing';
import { CustomerDialog, CustomerHistory } from './CustomerManagement';
import { ActivityTimeline, InternalAdminNotes, ProductInventorySummary, ProductSalesSummary } from '../components/EntityProfileSections';

const names = row => [row.first_name, row.last_name].filter(Boolean).join(' ') || 'Name not provided';
function sum(rows, key) { return rows.reduce((total, row) => total + pence(row[key]), 0) / 100; }
export function DemoReports({ expense = false }) {
  const rows = expense ? expenses : invoices;
  const field = expense ? 'amount' : 'total';
  const periods = ['Jan','Feb','Mar','Apr','May','Jun'].map((label, index) => ({ label,
    value: sum(rows.filter(row => Number((row.date || row.invoice_date).slice(5, 7)) === index + 1), field) }));
  const groups = expense ? ['Premises','Logistics','Software'].map(label => ({ label, value: sum(expenses.filter(row => row.category === label), 'amount') })) :
    ['United Kingdom','Germany','France'].map(label => ({ label, value: sum(invoices.filter(row => row.customer.country === label), 'total') }));
  return <div className="chart-grid"><Bars title={expense ? 'Monthly expenses' : 'Revenue trends'} values={periods}/><Bars title={expense ? 'Expenses by category' : 'Sales by country'} values={groups} color="mint"/></div>;
}

export function Overview() {
  const { demo, user } = useApp();
  const expense = user.role === 'expense_demo';
  return <><PageHeading eyebrow="YOUR WORKSPACE AT A GLANCE" title={expense ? 'Expense overview' : 'Business overview'} description={demo ? 'A little perspective on a growing business. Synthetic January–June 2026 fixtures.' : 'Recorded orders and business totals.'} action={<Badge tone="green">{demo ? 'Synthetic workspace' : (roles[user.role]?.title || 'Account overview')}</Badge>}/>
    {demo ? <><div className="stats-grid">{expense ? <><Stat title="Total expenses" value={money(sum(expenses, 'amount'))} icon={PoundSterling} note="All synthetic fixture periods"/><Stat title="June expenses" value={money(sum(expenses.filter(r => r.date.startsWith('2026-06')), 'amount'))} icon={Receipt} note="Synthetic June 2026"/><Stat title="Categories" value="3" icon={Package} note="Synthetic expense groups"/><Stat title="Expense records" value={expenses.length} icon={Receipt} note="Baseline demo fixtures"/></> : <><Stat title="Total revenue" value={money(sum(invoices, 'total'))} icon={PoundSterling} note="Synthetic invoices · GBP"/><Stat title="Total products" value={products.length} icon={Package} note="Complete Online Retail source catalog"/><Stat title="Total customers" value={customers.length} icon={Users} note="Synthetic profiles"/><Stat title="Total invoices" value={invoices.length} icon={Receipt} note="Synthetic sales records"/></>}</div><DemoReports expense={expense}/>{expense ? <section className="panel"><div className="panel-heading"><h2>Recent expenses</h2><Link to="/app/expenses">View expense workspace <ArrowUpRight size={15}/></Link></div>{expenses.slice(0, 3).map(row => <div className="rank-row" key={row.id}><span className="square-icon"><Receipt size={19}/></span><div><strong>{row.title}</strong><small>{row.category} · {row.date}</small></div><strong>{money(row.amount)}</strong></div>)}</section> : <div className="chart-grid"><RecentInvoices/><BestSellers/></div>}</> : <>{user.role === 'super_admin' && <><OperationsOverview/>{import.meta.env?.DEV && <AdminExtras/>}</>}<LiveFinance/></>}
    <section className="insight-strip"><ShieldCheck/><div><strong>A workspace you can trust</strong><p>{demo ? 'This workspace never connects to PostgreSQL. Demo actions are never real transactions.' : 'The API remains the authority for access. Team changes require administrator access.'}</p></div></section></>;
}
function RecentInvoices() {
  const { user } = useApp();
  return <section className="panel"><div className="panel-heading"><h2>Recent transactions</h2><Link to={workspacePath(user.role, 'invoices')}>View all <ArrowUpRight size={15}/></Link></div>{[...invoices].sort((a,b) => b.invoice_date.localeCompare(a.invoice_date)).slice(0,4).map(row => <div className="rank-row" key={row.invoice_id}><span className="square-icon"><Receipt size={19}/></span><div><Link to={workspacePath(user.role, `invoices/${row.invoice_id}`)}>{row.invoice_no}</Link><small>{row.customer.country} · {row.invoice_date.slice(0,10)}</small></div><strong>{money(row.total)}</strong></div>)}</section>;
}
function BestSellers() {
  const { user } = useApp();
  const ranked = products.map(product => ({ ...product, units: invoices.flatMap(row => row.items).filter(item => item.product.product_id === product.product_id).reduce((total,item) => total+item.quantity,0) })).sort((a,b) => b.units-a.units);
  return <section className="panel"><div className="panel-heading"><h2>Best-selling products</h2><Badge>Demo units</Badge></div>{ranked.slice(0,4).map((row,i) => <div className="rank-row" key={row.product_id}><span className="rank">0{i+1}</span><div><Link to={workspacePath(user.role, `products/${row.product_id}`)}>{row.description}</Link><small>{row.stock_code}</small></div><strong>{row.units} units</strong></div>)}</section>;
}
export function Reports() {
  const { demo, user } = useApp();
  const [report, setReport] = useState('orders');
  return <><PageHeading eyebrow="THE BIGGER PICTURE" title="Reports & analytics" description="Understand the story behind your numbers."/>{demo ? <><div className="notice">DEMO DATA · Baseline synthetic fixtures only. These are not live financial reports or edited expense-session totals.</div><DemoReports expense={user.role === 'expense_demo'}/>{user.role !== 'expense_demo' && <div className="chart-grid"><BestSellers/><section className="panel"><h2>Customer analytics</h2>{customers.map(row => <div key={row.customer_id} className="rank-row"><div><strong>{names(row)}</strong><small>{row.country}</small></div><span>{invoices.filter(i => i.customer.customer_id === row.customer_id).length} demo invoices</span></div>)}</section></div>}<p className="muted">Limitations: a small synthetic sample, one currency and six fixture months; no forecasting, causal inference or production performance claims.</p></> : <>
      <div className="button-group" style={{ flexWrap: "wrap", marginBottom: 16 }} role="group" aria-label="Report view">
        <button className={report === "orders" ? "button primary" : "button secondary"} aria-pressed={report === 'orders'} onClick={() => setReport('orders')}>Order reports</button>
        <button className={report === "financial" ? "button primary" : "button secondary"} aria-pressed={report === 'financial'} onClick={() => setReport('financial')}>Financial performance</button>
        <button className={report === "sales" ? "button primary" : "button secondary"} aria-pressed={report === 'sales'} onClick={() => setReport('sales')}>Historical sales</button>
      </div>
      {report === 'sales' ? <SalesSummary/> : report === 'financial' ? <FinancialPerformance/> : <LiveFinance filters/>}
    </>}</>;
}
export function TeamAccounts() {
  const { accountApi, user, demo } = useApp();
  const [account, setAccount] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function lookup(event) {
    event.preventDefault();
    if (busy) return;
    const email = new FormData(event.currentTarget).get('email');
    setBusy(true);
    setError('');
    setAccount(null);
    try {
      setAccount(await accountApi.lookupAccount(email));
    } catch (failure) {
      setError(failure.status === 404 ? 'No account found for this email address.' : failure.message);
    } finally {
      setBusy(false);
    }
  }

  return <>
    <PageHeading title="Team Accounts" description="Create accounts and change roles for existing accounts by email."/>
    {!demo && <><section className="panel team-actions">
      <Link className="button primary" to="/app/users/create">Create account</Link>
      <Link className="button secondary" to="/app/users/change-role">Change account role</Link>
    </section>
    <section className="panel account-management-form">
      <h2>Find an account</h2>
      <form onSubmit={lookup}>
        <label>Account email<input type="email" name="email" maxLength={255} autoComplete="off" required/></label>
        <button className="button secondary" disabled={busy}>{busy ? 'Searching…' : 'Find account'}</button>
      </form>
      {error && <p role="alert" className="field-error">{error}</p>}
      {account && <div className="account-lookup-result">
        <dl aria-live="polite">
          <dt>Account</dt><dd>{names(account)} · {account.email}</dd>
          <dt>Current role</dt><dd>{roles[account.role].title}</dd>
          <dt>Status</dt><dd>{account.is_active ? 'Active' : 'Inactive'}</dd>
        </dl>
        {account.email !== user.email && <Link className="button primary" to="/app/users/change-role"
          state={{ email: account.email }}>Change role for this account</Link>}
      </div>}
    </section>
    </>}
    <TeamList/>
  </>;
}

export function RecordList({ resource, selectedId }) {
  const { user, demo, api } = useApp();
  const manageProducts = resource === 'products' && user.role === 'super_admin' && !demo;
  const manageCustomers = resource === 'customers' && user.role === 'super_admin' && !demo;
  const [creatingCustomer, setCreatingCustomer] = useState(false);
  const [createdCustomer, setCreatedCustomer] = useState(null);
  const [creatingProduct, setCreatingProduct] = useState(false);
  const [selectedProducts, setSelectedProducts] = useState([]);
  const [bulk, setBulk] = useState(false);
  const [productFeedback, setProductFeedback] = useState('');
  const [exportError, setExportError] = useState('');
  const [productRevision, refreshProductSummary] = useState(0);
  function productSaved(message) {
    setProductFeedback(message);
    refreshProductSummary(value => value + 1);
    setBulk(false);
    setSelectedProducts([]);
    state.retry();
  }
  const [createdProduct, setCreatedProduct] = useState(null);
  const explorer = user.role === 'supervisor';
  const detailPanel = useRef(null);
  useEffect(() => {
    if (selectedId) detailPanel.current?.focus();
  }, [selectedId]);
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState({ key: '', reverse: false });
  const [filter, setFilter] = useState('');
  const [productFilters, setProductFilters] = useState({});
  const state = useResource(resource, { page, search, ...productFilters,
    catalogStatus: resource === 'products' ? filter : undefined,
    country: resource === 'customers' ? filter : undefined,
    year: resource === 'invoices' ? filter : undefined,
    sort: sort.key, direction: sort.key ? (sort.reverse ? 'desc' : 'asc') : undefined,
  });
  const rows = state.data?.items || [];
  const title = resource[0].toUpperCase() + resource.slice(1);
  const filterLabel = { products: 'Catalog status', customers: 'Customer country', invoices: 'Invoice year' }[resource];
  const searchLabel = {
    products: 'Search by stock code or description',
    customers: 'Search by source customer ID',
    invoices: 'Search by invoice number',
  }[resource];
  const key = { products: 'product_id', customers: 'customer_id', invoices: 'invoice_id' }[resource];
  const detail = row => <Link className="row-link" to={`/app/${resource}/${row[key]}`}
    aria-label={`View record ${recordTitle(resource, row)}, ID ${row[key]}`}
    aria-current={String(row[key]) === selectedId ? 'true' : undefined}>View <ArrowUpRight size={14}/></Link>;
  const columns = resource === 'products' ? [
    ...(manageProducts ? [{ key:'selection', label:'Select', render:row => <input type="checkbox"
      aria-label={'Select ' + row.stock_code} checked={selectedProducts.includes(row.product_id)}
      disabled={selectedProducts.length >= 100 && !selectedProducts.includes(row.product_id)}
      onChange={event => setSelectedProducts(ids => event.target.checked ? [...ids, row.product_id] : ids.filter(id => id !== row.product_id))}/> }] : []),
    { key:'description', label:'Product', sortable:true, render:row => <div className="product-cell"><ProductArt product={row} small index={row.product_id}/><div><strong>{row.catalog_metadata?.name || row.description || 'Description not provided'}</strong><small>{row.stock_code}</small></div></div> },
    { key:'stock_code', label:'Stock code', sortable:true },
    { key:'current_price', label:manageProducts ? 'Regular price' : 'Price', sortable:true, render:row => money(row.regular_price ?? row.current_price) },
    ...(manageProducts ? [
      { key:'final', label:'Selling price', render:row => <>{money(row.current_price)} {Number(row.regular_price) > Number(row.current_price) && <Badge tone="green">Sale</Badge>} <ProductWarnings row={row}/></> },
      { key:'category', label:'Category', render:row => row.catalog_metadata?.category || 'Uncategorized' },
      { key:'stock_quantity', label:'Stock', render:row => row.stock_quantity == null ? 'Unavailable' :
        `${row.stock_quantity} available · ${row.stock_quantity === 0 ? 'Out of stock' : row.stock_quantity <= (row.catalog_metadata?.low_stock_threshold ?? 5) ? 'Low stock' : 'In stock'}` },
    ] : []),
    { key:'is_active', label:'Catalog status', render:row => <Badge tone={row.is_active ? 'green' : ''}>{row.is_active ? (row.stock_quantity === 0 ? 'Out of Stock' : 'Active') : ({draft:'Draft',archived:'Archived'}[row.catalog_metadata?.visibility] || 'Inactive')}</Badge> },
  ] : resource === 'customers' ? [
    { key:'first_name', label:'Customer', sortable:true, render:row => <strong>{names(row)}</strong> },
    { key:'original_customer_id', label:'Source ID', sortable:true },
    { key:'country', label:'Customer country', sortable:true },
    { key:'email', label:'Email' },
  ] : [
    { key:'invoice_no', label:'Invoice', sortable:true, render:row => <strong>{row.invoice_no}</strong> },
    { key:'invoice_date', label:'Invoice date', sortable:true, render:row => row.invoice_date.slice(0,10) },
    { key:'customer', label:'Customer', render:row => row.customer ? names(row.customer) : 'Not provided / withheld' },
    { key:'total', label:'Total', sortable:true, render:row => money(row.total) },
  ];
  return <>
    <PageHeading title={title} action={manageProducts
      ? <button className="button primary" onClick={() => setCreatingProduct(true)}><Plus size={17}/> Create product</button>
      : manageCustomers ? <button className="button primary" onClick={() => setCreatingCustomer(true)}><Plus size={17}/> Create customer</button>
      : resource === 'invoices' && !demo && ['super_admin', 'supervisor', 'payment_admin'].includes(user.role)
        ? <Link className="button secondary" to="/operational-invoices">Operational invoices</Link> : null}/>
    {createdCustomer && <p className="success-box" role="status">Customer created.{' '}
      <Link to={`/app/customers/${createdCustomer.customer_id}`}>View created customer</Link></p>}
    {creatingCustomer && <CustomerDialog onClose={() => setCreatingCustomer(false)} onSaved={row => {
      setCreatingCustomer(false);
      setCreatedCustomer(row);
      state.retry();
    }}/>}
    {manageProducts && <><ProductSummary revision={productRevision}/>
      <form className="table-toolbar" onSubmit={event => {
        event.preventDefault();
        setProductFilters(Object.fromEntries(new FormData(event.currentTarget)));
        setPage(1);
      }}><label>Category<input name="category" maxLength={100}/></label>
        <label>Minimum selling price<input name="minPrice" type="number" min="0" step="0.01"/></label>
        <label>Maximum selling price<input name="maxPrice" type="number" min="0" step="0.01"/></label>
        <button className="button secondary">Apply product filters</button>
        <button type="reset" className="text-link" onClick={() => { setProductFilters({}); setPage(1); }}>Clear product filters</button>
        <button type="button" className="button secondary" onClick={() => { setSelectedProducts([]); setBulk(true); }}>Manage category promotions</button>
      </form></>}
    {productFeedback && <p className="success-box" role="status">{productFeedback}</p>}
    {exportError && <p role="alert">{exportError}</p>}
    {manageProducts && selectedProducts.length > 0 && <div className="table-toolbar">
      <strong>{selectedProducts.length} selected</strong><button className="button secondary" onClick={() => setBulk(true)}>Manage selected products</button>
      <button className="button secondary" onClick={async () => {
        setExportError('');
        try { await exportSelectedProducts(api, selectedProducts, rows); }
        catch { setExportError('Unable to export the selected products.'); }
      }}>Export selected CSV</button>
      <button className="text-link" onClick={() => setSelectedProducts([])}>Clear selection</button>
    </div>}
    {bulk && <BulkPromotions selected={selectedProducts} close={() => setBulk(false)} onSaved={productSaved}/>}
    {createdProduct && <p className="success-box" role="status">Product created as inactive.{' '}
      <Link to={`/app/products/${createdProduct.product_id}`}>View created product</Link></p>}
    {creatingProduct && <ProductDialog mode="create" onClose={() => setCreatingProduct(false)} onSaved={row => {
      setCreatingProduct(false);
      setCreatedProduct(row);
      refreshProductSummary(value => value + 1);
      state.retry();
    }}/>}
    <div className={explorer ? 'records-explorer-grid' : undefined}>
    <section className="panel records-panel">
      <div className="table-toolbar">
        <form className="search-field" onSubmit={event => {
          event.preventDefault();
          setSearch(query);
          setPage(1);
        }}>
          <Search size={17}/>
          <input aria-label={`Search ${resource}`} placeholder={searchLabel} value={query} onChange={event => setQuery(event.target.value)}/>
          <button type="submit">Search</button>
        </form>
        {resource === 'products' ? <select aria-label={filterLabel} value={filter} onChange={event => {
          setFilter(event.target.value);
          setPage(1);
        }}><option value="">All catalog statuses</option><option value="active">Active</option><option value="inactive">Inactive</option>{manageProducts && <><option value="draft">Draft</option><option value="archived">Archived</option><option value="sale">On sale</option><option value="regular">Without discounts</option><option value="low_stock">Low stock</option><option value="out_of_stock">Out of stock</option></>}</select> :
          <form className="record-filter" onSubmit={event => {
            event.preventDefault();
            setFilter(new FormData(event.currentTarget).get('filter').trim());
            setPage(1);
          }}>
            <input aria-label={filterLabel} placeholder={filterLabel} name="filter"
              type={resource === 'invoices' ? 'number' : 'text'}
              min={resource === 'invoices' ? 1 : undefined} max={resource === 'invoices' ? 9998 : undefined}
              maxLength={resource === 'customers' ? 100 : undefined}/>
            <button className="button secondary" type="submit">Apply filter</button>
          </form>}
      </div>
      <p className="table-note">Search, filters and sorting apply to all records.</p>
      <ResourceState state={state}>
        <DataTable columns={[...columns, { key:'view', label:manageProducts ? 'Actions' : 'Details', render:manageProducts ? row => <ProductActions row={row} onSaved={productSaved}/> : detail }]} rows={rows}
          rowKey={key} sort={sort} label={title} setSort={next => { setSort(next); setPage(1); }}/>
        <Pagination page={page} total={state.data?.total || 0} onPage={setPage}/>
      </ResourceState>
    </section>
    {explorer && <aside ref={detailPanel} tabIndex={-1} className="panel explorer-detail" aria-label="Record details">
      <div className="explorer-detail-heading">
        <h2>Record details</h2>
        {selectedId && <Link to={`/app/${resource}`} className="explorer-close" aria-label="Close record details"><X size={18}/></Link>}
      </div>
      {selectedId ? <ExplorerDetail key={selectedId} resource={resource} id={selectedId}/> : <p className="muted">Select a record to view its details.</p>}
    </aside>}
    </div>
  </>;
}

function recordTitle(resource, row) {
  if (resource === 'products') return row.description || row.stock_code;
  if (resource === 'customers') return names(row);
  return `Invoice ${row.invoice_no}`;
}

function RecordFields({ resource, row }) {
  if (resource === 'products') return <>
    <ProductArt product={row} index={row.product_id}/>
    <dl>
      <dt>Stock code</dt><dd>{row.stock_code}</dd>
      <dt>Current price</dt><dd>{money(row.current_price)}</dd>
      <dt>Catalog status</dt><dd>{row.is_active ? 'Active' : 'Inactive'}</dd>
      <dt>Country of manufacture</dt><dd>{provenance.origin}</dd>
      <dt>Dataset source</dt><dd>{provenance.source}</dd>
    </dl>
  </>;
  if (resource === 'customers') return <dl>
    {['original_customer_id', 'email', 'phone', 'country', 'city', 'address'].map(field =>
      <React.Fragment key={field}><dt>{field.replaceAll('_', ' ')}</dt><dd>{row[field] || 'Not provided'}</dd></React.Fragment>)}
    <dt>Account link</dt><dd>{row.has_account ? 'Linked account' : 'No linked account'}</dd>
  </dl>;
  return <>
    <dl>
      <dt>Invoice date</dt><dd>{row.invoice_date.replace('T', ' ')}</dd>
      <dt>Customer</dt><dd>{row.customer ? names(row.customer) : 'Not provided / withheld'}</dd>
      <dt>Invoice total</dt><dd>{money(row.total)}</dd>
      <dt>Payment status</dt><dd>Not tracked in this response</dd>
    </dl>
    <div className="table-scroll">
      <table>
        <thead><tr><th scope="col">Item</th><th scope="col">Qty</th><th scope="col">Historical price</th><th scope="col">Line total</th></tr></thead>
        <tbody>{row.items.map(item => <tr key={item.invoice_item_id}>
          <td>{item.product.description || item.product.stock_code}</td>
          <td>{item.quantity}</td><td>{money(item.unit_price)}</td><td>{money(item.line_total)}</td>
        </tr>)}</tbody>
      </table>
    </div>
  </>;
}

function ExplorerDetail({ resource, id }) {
  const { demo } = useApp();
  const state = useResource(resource, { id });
  const row = state.data;
  return <ResourceState state={state}>
    {row && <><h3>{recordTitle(resource, row)}</h3><RecordFields resource={resource} row={row}/>
      {resource === 'customers' && !demo && <CustomerHistory key={id} id={id}/>}</>}
  </ResourceState>;
}

function ProductWarnings({ row }) {
  const remaining = Date.parse(row.sale_ends_at) - Date.now();
  const low = row.stock_quantity > 0 && row.stock_quantity <= (row.catalog_metadata?.low_stock_threshold ?? 5);
  return <>{low && <Badge tone="amber">Low stock</Badge>}
    {remaining > 0 && remaining <= 7 * 86400000 && <Badge tone="amber">Promotion ends within 7 days</Badge>}</>;
}

export function RecordDetail({ resource }) {
  const { id } = useParams();
  const { user, demo } = useApp();
  const state = useResource(resource, { id });
  const row = state.data;
  const manageProduct = resource === 'products' && user.role === 'super_admin' && !demo;
  const manageCustomer = resource === 'customers' && user.role === 'super_admin' && !demo;
  const [dialog, setDialog] = useState(null);
  const [notice, setNotice] = useState('');
  return <>
    <Link className="back-link" to={`/app/${resource}`}><ArrowLeft size={16}/> Back to {resource}</Link>
    {notice && <p className="success-box" role="status">{notice}</p>}
    <ResourceState state={state}>{row && <>
      <PageHeading title={recordTitle(resource, row)}
        action={manageProduct ? <div className="button-group">
          <Link className="button secondary" to={'/app/inventory?search=' + encodeURIComponent(row.stock_code)}>Manage stock</Link>
          <button className="button secondary" onClick={() => setDialog('pricing')}>Pricing and audit history</button>
          <button className="button secondary" disabled={row.catalog_revision == null}
            onClick={() => setDialog('edit')}>Edit product</button>
          <button className="button secondary" disabled={row.catalog_revision == null}
            onClick={() => setDialog('status')}>{row.is_active ? 'Deactivate' : 'Reactivate'} product</button>
        </div> : manageCustomer && <button className="button secondary" disabled={row.customer_revision == null}
          onClick={() => setDialog('customer')}>Edit customer</button>}/>
      {manageCustomer && row.customer_revision == null && <p className="notice">Customer editing requires the customer management migration.</p>}
      {dialog === 'customer' && <CustomerDialog customer={row} onClose={() => { setDialog(null); state.retry(); }}
        onSaved={() => { setDialog(null); setNotice('Customer updated.'); state.retry(); }}/>}
      {manageProduct && row.catalog_revision == null && <p className="notice">Product editing requires the catalog migration.</p>}
      {dialog === 'pricing' && manageProduct && <PricingDialog id={row.product_id} onClose={() => setDialog(null)} onSaved={message => {
        setDialog(null); setNotice(message); state.retry();
      }}/>}
      {dialog && dialog !== 'pricing' && manageProduct && <ProductDialog mode={dialog} product={row} onClose={() => {
        setDialog(null);
        state.retry();
      }} onSaved={(_, message) => {
        setDialog(null);
        setNotice(message);
        state.retry();
      }}/>}
      {resource === 'products' && <section className="panel">
        <ProductArt product={row} small/>
        <dl><dt>Original price</dt><dd>{money(row.regular_price ?? row.current_price)}</dd>
          <dt>Current selling price</dt><dd>{money(row.current_price)}</dd>
          {Number(row.regular_price) > Number(row.current_price) && <><dt>Discount</dt><dd>{Math.round((1 - Number(row.current_price) / Number(row.regular_price)) * 100)}%</dd></>}
          <dt>Available stock</dt><dd>{row.stock_quantity ?? 'Unavailable'}</dd>
        </dl><ProductWarnings row={row}/>
      </section>}
      {resource === 'products' && !demo && <><ProductInventorySummary productId={row.product_id}/><ProductSalesSummary productId={row.product_id}/><ActivityTimeline entityType="product" entityId={row.product_id}/><InternalAdminNotes entityType="product" entityId={row.product_id}/></>}
      <section className="panel detail-panel"><RecordFields resource={resource} row={row}/></section>
      {resource === 'customers' && !demo && <><CustomerHistory key={id} id={id}/><ActivityTimeline entityType="customer" entityId={row.customer_id}/><InternalAdminNotes entityType="customer" entityId={row.customer_id}/></>}
      {resource === 'customers' && row.user_id && <section className="panel"><h2>Linked customer account</h2><Link className="button secondary" to={`/app/customer-accounts/${row.user_id}`}>Open customer account profile</Link></section>}
    </>}</ResourceState>
  </>;
}

function TeamList() {
  const resource = "users";
  const { user, demo } = useApp();
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState({ key: '', reverse: false });
  const [filter, setFilter] = useState('all');
  const [teamRole, setTeamRole] = useState('all');
  const [dialog, setDialog] = useState(null);
  const [notice, setNotice] = useState('');
  const state = useResource(resource, { page, search, sort: sort.key || undefined,
    direction: sort.reverse ? 'desc' : 'asc', status: filter, role: teamRole });
  const rows = state.data?.items || [];
  function saved(message) {
    setDialog(null);
    setNotice(message);
    setPage(1);
    state.retry();
  }
  const columns = [
    { key:'first_name',label:'Member',sortable:true,render:r => names(r) },
    { key:'email',label:'Email',sortable:true },
    { key:'role',label:'Role',sortable:true,render:r => <Badge>{r.role}</Badge> },
    { key:'is_active',label:'Account',sortable:true,render:r => <Badge tone={r.is_active ? 'green' : 'amber'}>{r.is_active ? 'Active' : 'Inactive'}</Badge> },
    { key:'actions',label:'Manage',render:r => demo
      ? <button className="text-link" onClick={() => setDialog('Manage role')}>Review role</button>
      : r.user_id === user.user_id ? 'Your account' : <div className="button-group">
        <button className="text-link" onClick={() => setDialog({row:r})}>{r.is_active ? 'Edit' : 'Reactivate'}</button>
        {r.is_active && <button className="text-link" onClick={() => setDialog({row:r,deactivate:true})}>Deactivate</button>}
      </div> },
  ];
  return <>
    {notice && <p className="success-box" role="status">{notice}</p>}
    <section className="panel records-panel">
      <div className="table-toolbar">
        <form className="search-field" onSubmit={event => { event.preventDefault(); setSearch(query); setPage(1); }}>
          <Search size={17}/><input aria-label={`Search ${resource}`} placeholder={`Search ${resource}?`}
            maxLength={200} value={query} onChange={event => setQuery(event.target.value)}/><button type="submit">Search</button>
        </form>
        <select aria-label="Filter account status" value={filter}
          onChange={event => { setFilter(event.target.value); setPage(1); }}>
          <option value="all">All statuses</option><option value="active">Active</option><option value="inactive">Inactive</option>
        </select>
        <select aria-label="Filter team role" value={teamRole}
          onChange={event => { setTeamRole(event.target.value); setPage(1); }}>
          <option value="all">All roles</option>{teamRoles.map(role => <option key={role} value={role}>{role}</option>)}
        </select>
        <Badge>{demo ? 'DEMO DATA' : 'Live accounts'}</Badge>
      </div>
      <ResourceState state={state}>
        <DataTable columns={columns} rows={rows} rowKey="user_id" sort={sort}
          setSort={value => { setSort(value); setPage(1); }}/>
        <Pagination page={page} total={state.data?.total || 0} onPage={setPage}/>
      </ResourceState>
    </section>
    {dialog && (typeof dialog === 'string'
      ? <ManagementDialog title={dialog} resource={resource} onClose={() => setDialog(null)}/>
      : <TeamAccountDialog {...dialog} onClose={() => setDialog(null)} onSaved={saved}/>)}
  </>;
}

function ManagementDialog({ title, resource, onClose }) {
  const fields = resource === 'products' ? ['Stock code','Description','Unit price'] : resource === 'customers' ? ['First name','Last name','Email','Country'] : resource === 'invoices' ? ['Customer ID','Invoice date','Product ID','Quantity','Unit price'] : ['Member ID'];
  return <Modal title={title} onClose={onClose}><p className="notice">{unavailable}</p><form onSubmit={event => event.preventDefault()}>{fields.map(label => <label key={label}>{label}<input disabled placeholder="Requires approved backend support"/></label>)}{resource === 'users' && <label>Role<select disabled><option>Select role</option><option>super_admin</option><option>supervisor</option><option>payment_admin</option><option>customer</option></select></label>}<div className="modal-actions"><button type="button" className="button secondary" onClick={onClose}>Close</button><button className="button primary" disabled title={unavailable}>Save unavailable</button></div></form></Modal>;
}
