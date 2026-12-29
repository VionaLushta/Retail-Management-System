import React, { useEffect, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { Link, Navigate, useParams, useSearchParams } from 'react-router-dom';
import { useApp } from '../contexts/AppContext';
import CommunicationCenter, { NotificationBell, NotificationCenter } from '../components/Communication';
import { useLifecycle } from './OrderLifecycle';
import { CourierLocation } from './CustomerExperience';
import { PageHeading } from '../components/UI';
import { money, pence } from '../services/policy';
import './OperationalInvoice.css';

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
    <h2>{row.order_reference || `Order #${row.order_id}`}</h2>
    <p>Internal order ID #{row.order_id}</p>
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
    {row.invoice_no && <Link className="button secondary" to={'/operational-invoices/'+row.order_id}>View invoice</Link>}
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
    try {setAccounts(await api.courierAccounts(id));} catch(error){setStatus(error.message);}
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

const invoiceRoles = ['super_admin','supervisor','payment_admin','customer','courier'];
const invoiceBack = role => role === 'courier' ? '/courier' : role === 'customer' ? '/store/orders' :
  role === 'super_admin' ? '/app/orders' : '/app/invoices';

function InvoiceSheet({ data, id, printReady }) {
  const amount = value => money(value,data.currency);
  const billing = data.billing || {};
  return <article className={'invoice-sheet'+(printReady ? ' print-authorized' : '')} aria-label="Billing document">
    <header className="invoice-heading">
      <div className="brand">retail<span>studio.</span></div>
      <h1>Invoice {data.invoice_no}</h1>
    </header>
    <dl className="invoice-meta">
      <div><dt>Order</dt><dd>#{data.order_id || id}</dd></div>
      <div><dt>Issued (UTC)</dt><dd>{data.issued_at?.slice(0,10) || 'Unavailable'}</dd></div>
      <div><dt>Order status</dt><dd>{label(data.order_status)}</dd></div>
      <div><dt>Payment status</dt><dd>{label(data.payment_status)}</dd></div>
    </dl>
    {data.billing && <section className="invoice-billing">
      <h2>Billing details</h2>
      {['name','address','city','postal_code','country'].map(key => billing[key] && <div key={key}>{String(billing[key])}</div>)}
    </section>}
    <div className="invoice-scroll"><table className="invoice-table">
      <thead><tr><th scope="col">Product</th><th scope="col">Quantity</th><th scope="col">Unit price</th><th scope="col">Line total</th></tr></thead>
      <tbody>{(data.items || []).map((item,index) => <tr key={item.product_id || index}>
        <td>{item.description || item.stock_code}<small>{item.stock_code}</small></td>
        <td>{item.quantity}</td><td>{amount(item.unit_price)}</td><td>{amount(pence(item.unit_price)*item.quantity/100)}</td>
      </tr>)}</tbody>
      <tfoot><tr><th colSpan="3" scope="row">Delivery</th><td>{amount(data.delivery_fee)}</td></tr>
      <tr><th colSpan="3" scope="row">Total ({data.currency})</th><td>{amount(data.total)}</td></tr></tfoot>
    </table></div>
    <dl className="invoice-meta invoice-balances">
      <div><dt>Paid</dt><dd>{amount(data.paid)}</dd></div>
      <div><dt>Refunded</dt><dd>{amount(data.refunded)}</dd></div>
      <div><dt>Outstanding</dt><dd>{amount(data.outstanding)}</dd></div>
    </dl>
    <p className="invoice-footnote">Non-fiscal billing document.</p>
  </article>;
}

function InvoiceReadError({ failure, retry }) {
  if (!failure) return null;
  const unavailable = [401,403,404].includes(failure.status);
  return <p role="alert">
    {failure.status===404 ? 'No invoice is available for this order.' : failure.message}
    {!unavailable && <> <button type="button" className="text-link" onClick={retry}>Retry</button></>}
  </p>;
}

function minorUnits(value) {
  const match = /^(\d+)(?:\.(\d{1,2}))?$/.exec(String(value));
  return match ? BigInt(match[1] + (match[2] || '').padEnd(2, '0')) : null;
}

export function OperationalInvoice() {
  const { id }=useParams();
  const { api,user,demo,loading }=useApp();
  const [record,setRecord]=useState(null);
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const [exporting,setExporting]=useState(false);
  const [printReady,setPrintReady]=useState(false);
  const retry=useRef(null);
  const posting=useRef(false);
  const [amountError,setAmountError]=useState('');
  const [readError,setReadError]=useState(null);
  const [exportFailure,setExportFailure]=useState('');
  const [revision,setRevision]=useState(0);
  const permitted=!demo && invoiceRoles.includes(user?.role);
  const identity = user?.user_id + ':' + user?.role + ':' + id;
  const currentIdentity=useRef(identity);
  currentIdentity.current=identity;
  useEffect(()=>{
    if (!permitted) return;
    let current=true;
    setError('');
    setAmountError('');
    setReadError(null);
    setExportFailure('');
    setRecord(null);
    api.operationalInvoice(id).then(value=>{if(current)setRecord({identity,value});},
      failure=>{if(current)setReadError(failure);});
    return ()=>{current=false;};
  },[api,id,identity,permitted,revision]);
  const data=record?.identity===identity ? record.value : null;

  function exportError(failure) {
    if ([401,403,404].includes(failure.status)) setRecord(null);
    setExportFailure(failure.message);
  }

  async function download() {
    setExporting(true);
    setExportFailure('');
    try {
      const blob=await api.operationalPdf(id);
      if (currentIdentity.current!==identity) return;
      const url=URL.createObjectURL(blob);
      const anchor=document.createElement('a');
      anchor.href=url;
      anchor.download=data.invoice_no+'.pdf';
      anchor.click();
      setTimeout(()=>URL.revokeObjectURL(url),1000);
    } catch(failure) {if (currentIdentity.current===identity) exportError(failure);}
    finally {setExporting(false);}
  }

  async function printInvoice() {
    setExporting(true);
    setExportFailure('');
    try {
      const latest=await api.operationalInvoice(id);
      if (currentIdentity.current!==identity) return;
      flushSync(() => { setRecord({identity,value:latest}); setPrintReady(true); });
      window.print();
    } catch(failure) {
      if (currentIdentity.current===identity) exportError(failure);
    } finally {
      setPrintReady(false);
      setExporting(false);
    }
  }

  async function post(event) {
    event.preventDefault();
    const form=event.currentTarget;
    const values=Object.fromEntries(new FormData(form));
    if (posting.current || busy) return;
    setError('');
    setAmountError('');
    const refund = values.kind === 'refund';
    const amount = minorUnits(values.amount);
    const limit = refund ? minorUnits(data.paid) - minorUnits(data.refunded) : minorUnits(data.outstanding);
    if (!amount || amount > limit) {
      setAmountError(refund ? 'Enter a positive amount within the refundable balance.' :
        'Enter a positive amount within the outstanding balance.');
      return;
    }
    if (!refund && data.payment_method === 'cash' && (!data.collected_at || amount !== limit)) {
      setAmountError('Cash payments require courier collection and the full outstanding amount.');
      return;
    }
    if (!window.confirm(`Invoice ${data.invoice_no}: ${values.kind} ${values.amount} ${data.currency}?`)) return;
    const fingerprint=JSON.stringify({identity,...values});
    if (retry.current?.fingerprint!==fingerprint) retry.current={fingerprint,key:crypto.randomUUID()};
    posting.current=true;
    setBusy(true);
    try {
      const value=await api.operationalPayment(id,{...values,request_id:retry.current.key});
      if (currentIdentity.current!==identity) return;
      setRecord({identity,value});
      setError('');
      retry.current=null;
      form.reset();
    } catch(failure) {
      if (currentIdentity.current===identity)
        setError(failure.status===409?'Check the balance, reference and courier collection record.':failure.message);
    } finally {
      posting.current=false;
      setBusy(false);
    }
  }

  if (loading) return <p role="status">Checking your session...</p>;
  if (!user) return <Navigate replace to="/login"/>;
  if (!permitted) return <Navigate replace to="/unauthorized"/>;
  return <main className="store-section" id="main-content">
    <Link to={invoiceBack(user.role)}>Back to workspace</Link>
    {!data && <PageHeading title="Operational invoice"/>}
    {error && <p role="alert">{error}</p>}
    <InvoiceReadError failure={readError} retry={()=>setRevision(value=>value+1)}/>
    {exportFailure && <p role="alert">{exportFailure}</p>}
    {!data && !readError && !exportFailure && <p role="status">Loading invoice...</p>}
    {data && <>
      <nav className="invoice-actions" aria-label="Invoice actions">
        <button className="button secondary" disabled={exporting} onClick={download}>Download PDF</button>
        <button className="button secondary" disabled={exporting} onClick={printInvoice}>Print invoice</button>
      </nav>
      <InvoiceSheet data={data} id={id} printReady={printReady}/>
      <section className="panel invoice-events">
        <h2>{label(data.payment_status)}</h2>
        {data.payment_method==='cash' && <p>Courier cash: {data.collected_at ? 'Reported received' : 'Not reported received'}</p>}
        {user.role!=='courier' && <><h3>Payment history</h3>
          {data.payments.length===0 ? <p>No payment events.</p> : <ul>{data.payments.map((event,index)=>
            <li key={index}>{event.kind} {money(event.amount,data.currency)} {new Date(event.recorded_at).toLocaleString()}
              {event.reference && ' - '+event.reference}</li>)}</ul>}</>}
      </section>
      {user.role==='super_admin' && data.order_status==='delivered' && <form className="panel form-grid" onSubmit={post}>
        <h2>Record completed payment or refund</h2>
        <label>Event<select name="kind"><option value="payment">Payment</option><option value="refund">Refund</option></select></label>
        <label>Amount ({data.currency})
          <input name="amount" type="number" min="0.01" step="0.01" required
            aria-invalid={Boolean(amountError)} aria-describedby={amountError ? 'amount-error' : undefined}
            onChange={()=>setAmountError('')} onInvalid={()=>setAmountError('Enter a positive amount with up to two decimals.')}/>
          {amountError && <span id="amount-error" className="field-error" role="alert">{amountError}</span>}
        </label>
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
  const allowed=!demo && invoiceRoles.includes(user?.role);
  const identity=user?.user_id + ':' + user?.role;
  const [revision,setRevision]=useState(0);
  useEffect(()=>{
    if (!allowed) return;
    let current=true;
    setResult(null);
    api.operationalInvoices(before).then(data=>{if(current)setResult({data});},
      error=>{if(current)setResult({error});});
    return ()=>{current=false;};
  },[api,before,allowed,identity,revision]);
  if (loading) return <p role="status">Checking your session...</p>;
  if (!user) return <Navigate replace to="/login"/>;
  if (!allowed) return <Navigate replace to="/unauthorized"/>;
  return <main className="store-section" id="main-content">
    <PageHeading title="Operational invoices"/>
    <Link to={invoiceBack(user.role)}>Back to workspace</Link>
    <InvoiceReadError failure={result?.error} retry={()=>setRevision(value=>value+1)}/>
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
