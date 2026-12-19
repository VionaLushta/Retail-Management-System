import React, { useEffect, useRef, useState } from 'react';
import { Link, Navigate, useParams, useSearchParams } from 'react-router-dom';
import { useApp } from '../contexts/AppContext';
import CommunicationCenter, { NotificationBell, NotificationCenter } from '../components/Communication';
import { useLifecycle } from './OrderLifecycle';
import { CourierLocation } from './CustomerExperience';
import { PageHeading } from '../components/UI';
import { money } from '../services/policy';

const nextStates = {
  ready: ['accepted'], accepted:['picked_up'], picked_up: ['in_transit'], in_transit: ['out_for_delivery','failed'],
  out_for_delivery: ['delivered','failed'], failed: ['rescheduled','out_for_delivery','returned'], rescheduled:['out_for_delivery','rescheduled','returned'],
};
const label = value => value?.replaceAll('_',' ');

function DeliveryCard({ row, onChange }) {
  const { api } = useApp();
  const [error,setError] = useState('');
  const [busy,setBusy] = useState(false);
  const [next,setNext] = useState('');
  async function submit(event) {
    event.preventDefault();
    const form=new FormData(event.currentTarget);
    setBusy(true);
    setError('');
    try {
      await api.courierUpdate(row.order_id,{status:next,notes:form.get('reason') || '',
        ...(next==='rescheduled' ? {scheduled_for:new Date(form.get('schedule')).toISOString()} : {}),
        ...(next==='delivered' && row.payment_method==='cash' ? {collection:'collected'} : form.has('cashFailed') ? {collection:'failed'} : {})});
      onChange();
    } catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  return <section className="panel">
    <h2>Delivery #{row.order_id}</h2>
    <p>{label(row.order_status==='cancelled'?'cancelled':row.status)} · {money(row.total,row.currency)} · {row.payment_method} on delivery</p>
    <p>{row.address}, {row.city} {row.postal_code}</p>
    {row.phone && <p>{row.phone}</p>}
    {row.payment_method==='cash' && <p>Cash collection {row.collected_at ? new Date(row.collected_at).toLocaleString() : label(row.collection_status)}
      {row.collected_at && (' ? Reconciled '+money(row.cash_reconciled || 0,row.currency))}</p>}
    {!!row.cash_history?.length && <details><summary>Cash reconciliation history</summary>
      <ul>{row.cash_history.map((entry,index)=><li key={index}>{money(entry.amount,row.currency)} ? {new Date(entry.recorded_at).toLocaleString()}</li>)}</ul>
    </details>}
    {row.estimated_delivery_at && !['delivered','cancelled'].includes(row.order_status) && row.status!=='returned' &&
      <p>Estimated delivery {new Date(row.estimated_delivery_at).toLocaleString()}</p>}
    <details><summary>Delivery history</summary><ul>{row.history.map((entry,i) =>
      <li key={i}>{entry.event==='courier_assignment' ? 'Courier assignment' : label(entry.status)}
        {entry.notes && ' · '+entry.notes} · {new Date(entry.at).toLocaleString()}</li>)}</ul></details>
    {row.order_status!=='cancelled' && ['in_transit','out_for_delivery'].includes(row.status) && api.shareLocation && <CourierLocation id={row.order_id}/>}
    {row.order_status!=='cancelled' && nextStates[row.status]?.length > 0 && <form className="form-grid" onSubmit={submit}>
      <label>Update status<select required value={next} onChange={event=>setNext(event.target.value)}>
        <option value="">Select status</option>{nextStates[row.status].map(value=><option key={value} value={value}>{label(value)}</option>)}
      </select></label>
      {['failed','rescheduled','returned'].includes(next) && <label>{next==='failed'?'Failure reason':next==='returned'?'Return reason':'Reschedule reason'}<input name="reason" required maxLength={500}/></label>}
      {next==='rescheduled' && <label>New delivery time<input type="datetime-local" name="schedule" required/></label>}
      {next==='failed' && row.payment_method==='cash' && <label><input type="checkbox" name="cashFailed"/> Cash was not collected</label>}
      {next==='delivered' && row.payment_method==='cash' && <label><input type="checkbox" required/> Cash received in full</label>}
      <button className="button primary" disabled={busy}>Update delivery</button>
    </form>}
    {error && <p role="alert">{error}</p>}
  </section>;
}

export function CourierWorkspace({ messages = false, notifications = false }) {
  const { api,user,loading,demo,logout }=useApp();
  const [params] = useSearchParams();
  const orderId = params.get('order');
  const [before,setBefore]=useState('');
  const [stage,setStage]=useState('');
  const [logoutError,setLogoutError]=useState('');
  const [result,reload]=useLifecycle(signal=>api.courierDeliveries(orderId ? '' : before,orderId,stage,signal),
    user?.role==='courier' && !demo && !messages && !notifications,[api,before,user,orderId,stage]);
  if (loading) return <p role="status">Checking your session…</p>;
  if (!user) return <Navigate replace to="/login/courier"/>;
  if (demo || user.role!=='courier') return <Navigate replace to="/unauthorized"/>;
  if (messages || notifications) return <main id="main-content" className="store-section">
    <Link to="/courier">Back to deliveries</Link>
    <NotificationBell/>
    {messages ? <CommunicationCenter/> : <NotificationCenter/>}
  </main>;
  return <main className="store-section" id="main-content">
    <Link to="/notification-settings">Notification preferences</Link>
    <PageHeading title={orderId ? `Delivery for order #${orderId}` : 'My deliveries'}
      description="Delivery updates and collection records for your assignments."
      action={orderId && <Link to="/courier">All deliveries</Link>}/>
    <NotificationBell/>
    <button className="button secondary" onClick={async()=>{try {await logout();} catch(error){setLogoutError(error.message);}}}>Sign out</button>
    {logoutError && <p role="alert">{logoutError}</p>}
    {!orderId && <label>Delivery history<select value={stage} onChange={event=>{setStage(event.target.value);setBefore('');}}>
      {Object.entries({'':'All assignments',assigned:'New assignments',accepted:'Accepted',ready:'Ready for pickup',
        picked_up:'Picked up',active:'Active delivery',delivered:'Delivered',failed:'Failed',rescheduled:'Rescheduled',
        returned:'Returned',cancelled:'Cancelled',cash:'Cash collection and reconciliation'}).map(([value,title])=>
          <option key={value} value={value}>{title}</option>)}
    </select></label>}
    {result?.error && <p role="alert">{result.error} <button onClick={reload}>Retry</button></p>}
    {!result && <p role="status">Loading deliveries…</p>}
    {result?.data?.items.length===0 && <p>No assigned deliveries.</p>}
    {result?.data?.items.map(row=><DeliveryCard key={row.order_id+':'+row.status} row={row} onChange={reload}/>)}
    {result?.data?.next && <button className="button secondary" onClick={()=>setBefore(result.data.next)}>Older deliveries</button>}
    {before && <button className="button secondary" onClick={()=>setBefore('')}>Latest deliveries</button>}
  </main>;
}

export function AssignCourier({ id }) {
  const { api }=useApp();
  const [accounts,setAccounts]=useState(null);
  const [status,setStatus]=useState('');
  const [busy,setBusy]=useState(false);
  async function load() {
    try {setAccounts(await api.courierAccounts());} catch(error){setStatus(error.message);}
  }
  async function assign(event) {
    event.preventDefault();
    const selected=new FormData(event.currentTarget).get('courier');
    setBusy(true);
    try {
      await api.assignCourier(id,selected ? Number(selected) : null);
      setStatus(selected ? 'Courier assigned.' : 'Courier unassigned.');
    } catch(error) {setStatus(error.message);}
    finally {setBusy(false);}
  }
  return <div>
    {!accounts ? <button className="button secondary" onClick={load}>Assign individual courier</button> :
      <form onSubmit={assign} className="form-grid">
        <label>Courier<select name="courier"><option value="">Unassigned</option>
          {accounts.map(row=><option key={row.user_id} value={row.user_id}>{row.first_name} {row.last_name}</option>)}</select></label>
        <button className="button secondary" disabled={busy}>Save courier assignment</button>
      </form>}
    {status && <p role="status">{status}</p>}
  </div>;
}

export function NativePriceForm({ id }) {
  const { api }=useApp();
  const [status,setStatus]=useState('');
  async function save(event) {
    event.preventDefault();
    const value=new FormData(event.currentTarget).get('eur');
    try { await api.setEurPrice(id,value || null); setStatus('Native EUR price saved.'); }
    catch(error) { setStatus(error.message); }
  }
  return <form onSubmit={save} className="form-grid">
    <label>Native EUR price<input name="eur" type="number" min="0.01" step="0.01" required/></label>
    <button className="button secondary">Save EUR price</button>
    {status && <p role="status">{status}</p>}
  </form>;
}

export function OperationalInvoice() {
  const { id }=useParams();
  const { api,user,demo,loading }=useApp();
  const [record,setRecord]=useState(null);
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const retry=useRef(null);
  const permitted=!demo && ['super_admin','payment_admin','customer'].includes(user?.role);
  useEffect(()=>{
    if (!permitted) return;
    let current=true;
    setError('');
    api.operationalInvoice(id).then(value=>{if(current)setRecord({id,value});},
      failure=>{if(current)setError(failure.status===404?'No invoice is available for this order.':failure.message);});
    return ()=>{current=false;};
  },[api,id,permitted]);
  const data=record?.id===id ? record.value : null;

  async function download() {
    try {
      const blob=await api.operationalPdf(id);
      const url=URL.createObjectURL(blob);
      const anchor=document.createElement('a');
      anchor.href=url;
      anchor.download=data.invoice_no+'.pdf';
      anchor.click();
      setTimeout(()=>URL.revokeObjectURL(url),1000);
    } catch(failure) {setError(failure.message);}
  }

  async function post(event) {
    event.preventDefault();
    const form=event.currentTarget;
    const values=Object.fromEntries(new FormData(form));
    const fingerprint=JSON.stringify({id,...values});
    if (retry.current?.fingerprint!==fingerprint) retry.current={fingerprint,key:crypto.randomUUID()};
    setBusy(true);
    setError('');
    try {
      setRecord({id,value:await api.operationalPayment(id,{...values,request_id:retry.current.key})});
      retry.current=null;
      form.reset();
    } catch(failure) {setError(failure.status===409?'Check the balance, reference and courier collection record.':failure.message);}
    finally {setBusy(false);}
  }

  if (loading) return <p role="status">Checking your session…</p>;
  if (!user) return <Navigate replace to="/login"/>;
  if (!permitted) return <Navigate replace to="/unauthorized"/>;
  return <main className="store-section" id="main-content">
    <Link to={user.role==='customer'?'/store/orders':user.role==='payment_admin'?'/app/invoices':'/app/orders'}>Back to workspace</Link>
    <PageHeading title={data ? 'Invoice '+data.invoice_no : 'Operational invoice'}/>
    {error && <p role="alert">{error}</p>}
    {!data && !error && <p role="status">Loading invoice...</p>}
    {data && <>
      <section className="panel">
        <h2>{label(data.payment_status)}</h2>
        <p>Total {money(data.total,data.currency)} · Outstanding {money(data.outstanding,data.currency)}</p>
        <p>Paid {money(data.paid,data.currency)} · Refunded {money(data.refunded,data.currency)}</p>
        {data.payment_method==='cash' && <p>Courier cash: {data.collected_at ? 'Reported received' : 'Not reported received'}</p>}
        <button className="button secondary" onClick={download}>Download PDF</button>
        <h3>Payment history</h3>
        {data.payments.length===0 ? <p>No payment events.</p> : <ul>{data.payments.map((event,index)=>
          <li key={index}>{event.kind} · {money(event.amount,data.currency)} · {new Date(event.recorded_at).toLocaleString()}
            {event.reference && ' · '+event.reference}</li>)}</ul>}
      </section>
      {user.role==='super_admin' && data.order_status==='delivered' && <form className="panel form-grid" onSubmit={post}>
        <h2>Record completed payment or refund</h2>
        <label>Event<select name="kind"><option value="payment">Payment</option><option value="refund">Refund</option></select></label>
        <label>Amount ({data.currency})<input name="amount" type="number" min="0.01" step="0.01" required/></label>
        <label>Receipt or refund reference<input name="reference" required maxLength={120}/></label>
        <button className="button primary" disabled={busy}>Record event</button>
      </form>}
    </>}
  </main>;
}


export function OperationalInvoiceList() {
  const { api,user,demo,loading }=useApp();
  const [before,setBefore]=useState('');
  const [result,setResult]=useState(null);
  const allowed=!demo && ['super_admin','payment_admin','customer'].includes(user?.role);
  useEffect(()=>{
    if (!allowed) return;
    let current=true;
    setResult(null);
    api.operationalInvoices(before).then(data=>{if(current)setResult({data});},
      error=>{if(current)setResult({error:error.message});});
    return ()=>{current=false;};
  },[api,before,allowed]);
  if (loading) return <p role="status">Checking your session...</p>;
  if (!user) return <Navigate replace to="/login"/>;
  if (!allowed) return <Navigate replace to="/unauthorized"/>;
  return <main className="store-section" id="main-content">
    <PageHeading title="Operational invoices"/>
    <Link to={user.role==='customer'?'/store/account':'/app/invoices'}>Back to workspace</Link>
    {result?.error && <p role="alert">{result.error}</p>}
    {!result && <p role="status">Loading invoices...</p>}
    {result?.data?.items.length===0 && <p>No operational invoices.</p>}
    {result?.data?.items.map(row=><div className="rank-row" key={row.order_id}>
      <Link to={'/operational-invoices/'+row.order_id}>{row.invoice_no}</Link>
      <span>{money(row.total,row.currency)} &middot; {label(row.status)}</span>
    </div>)}
    {result?.data?.next && <button className="button secondary" onClick={()=>setBefore(result.data.next)}>Older invoices</button>}
    {before && <button className="button secondary" onClick={()=>setBefore('')}>Latest invoices</button>}
  </main>;
}
