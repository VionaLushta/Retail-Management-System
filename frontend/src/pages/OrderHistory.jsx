import React, { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { Badge, Empty, PageHeading, Pagination, ResourceState } from '../components/UI';
import { useApp } from '../contexts/AppContext';
import { useResource } from '../hooks/useResource';
import { money, pence } from '../services/policy';

const formatDate = value => new Date(value).toLocaleString();
const paymentLabel = payment => payment === 'cash' ? 'Cash on delivery' : 'Card on delivery';

export function OrderHistory() {
  const { demo } = useApp();
  const [page, setPage] = useState(1);
  const state = useResource('my/orders', { page, enabled: !demo });
  return <section className="store-section">
    <PageHeading title="Order history"/>
    {demo ? <Empty title="Order history is available after real sign-in"/> :
      <ResourceState state={state}>
        {state.data?.items.length ? <section className="panel">
          <div className="table-scroll"><table>
            <thead><tr><th scope="col">Order</th><th scope="col">Date</th><th scope="col">Status</th>
              <th scope="col">Total</th></tr></thead>
            <tbody>{state.data.items.map(order => <tr key={order.order_id}>
              <td><Link className="text-link" to={`/store/order-history/${order.order_id}`}>Order #{order.order_id}</Link></td>
              <td>{formatDate(order.created_at)}</td><td><Badge>{order.status || "Recorded"}</Badge></td><td>{money(order.total, order.currency)}</td>
            </tr>)}</tbody>
          </table></div>
          <Pagination page={page} total={state.data.total} onPage={setPage}/>
        </section> : <Empty title="No orders yet"><Link className="text-link" to="/store/catalog">Browse the collection</Link></Empty>}
      </ResourceState>}
  </section>;
}

export function OrderDetails() {
  const { demo } = useApp();
  const { id } = useParams();
  const state = useResource('my/orders', { id, enabled: !demo });
  const order = state.data;
  return <section className="store-section">
    <Link className="back-link" to="/store/order-history"><ArrowLeft size={16}/> Order history</Link>
    {demo ? <Empty title="Order details are available after real sign-in"/> :
      <ResourceState state={state}>{order && <>
        <PageHeading title={`Order #${order.order_id}`} description={formatDate(order.created_at)}/>
        <section className="panel">
          <h2>Order confirmation and receipt</h2>
          <p><Badge>{order.status || "Recorded"}</Badge> {paymentLabel(order.payment_method)}</p>
          <div className="table-scroll"><table>
            <thead><tr><th scope="col">Product</th><th scope="col">Quantity</th>
              <th scope="col">Unit price</th><th scope="col">Line total</th></tr></thead>
            <tbody>{order.items.map(item => <tr key={item.stock_code}>
              <td>{item.description || item.stock_code}</td><td>{item.quantity}</td>
              <td>{money(item.unit_price, order.currency)}</td><td>{money(pence(item.unit_price) * item.quantity / 100, order.currency)}</td>
            </tr>)}</tbody>
          </table></div>
          <p><strong>Total {money(order.total, order.currency)}</strong></p>
          <p><Link to={'/store/invoices?order=' + order.order_id}>View invoice</Link></p>
        </section>
      </>}</ResourceState>}
  </section>;
}
