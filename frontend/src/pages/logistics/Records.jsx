import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowUpRight, X } from 'lucide-react';
import { CourierSelect } from './Network';
import { amount, Badge, date, destination, label, location, mapLink, recipient, RowAction, stages, Table, Timeline, transitions } from './ui';

const method = row => row.payment_method === 'cash' ? 'Cash on delivery' : 'Card on delivery';
const latestNote = (row, status) => [...(row.history ?? [])].reverse().find(event => event.status === status)?.notes || 'No reason recorded';

function Dialog({ title, onClose, children }) {
  const ref = useRef(null);
  useEffect(() => { ref.current.showModal(); }, []);
  return <dialog className="lg-dialog" ref={ref} aria-labelledby="lg-dialog-title" onCancel={event => { event.preventDefault(); onClose(); }}>
    <div className="lg-dialog-head"><h2 id="lg-dialog-title">{title}</h2><button type="button" className="lg-icon" aria-label="Close dialog" onClick={onClose}><X size={20}/></button></div>
    {children}
  </dialog>;
}

export function Orders({ rows, busy, mutate, error }) {
  const [selected, setSelected] = useState(null);
  const close = () => setSelected(null);
  return <>
    <Table caption="Incoming orders" columns={['Order', 'Destination', 'Order status', 'Payment', 'Dispatch']} rows={rows} render={row =>
      <tr key={row.order_id}><th scope="row">{row.order_reference || `Order #${row.order_id}`}<small>Internal ID #{row.order_id}</small><small>{date(row.created_at)}</small></th>
        <td>{row.municipality || row.city || '—'}<small>{row.country}</small>{row.selected_courier && <small>Customer selected: {row.selected_courier}</small>}</td><td><Badge status={row.status}/></td>
        <td><strong>{amount(row)}</strong><small>{method(row)}</small></td><td>{row.status === 'pending' ?
          <RowAction onClick={() => setSelected(row)}>Confirm order</RowAction> : row.eligible_couriers?.length ?
            <RowAction onClick={() => setSelected(row)}>Assign courier</RowAction> :
            <Badge status="uncovered">{row.country === 'Kosovo' ? 'No courier coverage' : 'Outside Kosovo'}</Badge>}</td></tr>}/>
    {selected && <Dialog title={(selected.status === 'pending' ? 'Confirm order #' : 'Assign courier to order #') + selected.order_id} onClose={close}>
      {error && <p className="lg-error" role="alert">{error}</p>}<p>{selected.municipality || selected.city}, {selected.country} · {amount(selected)}</p>
      {selected.status === 'pending' ? <div className="lg-dialog-actions"><button className="lg-button secondary" onClick={close}>Cancel</button>
        <button className="lg-button primary" disabled={busy} onClick={() => mutate('confirm', undefined, selected.order_id, close)}>Confirm order</button></div> :
        <form className="lg-form" onSubmit={event => {
          event.preventDefault();
          void mutate('register', { courier_id: Number(new FormData(event.currentTarget).get('courier_id')) }, selected.order_id, close);
        }}><CourierSelect couriers={selected.eligible_couriers} recommended={selected.recommended_courier}/>
          <div className="lg-dialog-actions"><button type="button" className="lg-button secondary" onClick={close}>Cancel</button><button className="lg-button primary" disabled={busy}>Register shipment</button></div></form>}
    </Dialog>}
  </>;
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
