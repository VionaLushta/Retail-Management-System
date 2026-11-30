import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { Heart, MapPin, MessageCircle, Send } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { useResource } from '../hooks/useResource';
import { Empty, ProductArt, ResourceState } from '../components/UI';
import municipalities from '../services/kosovo-municipalities.json';
import { cartCompatiblePrice, storefrontMoney } from '../services/policy';

const questions = ['Where is my order?', 'Track my order #12.', 'When will my order arrive?',
  'What products have I ordered?', 'Can I cancel my order?', 'How much have I spent?',
  'What was my last purchase?', 'Which courier is delivering my order?', 'What payment method did I choose?'];

export function ShoppingAssistant() {
  const { api } = useApp();
  const [messages, setMessages] = useState([]);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);

  async function send(input) {
    const message = input.trim();
    if (!message || busy) return;
    setDraft('');
    setBusy(true);
    setMessages(previous => [...previous, { role: 'customer', text: message }]);
    try {
      const response = await api.askAssistant(message);
      setMessages(previous => [...previous, { role: 'assistant', text: response.reply, orders: response.orders }]);
    } catch (failure) {
      setMessages(previous => [...previous, { role: 'assistant', text: failure.status === 429
        ? 'You have reached the message limit. Please try again later.' : 'I could not load your order information. Please try again.' }]);
    } finally {
      setBusy(false);
    }
  }

  return <section className="review-card assistant">
    <header className="history-order-header">
      <h2><MessageCircle size={21} aria-hidden="true"/> Retail Studio Assistant</h2>
      <button className="text-link" type="button" disabled={busy || !messages.length} onClick={() => setMessages([])}>Clear conversation</button>
    </header>
    <p className="muted">This assistant reads your saved order records. It can help with orders, courier details, and payments on delivery.</p>
    <div className="assistant-messages" role="log" aria-label="Conversation">
      <p>Welcome! Ask me about one of your orders or your purchase history.</p>
      {messages.map(({ role, text, orders }, index) => <div key={index} data-speaker={role}>
        <strong>{role === 'customer' ? 'You' : 'Retail Studio Assistant'}</strong>
        <p>{text}</p>
        {orders?.map(id => <Link key={id} className="button secondary" to={`/store/orders/${id}#tracking`}>View order #{id}</Link>)}
      </div>)}
      {busy && <p>Checking your records…</p>}
    </div>
    {!messages.length && <div className="history-actions">{questions.map(question =>
      <button className="button secondary" key={question} type="button" onClick={() => send(question)}>{question}</button>)}</div>}
    <form onSubmit={event => { event.preventDefault(); void send(draft); }}>
      <label>Your question<input value={draft} onChange={event => setDraft(event.target.value)} maxLength={600} required/></label>
      <button className="button primary" disabled={busy || !draft.trim()}>Send <Send size={16} aria-hidden="true"/></button>
    </form>
  </section>;
}

export function AddressBook({ state, user }) {
  const { api } = useApp();
  const [editing, setEditing] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');

  async function change(action, success) {
    setBusy(true);
    setError('');
    setMessage('');
    try {
      await action();
      setEditing(null);
      setMessage(success);
      state.retry();
    } catch (failure) {
      setError(failure.status === 409 ? 'You can save up to 20 addresses.' : failure.message);
    } finally {
      setBusy(false);
    }
  }

  return <ResourceState state={state}>
    <section className="review-card">
      <h2>My addresses</h2>
      {!state.data?.enabled ? <p>Saved addresses are unavailable in this environment.</p> : <>
        {message && <p role="status">{message}</p>}
        {error && <p role="alert" className="field-error">{error}</p>}
        {!state.data.addresses.length && !editing && <Empty title="No saved addresses"/>}
        <div className="account-address-list">
          {state.data.addresses.map(address => <article key={address.id}>
            <h3>{address.label}</h3>
            <p>{address.first_name} {address.last_name}<br/>{address.address}{address.apartment && `, ${address.apartment}`}
              <br/>{address.city}, {address.postal_code}, {address.country}<br/>{address.phone}</p>
            <p>{[address.default_shipping && 'Default shipping', address.default_billing && 'Default billing'].filter(Boolean).join(' / ')}</p>
            {address.instructions && <p>{address.instructions}</p>}
            {address.location && <a className="text-link"
              href={`https://www.openstreetmap.org/?mlat=${address.location.latitude}&mlon=${address.location.longitude}#map=16/${address.location.latitude}/${address.location.longitude}`}
              target="_blank" rel="noreferrer">Open saved pin in OpenStreetMap</a>}
            <div className="history-actions">
              <button className="button secondary" disabled={busy} onClick={() => setEditing(address)}>Edit address</button>
              <button className="text-link" disabled={busy} onClick={() => {
                if (window.confirm(`Remove this ${address.label.toLowerCase()} address?`)) {
                  void change(() => api.deleteAddress(address.id), 'Address removed.');
                }
              }}>Remove address</button>
            </div>
          </article>)}
        </div>
        {editing ? <AddressForm key={editing.id ?? 'new'} address={editing} busy={busy}
          onCancel={() => setEditing(null)} onSave={body => change(() => api.saveAddress(editing.id, body), 'Address saved.')}/>
          : <button className="button primary" disabled={busy} onClick={() => setEditing({
            label: 'Home', first_name: user.first_name, last_name: user.last_name,
            default_shipping: !state.data.addresses.length,
          })}>Add address</button>}
      </>}
    </section>
  </ResourceState>;
}

function AddressForm({ address, busy, onCancel, onSave }) {
  const [location, setLocation] = useState(address.location ?? null);
  const [locationStatus, setLocationStatus] = useState('');
  const [locating, setLocating] = useState(false);
  const fields = [
    ['first_name', 'First name', 100], ['last_name', 'Last name', 100], ['phone', 'Phone number', 30],
    ['address', 'Street address', 200], ['city', 'City or village', 200], ['postal_code', 'Postal code', 5],
    ['neighborhood','Neighborhood',120], ['house_number','House or building number',40], ['entrance','Entrance',120],
    ['floor','Floor',120], ['apartment','Apartment number',100], ['instructions','Delivery instructions',300],
  ];

  function locate() {
    if (!navigator.geolocation) {
      setLocationStatus('Location is unavailable in this browser.');
      return;
    }
    setLocating(true);
    setLocationStatus('Finding your location.');
    navigator.geolocation.getCurrentPosition(({ coords }) => {
      setLocation({ latitude: coords.latitude, longitude: coords.longitude });
      setLocationStatus('Location pin selected.');
      setLocating(false);
    }, () => {
      setLocationStatus('Unable to get your location. You can still save the address.');
      setLocating(false);
    }, { timeout: 10000 });
  }

  return <form className="account-edit-form" onSubmit={event => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const body = Object.fromEntries([...form].filter(([key]) => !key.startsWith('default_'))
      .map(([key, value]) => [key, value.trim()]));
    const { municipality, neighborhood, house_number, entrance, floor, apartment, instructions, ...main } = body;
    onSave({ ...main, country: 'Kosovo', apartment, instructions, location,
      address_details: { municipality, neighborhood, house_number, entrance, floor, apartment, instructions }, default_shipping: form.has('default_shipping'), default_billing: form.has('default_billing') });
  }}>
    <fieldset disabled={busy}>
      <legend>{address.id ? 'Edit address' : 'Add an address'}</legend>
      <label>Address label<select name="label" defaultValue={address.label}>
        {['Home', 'Work', 'Other'].map(label => <option key={label}>{label}</option>)}
      </select></label>
      <div className="form-grid">
        <label>Country<input value="Kosovo" readOnly/></label>
        <label>Municipality<select name="municipality" defaultValue={address.address_details?.municipality ?? ''} required>
          <option value="">Choose a municipality</option>{municipalities.map(name => <option key={name}>{name}</option>)}
        </select></label>
        {fields.map(([key, label, maxLength]) => <label key={key}>{label}
        <input name={key} type={key === 'phone' ? 'tel' : 'text'} maxLength={maxLength} defaultValue={address.address_details?.[key] ?? address[key] ?? ''} pattern={key === 'postal_code' ? '[1-7][0-9]{4}' : undefined}
          required={!['apartment', 'instructions','neighborhood','entrance','floor'].includes(key)}/></label>)}</div>
      <label className="checkout-address-confirm"><input type="checkbox" name="default_shipping"
        defaultChecked={address.default_shipping}/> Default shipping address</label>
      <label className="checkout-address-confirm"><input type="checkbox" name="default_billing"
        defaultChecked={address.default_billing}/> Default billing address</label>
      <div className="history-actions">
        <button className="button secondary" type="button" disabled={locating} onClick={locate}><MapPin size={16}/> Use current location</button>
        {location && <button className="text-link" type="button" onClick={() => {
          setLocation(null); setLocationStatus('Location pin removed.');
        }}>Remove pin</button>}
      </div>
      {(locationStatus || location) && <p role="status">{locationStatus || 'A location pin is saved for this address.'}</p>}
      <div className="history-actions">
        <button className="button primary" disabled={locating}>{busy ? 'Saving address' : 'Save address'}</button>
        <button className="button secondary" type="button" onClick={onCancel}>Cancel</button>
      </div>
    </fieldset>
  </form>;
}

export function Wishlist({ enabled, addToCart }) {
  const { setWishlistProduct, setCart } = useApp();
  const state = useResource('account/wishlist', { enabled });
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(null);
  return <section className="review-card">
    <h2><Heart size={19} aria-hidden="true"/> My wishlist</h2>
    {!enabled ? <p>Wishlist is unavailable in this environment.</p> :
      <ResourceState state={state}>
        {message && <p role="status">{message} <Link to="/store/cart">View bag</Link></p>}
        {error && <p role="alert">{error}</p>}
        {state.data?.length ? <ul className="review-products history-products">{state.data.map(product => <li key={product.product_id}>
          <ProductArt product={product} small index={product.product_id}/>
          <div>
            <Link to={`/store/products/${product.product_id}`}>{product.description || product.stock_code}</Link>
            <small>{storefrontMoney(product.current_price)} / {product.in_stock ? 'Available' : 'Unavailable'}</small>
            <div className="history-actions">
              <button className="button primary" disabled={!product.in_stock || !cartCompatiblePrice(product.current_price)}
                onClick={() => {
                  addToCart(setCart, product, 1);
                  setMessage('Added to your bag.');
                }}>Add to bag</button>
              <button className="text-link" disabled={busy !== null} onClick={async () => {
                setBusy(product.product_id);
                setError('');
                try {
                  await setWishlistProduct(product.product_id, false);
                } catch (failure) {
                  setError(failure.message);
                } finally {
                  setBusy(null);
                }
              }}>Remove from wishlist</button>
            </div>
          </div>
        </li>)}</ul> : <Empty title="Your wishlist is empty"><Link to="/store/catalog">Explore the collection</Link></Empty>}
      </ResourceState>}
  </section>;
}

export function RecentlyViewed({ enabled, tracking, addToCart }) {
  const { api, setCart, setWishlistProduct } = useApp();
  const state = useResource('account/recent', { enabled: enabled && tracking });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  async function change(action, label, refresh = false) {
    setBusy(true);
    setError('');
    setMessage('');
    try {
      await action();
      setMessage(label);
      if (refresh) state.retry();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }
  return <section className="review-card">
    <h2>Recently viewed</h2>
    {!enabled ? <p>View history is unavailable in this environment.</p>
      : !tracking ? <p>View history is off. Enable it in <Link to="/store/account?view=profile">My Profile</Link>.</p>
      : <ResourceState state={state}>
        {error && <p role="alert">{error}</p>}
        {message && <p role="status">{message}</p>}
        {state.data?.length ? <>
          <ul className="account-recent-products" aria-label="Recently viewed products">
            {state.data.map(product => <li key={product.product_id}><Link to={`/store/products/${product.product_id}`}>
              <ProductArt product={product} small index={product.product_id}/>
              <strong>{product.description || product.stock_code}</strong><br/>{storefrontMoney(product.current_price)}
            </Link>
              <p>{product.in_stock ? 'Available' : 'Unavailable'}</p>
              {product.viewed_at && <time dateTime={product.viewed_at}>{new Date(product.viewed_at).toLocaleString()}</time>}
              <div className="history-actions">
                <button type="button" className="text-link" disabled={!product.in_stock || !cartCompatiblePrice(product.current_price)}
                  onClick={() => { addToCart(setCart, product, 1); setMessage('Added to your bag.'); }}>Add to bag</button>
                <button type="button" className="text-link" disabled={busy || !product.is_active}
                  onClick={() => change(() => setWishlistProduct(product.product_id, true), 'Saved to your wishlist.')}>Add to wishlist</button>
                <button type="button" className="text-link" disabled={busy}
                  onClick={() => change(() => api.removeRecentlyViewed(product.product_id), 'Removed from history.', true)}>Remove</button>
              </div>
            </li>)}
          </ul>
          <button className="button secondary" disabled={busy}
            onClick={() => change(api.clearRecentlyViewed, 'History cleared.', true)}>Clear history</button>
        </> : <Empty title="No recently viewed products"/>}
      </ResourceState>}
  </section>;
}

export function PurchaseReviews({ enabled, orderId, productId }) {
  const { api } = useApp();
  const state = useResource('account/reviews', { enabled });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [editing, setEditing] = useState(null);
  const alreadyReviewed = state.data?.some(review => review.order_id === orderId && String(review.product_id) === productId);
  return <section className="review-card">
    <h2>My reviews</h2>
    {!enabled ? <p>Reviews are unavailable in this environment.</p> : <ResourceState state={state}>
      {message && <p role="status">{message}</p>}
      {error && <p role="alert">{error}</p>}
      {(editing || (orderId && productId && !alreadyReviewed)) && <form key={editing ? `${editing.order_id}-${editing.product_id}` : 'new'}
        className="account-edit-form" onSubmit={async event => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        setBusy(true);
        setError('');
        try {
          const body = { rating: Number(form.get('rating')), title: form.get('title').trim(), text: form.get('text').trim() };
          if (editing) await api.changeReview(editing.order_id, editing.product_id, body);
          else await api.submitReview(orderId, productId, body);
          setEditing(null);
          setMessage('Review saved.');
          state.retry();
        } catch (failure) {
          setError(failure.status === 404 ? 'Only delivered purchases can be reviewed.' :
            failure.status === 409 ? 'This purchase was already reviewed or your review limit was reached.' : failure.message);
        } finally {
          setBusy(false);
        }
      }}>
        <fieldset disabled={busy}>
          <legend>{editing ? `Edit your review of ${editing.product_name}` : `Review a purchase from Order #${orderId}`}</legend>
          <label>Star rating<select name="rating" defaultValue={editing?.rating ?? ''} required>
            <option value="" disabled>Choose a rating</option>
            {[5, 4, 3, 2, 1].map(rating => <option key={rating} value={rating}>{rating} out of 5</option>)}
          </select></label>
          <label>Review title<input name="title" defaultValue={editing?.title ?? ''} maxLength={80}/></label>
          <label>Your review<textarea name="text" defaultValue={editing?.text ?? ''} required maxLength={500} rows={4}/></label>
          <button className="button primary">{busy ? 'Saving review' : editing ? 'Save review' : 'Submit review'}</button>
          {editing && <button className="button secondary" type="button" onClick={() => setEditing(null)}>Cancel edit</button>}
        </fieldset>
      </form>}
      {state.data?.length ? <ul className="account-event-list">
        {state.data.map(review => <li key={`${review.order_id}-${review.product_id}`}>
          <strong>{review.product_name}</strong>
          {review.title && <p><strong>{review.title}</strong></p>}
          <p>{review.rating} out of 5 / Verified purchase</p>
          <p>{review.text}</p>
          <time dateTime={review.created_at}>{new Date(review.created_at).toLocaleDateString()}</time>
          <div className="history-actions">
            <button type="button" className="text-link" disabled={busy} onClick={() => setEditing(review)}>Edit review</button>
            <button type="button" className="text-link" disabled={busy} onClick={async () => {
              if (!window.confirm('Delete this review?')) return;
              setBusy(true);
              setError('');
              try {
                await api.changeReview(review.order_id, review.product_id);
                setEditing(null);
                setMessage('Review deleted.');
                state.retry();
              } catch (failure) {
                setError(failure.message);
              } finally {
                setBusy(false);
              }
            }}>Delete review</button>
          </div>
        </li>)}
      </ul> : !orderId && <Empty title="No reviews yet"><Link to="/store/orders/purchases">View purchase history</Link></Empty>}
    </ResourceState>}
  </section>;
}

export function OrderNotifications({ state }) {
  const { api } = useApp();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function mark(id) {
    setBusy(true);
    setError('');
    try {
      await api.markNotificationsRead(id);
      state.retry();
    } catch (failure) {
      setError(failure.status === 409 ? 'Use Mark all as read to clear your unread list.' : failure.message);
    } finally {
      setBusy(false);
    }
  }
  return <section className="review-card">
    <h2>Notifications</h2>
    <ResourceState state={state}>{state.data && (!state.data.enabled
      ? <p>Order notifications are unavailable in this environment.</p>
      : <>
        <p>{state.data.unread} unread order updates</p>
        {error && <p role="alert">{error}</p>}
        {state.data.unread > 0 && <button className="button secondary" disabled={busy}
          onClick={() => mark()}>Mark all as read</button>}
        {state.data.items.length ? <ul className="account-event-list">
          {state.data.items.map(event => <li key={event.id} data-unread={!event.read}>
            <Link to={`/store/orders/${event.order_id}`}><strong>
              Order #{event.order_id} {event.status === 'pending' ? 'placed' : event.status}
            </strong></Link>
            <p><time dateTime={event.occurred_at}>{new Date(event.occurred_at).toLocaleString()}</time></p>
            {!event.read && <button className="text-link" disabled={busy}
              onClick={() => mark(event.id)}>Mark as read</button>}
          </li>)}
        </ul> : <Empty title="No order notifications yet"/>}
      </>)}</ResourceState>
  </section>;
}
