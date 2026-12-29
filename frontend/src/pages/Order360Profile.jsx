import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { CalendarDays, CheckCircle2, MapPin, Package, ShoppingBag, Truck, UserRound, WalletCards } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { ActivityTimeline, InternalAdminNotes, InternalAdminNotesPreview } from '../components/EntityProfileSections';
import { Badge, Empty } from '../components/UI';
import { money } from '../services/policy';
import { OrderTracking } from './CustomerExperience';
import './order-lifecycle.css';

const label = value => value ? String(value).replaceAll('_',' ') : 'Not recorded';
const date = value => value ? new Date(value).toLocaleString() : 'Timestamp unavailable';
const dateValue = entry => entry.at || entry.created_at || entry.occurred_at || entry.received_at;
const lineTotal = item => Math.round(Number(item.unit_price || 0) * 100) * Number(item.quantity || 0) / 100;

export default function Order360Profile({id,staff,order,renderAssignment,renderReturn}) {
  const {api,demo,user}=useApp();
  const [result,setResult]=useState(null);
  const [tab,setTab]=useState('overview');
  const [invoice,setInvoice]=useState(null);
  const [invoiceState,setInvoiceState]=useState('idle');
  const [messages,setMessages]=useState({});
  const [messagesState,setMessagesState]=useState('idle');
  const [action,setAction]=useState(false);
  const [nextStatus,setNextStatus]=useState('');
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [notice,setNotice]=useState('');

  useEffect(()=>{
    if(demo || !api.orderLifecycle) return;
    let active=true;
    const controller=new AbortController();
    async function load() {
      try {const data=await api.orderLifecycle(id,controller.signal);if(active)setResult({data});}
      catch(failure){if(active)setResult({error:failure.message,status:failure.status});}
    }
    load();
    const timer=setInterval(load,10000);
    return ()=>{active=false;controller.abort();clearInterval(timer);};
  },[api,id,demo]);

  useEffect(()=>{
    if(!['overview','payments','returns'].includes(tab) || !api.operationalInvoice) return;
    let active=true;
    setInvoice(null);setInvoiceState('loading');
    api.operationalInvoice(id).then(data=>{if(active){setInvoice(data);setInvoiceState('ready');}},failure=>{
      if(active){setInvoice(null);setInvoiceState(failure.status===404?'missing':'error');setError(failure.message);}
    });
    return ()=>{active=false;};
  },[api,id,tab]);

  useEffect(()=>{
    const threads=result?.data?.threads || [];
    if(tab!=='communications' || !threads.length || !api.communicationThread) return;
    let active=true;
    const controller=new AbortController();
    setMessagesState('loading');
    Promise.all(threads.map(async thread=>{
      try {return [thread.id,await api.communicationThread(thread.id,'list',{page:1,signal:controller.signal})];}
      catch(failure){return [thread.id,{error:failure.message}];}
    })).then(rows=>{if(active){setMessages(Object.fromEntries(rows));setMessagesState('ready');}});
    return ()=>{active=false;controller.abort();};
  },[api,tab,result?.data?.order_id,result?.data?.threads]);

  if(demo) return <Empty title="Order profiles require live sign-in">Demo mode has no operational orders. Sign in to open a PostgreSQL order profile.</Empty>;
  if(!api.orderLifecycle) return <p role="alert">The order profile service is unavailable.</p>;
  if(!result) return <section className="order-profile-loading" role="status">Loading order profile…</section>;
  if(result.error && result.status===404) return <Empty title="Order not found">This order is not available to your account.</Empty>;
  if(result.error) return <section className="panel order-profile-error"><h1>Order #{id}</h1><p role="alert">{result.error}</p>
    <button className="button secondary" onClick={()=>{setResult(null);setError('');}}>Retry</button></section>;
  const data=result.data;
  if(!data) return <Empty title="Order not found">This order is not available to your account.</Empty>;

  const items=order?.items || data.items || [];
  const address=[order?.address || data.address,order?.city || data.city,order?.postal_code || data.postal_code,
    order?.country || data.country].filter(Boolean).join(', ');
  const events=[...(data.status_history || []),...(data.shipment_history || [])]
    .map(entry=>({...entry,at:dateValue(entry)})).sort((a,b)=>new Date(a.at || 0)-new Date(b.at || 0));
  const quantity=items.reduce((sum,item)=>sum+Number(item.quantity || 0),0);
  const itemTotal=items.reduce((sum,item)=>sum+Math.round(Number(item.unit_price || 0)*100)*Number(item.quantity || 0),0)/100;
  const returnedByProduct=(data.returns || []).reduce((totals,row)=>({
    ...totals,[String(row.product_id)]:(totals[String(row.product_id)] || 0)+Number(row.quantity || 0),
  }),{});
  const orderTimeline=[
    ...(data.created_at?[{event:'order_created',status:'pending',at:data.created_at,actor_role:'customer'}]:[]),
    ...events.filter(event=>event.at).map((event,index)=>({...event,event_id:`${event.status||event.event||'event'}-${index}`})),
  ];
  const recentActivity=[...orderTimeline].reverse().slice(0,5);
  const cancellation=[...events].reverse().find(event=>event.status==='cancelled' || event.event==='cancelled');
  const tabs=[['overview','Overview'],['products','Products'],['payments','Payments & Invoices'],
    ['delivery','Delivery & Tracking'],['communications','Communications'],['returns','Returns & Refunds'],
    ['activity','Activity History'],...(staff?[['notes','Internal Notes']]:[])];

  function navigateTabs(event, index) {
    const last = tabs.length - 1;
    const target = {
      ArrowLeft: index === 0 ? last : index - 1,
      ArrowRight: index === last ? 0 : index + 1,
      Home: 0,
      End: last,
    }[event.key];
    if (target === undefined) return;
    event.preventDefault();
    const button = event.currentTarget.parentElement.children[target];
    setTab(tabs[target][0]);
    button.focus({preventScroll:true});
    button.scrollIntoView({block:'nearest', inline:'nearest'});
  }

  async function updateStatus(event) {
    event.preventDefault();
    const form=new FormData(event.currentTarget);const status=String(form.get('status') || '');
    const reason=String(form.get('reason') || '').trim();
    if(status==='cancelled' && !reason){setError('A cancellation reason is required.');return;}
    setBusy(true);setError('');setNotice('');
    try {await api.updateOrderStatus(id,status,reason);setAction(false);setNextStatus('');setNotice('Order status updated.');
      const fresh=await api.orderLifecycle(id);setResult({data:fresh});}
    catch(failure){setError(failure.status===409?'This status transition is not available. Use the logistics workflow for dispatched orders.':failure.message);}
    finally {setBusy(false);}
  }
  const hasReturns = Object.keys(returnedByProduct).length > 0;
  const productTable = <div className="table-scroll"><table aria-label="Ordered products"><thead><tr>
    <th>Product</th><th>SKU</th><th>Quantity</th><th>Recorded unit price</th><th>Discount</th><th>Line total</th>
    {hasReturns && <th>Returned</th>}
  </tr></thead><tbody>{items.map(item => <tr key={item.product_id}>
    <td><Link className="order-product-link" to={(staff ? "/app/products/" : "/store/products/") + item.product_id}>
      <span className="order-product-mark" aria-hidden="true"><Package size={18}/></span>
      <span>{item.description || item.stock_code || "Product #" + item.product_id}</span></Link></td>
    <td>{item.stock_code || "Not recorded"}</td><td>{item.quantity}</td>
    <td>{money(item.unit_price,data.currency)}</td>
    <td>{item.discount ? String(item.discount.percent) + "%" + (item.discount.code ? " - " + item.discount.code : "") : "Not recorded"}</td>
    <td>{money(lineTotal(item),data.currency)}</td>
    {hasReturns && <td>{returnedByProduct[String(item.product_id)] || 0}</td>}
  </tr>)}</tbody></table></div>;
  function eventList(list) {
    return list.length ? <ol className="order-event-list">{list.map((entry,index) => <li
      key={String(entry.event_id || entry.status || entry.event || "event") + ":" + String(entry.at || index) + ":" + index}>
      <time>{date(entry.at)}</time>
      <strong>{label(entry.description || (entry.event === "courier_assignment" ? "Courier assignment" : entry.status || entry.event))}</strong>
      {entry.previous_status && <span>From {label(entry.previous_status)}</span>}
      {(entry.reason || entry.notes) && <span>{entry.reason || entry.notes}</span>}
      {(entry.actor_name || entry.actor_role || (staff && entry.actor_id)) &&
        <span>{entry.actor_name || (entry.actor_role ? label(entry.actor_role) : "Account #" + entry.actor_id)}</span>}
    </li>)}</ol> : <p>No detailed events are recorded.</p>;
  }


  const financialRows = [
    ["Recorded item lines", money(itemTotal, data.currency)],
    ...(invoice ? [["Delivery fee", money(invoice.delivery_fee, invoice.currency)],
      ["Collected", money(invoice.paid, invoice.currency)],
      ["Refunded", money(invoice.refunded, invoice.currency)],
      ["Outstanding", money(invoice.outstanding, invoice.currency)]] : []),
    ["Order total", money(data.total, data.currency)],
  ];
  const timelineTitle = entry => entry.description ||
    (entry.event === "order_created" ? "Order placed" :
      entry.event === "courier_assignment" ? "Courier assignment" : label(entry.status || entry.event));
  const orderInfo = [
    ["Order ID", "#" + data.order_id],
    ["Payment method", label(data.payment_method)],
    ["Payment status", label(data.payment_status)],
    ["Currency", data.currency || "Not recorded"],
    ["Delivery status", label(data.shipment_status || data.status)],
  ];

  return <main className="order-profile">
    <nav className="order-breadcrumb" aria-label="Breadcrumb">
      <Link to={staff ? "/app/orders" : "/store/orders"}>Orders</Link><span>/</span><span>{data.order_reference || `Order #${data.order_id}`}</span>
    </nav>
    <header className="order-profile-header">
      <div className="order-profile-heading">
        <p className="eyebrow">ORDER PROFILE</p><h1>{data.order_reference || `Order #${data.order_id}`}</h1><p>Internal order ID: #{data.order_id}</p>
        <p>Created {date(data.created_at)}{events.length && events.at(-1).at ? " | Last updated " + date(events.at(-1).at) : ""}</p>
        {staff ? <Link to={"/app/customer-accounts/" + data.user_id}>{data.customer_name || "Customer"} | Account #{data.user_id}</Link> : <span>My order</span>}
      </div>
      <div className="order-profile-actions">
        <Badge>{label(data.status)}</Badge><Badge>{label(data.payment_status)}</Badge>
        <Link className="button secondary" to={staff ? "/admin/messages?order=" + id : "/store/account/support?order=" + id}>
          Contact {staff ? "customer" : "support"}
        </Link>
        {data.invoice_no && <Link className="button secondary" to={"/operational-invoices/" + id}>Download invoice</Link>}
        <details className="order-action-menu"><summary className="button primary">Actions</summary><div className="panel">
          {staff && <Link to="/logistics-manager/orders">Open logistics workspace</Link>}
          {data.invoice_no && <Link to={"/operational-invoices/" + id}>Invoice, payment ledger and PDF</Link>}
          {staff && ["pending","confirmed","processing"].includes(data.status) &&
            <button type="button" onClick={() => { setAction(true); setTab("overview"); }}>Update order status</button>}
          {staff && <button type="button" onClick={() => setTab("delivery")}>Open courier and delivery tools</button>}
          {staff && <button type="button" onClick={() => setTab("notes")}>Add internal note</button>}
          {staff && data.status === "delivered" && <button type="button" onClick={() => setTab("returns")}>Process return</button>}
          {staff && data.invoice_no && data.payment_status !== "refunded" &&
            <Link to={"/operational-invoices/" + id}>Open payment ledger to process refund</Link>}
        </div></details>
      </div>
    </header>

    <section className="order-profile-summary" aria-label="Order summary">
      <article><ShoppingBag aria-hidden="true"/><div><span>Order total</span><strong>{money(data.total, data.currency)}</strong></div></article>
      <article><WalletCards aria-hidden="true"/><div><span>Payment</span><strong>{label(data.payment_status)}</strong></div></article>
      <article><Package aria-hidden="true"/><div><span>Products</span><strong>{items.length} {items.length === 1 ? 'line' : 'lines'} / {quantity} {quantity === 1 ? 'unit' : 'units'}</strong></div></article>
      <article><Truck aria-hidden="true"/><div><span>Delivery</span><strong>{label(data.shipment_status || data.status)}</strong></div></article>
      <article><UserRound aria-hidden="true"/><div><span>Courier</span><strong>{data.assigned_courier || data.courier_company || "Not assigned"}</strong></div></article>
    </section>

    <div className="order-profile-layout">
      <div className="order-profile-primary">
        <div className="order-profile-tabs" role="tablist" aria-label="Order profile sections">
          {tabs.map(([key, title], index) => <button key={key} type="button" role="tab" id={"order-tab-" + key}
            aria-selected={tab === key} aria-controls="order-tab-panel" tabIndex={tab === key ? 0 : -1}
            onKeyDown={event => navigateTabs(event,index)} onClick={() => setTab(key)}>{title}</button>)}
        </div>
        {notice && <p role="status">{notice}</p>}{error && <p role="alert">{error}</p>}
        <section id="order-tab-panel" role="tabpanel" aria-labelledby={"order-tab-" + tab} className="order-profile-panel">
          {tab === "overview" && <div className="order-overview">
            <section className="panel order-progress-card">
              <div className="panel-heading"><h2>Order progress</h2><span className="muted">Recorded events</span></div>
              {orderTimeline.length ? <ol className="order-progress">{orderTimeline.map((entry, index) => <li key={entry.event_id || index}>
                <span className="order-progress-mark" aria-hidden="true"><CheckCircle2 size={20}/></span>
                <div><strong>{timelineTitle(entry)}</strong><time>{date(entry.at)}</time>
                  {(entry.actor_name || entry.actor_role) && <small>by {entry.actor_name || label(entry.actor_role)}</small>}
                </div>
              </li>)}</ol> : <p>No lifecycle events are recorded.</p>}
            </section>

            <div className="order-products-financial">
              <section className="panel order-products-card">
                <div className="panel-heading"><h2>Ordered products</h2><span>{items.length} {items.length === 1 ? 'line' : 'lines'}</span></div>
                {items.length ? productTable : <Empty title="No product lines are recorded"/>}
              </section>
              <section className="panel order-financial-summary" aria-label="Order financial summary">
                <h2>Financial summary</h2>
                {financialRows.map(([title, value]) => <div key={title}><span>{title}</span><strong>{value}</strong></div>)}
                {invoiceState === "loading" && <p role="status">Loading invoice totals...</p>}
                {invoiceState === "error" && <p role="alert">Invoice totals are unavailable.</p>}
                {!invoice && invoiceState === "missing" && <p className="muted">No operational invoice is recorded.</p>}
              </section>
            </div>

            <div className="order-overview-bottom">
              <section className="panel"><div className="panel-heading"><h2>Recent activity</h2>
                <button type="button" className="text-link" onClick={() => setTab("activity")}>View history</button></div>
                {eventList(recentActivity)}
              </section>
              <section className="panel order-delivery-summary"><h2>Delivery details</h2>
                <p><MapPin size={17} aria-hidden="true"/><span><strong>Delivery address</strong>{address || "Address not recorded"}</span></p>
                <p><CalendarDays size={17} aria-hidden="true"/><span><strong>Estimated delivery</strong>{data.estimated_delivery_at ? date(data.estimated_delivery_at) : "No estimate recorded"}</span></p>
                <p><Truck size={17} aria-hidden="true"/><span><strong>Assigned courier</strong>{data.assigned_courier || data.courier_company || "Not assigned"}</span></p>
                {staff && renderAssignment?.(data)}
              </section>
            </div>

            {action && staff && <form className="panel order-status-form" onSubmit={updateStatus}>
              <h2>Update order</h2>
              <label>Status<select name="status" value={nextStatus} onChange={event => setNextStatus(event.target.value)} required>
                <option value="">Choose action</option>{data.status === "pending" && <option value="confirmed">Confirm order</option>}
                {data.status === "confirmed" && <option value="processing">Prepare order</option>}<option value="cancelled">Cancel order</option>
              </select></label>
              <label>Reason{nextStatus === "cancelled" ? " (required)" : " (optional)"}
                <input name="reason" maxLength={500} required={nextStatus === "cancelled"}/></label>
              <div className="button-group"><button className="button primary" disabled={busy || !nextStatus}>Save status</button>
                <button type="button" className="button secondary" onClick={() => { setAction(false); setNextStatus(""); }}>Cancel</button></div>
            </form>}
          </div>}

          {tab === "products" && <section className="panel"><h2>Products and saved purchase prices</h2>
            {items.length ? productTable : <Empty title="No product lines are recorded"/>}
          </section>}
          {tab === "payments" && <section className="panel"><h2>Payments and invoices</h2>
            {invoiceState === "loading" && <p role="status">Loading payment records...</p>}
            {invoiceState === "missing" && <Empty title="No operational invoice is recorded"/>}
            {invoiceState === "error" && <p role="alert">Could not load the invoice and payment history.</p>}
            {invoice && <><p><Link className="button secondary" to={"/operational-invoices/" + id}>Invoice {invoice.invoice_no} | Open PDF and ledger</Link></p>
              <dl className="order-financial-grid">{[["Currency",invoice.currency],["Total",money(invoice.total,invoice.currency)],
                ["Delivery fee",money(invoice.delivery_fee,invoice.currency)],["Collected",money(invoice.paid,invoice.currency)],
                ["Refunded",money(invoice.refunded,invoice.currency)],["Outstanding",money(invoice.outstanding,invoice.currency)]]
                .map(([title,value]) => <div key={title}><dt>{title}</dt><dd>{value}</dd></div>)}</dl>
              {invoice.billing && <section className="order-billing"><h3>Billing address</h3>
                <p>{[invoice.billing.name,invoice.billing.address,invoice.billing.city,invoice.billing.postal_code,invoice.billing.country].filter(Boolean).join(", ") || "No billing address recorded"}</p>
              </section>}
              <h3>Payment events</h3>{invoice.payments?.length ? eventList(invoice.payments.map(row => ({
                ...row, status: row.kind + " | " + money(row.amount,invoice.currency), at: row.recorded_at,
                reason: staff ? row.reference : null,
              }))) : <p>No payments recorded.</p>}
            </>}
          </section>}
          {tab === "delivery" && <><section className="panel"><h2>Delivery and tracking</h2>
            <p>Current status: {label(data.shipment_status || data.status)}</p>
            <p>{address || "Delivery address unavailable"}</p>{order?.tracking_id && <p>Tracking reference: {order.tracking_id}</p>}
            {staff && renderAssignment?.(data)}{eventList(data.shipment_history || [])}</section>
            <OrderTracking id={id} estimateEditable={staff}/>
          </>}
          {tab === "communications" && <section className="panel"><h2>Order communications</h2>
            {staff ? (data.threads?.length ? <>
              {messagesState === "loading" && <p role="status">Loading linked conversations...</p>}
              {data.threads.map(thread => { const rows = messages[thread.id]; return <details key={thread.id} className="order-thread">
                <summary>{thread.subject} | {date(thread.created_at)}</summary>
                {Array.isArray(rows) ? (rows.length ? <ol className="order-event-list">{rows.map(message => <li key={message.id}>
                  <strong>{message.sender_name || "Sender"} | {label(message.sender_role)}</strong><time>{date(message.created_at)}</time>
                  <span>{String(message.sender_id) === String(user?.user_id) ? "Sent" : "Received | " + (message.read_at ? "Read" : "Unread")}</span>
                  <p>{message.body}</p>{message.attachment_type && <a href={"/api/communication/threads/" + thread.id + "/attachments/" + message.id} download>
                    Download {label(message.attachment_type)} attachment</a>}
                </li>)}</ol> : <p>No messages in this conversation.</p>) : rows?.error ? <p role="alert">Could not load this conversation: {rows.error}</p>
                  : <p role="status">Conversation messages are loading.</p>}
                <Link to={"/admin/messages?thread=" + thread.id}>Open conversation in Communication Center</Link>
              </details>; })}
            </> : <p>No order-linked conversations recorded.</p>)
              : <><p>Messages remain in the original Communication Center thread.</p>
                <Link className="button secondary" to={"/store/account/support?order=" + id}>Open order support</Link></>}
          </section>}
          {tab === "returns" && <section className="panel"><h2>Returns and refunds</h2>
            {data.status === "cancelled" && <div className="order-cancellation"><h3>Cancellation</h3>
              <p>Recorded at {date(cancellation?.at)}</p>
              <p>Reason: {cancellation?.reason || cancellation?.notes || "No cancellation reason is present in the stored order history."}</p>
              {cancellation?.previous_status && <p>Previous status: {label(cancellation.previous_status)}</p>}
            </div>}
            {data.returns?.length ? <div className="table-scroll"><table aria-label="Recorded returns"><thead><tr>
              <th>Product</th><th>Quantity</th><th>Received</th><th>Restocked</th>{staff && <th>Actor</th>}
            </tr></thead><tbody>{data.returns.map((row,index) => <tr key={String(row.product_id) + ":" + index}>
              <td><Link to={staff ? "/app/products/" + row.product_id : "/store/products/" + row.product_id}>
                {items.find(item => String(item.product_id) === String(row.product_id))?.description || "Product #" + row.product_id}</Link></td>
              <td>{row.quantity}</td><td>{date(row.received_at)}</td><td>{row.restock ? "Yes" : "No"}</td>
              {staff && <td>{row.actor_id ? "Account #" + row.actor_id : "Not recorded"}</td>}
            </tr>)}</tbody></table></div> : <p>No return records for this order.</p>}
            {invoice && <p>Refunded: {money(invoice.refunded,invoice.currency)} | {label(invoice.payment_status)}</p>}
            {staff && data.status === "delivered" && renderReturn?.(data)}
            {staff && <p><Link to={"/operational-invoices/" + id}>Open payment ledger to record an authorized refund</Link></p>}
          </section>}
          {tab === "activity" && <ActivityTimeline entityType="order" entityId={id}/>}
          {tab === "notes" && staff && <InternalAdminNotes entityType="order" entityId={id}/>}
        </section>
      </div>
      <aside className="order-profile-aside">
        <section className="panel order-customer-card"><div className="panel-heading"><h2>Customer</h2>
          <span className="order-avatar" aria-hidden="true">{(data.customer_name || "Customer").split(/\s+/).map(part => part[0]).slice(0,2).join("").toUpperCase()}</span>
        </div>
          {staff ? <Link className="order-customer-link" to={"/app/customer-accounts/" + data.user_id}>
            <UserRound size={18} aria-hidden="true"/><span>{data.customer_name || "Customer"}<small>Customer account #{data.user_id}</small></span>
          </Link> : <p>Your customer account</p>}
          {staff && <p>{data.email || "Email not recorded"}</p>}
          {order?.phone && <p>{order.phone}</p>}
          <Link className="text-link" to={staff ? "/app/customer-accounts/" + data.user_id : "/store/account"}>View customer profile &rarr;</Link>
        </section>
        <section className="panel order-info-card"><h2>Order information</h2><dl>
          {orderInfo.map(([title,value]) => <div key={title}><dt>{title}</dt><dd>{value}</dd></div>)}
        </dl></section>
        {staff && <InternalAdminNotesPreview entityType="order" entityId={id} onOpen={() => setTab("notes")}/>}
      </aside>
    </div>
  </main>;
}
