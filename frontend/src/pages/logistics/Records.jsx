import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowUpRight, CheckCircle2, FileText, MapPin, Package, Truck, UserRound, X } from 'lucide-react';
import { amount, Badge, date, destination, label, location, mapLink, recipient, RowAction, stages, Table, Timeline, transitions } from './ui';

const method = row => row.payment_method === 'cash' ? 'Cash on delivery' : 'Card on delivery';
const latestNote = (row, status) => [...(row.history ?? [])].reverse().find(event => event.status === status)?.notes || 'No reason recorded';

function Dialog({ title, onClose, children, className = '' }) {
  const ref = useRef(null);
  useEffect(() => { ref.current.showModal(); }, []);
  return <dialog className={'lg-dialog ' + className} ref={ref} aria-labelledby="lg-dialog-title" onCancel={event => { event.preventDefault(); onClose(); }}>
    <div className="lg-dialog-head"><h2 id="lg-dialog-title">{title}</h2><button type="button" className="lg-icon" aria-label="Close dialog" onClick={onClose}><X size={20}/></button></div>
    {children}
  </dialog>;
}

export function Orders({ rows, busy, mutate, error, api, canViewInvoice, setSuccess }) {
  const [selected, setSelected] = useState(null);
  const [details, setDetails] = useState(null);
  const [detailState, setDetailState] = useState({ loading: false });
  const [courierId, setCourierId] = useState('');
  const [courierStaff, setCourierStaff] = useState({ loading:false, items:[] });
  const [assignedUserId, setAssignedUserId] = useState('');
  const close = () => { setSelected(null); setCourierId(''); setAssignedUserId(''); setCourierStaff({loading:false,items:[]}); };
  useEffect(() => {
    if (!details) return;
    const controller = new AbortController();
    setDetailState({ loading: true });
    api.logisticsOrder(details.order_id, controller.signal).then(data => {
      if (!controller.signal.aborted) setDetailState({ data });
    }).catch(failure => {
      if (!controller.signal.aborted) setDetailState({ error: failure.message });
    });
    return () => controller.abort();
  }, [api, details]);
  useEffect(() => {
    if (!selected || !courierId) { setCourierStaff({loading:false,items:[]}); setAssignedUserId(''); return; }
    const controller = new AbortController();
    setCourierStaff({loading:true,items:[]}); setAssignedUserId('');
    api.logisticsCourierStaff(courierId,controller.signal).then(items => {
      if (!controller.signal.aborted) {
        setCourierStaff({loading:false,items});
        setAssignedUserId(items.length === 1 ? items[0].user_id : '');
      }
    }).catch(failure => {
      if (!controller.signal.aborted) setCourierStaff({loading:false,items:[],error:failure.message});
    });
    return () => controller.abort();
  }, [api,selected,courierId]);
  const selectedCourier = selected?.eligible_couriers?.find(courier => courier.courier_id === courierId);
  const preferredChanged = Boolean(selected?.selected_courier && selectedCourier &&
    courierKey(selectedCourier.name) !== courierKey(selected.selected_courier));
  return <>
    <Table caption="Incoming orders" columns={['Order reference','Customer','Destination','Selected courier','Payment method','Total','Status','Actions']} rows={rows} render={row =>
      <tr key={row.order_id}>
        <th scope="row"><strong>{row.order_reference || `Order #${row.order_id}`}</strong><small>{date(row.created_at)}</small></th>
        <td>{row.customer_name || 'Customer'}<small>Order #{row.order_id}</small></td>
        <td>{row.municipality || row.city || '—'}<small>{row.country}</small></td>
        <td><strong>{row.selected_courier || 'No preference'}</strong>
          {row.assigned_courier && <small>Shipment: {row.assigned_courier}</small>}</td>
        <td>{method(row)}</td><td><strong>{amount(row)}</strong></td>
        <td><Badge status={row.queue_status || row.status}/></td>
        <td><div className="lg-order-actions">
          <button type="button" className="lg-button secondary compact" onClick={() => setDetails(row)}>View details</button>
          {row.status === 'pending' && !row.shipment_status && <button type="button" className="lg-button primary compact" disabled={busy}
            onClick={() => mutate('confirm', undefined, row.order_id)}>Confirm order</button>}
          {row.queue_status === 'confirmed' && row.eligible_couriers?.length > 0 && <button type="button" className="lg-button primary compact" disabled={busy}
            onClick={() => { setSelected(row); setCourierId(row.recommended_courier || ''); }}>Register shipment</button>}
          {row.queue_status === 'confirmed' && !row.eligible_couriers?.length && <Badge status="uncovered">No coverage</Badge>}
        </div></td>
      </tr>}/>
    {selected && <Dialog title="Register shipment" className="lg-assignment-dialog" onClose={close}>
      {error && <p className="lg-error" role="alert">{error}</p>}
      <div className="lg-assignment-order">
        <div><small>Order reference</small><strong>{selected.order_reference || `Order #${selected.order_id}`}</strong></div>
        <div><small>Destination</small><strong>{selected.municipality || selected.city}, {selected.country}</strong></div>
        <div><small>Payment method</small><strong>{method(selected)}</strong></div>
        <div><small>Order total</small><strong>{amount(selected)}</strong></div>
        <div><small>Current status</small><Badge status={selected.queue_status || selected.status}/></div>
      </div>
      <form className="lg-form" onSubmit={event => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        void mutate('register', { courier_id: Number(courierId), assigned_user_id:Number(assignedUserId),
          change_reason: preferredChanged ? form.get('change_reason') : null,
          notes: form.get('shipment_notes') || '' }, selected.order_id, result => {
          const courierWorker=courierStaff.items.find(staff=>staff.user_id===result.assigned_user_id);
          setSuccess({ order: selected, result, courierWorker }); close();
        });
      }}>
        <fieldset className="lg-courier-options"><legend>Eligible courier companies</legend>
          {selected.eligible_couriers.map(courier => {
            const preferred = courierKey(courier.name) === courierKey(selected.selected_courier);
            return <label key={courier.courier_id} className={'lg-courier-card ' + (courierId === courier.courier_id ? 'selected' : '')}>
              <input type="radio" name="courier_id" value={courier.courier_id} checked={courierId === courier.courier_id}
                onChange={() => {setCourierId(courier.courier_id);setAssignedUserId('');}} required/>
              <span className="lg-courier-card-icon"><Truck size={19}/></span>
              <span><strong>{courier.name}</strong><small>Coverage confirmed for {selected.municipality || selected.city}</small>
                {preferred && <em>Customer preference</em>}</span>
              {courierId === courier.courier_id && <CheckCircle2 size={18}/>}
            </label>;
          })}
        </fieldset>
        {courierId && <label>Courier staff member
          {courierStaff.loading ? <span className="lg-muted" role="status">Loading active courier staff…</span> :
            <select required value={assignedUserId} onChange={event => setAssignedUserId(event.target.value)}>
              <option value="">{courierStaff.items.length ? 'Select courier staff' : 'No active courier staff available'}</option>
              {courierStaff.items.map(staff=><option key={staff.user_id} value={staff.user_id}>{staff.first_name} {staff.last_name}</option>)}
            </select>}
          {courierStaff.error && <small className="lg-inline-error">{courierStaff.error}</small>}
          {!courierStaff.loading && !courierStaff.error && !courierStaff.items.length && <small className="lg-inline-error">Add an active courier staff member to this company before registering the shipment.</small>}
        </label>}
        {preferredChanged && <label className="lg-change-reason">Reason for changing the customer's preferred courier
          <textarea name="change_reason" required maxLength={500} placeholder="Explain why another eligible courier is needed."/>
        </label>}
        <label>Shipment notes (optional)<textarea name="shipment_notes" maxLength={500} placeholder="Add internal delivery instructions."/></label>
        {selected.delivery_fee != null && <p>Recorded delivery fee: <strong>{amount({total:selected.delivery_fee,currency:selected.currency})}</strong></p>}
        <p className="lg-muted">The courier service has not supplied an estimated delivery time for this shipment.</p>
        <div className="lg-dialog-actions"><button type="button" className="lg-button secondary" disabled={busy} onClick={close}>Cancel</button>
          <button className="lg-button primary" disabled={busy || !courierId || !assignedUserId || courierStaff.loading}>{busy ? 'Registering…' : 'Register shipment'}</button></div>
      </form>
    </Dialog>}
    {details && <OrderDetails order={detailState.data || details} loading={detailState.loading} error={detailState.error}
      onClose={() => {setDetails(null);setDetailState({loading:false});}} canViewInvoice={canViewInvoice}/>}
  </>;
}

export function ShipmentReceipt({ success, setSuccess }) {
  return <Dialog title="Shipment registered" className="lg-shipment-success" onClose={() => setSuccess(null)}>
      <div className="lg-success-mark"><CheckCircle2 size={25}/></div>
      <p>{success.order.order_reference} is now registered with {success.result.courier}{success.courierWorker ? ` and assigned to ${success.courierWorker.first_name} ${success.courierWorker.last_name}` : ''}.</p>
      <div className="lg-tracking-card"><small>Tracking reference</small><strong>{success.result.tracking_reference}</strong></div>
      <div className="lg-dialog-actions"><button className="lg-button secondary" onClick={() => setSuccess(null)}>Back to Incoming Orders</button>
        <Link className="lg-button primary" to={'/logistics-manager/shipments?status=registered'}>View Shipments <ArrowUpRight size={15}/></Link></div>
    </Dialog>;
}

const courierKey = value => String(value || '').toLowerCase().replace(/^posta\s*/, '').replace(/[^a-z0-9]/g, '');

function OrderDetails({ order, loading, error, onClose, canViewInvoice }) {
  const items = Array.isArray(order.items) ? order.items : [];
  const history = [...(order.status_history || []), ...(order.shipment_history || [])]
    .sort((a,b) => new Date(a.at || 0) - new Date(b.at || 0));
  const address = [order.address, order.municipality || order.city, order.postal_code, order.country,
    order.delivery_address_details?.house_number && `House ${order.delivery_address_details.house_number}`].filter(Boolean).join(', ');
  return <Dialog title={order.order_reference || `Order #${order.order_id}`} className="lg-drawer" onClose={onClose}>
    <div className="lg-drawer-summary"><Badge status={order.shipment_status ? (['registered','ready','accepted'].includes(order.shipment_status) ? 'assigned' : 'dispatched') : order.status}/>
      <strong>{amount(order)}</strong><small>{method(order)} · {order.currency}</small></div>
    {loading && <p className="lg-loading-inline" role="status">Loading order details…</p>}
    {error && <p className="lg-error" role="alert">{error}</p>}
    {!loading && !error && <>
      <section className="lg-drawer-section"><h3><UserRound size={17}/> Customer</h3><strong>{order.customer_name || 'Customer'}</strong>
        {order.email && <a href={'mailto:' + order.email}>{order.email}</a>}{order.phone && <a href={'tel:' + order.phone}>{order.phone}</a>}</section>
      <section className="lg-drawer-section"><h3><MapPin size={17}/> Delivery address</h3><p>{address || 'No address supplied'}</p>
        <p>Customer selected: {order.selected_courier || order.selected_courier_key || 'No preference'}{order.assigned_courier && ` · Assigned: ${order.assigned_courier}`}</p></section>
      <section className="lg-drawer-section"><h3><Package size={17}/> Order items</h3>
        {items.length ? <ul className="lg-order-items">{items.map((item,index) => <li key={item.product_id || item.stock_code || index}>
          <span><strong>{item.description || item.stock_code || 'Product'}</strong><small>Qty {item.quantity} · {amount({total:item.unit_price,currency:order.currency})} each</small></span>
          <strong>{amount({total:Number(item.unit_price || 0) * Number(item.quantity || 0),currency:order.currency})}</strong>
        </li>)}</ul> : <p>No item details are available.</p>}
      </section>
      <section className="lg-drawer-section"><h3><FileText size={17}/> Payment and invoice</h3>
        <p>Order total: <strong>{amount(order)}</strong></p><p>Delivery: <strong>{amount({total:order.delivery_fee || 0,currency:order.currency})}</strong></p>
        <p>Paid: <strong>{amount({total:order.net_paid || 0,currency:order.currency})}</strong> · {order.payment_status || 'outstanding'}</p>
        {order.invoice_no && <p>Invoice {order.invoice_no} {canViewInvoice && <a href={'/api/operational-invoices/' + order.order_id + '/pdf'} target="_blank" rel="noreferrer">Open PDF</a>}</p>}
      </section>
      <section className="lg-drawer-section"><h3>Order history</h3>
        <Timeline events={history}/>
      </section>
    </>}
  </Dialog>;
}

export function Shipments({ rows, section, busy, mutate, error }) {
  const [selected, setSelected] = useState(null);
  const exception = section === 'failed' || section === 'returns';
  const payment = section === 'payments';
  return <>
    <Table caption={payment ? 'Shipment collections' : 'Shipment records'} columns={['Order / tracking', 'Recipient & destination', 'Courier', payment ? 'Collection' : 'Status', exception ? 'Reason' : 'Amount', 'Action']}
      rows={rows} render={row => <tr key={row.order_id}>
        <th scope="row">#{row.order_id}<small className="lg-tracking" title={row.tracking_code}>{row.tracking_code}</small></th>
        <td>{recipient(row) || '—'}<small>{destination(row)}</small></td><td>{row.courier}</td>
        <td>{payment ? <><span>{method(row)}</span><small>{row.payment_method === 'cash' ? label(row.collection_status) : (row.payment_status?.replaceAll('_',' ') || 'Payment status unavailable')}</small></> : <Badge status={row.status}/>}</td>
        <td>{exception ? latestNote(row, section === 'failed' ? 'failed' : 'returned') : amount(row)}</td>
        <td><RowAction onClick={() => setSelected(row)}>View details</RowAction></td>
      </tr>}/>
    {selected && <ShipmentDetails shipment={selected} busy={busy} error={error} mutate={mutate} onClose={() => setSelected(null)}/>}
  </>;
}

function ShipmentDetails({ shipment, busy, mutate, onClose, error }) {
  const [target, setTarget] = useState('');
  const [confirm, setConfirm] = useState(null);
  const cash = shipment.payment_method === 'cash';
  const next = transitions[shipment.status] ?? [];
  return <Dialog title={'Shipment #' + shipment.order_id} onClose={onClose}>
    {error && <p className="lg-error" role="alert">{error}</p>}<div className="lg-detail-grid">
      <div><small>Shipment</small><Badge status={shipment.status}/><p>{shipment.courier}</p><code>{shipment.tracking_code}</code></div>
      <div><small>Recipient</small><strong>{recipient(shipment)}</strong><p>{destination(shipment)}</p>
        {shipment.phone && <a href={'tel:' + shipment.phone}>{shipment.phone}</a>}
        {location(shipment) && <a className="lg-text-link" href={mapLink(shipment)} target="_blank" rel="noreferrer">Open destination pin <ArrowUpRight size={15}/></a>}</div>
      <div><small>Payment</small><strong>{amount(shipment)}</strong><p>{method(shipment)}{cash && ' · ' + label(shipment.collection_status)}</p>
        {shipment.collected_at && <p>Collected {date(shipment.collected_at)}</p>}</div>
    </div>
    <div className="lg-dialog-actions" aria-label="Shipment communication">
      {['Message Super Admin', 'Report delivery problem', 'Request address correction'].map(subject =>
        <Link className="lg-button secondary compact" key={subject}
          to={'/logistics-manager/messages?' + new URLSearchParams({ order: shipment.order_id, subject })}>{subject}</Link>)}
    </div>
    <h3>Shipment timeline</h3><Timeline events={[...(shipment.history ?? [])].reverse()} notes/>
    {next.length > 0 && <form className="lg-form lg-update" onSubmit={event => {
      event.preventDefault();
      const fields = new FormData(event.currentTarget);
      setConfirm({ status: target, notes: fields.get('notes'), ...(target==='rescheduled' && {scheduled_for:new Date(fields.get('schedule')).toISOString()}), collection: cash && target === 'delivered' ? 'collected' : fields.has('collection_failed') ? 'failed' : null });
    }}>
      <label>Next status<select required value={target} onChange={event => { setTarget(event.target.value); setConfirm(null); }}>
        <option value="">Choose a status</option>{next.map(status => <option key={status} value={status}>{stages[status]}</option>)}</select></label>
      <label>Delivery notes<textarea name="notes" required={['failed','rescheduled','returned'].includes(target)} maxLength={500} onChange={() => setConfirm(null)}/></label>
      {target==='rescheduled' && <label>New delivery time<input type="datetime-local" name="schedule" required onChange={()=>setConfirm(null)}/></label>}
      {cash && target === 'delivered' && <label className="lg-check"><input type="checkbox" required onChange={() => setConfirm(null)}/> I collected {amount(shipment)} in cash</label>}
      {cash && target === 'failed' && <label className="lg-check"><input type="checkbox" name="collection_failed" onChange={() => setConfirm(null)}/> Cash collection failed</label>}
      {confirm ? <div className="lg-confirm"><strong>Set status to {label(confirm.status).toLowerCase()}?</strong><div className="lg-dialog-actions">
        <button type="button" className="lg-button secondary" onClick={() => setConfirm(null)}>Go back</button>
        <button type="button" className="lg-button primary" disabled={busy} onClick={() => mutate('update', confirm, shipment.order_id, onClose)}>Confirm update</button>
      </div></div> : <button className="lg-button primary" disabled={!target || busy}>Review shipment update</button>}
    </form>}
  </Dialog>;
}
