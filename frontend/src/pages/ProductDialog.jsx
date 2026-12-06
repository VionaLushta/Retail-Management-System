import React, { useId, useRef, useState } from 'react';
import { Modal } from '../components/UI';
import { useApp } from '../contexts/AppContext';

export default function ProductDialog({ mode, product, onClose, onSaved }) {
  const { api } = useApp();
  const descriptionId = useId();
  const saving = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const statusChange = mode === 'status';
  const action = product?.is_active ? 'Deactivate' : 'Reactivate';
  const title = statusChange ? `${action} product?` : mode === 'create' ? 'Create product' : 'Edit product';

  async function submit(event) {
    event.preventDefault();
    if (saving.current) return;
    const values = Object.fromEntries(new FormData(event.currentTarget));
    saving.current = true;
    setBusy(true);
    setError('');
    try {
      const revision = { expected_revision: product?.catalog_revision };
      const row = statusChange
        ? await api.setProductStatus(product.product_id, { ...revision, is_active: !product.is_active })
        : mode === 'create'
          ? await api.createProduct(values)
          : await api.updateProduct(product.product_id, { ...values, ...revision });
      onSaved(row, statusChange
        ? (row.is_active ? 'Product reactivated.' : 'Product deactivated.')
        : mode === 'create' ? 'Product created as inactive.' : 'Product updated.');
    } catch (failure) {
      setError({
        409: 'This stock code is already in use.',
        412: 'Another update changed this product. Close the form and reload the product before trying again.',
        422: 'Enter a valid stock code, description and price with up to two decimal places.',
        503: 'Product management is temporarily unavailable.',
      }[failure.status] || failure.message);
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }

  return <Modal title={title} onClose={() => { if (!saving.current) onClose(); }}>
    <form onSubmit={submit}>
      <fieldset disabled={busy}>
        {statusChange ? <p>{action} {product.description || product.stock_code}?
          {product.is_active ? ' It will be removed from the storefront.' : ' It will appear for sale when it has stock and a positive price.'}
        </p> : <>
          <label>Stock code<input name="stock_code" defaultValue={product?.stock_code} maxLength={60} required/></label>
          <label htmlFor={descriptionId}>Description</label>
          <textarea id={descriptionId} name="description" defaultValue={product?.description ?? ''} maxLength={500} required/>
          <label>Current price (GBP)<input name="current_price" type="number" min="0" max="9999999999.99"
            step="0.01" defaultValue={product?.regular_price ?? product?.current_price} required/></label>
          {mode === 'create' && <p>New products are inactive with zero stock. Set stock in Inventory, then reactivate the product.</p>}
        </>}
        <div className="modal-actions">
          <button type="button" className="button secondary" onClick={onClose}>Close</button>
          <button className={statusChange && product.is_active ? 'button danger' : 'button primary'}>
            {busy ? 'Saving...' : statusChange ? `Confirm ${action.toLowerCase()}` : 'Save product'}
          </button>
        </div>
      </fieldset>
      {error && <p role="alert" className="field-error">{error}</p>}
    </form>
  </Modal>;
}
