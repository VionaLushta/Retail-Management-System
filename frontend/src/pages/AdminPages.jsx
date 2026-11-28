import React, { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowUpRight, Package, Users, Receipt, PoundSterling, Plus, Search, Download, Pencil, Trash2, ArrowLeft, ShieldCheck } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { useResource } from '../hooks/useResource';
import { Badge, Bars, DataTable, Empty, Modal, PageHeading, Pagination, ProductArt, ResourceState, Stat } from '../components/UI';
import { money, pence, unavailable } from '../services/policy';
import { provenance } from '../services/product-images';
import { products, customers, invoices, expenses } from '../demo/fixtures';
import TeamAccountDialog, { teamRoles } from './TeamAccountDialog';
import LiveFinance from './LiveFinance';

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
  return <><PageHeading eyebrow="YOUR WORKSPACE AT A GLANCE" title={expense ? 'Expense overview' : 'Business overview'} description={demo ? 'A little perspective on a growing business. Synthetic January–June 2026 fixtures.' : 'Recorded orders and business totals.'} action={<Badge tone="green">{demo ? 'Synthetic workspace' : 'Read-only access'}</Badge>}/>
    {demo ? <><div className="stats-grid">{expense ? <><Stat title="Total expenses" value={money(sum(expenses, 'amount'))} icon={PoundSterling} note="All synthetic fixture periods"/><Stat title="June expenses" value={money(sum(expenses.filter(r => r.date.startsWith('2026-06')), 'amount'))} icon={Receipt} note="Synthetic June 2026"/><Stat title="Categories" value="3" icon={Package} note="Synthetic expense groups"/><Stat title="Expense records" value={expenses.length} icon={Receipt} note="Baseline demo fixtures"/></> : <><Stat title="Total revenue" value={money(sum(invoices, 'total'))} icon={PoundSterling} note="Synthetic invoices · GBP"/><Stat title="Total products" value={products.length} icon={Package} note="Complete Online Retail source catalog"/><Stat title="Total customers" value={customers.length} icon={Users} note="Synthetic profiles"/><Stat title="Total invoices" value={invoices.length} icon={Receipt} note="Synthetic sales records"/></>}</div><DemoReports expense={expense}/>{expense ? <section className="panel"><div className="panel-heading"><h2>Recent expenses</h2><Link to="/app/expenses">View expense workspace <ArrowUpRight size={15}/></Link></div>{expenses.slice(0, 3).map(row => <div className="rank-row" key={row.id}><span className="square-icon"><Receipt size={19}/></span><div><strong>{row.title}</strong><small>{row.category} · {row.date}</small></div><strong>{money(row.amount)}</strong></div>)}</section> : <div className="chart-grid"><RecentInvoices/><BestSellers/></div>}</> : <LiveFinance/>}
    <section className="insight-strip"><ShieldCheck/><div><strong>A workspace you can trust</strong><p>{demo ? 'This workspace never connects to PostgreSQL. Demo actions are never real transactions.' : 'The API remains the authority for access. Team changes require administrator access.'}</p></div></section></>;
}
function RecentInvoices() {
  return <section className="panel"><div className="panel-heading"><h2>Recent transactions</h2><Link to="/app/invoices">View all <ArrowUpRight size={15}/></Link></div>{[...invoices].sort((a,b) => b.invoice_date.localeCompare(a.invoice_date)).slice(0,4).map(row => <div className="rank-row" key={row.invoice_id}><span className="square-icon"><Receipt size={19}/></span><div><Link to={`/app/invoices/${row.invoice_id}`}>{row.invoice_no}</Link><small>{row.customer.country} · {row.invoice_date.slice(0,10)}</small></div><strong>{money(row.total)}</strong></div>)}</section>;
}
function BestSellers() {
  const ranked = products.map(product => ({ ...product, units: invoices.flatMap(row => row.items).filter(item => item.product.product_id === product.product_id).reduce((total,item) => total+item.quantity,0) })).sort((a,b) => b.units-a.units);
  return <section className="panel"><div className="panel-heading"><h2>Best-selling products</h2><Badge>Demo units</Badge></div>{ranked.slice(0,4).map((row,i) => <div className="rank-row" key={row.product_id}><span className="rank">0{i+1}</span><div><Link to={`/app/products/${row.product_id}`}>{row.description}</Link><small>{row.stock_code}</small></div><strong>{row.units} units</strong></div>)}</section>;
}
export function Reports() {
  const { demo, user } = useApp();
  return <><PageHeading eyebrow="THE BIGGER PICTURE" title="Reports & analytics" description="Understand the story behind your numbers."/>{demo ? <><div className="notice">DEMO DATA · Baseline synthetic fixtures only. These are not live financial reports or edited expense-session totals.</div><DemoReports expense={user.role === 'expense_demo'}/>{user.role !== 'expense_demo' && <div className="chart-grid"><BestSellers/><section className="panel"><h2>Customer analytics</h2>{customers.map(row => <div key={row.customer_id} className="rank-row"><div><strong>{names(row)}</strong><small>{row.country}</small></div><span>{invoices.filter(i => i.customer.customer_id === row.customer_id).length} demo invoices</span></div>)}</section></div>}<p className="muted">Limitations: a small synthetic sample, one currency and six fixture months; no forecasting, causal inference or production performance claims.</p></> : <LiveFinance filters/>}</>;
}
export function RecordList({ resource }) {
  const { user, demo } = useApp();
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState({ key: '', reverse: false });
  const [filter, setFilter] = useState('all');
  const [teamRole, setTeamRole] = useState('all');
  const [dialog, setDialog] = useState(null);
  const [notice, setNotice] = useState('');
  const isUsers = resource === 'users';
  const statusFilter = isUsers || resource === 'products';
  const state = useResource(resource, { page, search, sort: sort.key || undefined,
    direction: sort.reverse ? 'desc' : 'asc', status: statusFilter ? filter : undefined,
    role: isUsers ? teamRole : undefined });
  const rows = state.data?.items || [];
  function saved(message) {
    setDialog(null);
    setNotice(message);
    setPage(1);
    state.retry();
  }
  const key = { products: 'product_id', customers: 'customer_id', invoices: 'invoice_id', users: 'user_id' }[resource];
  const title = resource === 'users' ? 'Team & access' : resource[0].toUpperCase()+resource.slice(1);
  const detail = row => <Link className="row-link" to={`/app/${resource}/${row[key]}`}>View <ArrowUpRight size={14}/></Link>;
  const columns = resource === 'products' ? [
    { key:'description', label:'Product', sortable:true, render:row => <div className="product-cell"><ProductArt product={row} small index={row.product_id}/><div><strong>{row.description || 'Description not provided'}</strong><small>{row.stock_code}</small></div></div> },
    { key:'stock_code',label:'Stock code',sortable:true }, { key:'current_price',label:'Price',sortable:true,render:r => money(r.current_price) },
    { key:'is_active',label:'Catalog status',render:r => <Badge tone={r.is_active ? 'green' : ''}>{r.is_active ? 'Active' : 'Inactive'}</Badge> }, { key:'view',label:'Details',render:detail },
  ] : resource === 'customers' ? [
    { key:'first_name',label:'Customer',sortable:true,render:r => <strong>{names(r)}</strong> }, { key:'original_customer_id',label:'Source ID',sortable:true },
    { key:'country',label:'Customer country',sortable:true }, { key:'email',label:'Email' }, { key:'view',label:'Details',render:detail },
  ] : resource === 'invoices' ? [
    { key:'invoice_no',label:'Invoice',sortable:true,render:r => <strong>{r.invoice_no}</strong> },
    { key:'invoice_date',label:'Invoice date',sortable:true,render:r => r.invoice_date.slice(0,10) },
    { key:'customer',label:'Customer',render:r => r.customer ? names(r.customer) : 'Not provided / withheld' },
    { key:'total',label:'Total',sortable:true,render:r => money(r.total) }, { key:'status',label:'Payment status',render:() => 'Not available' }, { key:'view',label:'Details',render:detail },
  ] : [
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
  const create = user.role === 'super_admin' && (demo ?
    <button className="button primary" onClick={() => setDialog(resource === 'invoices' ? 'Create invoice' : `Add ${resource.slice(0,-1)}`)}>
      <Plus size={17}/> {resource === 'invoices' ? 'Create invoice' : 'Add record'}
    </button> : isUsers && <div className="button-group"><Link to="/create-account" className="button primary"><Plus size={17}/> Create account</Link><Link className="button secondary" to="/app/users/change-role">Change account role</Link></div>);
  return <>
    <PageHeading eyebrow="BUSINESS OPERATIONS" title={title}
      description={resource === 'products' ? 'A considered collection. Every product, in one place.' :
        `Browse ${title.toLowerCase()} with clear, permission-aware access.`} action={create}/>
    {notice && <p className="success-box" role="status">{notice}</p>}
    <section className="panel records-panel">
      <div className="table-toolbar">
        <form className="search-field" onSubmit={event => { event.preventDefault(); setSearch(query); setPage(1); }}>
          <Search size={17}/><input aria-label={`Search ${resource}`} placeholder={`Search ${resource}?`}
            maxLength={200} value={query} onChange={event => setQuery(event.target.value)}/><button type="submit">Search</button>
        </form>
        {statusFilter && <select aria-label={isUsers ? 'Filter account status' : 'Filter catalog status'} value={filter}
          onChange={event => { setFilter(event.target.value); setPage(1); }}>
          <option value="all">All statuses</option><option value="active">Active</option><option value="inactive">Inactive</option>
        </select>}
        {isUsers && <select aria-label="Filter team role" value={teamRole}
          onChange={event => { setTeamRole(event.target.value); setPage(1); }}>
          <option value="all">All roles</option>{teamRoles.map(role => <option key={role} value={role}>{role}</option>)}
        </select>}
        <Badge>{demo ? 'DEMO DATA' : isUsers ? 'Live accounts' : 'Live read-only'}</Badge>
      </div>
      <ResourceState state={state}>
        <DataTable columns={columns} rows={rows} rowKey={key} sort={sort}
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
export function RecordDetail({ resource }) {
  const { id } = useParams();
  const { user, demo } = useApp();
  const state = useResource(resource, { id });
  const [dialog,setDialog] = useState(null);
  const row = state.data;
  return <><Link className="back-link" to={`/app/${resource}`}><ArrowLeft size={16}/> Back to {resource}</Link><ResourceState state={state}>{row && <><PageHeading eyebrow="RECORD DETAILS" title={resource === 'products' ? row.description || row.stock_code : resource === 'customers' ? names(row) : `Invoice ${row.invoice_no}`} description={demo ? 'PREVIEW - Source products; other records synthetic' : 'Authorized read-only record'} action={demo && user.role === 'super_admin' && <div className="button-group"><button className="button secondary" onClick={() => setDialog('Edit record')}><Pencil size={16}/> Edit</button><button className="button danger" onClick={() => setDialog('Delete record')}><Trash2 size={16}/> Delete</button></div>}/><section className="panel detail-panel">{resource === 'products' ? <><ProductArt product={row} index={row.product_id}/><dl><dt>Stock code</dt><dd>{row.stock_code}</dd><dt>{demo ? 'Historical source price' : 'API current price'}</dt><dd>{money(row.current_price)}</dd><dt>Catalog status</dt><dd>{row.is_active ? 'Active' : 'Inactive'}</dd><dt>Price basis</dt><dd>{demo ? 'Historical source-row price (preview only)' : 'Current price from the API'}</dd><dt>Country of manufacture</dt><dd>{provenance.origin}</dd><dt>Dataset source</dt><dd>{provenance.source}</dd><dt>Inventory quantity</dt><dd>Not tracked by the existing API</dd></dl></> : resource === 'customers' ? <dl>{['original_customer_id','email','phone','country'].map(field => <React.Fragment key={field}><dt>{field.replaceAll('_',' ')}</dt><dd>{row[field] || 'Not provided'}</dd></React.Fragment>)}</dl> : <><dl><dt>Invoice date</dt><dd>{row.invoice_date.replace('T',' ')}</dd><dt>Customer</dt><dd>{row.customer ? names(row.customer) : 'Not provided / withheld'}</dd><dt>Payment status</dt><dd>Not tracked in this response</dd><dt>Invoice total</dt><dd>{money(row.total)}</dd></dl><div className="table-scroll"><table><thead><tr><th>Item</th><th>Quantity</th><th>Historical price</th><th>Line total</th></tr></thead><tbody>{row.items.map(item => <tr key={item.invoice_item_id}><td>{item.product.description || item.product.stock_code}</td><td>{item.quantity}</td><td>{money(item.unit_price)}</td><td>{money(item.line_total)}</td></tr>)}</tbody></table></div></>}</section>{resource === 'customers' && <section className="panel"><h2>Purchase history</h2>{demo ? invoices.filter(i => i.customer.customer_id === row.customer_id).map(i => <div className="rank-row" key={i.invoice_id}><Link to={`/app/invoices/${i.invoice_id}`}>{i.invoice_no}</Link><strong>{money(i.total)}</strong></div>) : <p className="muted">The API has no customer-specific purchase-history endpoint. Other records are not fetched to infer a history.</p>}</section>}</>}</ResourceState>{dialog && (dialog === 'Delete record' ? <Modal title="Delete record?" onClose={() => setDialog(null)}><p>{unavailable}</p><button className="button danger" disabled>Deletion unavailable</button></Modal> : <ManagementDialog title={dialog} resource={resource} onClose={() => setDialog(null)}/>)}</>;
}
