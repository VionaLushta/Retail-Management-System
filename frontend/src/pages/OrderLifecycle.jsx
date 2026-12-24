import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../contexts/AppContext';
import { Badge, Empty, PageHeading, Pagination } from '../components/UI';
import { money } from '../services/policy';
import './order-lifecycle.css';

const stages = {
  '':'All Orders', pending:'Pending Orders', confirmed:'Confirmed Orders', processing:'Processing Orders',
  ready:'Ready for Dispatch', assigned:'Assigned to Courier', out_for_delivery:'Out for Delivery',
  delivered:'Delivered Orders', failed:'Failed Deliveries', rescheduled:'Rescheduled Deliveries',
  cancelled:'Cancelled Orders', returned:'Returned Orders', refunded:'Refunded Orders',
};
const stageGroups = {
  'Preparation': ['pending','confirmed','processing'],
  'Dispatch': ['ready','assigned','out_for_delivery'],
  'Completed & exceptions': ['delivered','failed','rescheduled','cancelled','returned','refunded'],
};
export const lifecycleLabel = value => value?.replaceAll('_',' ');
const date = value => value ? new Date(value).toLocaleString() : '—';
const itemText = item => item.quantity + ' × ' + (item.description || item.stock_code);

export function useLifecycle(loader, enabled, dependencies) {
  const [result,setResult] = useState(null);
  const [revision,setRevision] = useState(0);
  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    let pending = false;
    setResult(null);
    async function update() {
      if (pending) return;
      pending = true;
      try {
        const data = await loader(controller.signal);
        if (!controller.signal.aborted) setResult({data});
      } catch(error) {
        if (!controller.signal.aborted) setResult(previous => ({...previous,error:error.message}));
      } finally { pending = false; }
    }
    update();
    const timer = setInterval(update,10000);
    return () => {controller.abort(); clearInterval(timer);};
  },[enabled,revision,...dependencies]);
  return [result,()=>setRevision(value=>value+1)];
}

export function LifecycleOrders({staff}) {
  const {api} = useApp();
  const [filters,setFilters] = useState({stage:'',sort:'newest'});
  const [page,setPage] = useState(1);
  const [couriers,setCouriers] = useState([]);
  const [exportError,setExportError] = useState('');
  const [exporting,setExporting] = useState(false);
  const params=Object.fromEntries(Object.entries(filters).filter(([,value])=>value));
  const [result,reload]=useLifecycle(signal=>api.lifecycleList(staff,{...params,page},signal),true,[api,staff,filters,page]);
  useEffect(()=>{
    if (!staff) return;
    let active=true;
    api.courierAccounts().then(data=>{if(active)setCouriers(data);},()=>{if(active)setCouriers([]);});
    return ()=>{active=false;};
  },[api,staff]);
  function filter(update) {setPage(1);setFilters(previous=>({...previous,...update}));}
  async function download(format) {
    setExportError(''); setExporting(true);
    try {
      const blob=await api.lifecycleExport(format,params);
      const url=URL.createObjectURL(blob);
      const link=document.createElement('a');
      link.href=url; link.download='orders.'+format; link.click();
      setTimeout(()=>URL.revokeObjectURL(url),1000);
    } catch (error) {
      setExportError(error.status===422 ? 'Check the date range or narrow the export to 5,000 orders.' : error.message);
    } finally {setExporting(false);}
  }
  return <section className={staff ? 'lifecycle lifecycle-admin' : 'store-section lifecycle'}>
    <PageHeading title={staff?'Orders':'My orders'}
      description={staff?'Order management and delivery history':'Your purchases, payments and delivery updates'}
      action={staff && <div className="button-group"><Link className="button secondary" to="/logistics-manager/shipments">Shipments</Link><details className="lifecycle-export">
        <summary className="button secondary">Export orders</summary>
        <div className="panel">
          <button type="button" disabled={exporting} onClick={()=>download('csv')}>Export CSV</button>
          <button type="button" disabled={exporting} onClick={()=>download('xlsx')}>Export Excel</button>
        </div>
      </details></div>}/>
    {staff && <form className="panel lifecycle-controls" onSubmit={event=>{
      event.preventDefault(); filter(Object.fromEntries(new FormData(event.currentTarget)));
    }} onReset={()=>{setPage(1);setFilters({stage:'',sort:'newest'});}}>
      <div className="lifecycle-toolbar">
        <label>Search orders<input name="search" maxLength={120} placeholder="Order number, name or email"/></label>
        <label>Order status<select aria-label="Order status" value={filters.stage} onChange={event=>filter({stage:event.target.value})}>
          <option value="">{stages['']}</option>
          {Object.entries(stageGroups).map(([group,keys])=><optgroup key={group} label={group}>
            {keys.map(key=><option key={key} value={key}>{stages[key]}</option>)}
          </optgroup>)}
        </select></label>
        <label>Sort orders<select name="sort"><option value="newest">Newest first</option><option value="oldest">Oldest first</option><option value="status">Order status</option></select></label>
        <button className="button primary">Apply filters</button>
      </div>
      <details className="lifecycle-more">
        <summary>More filters</summary>
        <div className="lifecycle-toolbar">
          <label>From (UTC)<input name="start" type="date"/></label>
          <label>To (UTC)<input name="end" type="date"/></label>
          <label>Courier<select name="courier_id"><option value="">All couriers</option>
            {couriers.map(person=><option key={person.user_id} value={person.user_id}>{person.first_name} {person.last_name}</option>)}
          </select></label>
          <label>Customer account ID<input name="customer_id" inputMode="numeric" pattern="[0-9]+"/></label>
        </div>
      </details>
      <div className="lifecycle-filter-footer">
        <span>{stages[filters.stage]}{filters.search && ' / Search: '+filters.search}{(filters.start || filters.end || filters.courier_id || filters.customer_id) && ' / Additional filters applied'}</span>
        <button type="reset" className="text-link">Reset filters</button>
      </div>
    </form>}
    {exportError && <p role="alert">{exportError}</p>}
    {result?.error && <p role="alert">{result.error} <button onClick={reload}>Retry</button></p>}
    {!result && <p role="status">Loading orders…</p>}
    {staff && result?.data && <p className="lifecycle-result">
      <strong>{result.data.total.toLocaleString()}</strong> {result.data.total===1?'matching order':'matching orders'}
    </p>}
    {result?.data && (result.data.items.length ? <section className="panel records-panel">
      <div className="table-scroll" role="region" aria-label="Order history" tabIndex={0}>
        <table><thead><tr><th scope="col">Order</th>{staff && <th scope="col">Customer</th>}
          <th scope="col">Products</th><th scope="col">Delivery</th><th scope="col">Payment</th></tr></thead>
          <tbody>{result.data.items.map(row=><tr key={row.order_id}>
            <td><Link className="row-link" to={(staff?'/app':'/store')+'/orders/'+row.order_id}>Order #{row.order_id}</Link><small>{date(row.created_at)}</small></td>
            {staff && <td>{row.customer_name}<small>{row.email}</small></td>}
            <td>{row.items.map(item=><small key={item.product_id}>{itemText(item)}</small>)}</td>
            <td><Badge>{lifecycleLabel(row.status==='cancelled'?'cancelled':row.shipment_status || row.status)}</Badge>
              {row.has_returns && <small>Return recorded</small>}
              <small>{row.assigned_courier || row.courier_company}</small>
              {staff && <small>{[row.address,row.city,row.postal_code].filter(Boolean).join(', ')}</small>}
              {row.estimated_delivery_at && !['delivered','cancelled'].includes(row.status) && row.shipment_status!=='returned' && <small>ETA {date(row.estimated_delivery_at)}</small>}</td>
            <td>{money(row.total,row.currency)}<small>{row.payment_method} on delivery</small><small>{lifecycleLabel(row.payment_status)}</small></td>
          </tr>)}</tbody></table>
      </div>
      <Pagination page={page} total={result.data.total} onPage={setPage}/>
    </section> : <Empty title="No orders match this view"/>)}
  </section>;
}

export function LifecycleDetails({id,staff}) {
  const {api,demo}=useApp();
  const [result,reload]=useLifecycle(signal=>api.orderLifecycle(id,signal),!demo && !!api.orderLifecycle,[api,id]);
  const [actionError,setActionError]=useState('');
  const [busy,setBusy]=useState(false);
  const data=result?.data;
  useEffect(() => {
    const anchor = window.location.hash.slice(1);
    if (data && ['order-customer','order-courier'].includes(anchor)) {
      document.getElementById(anchor)?.scrollIntoView?.({block:'center'});
    }
  },[data?.order_id]);
  if (demo || !api.orderLifecycle) return null;
  async function update(event) {
    event.preventDefault();
    const form=new FormData(event.currentTarget);
    setBusy(true);setActionError('');
    try {await api.updateOrderStatus(id,form.get('status'),form.get('reason'));reload();}
    catch(error){setActionError(error.status===409?'This transition is unavailable. Use the shipment workflow for dispatched orders.':error.message);}
    finally {setBusy(false);}
  }
  return <section className="panel lifecycle">
    <h2>Order history and payment</h2>
    {!result && <p role="status">Loading history…</p>}
    {result?.error && <p role="alert">{result.error} <button onClick={reload}>Retry</button></p>}
    {data && <>
      {staff && <p id="order-customer">{data.customer_name} · {data.email} · Customer #{data.user_id}</p>}
      <p>Payment: {lifecycleLabel(data.payment_status)}{Number(data.refunded)>0 && ' · Refunded '+money(data.refunded,data.currency)}</p>
      {data.invoice_no && <p><Link to={'/operational-invoices/'+id}>Invoice {data.invoice_no}, payment history and PDF</Link></p>}
      {(data.assigned_courier || data.courier_company) && <p id="order-courier">Courier: {data.assigned_courier || data.courier_company}</p>}
      {!staff && <p><Link to={'/store/account/support?order='+id}>Contact support about this order</Link></p>}
      {!staff && data.shipment_history.some(entry=>['failed','rescheduled','returned'].includes(entry.status)) &&
        <details><summary>Delivery attempts and schedule changes</summary><ul>
          {data.shipment_history.filter(entry=>['failed','rescheduled','returned'].includes(entry.status)).map((entry,index)=>
            <li key={index}>{lifecycleLabel(entry.status)} ? {date(entry.at)}{entry.scheduled_for && ' ? New estimate '+date(entry.scheduled_for)}</li>)}
        </ul></details>}
      {data.returns.length>0 && <><h3>Returns</h3><ul>{data.returns.map((entry,index)=><li key={index}>{entry.quantity} × {data.items.find(item=>String(item.product_id)===entry.product_id)?.description || 'Product #'+entry.product_id} · {date(entry.received_at)}{staff && entry.actor_id && ' ? Account #'+entry.actor_id+(entry.restock?' ? Restocked':'')}</li>)}</ul></>}
      {staff && <>
        {['pending','confirmed','processing'].includes(data.status) && <form className="lifecycle-filters" onSubmit={update}>
          <label>Order action<select name="status" required><option value="">Choose action</option>
            {data.status==='pending' && <option value="confirmed">Confirm</option>}
            {data.status==='confirmed' && <option value="processing">Start processing</option>}
            <option value="cancelled">Cancel order</option>
          </select></label>
          <label>Reason<input name="reason" maxLength={500}/></label>
          <button className="button primary" disabled={busy}>Update order</button>
        </form>}
        {actionError && <p role="alert">{actionError}</p>}
        <p><Link to="/logistics-manager/shipments">Open dispatch workspace</Link></p>
        <details><summary>Order and shipment audit trail</summary>
          {[...(data.status_history || []),...(data.shipment_history || [])].sort((a,b)=>new Date(a.at)-new Date(b.at)).map((entry,index)=>
            <p key={index}>{date(entry.at)} · {entry.event==='courier_assignment'?'Courier assignment':lifecycleLabel(entry.status)}
              {entry.previous_status && ' · From '+lifecycleLabel(entry.previous_status)}
              {entry.actor_id && ' · Account #'+entry.actor_id}{(entry.reason || entry.notes) && ' · '+(entry.reason || entry.notes)}</p>)}
        </details>
        <details><summary>Order conversations</summary>{data.threads.length ? <ul>{data.threads.map(thread=>
          <li key={thread.id}><Link to={'/admin/messages?thread='+thread.id}>{thread.subject}</Link> · {date(thread.created_at)}</li>)}</ul> : <p>No conversations linked to this order for your account.</p>}</details>
      </>}
    </>}
  </section>;
}
