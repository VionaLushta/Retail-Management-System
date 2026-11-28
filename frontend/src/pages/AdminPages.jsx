import React, { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowUpRight, Package, Users, Receipt, PoundSterling, Plus, Search, Pencil, Trash2, ArrowLeft } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { useResource } from '../hooks/useResource';
import { Badge, DataTable, Empty, Modal, PageHeading, Pagination, ProductArt, ResourceState, Stat } from '../components/UI';
import { money, unavailable } from '../services/policy';
import { provenance } from '../services/product-images';

const names = row => [row.first_name, row.last_name].filter(Boolean).join(' ') || 'Name not provided';
function LiveCounts() {
  const productState = useResource('products');
  const customerState = useResource('customers');
  const invoiceState = useResource('invoices');
  return <><div className="stats-grid"><Stat title="Total revenue" value="Unavailable" icon={PoundSterling} note="Reporting endpoint required"/>{[['Total products',productState,Package],['Total customers',customerState,Users],['Total invoices',invoiceState,Receipt]].map(([title,state,icon]) => <Stat key={title} title={title} value={state.loading ? 'Loading…' : state.error ? 'Unavailable' : state.data.total.toLocaleString()} icon={icon} note={state.error || 'Total reported by the authorized API'}/>)}</div><section className="panel"><Empty title="Live financial summaries are not available yet">The API supports paginated record views, not complete revenue or country aggregates. We never calculate global financial totals from one page.</Empty></section></>;
}
export function Overview() {
  return <><PageHeading title="Business overview" description="Browse the products, customers and invoices available to your account."/><LiveCounts/></>;
}
export function Reports() {
  return <><PageHeading title="Reports & analytics"/><Empty title="Reporting endpoint required">Financial summaries are currently unavailable.</Empty></>;
}
export function RecordList({ resource }) {
  const { user } = useApp();
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState({ key: '', reverse: false });
  const [filter, setFilter] = useState('all');
  const [dialog, setDialog] = useState(null);
  const isUsers = resource === 'users';
  const state = useResource(resource, { page, search, enabled: !isUsers });
  let rows = state.data?.items || [];
  if (resource === 'products' && filter !== 'all') rows = rows.filter(row => row.is_active === (filter === 'active'));
  if (sort.key) rows = [...rows].sort((a,b) => (['current_price','total'].includes(sort.key) ? Number(a[sort.key])-Number(b[sort.key]) : String(a[sort.key] ?? '').localeCompare(String(b[sort.key] ?? ''),undefined,{numeric:true})) * (sort.reverse ? -1 : 1));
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
  ] : [ { key:'first_name',label:'Member',render:r => names(r) }, { key:'email',label:'Email' }, { key:'role',label:'Role',render:r => <Badge>{r.role}</Badge> }, { key:'is_active',label:'Account',render:r => <Badge tone={r.is_active ? 'green' : 'amber'}>{r.is_active ? 'Active' : 'Inactive'}</Badge> }, { key:'actions',label:'Manage',render:() => <button className="text-link" onClick={() => setDialog('Manage role')}>Review role</button> } ];
  return <><PageHeading eyebrow="BUSINESS OPERATIONS" title={title} description={resource === 'products' ? 'A considered collection. Every product, in one place.' : `Browse ${title.toLowerCase()} with clear, permission-aware access.`} action={user.role === 'super_admin' && (isUsers
      ? <div className="button-group"><Link className="button secondary" to="/create-account">Create account</Link><Link className="button primary" to="/app/users/change-role">Change account role</Link></div>
      : <button className="button primary" onClick={() => setDialog(resource === 'invoices' ? 'Create invoice' : `Add ${resource.slice(0,-1)}`)}><Plus size={17}/> {resource === 'invoices' ? 'Create invoice' : 'Add record'}</button>)}/>
    {isUsers ? <Empty title="User-management API not available">Use an existing account?s email address to change its role.</Empty> : <section className="panel records-panel"><div className="table-toolbar"><form onSubmit={event => { event.preventDefault(); setSearch(query); setPage(1); }} className="search-field"><Search size={17}/><input aria-label={`Search ${resource}`} placeholder={`Search ${resource}…`} value={query} onChange={event => setQuery(event.target.value)}/><button type="submit">Search</button></form>{resource === 'products' && <select aria-label="Filter catalog status on current page" value={filter} onChange={event => setFilter(event.target.value)}><option value="all">All catalog statuses</option><option value="active">Active</option><option value="inactive">Inactive</option></select>}<Badge>Live read-only</Badge></div><p className="table-note">Sorting and catalog-status filters apply to the current page. Search uses the API’s supported fields.</p><ResourceState state={isUsers ? {loading:false} : state}><DataTable columns={columns} rows={rows} rowKey={key} sort={sort} setSort={setSort}/>{!isUsers && <Pagination page={page} total={state.data?.total || 0} onPage={setPage}/>}</ResourceState></section>}
    {dialog && <ManagementDialog title={dialog} resource={resource} onClose={() => setDialog(null)}/>}</>;
}
function ManagementDialog({ title, resource, onClose }) {
  const fields = resource === 'products' ? ['Stock code','Description','Unit price'] : resource === 'customers' ? ['First name','Last name','Email','Country'] : resource === 'invoices' ? ['Customer ID','Invoice date','Product ID','Quantity','Unit price'] : ['Member ID'];
  return <Modal title={title} onClose={onClose}><p className="notice">{unavailable}</p><form onSubmit={event => event.preventDefault()}>{fields.map(label => <label key={label}>{label}<input disabled placeholder="Requires approved backend support"/></label>)}{resource === 'users' && <label>Role<select disabled><option>Select role</option><option>super_admin</option><option>supervisor</option><option>customer</option></select></label>}<div className="modal-actions"><button type="button" className="button secondary" onClick={onClose}>Close</button><button className="button primary" disabled title={unavailable}>Save unavailable</button></div></form></Modal>;
}
export function RecordDetail({ resource }) {
  const { id } = useParams();
  const { user } = useApp();
  const state = useResource(resource, { id });
  const [dialog,setDialog] = useState(null);
  const row = state.data;
  return <><Link className="back-link" to={`/app/${resource}`}><ArrowLeft size={16}/> Back to {resource}</Link><ResourceState state={state}>{row && <><PageHeading eyebrow="RECORD DETAILS" title={resource === 'products' ? row.description || row.stock_code : resource === 'customers' ? names(row) : `Invoice ${row.invoice_no}`} description="Authorized read-only record" action={user.role === 'super_admin' && <div className="button-group"><button className="button secondary" onClick={() => setDialog('Edit record')}><Pencil size={16}/> Edit</button><button className="button danger" onClick={() => setDialog('Delete record')}><Trash2 size={16}/> Delete</button></div>}/><section className="panel detail-panel">{resource === 'products' ? <><ProductArt product={row} index={row.product_id}/><dl><dt>Stock code</dt><dd>{row.stock_code}</dd><dt>API current price</dt><dd>{money(row.current_price)}</dd><dt>Catalog status</dt><dd>{row.is_active ? 'Active' : 'Inactive'}</dd><dt>Price basis</dt><dd>Current price from the API</dd><dt>Country of manufacture</dt><dd>{provenance.origin}</dd><dt>Dataset source</dt><dd>{provenance.source}</dd><dt>Inventory quantity</dt><dd>Not tracked by the existing API</dd></dl></> : resource === 'customers' ? <dl>{['original_customer_id','email','phone','country'].map(field => <React.Fragment key={field}><dt>{field.replaceAll('_',' ')}</dt><dd>{row[field] || 'Not provided'}</dd></React.Fragment>)}</dl> : <><dl><dt>Invoice date</dt><dd>{row.invoice_date.replace('T',' ')}</dd><dt>Customer</dt><dd>{row.customer ? names(row.customer) : 'Not provided / withheld'}</dd><dt>Payment status</dt><dd>Not tracked in this response</dd><dt>Invoice total</dt><dd>{money(row.total)}</dd></dl><div className="table-scroll"><table><thead><tr><th>Item</th><th>Quantity</th><th>Historical price</th><th>Line total</th></tr></thead><tbody>{row.items.map(item => <tr key={item.invoice_item_id}><td>{item.product.description || item.product.stock_code}</td><td>{item.quantity}</td><td>{money(item.unit_price)}</td><td>{money(item.line_total)}</td></tr>)}</tbody></table></div></>}</section>{resource === 'customers' && <section className="panel"><h2>Purchase history</h2><p className="muted">The API has no customer-specific purchase-history endpoint. Other records are not fetched to infer a history.</p></section>}</>}</ResourceState>{dialog && (dialog === 'Delete record' ? <Modal title="Delete record?" onClose={() => setDialog(null)}><p>{unavailable}</p><button className="button danger" disabled>Deletion unavailable</button></Modal> : <ManagementDialog title={dialog} resource={resource} onClose={() => setDialog(null)}/>)}</>;
}
