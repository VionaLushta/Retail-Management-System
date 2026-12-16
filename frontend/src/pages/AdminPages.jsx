import React, { useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import { ArrowUpRight, Package, Users, Receipt, ArrowLeft, ClipboardList, ShieldCheck, X } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { useResource } from '../hooks/useResource';
import { Badge, DataTable, Empty, PageHeading, Pagination, ProductArt, ResourceState, Stat } from '../components/UI';
import SearchAutocomplete, { SearchForm } from '../components/SearchAutocomplete';
import { allowed, money, roles } from '../services/policy';
import { provenance } from '../services/product-images';
import { customerLabel, customerName, customerEmail } from '../services/customer';
import { SalesOverview, ProductEditor } from '../components/StoreManagement';
import PaymentStatus from '../components/PaymentStatus';

const names = row => [row.first_name, row.last_name].filter(Boolean).join(' ') || 'Name not provided';

function OverviewCount({ resource, title, icon }) {
  const state = useResource(resource);
  return <div className="overview-count">
    <ResourceState state={state}>
      {state.data && <Link to={`/app/${resource}`}>
        <Stat title={title} value={state.data.total.toLocaleString()} icon={icon}/>
      </Link>}
    </ResourceState>
  </div>;
}

export function Overview() {
  const { user } = useApp();
  const actions = [
    ['users', 'Manage team accounts', ShieldCheck],
    ['inventory', 'View inventory', Package],
    ['orders', 'Manage orders', ClipboardList],
  ];
  return <>
    <PageHeading title="Business overview" description="Catalog and sales records available to your workspace."/>
    <div className="stats-grid overview-stats">
      <OverviewCount resource="products" title="Total products" icon={Package}/>
      <OverviewCount resource="customers" title="Total customers" icon={Users}/>
      <OverviewCount resource="invoices" title="Total invoices" icon={Receipt}/>
    </div>
    <SalesOverview/>
    <section className="panel" aria-labelledby="quick-actions">
      <h2 id="quick-actions">Quick Actions</h2>
      <div className="team-actions">
        {actions.filter(([path]) => allowed(user.role, path)).map(([path, label, Icon]) =>
          <Link key={path} to={`/app/${path}`} className={`button ${path === 'users' ? 'primary' : 'secondary'}`}>
            <Icon size={17}/>{label}
          </Link>)}
      </div>
    </section>
  </>;
}

export function TeamAccounts() {
  const { accountApi, user } = useApp();
  const { state: locationState } = useLocation();
  const [account, setAccount] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [query, setQuery] = useState(locationState?.accountSearch || '');
  const [search, setSearch] = useState(locationState?.accountSearch || '');
  const [page, setPage] = useState(1);
  const matches = useResource('accounts', { search, page, enabled: Boolean(search) });

  function chooseAccount(row) {
    setQuery(row.email);
    setError('');
    setSearch('');
    setAccount(row);
  }

  async function lookup(event) {
    event.preventDefault();
    if (busy) return;
    const email = new FormData(event.currentTarget).get('email');
    setBusy(true);
    setError('');
    setSearch('');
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
    <section className="panel team-actions">
      <Link className="button primary" to="/app/users/create">Create account</Link>
      <Link className="button secondary" to="/app/users/change-role">Change account role</Link>
    </section>
    <section className="panel account-management-form">
      <h2>Find an account</h2>
      <form onSubmit={lookup}>
        <label>Account email
          <SearchAutocomplete resource="accounts" label="Account email" name="email" type="email" required
            placeholder="Search name, email or ID" maxLength={255} value={query} onChange={setQuery}
            disabled={busy} onSelect={chooseAccount} onViewAll={term => {
              setError('');
              setAccount(null);
              setSearch(term);
              setPage(1);
            }}/>
        </label>
        <button className="button secondary" disabled={busy}>{busy ? 'Searching…' : 'Find account'}</button>
      </form>
      {error && <p role="alert" className="field-error">{error}</p>}
      {search && <ResourceState state={matches}>{matches.data && <>
        {matches.data.items.length ? <ul className="account-search-results">{matches.data.items.map(row =>
          <li key={row.user_id}><button type="button" className="text-link" onClick={() => chooseAccount(row)}>
            {names(row)} · {row.email}
          </button></li>)}</ul> : <p>No matching accounts.</p>}
        <Pagination total={matches.data.total} page={page} onPage={setPage}/>
      </>}</ResourceState>}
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
  </>;
}

export function RecordList({ resource, selectedId }) {
  const { user } = useApp();
  const navigate = useNavigate();
  const explorer = user.role === 'supervisor';
  const [editing, setEditing] = useState(null);
  const canEdit = resource === 'products' && user.role === 'super_admin';
  const detailPanel = useRef(null);
  useEffect(() => {
    if (selectedId) detailPanel.current?.focus();
  }, [selectedId]);
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState({ key: '', reverse: false });
  const [filter, setFilter] = useState('');
  const state = useResource(resource, { page, search,
    catalogStatus: resource === 'products' ? filter : undefined,
    country: resource === 'customers' ? filter : undefined,
    year: resource === 'invoices' ? filter : undefined,
    sort: sort.key, direction: sort.key ? (sort.reverse ? 'desc' : 'asc') : undefined,
  });
  const rows = state.data?.items || [];
  const hasAliases = resource === 'customers' && rows.some(row => !customerName(row));
  const title = resource[0].toUpperCase() + resource.slice(1);
  const filterLabel = { products: 'Catalog status', customers: 'Customer country', invoices: 'Invoice year' }[resource];
  const searchLabel = {
    products: 'Search product name, SKU or ID',
    customers: 'Search name, email or customer ID',
    invoices: 'Search invoice number or ID',
  }[resource];
  const key = { products: 'product_id', customers: 'customer_id', invoices: 'invoice_id' }[resource];
  const detail = row => <Link className="row-link" to={`/app/${resource}/${row[key]}`}
    aria-label={`View record ${recordTitle(resource, row)}, ID ${row[key]}`}
    aria-current={String(row[key]) === selectedId ? 'true' : undefined}>View <ArrowUpRight size={14}/></Link>;
  const columns = resource === 'products' ? [
    { key:'description', label:'Product', sortable:true, render:row => <div className="product-cell"><ProductArt product={row} small index={row.product_id}/><div><strong>{row.description || 'Description not provided'}</strong><small>{row.stock_code}</small></div></div> },
    { key:'stock_code', label:'Stock code', sortable:true },
    { key:'current_price', label:'Price', sortable:true, render:row => money(row.current_price) },
    { key:'is_active', label:'Catalog status', render:row => <Badge tone={row.is_active ? 'green' : ''}>{row.is_active ? 'Active' : 'Inactive'}</Badge> },
  ] : resource === 'customers' ? [
    { key:'first_name', label:'Customer', sortable:true, render:row => <strong>{customerLabel(row)}</strong> },
    { key:'original_customer_id', label:'Source ID', sortable:true },
    { key:'country', label:'Customer country', sortable:true },
    { key:'email', label:'Email', render:row => customerEmail(row) || '—' },
  ] : [
    { key:'invoice_no', label:'Invoice', sortable:true, render:row => <strong>{row.invoice_no}</strong> },
    { key:'invoice_date', label:'Invoice date', sortable:true, render:row => row.invoice_date.slice(0,10) },
    { key:'customer', label:'Customer', render:row => row.customer ? customerLabel(row.customer) : 'Not provided / withheld' },
    { key:'total', label:'Total', sortable:true, render:row => money(row.total) },
    { key:'payment_status', label:'Payment status', render:row => <PaymentStatus invoice={row}/> },
  ];
  return <>
    {editing && <ProductEditor product={editing} onClose={() => setEditing(null)}
      onSaved={id => { setEditing(null); navigate('/app/products/' + id); }}/>}
    <PageHeading title={title} action={canEdit && <button className="button primary" onClick={() => setEditing({})}>Add product</button>} description={hasAliases
      ? 'Unnamed customers have fictional names. Addresses ending in @example.invalid are for display only.' : undefined}/>
    <div className={explorer ? 'records-explorer-grid' : undefined}>
    <section className="panel records-panel">
      <div className="table-toolbar">
        <SearchForm resource={resource} label={`Search ${resource}`} placeholder={searchLabel}
          value={query} onChange={setQuery}
          catalogStatus={resource === 'products' ? filter : undefined}
          country={resource === 'customers' ? filter : undefined} year={resource === 'invoices' ? filter : undefined}
          onViewAll={term => { setSearch(term); setPage(1); }}
          onSelect={row => navigate(`/app/${resource}/${row[key]}`)}/>
        {resource === 'products' ? <select aria-label={filterLabel} value={filter} onChange={event => {
          setFilter(event.target.value);
          setPage(1);
        }}><option value="">All catalog statuses</option><option value="active">Active</option><option value="inactive">Inactive</option></select> :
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
        <DataTable columns={[...columns, { key:'view', label:'Details', render:row => <>{detail(row)}
          {canEdit && <button className="text-link" onClick={() => setEditing(row)} aria-label={`Edit ${row.stock_code}`}>Edit</button>}</> }]} rows={rows}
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
  if (resource === 'customers') return customerLabel(row);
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
    <dt>Record ID</dt><dd>{row.customer_id}</dd>
    {!customerName(row) && <><dt>Name source</dt><dd>Fictional alias</dd></>}
    {customerEmail(row) && <><dt>{row.email?.trim() ? 'Email' : 'Sample email'}</dt><dd>{customerEmail(row)}</dd></>}
    {['original_customer_id', 'phone', 'country'].filter(field => String(row[field] ?? '').trim()).map(field =>
      <React.Fragment key={field}><dt>{field === 'original_customer_id' ? 'Source ID' : field}</dt><dd>{row[field]}</dd></React.Fragment>)}
  </dl>;
  return <>
    <dl>
      <dt>Invoice date</dt><dd>{row.invoice_date.replace('T', ' ')}</dd>
      <dt>Customer</dt><dd>{row.customer ? customerLabel(row.customer) : 'Not provided / withheld'}</dd>
      <dt>Invoice total</dt><dd>{money(row.total)}</dd>
      <dt>Payment status</dt><dd><PaymentStatus invoice={row}/></dd>
      <dt>Document</dt><dd><a href={`/api/invoices/${row.invoice_id}/pdf`} download className="button secondary">Download PDF</a></dd>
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
  const state = useResource(resource, { id });
  const row = state.data;
  return <ResourceState state={state}>
    {row && <><h3>{recordTitle(resource, row)}</h3><RecordFields resource={resource} row={row}/></>}
  </ResourceState>;
}

export function RecordDetail({ resource }) {
  const { id } = useParams();
  const { user } = useApp();
  const state = useResource(resource, { id });
  const row = state.data;
  return <>
    <Link className="back-link" to={`/app/${resource}`}><ArrowLeft size={16}/> Back to {resource}</Link>
    <ResourceState state={state}>{row && <>
      <PageHeading title={recordTitle(resource, row)}
        action={resource === 'products' && allowed(user.role, 'inventory') &&
          <Link className="button secondary" to="/app/inventory" state={{ product: row }}>Manage stock</Link>}/>
      <section className="panel detail-panel"><RecordFields resource={resource} row={row}/></section>
    </>}</ResourceState>
  </>;
}
