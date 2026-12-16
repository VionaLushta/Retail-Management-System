import React, { useRef, useState } from 'react';
import { Badge, Modal } from '../components/UI';

const MAX_QUANTITY = 1_000_000_000;
const labels = {
  add: 'Add stock', remove: 'Remove stock', set: 'Set physical stock',
  reserve: 'Reserve stock', release: 'Release manual reservation',
  restock: 'Mark pending restock', edit_restock: 'Edit pending restock',
  receive_all: 'Confirm received', receive: 'Receive partial quantity',
  cancel_restock: 'Cancel pending restock', discontinue: 'Discontinue product',
  reactivate: 'Reactivate product', order_reserved: 'Order placed',
  order_confirmed: 'Order confirmed', order_cancelled: 'Order cancelled',
};

export const operationalLabels = {
  pending_restock: 'Pending Restock', reserved: 'Reserved', discontinued: 'Discontinued',
};
export const operationLabel = operation => labels[operation] || operation;

export function reservedUnits(product) {
  return product.inventory_manual_reserved == null || product.inventory_order_reserved == null
    ? null : product.inventory_manual_reserved + product.inventory_order_reserved;
}

export function operationalBadges(product) {
  return [
    product.inventory_incoming > 0 && 'pending_restock',
    reservedUnits(product) > 0 && 'reserved',
    product.inventory_discontinued && 'discontinued',
  ].filter(Boolean);
}

const setupOperations = ['restock', 'edit_restock'];
const quantityOperations = ['add', 'remove', 'set', 'reserve', 'release', 'restock', 'edit_restock', 'receive'];

function displayQuantity(value) {
  return value == null ? 'Unavailable' : value.toLocaleString();
}

export default function InventoryManagementDialog({ product, writesAvailable, availability, busy, feedback, onClose, onSave }) {
  const [operation, setOperation] = useState('');
  const [quantity, setQuantity] = useState('');
  const request = useRef(null);
  const available = product.stock_quantity;
  const reserved = reservedUnits(product);
  const incoming = product.inventory_incoming;
  const physical = reserved == null || available == null ? null : available + reserved;
  const enabled = writesAvailable && product.inventory_version != null && available != null;
  const pending = incoming > 0;
  const discontinued = product.inventory_discontinued;
  const allowed = {
    add: true, remove: available > 0, set: true, reserve: available > 0,
    release: product.inventory_manual_reserved > 0,
    restock: !pending, edit_restock: pending, receive_all: pending, receive: incoming > 1,
    cancel_restock: pending, discontinue: !discontinued, reactivate: discontinued,
  };
  const limits = {
    add: MAX_QUANTITY - (physical ?? 0), remove: available, set: MAX_QUANTITY,
    reserve: available, release: product.inventory_manual_reserved, receive: Math.max(0, incoming - 1),
  };
  const setup = setupOperations.includes(operation);
  const hasQuantity = quantityOperations.includes(operation);
  const quantityValid = !hasQuantity || (/^\d+$/.test(quantity) &&
    Number(quantity) >= (operation === 'set' ? reserved : 1) &&
    Number(quantity) <= (limits[operation] ?? MAX_QUANTITY));
  const requiresConfirmation = operation === 'cancel_restock' || operation === 'discontinue';

  function submit(event) {
    event.preventDefault();
    if (busy || !enabled || !allowed[operation] || !quantityValid) return;
    const data = new FormData(event.currentTarget);
    const body = {
      expected_version: product.inventory_version,
      operation: operation === 'receive_all' ? 'receive' : operation,
      reason: data.get('reason')?.trim() || undefined,
      ...(hasQuantity ? { quantity: Number(quantity) } : {}),
      ...(operation === 'receive_all' ? { quantity: incoming } : {}),
      ...(setup ? {
        expected_date: data.get('expected_date'), supplier: data.get('supplier')?.trim() || undefined,
        reference: data.get('reference')?.trim() || undefined, notes: data.get('notes')?.trim() || undefined,
      } : {}),
    };
    const fingerprint = JSON.stringify(body);
    if (request.current?.fingerprint !== fingerprint) {
      request.current = { fingerprint, id: crypto.randomUUID() };
    }
    onSave({ ...body, request_id: request.current.id });
  }

  return <Modal title="Manage Inventory" onClose={busy ? () => {} : onClose}>
    <p><strong>{product.description || product.stock_code}</strong> · {product.stock_code}</p>
    <div className="inventory-management-badges">
      <Badge tone={`inventory-status ${product.stock_status || 'untracked'}`}>{availability}</Badge>
      {operationalBadges(product).map(flag =>
        <Badge key={flag} tone={`inventory-status ${flag}`}>{operationalLabels[flag]}</Badge>)}
    </div>
    <dl className="inventory-balances">
      {[['Physical stock', physical], ['Available', available], ['Reserved', reserved], ['Incoming', incoming]]
        .map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{displayQuantity(value)}</dd></div>)}
    </dl>
    {reserved > 0 && <p className="muted">Reserved units include {product.inventory_manual_reserved} manual
      and {product.inventory_order_reserved} for pending orders.</p>}
    {pending && <p className="muted">
      Expected {product.inventory_expected_date || 'date unavailable'}
      {product.inventory_supplier ? ` · ${product.inventory_supplier}` : ''}
      {product.inventory_reference ? ` · Ref. ${product.inventory_reference}` : ''}
    </p>}
    {!enabled && <p className="notice">Inventory changes are currently unavailable. Contact your administrator if this continues.</p>}
    <form onSubmit={submit}>
      <fieldset disabled={!enabled || busy}>
        <label>Adjustment type
          <select value={operation} required onChange={event => {
            const next = event.target.value;
            setOperation(next);
            setQuantity(next === 'set' ? String(physical) : next === 'edit_restock' ? String(incoming) : '');
          }}>
            <option value="">Choose an operation</option>
            {Object.entries(allowed).map(([key, possible]) =>
              <option key={key} value={key} disabled={!possible}>{operationLabel(key)}</option>)}
          </select>
        </label>
        {hasQuantity && <label>{operation === 'set' ? 'Physical quantity' : 'Quantity'}
          <input type="number" inputMode="numeric" min={operation === 'set' ? reserved : 1}
            max={limits[operation] ?? MAX_QUANTITY} step="1" value={quantity} required
            onChange={event => setQuantity(event.target.value)}/>
        </label>}
        {operation === 'receive_all' && <p>Receive all {displayQuantity(incoming)} pending units.</p>}
        {setup && <div key={operation}>
          <div className="form-grid">
            <label>Expected delivery date<input type="date" name="expected_date" required
              defaultValue={operation === 'edit_restock' ? product.inventory_expected_date : undefined}/></label>
            <label>Supplier name<input name="supplier" maxLength={120}
              defaultValue={operation === 'edit_restock' ? product.inventory_supplier ?? '' : ''}/></label>
          </div>
          <label>Reference number<input name="reference" maxLength={120}
            defaultValue={operation === 'edit_restock' ? product.inventory_reference ?? '' : ''}/></label>
          <label>Delivery notes<textarea name="notes" maxLength={500} rows={2}
            defaultValue={operation === 'edit_restock' ? product.inventory_notes ?? '' : ''}/></label>
        </div>}
        {requiresConfirmation && <label className="inventory-confirm">
          <input type="checkbox" required/> Confirm {operationLabel(operation).toLowerCase()}
        </label>}
        {operation && <label>Reason for adjustment<textarea name="reason" maxLength={500} rows={2}/></label>}
      </fieldset>
      {feedback?.error && <p role="alert" className="field-error">{feedback.message}</p>}
      <div className="modal-actions">
        <button type="button" className="button secondary" disabled={busy} onClick={onClose}>Cancel</button>
        <button className="button primary" disabled={!enabled || busy || !operation || !quantityValid}>
          {busy ? 'Saving…' : 'Save Changes'}
        </button>
      </div>
    </form>
  </Modal>;
}
