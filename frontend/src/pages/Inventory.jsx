import React, { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Search } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { useResource } from '../hooks/useResource';
import { Badge, PageHeading, Pagination, ResourceState } from '../components/UI';
import { productName } from '../services/product-images';

export default function Inventory() {
  const { api } = useApp();
  const [params] = useSearchParams();
  const [query, setQuery] = useState(() => params.get('search') || '');
  const [search, setSearch] = useState(query);
  const [page, setPage] = useState(1);
  const [lowStock, setLowStock] = useState(false);
  const [ordering, setOrdering] = useState('');
  const [feedback, setFeedback] = useState(null);
  const [saving, setSaving] = useState(false);
  const [sort, direction] = ordering.split(':');
  const state = useResource('inventory', { page, search, lowStock, sort, direction });

  async function update(event, product) {
    event.preventDefault();
    const quantity = Number(new FormData(event.currentTarget).get('quantity'));
    if (saving || quantity === product.stock_quantity) return;
    setSaving(true);
    setFeedback(null);
    try {
      await api.updateStock(product.product_id, product.stock_quantity, quantity);
      setFeedback({ message: `Stock saved for ${product.stock_code}.` });
      if (lowStock && quantity > 5 && state.data.items.length === 1 && page > 1) {
        setPage(page - 1);
      } else {
        state.retry();
      }
    } catch (error) {
      setFeedback({ error: true, message: error.status === 409
        ? 'Stock changed since you opened this page. Check the current quantity and try again.'
        : error.message });
      if (error.status === 409) state.retry();
    } finally {
      setSaving(false);
    }
  }

  return <>
    <PageHeading title="Inventory" description="Set available quantities and review active products with five units or fewer."/>
    {feedback && <p className={feedback.error ? 'field-error' : 'notice'}
      role={feedback.error ? 'alert' : 'status'}>{feedback.message}</p>}
    <section className="panel records-panel">
      <div className="table-toolbar">
        <form className="search-field" onSubmit={event => {
          event.preventDefault();
          setSearch(query);
          setPage(1);
        }}>
          <Search size={17}/>
          <input aria-label="Search inventory" value={query} onChange={event => setQuery(event.target.value)}/>
          <button type="submit">Search</button>
        </form>
        <label className="catalog-availability">
          <input type="checkbox" checked={lowStock} onChange={event => {
            setLowStock(event.target.checked);
            setPage(1);
          }}/>
          Low stock only
        </label>
        <select aria-label="Sort all inventory" value={ordering} onChange={event => {
          setOrdering(event.target.value);
          setPage(1);
        }}>
          <option value="">Catalog order</option>
          <option value="description:asc">Product name</option>
          <option value="stock_quantity:asc">Lowest stock first</option>
          <option value="stock_quantity:desc">Highest stock first</option>
        </select>
      </div>
      <ResourceState state={state}>{state.data && <>
        <div className="table-scroll">
          <table aria-label="Inventory stock">
            <thead><tr><th scope="col">Product</th><th scope="col">Stock</th><th scope="col">Adjust quantity</th></tr></thead>
            <tbody>{state.data.items.map(product => <tr key={product.product_id}>
              <td><strong>{productName(product)}</strong><br/>{product.stock_code}</td>
              <td>{product.stock_quantity == null ? 'Tracking unavailable' : <>
                {product.stock_quantity} {product.stock_quantity <= 5 && product.is_active && <Badge>Low stock</Badge>}
              </>}</td>
              <td>{product.stock_quantity != null && <form className="stock-adjustment"
                onSubmit={event => update(event, product)}>
                <input type="number" name="quantity" min="0" max="1000000000" step="1" required
                  aria-label={`Stock quantity for ${product.stock_code}`} defaultValue={product.stock_quantity}/>
                <button className="button secondary" disabled={saving}>Save</button>
              </form>}</td>
            </tr>)}</tbody>
          </table>
        </div>
        {!state.data.items.length && <p className="table-note">No matching products.</p>}
        <Pagination page={page} total={state.data.total} onPage={setPage}/>
      </>}</ResourceState>
    </section>
  </>;
}
