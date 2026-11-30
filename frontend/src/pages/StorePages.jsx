import React, { useEffect, useRef, useState } from 'react';
import { Link, Outlet, useLocation, useParams } from 'react-router-dom';
import { ArrowRight, ArrowLeft, ShoppingBag, Plus, Minus, Trash2, ShieldCheck, MapPin, Package, Search, Wallet, CreditCard, LockKeyhole, Check, Truck, Mail, Pencil, UserRound, Heart, Settings, LifeBuoy, LogOut, LayoutGrid, Clock3, CircleX, Bell, Star } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { useResource } from '../hooks/useResource';
import { Badge, Empty, PageHeading, Pagination, ProductArt, ResourceState } from '../components/UI';
import { money, storefrontMoney, cartTotal, cartCompatiblePrice } from '../services/policy';
import municipalities from '../services/kosovo-municipalities.json';
import { provenance } from '../services/product-images';
import { AddressBook, OrderNotifications, PurchaseReviews, RecentlyViewed, ShoppingAssistant, Wishlist } from './AccountExtras';
export function StoreHome() {
  return <><section className="store-hero"><div><div className="eyebrow">THE EVERYDAY, RECONSIDERED</div><h1>Little things.<br/><em>Lasting impressions.</em></h1><p>Discover a considered collection of simple objects for the way you live, work and give.</p><Link className="button primary" to="/store/catalog">Explore the collection <ArrowRight size={18}/></Link></div><img className="store-hero-photo" src="/images/store-aisle.jpg" alt=""/></section><section className="store-promise"><span><Package size={20}/> Thoughtfully presented</span><span><ShieldCheck size={20}/> Transparent catalog experience</span><span><ShoppingBag size={20}/> Keep your shopping bag between visits</span></section><Catalog featured/></>;
}
function addToBag(setCart, product, quantity) {
  setCart(current => {
    const existing = current.find(row => row.product.product_id === product.product_id);
    if (!existing) return [...current, { product, quantity }];
    return current.map(row => row === existing
      ? { ...row, product, quantity: Math.min(99, row.quantity + quantity) }
      : row);
  });
}

function canBuy(product) {
  return product.is_active === true && product.in_stock !== false && cartCompatiblePrice(product.current_price);
}

export function Catalog({ featured = false, recommendations = false, excludeId }) {
  const { user, loading, cart, setCart } = useApp();
  const [added, setAdded] = useState('');
  const [page, setPage] = useState(1);
  const [filters, setFilters] = useState({});
  const { search: locationSearch } = useLocation();
  const searchField = useRef(null);
  const wishlist = useResource('account/wishlist', { enabled: user?.role === 'customer' });
  const savedIds = Array.isArray(wishlist.data) ? wishlist.data.map(item => item.product_id) : [];
  const state = useResource(user?.role === 'customer' ? 'catalog/products' : 'public/products', {
    page, search: filters.search, filters, enabled: !loading,
  });

  useEffect(() => {
    if (!featured && new URLSearchParams(locationSearch).has('search')) searchField.current?.focus();
  }, [featured, locationSearch]);

  let rows = state.data?.items ?? [];
  if (recommendations) rows = rows.filter(product => canBuy(product) && product.product_id !== excludeId &&
    !cart.some(row => row.product.product_id === product.product_id));
  if (featured) rows = rows.slice(0, 4);

  return <section className={featured ? 'store-section catalog-featured' : 'store-section boutique-catalog'}>
    <PageHeading title={recommendations ? 'Explore more' : featured ? 'Made for the everyday' : 'The collection'}
      action={featured && <Link className="text-link" to="/store/catalog">Shop the collection <ArrowRight size={16}/></Link>}/>
    {!featured && <form className="boutique-filters" onSubmit={event => {
      event.preventDefault();
      setFilters(Object.fromEntries(new FormData(event.currentTarget)));
      event.currentTarget.querySelector('.catalog-filter-popover').open = false;
      setPage(1);
    }} onReset={() => { setFilters({}); setPage(1); }}>
      <div className="catalog-search"><Search size={18} aria-hidden="true"/><input ref={searchField} name="search"
        aria-label="Search collection" type="search" maxLength={200} placeholder="Search products"/>
        <button className="button primary" type="submit">Search</button></div>
      <label className="catalog-sort"><span className="checkout-sr-only">Sort by</span><select name="sort" defaultValue="default"
        onChange={event => event.currentTarget.form.requestSubmit()}>
        <option value="default">Featured</option><option value="low">Price: low to high</option>
        <option value="high">Price: high to low</option><option value="name">Name: A to Z</option>
      </select></label>
      <details className="catalog-filter-popover">
        <summary className="button secondary">Filters</summary>
        <div className="catalog-filter-panel">
        <div className="form-grid">
          <label>Minimum price (EUR)<input name="min_price" type="number" min="0" step=".01"/></label>
          <label>Maximum price (EUR)<input name="max_price" type="number" min="0" step=".01"/></label>
          <label>Availability<select name="availability" defaultValue="all">
            <option value="all">All products</option><option value="available">Available to order</option>
            <option value="unavailable">Unavailable</option>
          </select></label>
        </div>
        <div className="history-actions">
          <button className="button primary" type="submit">Apply filters</button>
          <button className="button secondary" type="reset">Clear</button>
        </div>
        </div>
      </details>
    </form>}
    {added && <p className="success-box" role="status">{added} added to your bag. <Link to="/store/cart">View bag</Link></p>}
    <ResourceState state={state}>
      {!featured && state.data && <p className="catalog-count">{state.data.total.toLocaleString()} products</p>}
      {rows.length ? <div className="product-grid boutique-grid">{rows.map(product => {
        const name = product.description || product.stock_code;
        const available = canBuy(product);
        return <article className="product-card boutique-product" key={product.product_id}>
          <div className="boutique-image">
            <Link to={`/store/products/${product.product_id}`} aria-label={name}>
              <ProductArt product={product} index={product.product_id}/>
            </Link>
            <WishlistToggle product={product} savedIds={savedIds}/>
          </div>
          <div className="boutique-card-content">
            <h3><Link to={`/store/products/${product.product_id}`}>{name}</Link></h3>
            <strong>{storefrontMoney(product.current_price)}</strong>
            {!available && <small>{product.in_stock === false ? 'Out of stock' : 'Unavailable to order'}</small>}
            <button type="button" className="button primary full" disabled={!available}
              aria-label={`Add ${name} to bag`} onClick={() => {
                addToBag(setCart, product, 1);
                setAdded(name);
              }}>{available ? 'Add to bag' : 'Unavailable'}</button>
          </div>
        </article>;
      })}</div> : <Empty title={featured ? 'No products to show' : 'No products match your search'}/>}
      {!featured && state.data && <Pagination page={page} total={state.data.total} onPage={setPage}/>}
    </ResourceState>
    {!featured && <p className="catalog-disclosure">AI-generated product images are illustrative and are not verified original photographs.</p>}
  </section>;
}

export function StoreProduct() {
  const { id } = useParams();
  return <ProductDetails key={id} id={id}/>;
}

function ProductDetails({ id }) {
  const { setCart, user, loading, api } = useApp();
  const preferences = useResource('account/preferences', { enabled: user?.role === 'customer' });
  const state = useResource(user?.role === 'customer' ? 'catalog/products' : 'public/products', { id, enabled: !loading });
  const product = state.data;
  const [quantity, setQuantity] = useState(1);
  const [notice, setNotice] = useState('');
  const zoom = useRef(null);
  const rememberViews = preferences.data?.enabled && preferences.data.profile.remember_views;
  useEffect(() => {
    if (product?.is_active && rememberViews) void api.recordProductView(id).catch(() => {});
  }, [api, id, product, rememberViews]);

  return <section className="store-section boutique-detail">
    <Link className="back-link" to="/store/catalog"><ArrowLeft size={16}/> The collection</Link>
    <ResourceState state={state}>{product && <>
      <div className="product-detail">
        <div className="boutique-image">
          <button className="boutique-zoom" type="button" aria-label="Enlarge product image" onClick={() => zoom.current.showModal()}>
            <ProductArt product={product} index={product.product_id}/>
          </button>
          <WishlistToggle product={product}/>
          <dialog className="boutique-image-dialog" ref={zoom} aria-label="Product image">
            <form method="dialog"><button className="button secondary">Close image</button></form>
            <ProductArt product={product} index={product.product_id}/>
          </dialog>
        </div>
        <div className="boutique-detail-copy">
          <h1>{product.description || product.stock_code}</h1>
          <p className="product-price">{storefrontMoney(product.current_price)}</p>
          <p>{canBuy(product) ? 'Available to order' : product.in_stock === false ? 'Out of stock' : 'Unavailable to order'}</p>
          <label>Quantity<input type="number" min="1" max="99" value={quantity}
            onChange={event => setQuantity(Math.min(99, Math.max(1, Math.trunc(Number(event.target.value)) || 1)))}/></label>
          <button className="button primary full" disabled={!canBuy(product)} onClick={() => {
            addToBag(setCart, product, quantity); setNotice('Added to your shopping bag.');
          }}><ShoppingBag size={18}/> Add to bag</button>
          {notice && <p className="success-box" role="status">{notice} <Link to="/store/cart">View bag</Link></p>}
          <details open><summary>Product details</summary>
            <dl className="product-provenance"><dt>Product code</dt><dd>{product.stock_code}</dd>
              <dt>Country of manufacture</dt><dd>{provenance.origin}</dd></dl>
            <p>AI-generated product images are illustrative and are not verified original photographs.</p>
          </details>
          <details><summary>Delivery and payment</summary><p>Shipping and payment options are shown at checkout. Cash on delivery is available. The sample card option takes no online payment.</p></details>
        </div>
      </div>
      <ProductReviews id={id}/>
      <Catalog featured recommendations excludeId={product.product_id}/>
      {rememberViews && <RecentlyViewed enabled tracking addToCart={addToBag}/>}
    </>}</ResourceState>
  </section>;
}

function ProductReviews({ id }) {
  const [sort, setSort] = useState('recent');
  const [page, setPage] = useState(1);
  const state = useResource('product/reviews', { id, search: sort, page });
  const reviews = state.data;
  return <section className="review-card boutique-reviews">
    <h2>Customer reviews</h2>
    <ResourceState state={state}>{reviews && (reviews.count ? <>
      <p><strong>{reviews.average.toFixed(1)} out of 5</strong> · {reviews.count} {reviews.count === 1 ? 'review' : 'reviews'}</p>
      <ul className="review-distribution">{[5, 4, 3, 2, 1].map(rating =>
        <li key={rating}><span>{rating} stars</span><meter min={0} max={reviews.count} value={reviews.distribution[rating] ?? 0}
          aria-label={`${rating}-star reviews`}/><span>{reviews.distribution[rating] ?? 0}</span></li>)}</ul>
      <label>Sort reviews<select value={sort} onChange={event => { setSort(event.target.value); setPage(1); }}>
        <option value="recent">Most recent</option><option value="highest">Highest rating</option><option value="lowest">Lowest rating</option>
      </select></label>
      <ul className="account-event-list">{reviews.items.map((review, index) => <li key={`${review.created_at}-${index}`}>
        <strong>{review.title || `${review.rating} out of 5`}</strong>
        <p>{review.rating} stars · Verified purchase</p><p>{review.text}</p>
        <time dateTime={review.created_at}>{new Date(review.created_at).toLocaleDateString()}</time>
      </li>)}</ul>
      <Pagination page={page} total={reviews.count} onPage={setPage}/>
    </> : <p>No reviews yet.</p>)}</ResourceState>
  </section>;
}

function WishlistToggle({ product, savedIds }) {
  const { user, setWishlistProduct } = useApp();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const owned = useResource('account/wishlist', { enabled: !savedIds && user?.role === 'customer' });
  const ids = savedIds ?? (Array.isArray(owned.data) ? owned.data.map(item => item.product_id) : []);
  const saved = ids.includes(product.product_id);
  if (user?.role !== 'customer') return <Link className="button secondary product-wishlist" to={user ? '/store/account?view=wishlist' : '/login/customer'}
    state={{ wishlistProduct: product.product_id }} aria-label="Sign in to save this product"><Heart size={17}/></Link>;
  return <div className="product-wishlist">
    <button className="button secondary" type="button" aria-pressed={saved}
      aria-label={`${saved ? 'Remove from wishlist' : 'Save to wishlist'}: ${product.description || product.stock_code}`}
      disabled={busy || (!savedIds && owned.loading)} onClick={async () => {
        setBusy(true);
        setError('');
        try { await setWishlistProduct(product.product_id, !saved); }
        catch { setError('Could not update your wishlist.'); }
        finally { setBusy(false); }
      }}><Heart size={17} fill={saved ? 'currentColor' : 'none'} aria-hidden="true"/></button>
    {error && <small role="alert">{error}</small>}
  </div>;
}

export function Cart() {
  const { cart, setCart } = useApp();
  const hasInactiveItems = cart.some(({ product }) => !canBuy(product));

  function update(id, quantity) {
    setCart(items => items.map(row => row.product.product_id === id ? { ...row, quantity } : row));
  }

  return <section className="store-section">
    <CheckoutProgress stage={0}/>
    <PageHeading title="Your shopping bag"/>
    <Link className="back-link" to="/store/catalog"><ArrowLeft size={16}/> Continue shopping</Link>
    {!cart.length && <Empty title="Your bag is waiting">
      <Link to="/store/catalog" className="button primary">Explore the collection</Link>
    </Empty>}
    <div className={cart.length ? 'checkout-grid' : undefined}>
      {!!cart.length &&
      <section className="panel">
        {cart.map(({ product, quantity }) => <div className="cart-row" key={product.product_id}>
          <ProductArt product={product} small index={product.product_id}/>
          <div>
            <Link to={`/store/products/${product.product_id}`}>{product.description || product.stock_code}</Link>
            <small>{storefrontMoney(product.current_price)} each</small>
            <strong>{storefrontMoney(cartTotal([{ product, quantity }]) / 100)}</strong>
            <small>{product.is_active ? 'Available to order' : 'Unavailable for checkout'}</small>
            <div className="quantity-control">
              <button aria-label={`Decrease ${product.description}`} disabled={quantity === 1} onClick={() => update(product.product_id, quantity - 1)}><Minus size={14}/></button>
              <span>{quantity}</span>
              <button aria-label={`Increase ${product.description}`} disabled={quantity === 99} onClick={() => update(product.product_id, quantity + 1)}><Plus size={14}/></button>
            </div>
          </div>
          <button aria-label={`Remove ${product.description}`} onClick={() => {
            setCart(items => items.filter(row => row.product.product_id !== product.product_id));
          }}><Trash2 size={18}/></button>
        </div>)}
      </section>}
      {!!cart.length && <OrderSummary cart={cart}>
        {hasInactiveItems && <p role="alert">Remove unavailable products before proceeding to checkout.</p>}
        {!hasInactiveItems && <Link className="button primary full" to="/store/checkout">
          Proceed to checkout <ArrowRight size={17}/>
        </Link>}
      </OrderSummary>}
    </div>
    <Catalog featured recommendations/>
  </section>;
}

const paymentLabels = { cash: 'Cash on Delivery', card: 'Credit or Debit Card on Delivery' };

export function OrderSummary({ cart, paymentMethod, children }) {
  const quantity = cart.reduce((total, row) => total + row.quantity, 0);
  const subtotal = cartTotal(cart) / 100;
  return <aside className="panel order-summary" aria-label="Bag summary">
    <h2>Bag summary</h2>
    {paymentMethod && <ul className="payment-summary-items">
      {cart.map(({ product, quantity }) => <li key={product.product_id}>
        <ProductArt product={product} small index={product.product_id}/>
        <div><strong>{product.description || product.stock_code}</strong><small>Qty {quantity}</small></div>
        <span>{storefrontMoney(cartTotal([{ product, quantity }]) / 100)}</span>
      </li>)}
    </ul>}
    <div><span>Items</span><span>{quantity}</span></div>
    <div><span>Subtotal</span><strong>{storefrontMoney(subtotal)}</strong></div>
    {paymentMethod && <>
      <div><span>Shipping</span><span>{storefrontMoney(0)}</span></div>
      <div className="payment-summary-total"><span>Total (EUR)</span><strong>{storefrontMoney(subtotal)}</strong></div>
      <div><span>Payment method</span><strong>{paymentLabels[paymentMethod]}</strong></div>
    </>}
    {children}
  </aside>;
}

const couriers = { lumi: 'Posta Lumi', mali: 'Posta Mali', ylli: 'Posta Ylli' };
const courierEstimates = { lumi: '1–2', mali: '2–3', ylli: '3–5' };
const addressFields = { address: '', city: '', postal_code: '', country: 'Kosovo', municipality: '', house_number: '' };
function googleMapsSearch(query) {
  return `https://www.google.com/maps/search/?${new URLSearchParams({ api: '1', query })}`;
}

const checkoutStages = ['Shopping bag', 'Authentication', 'Delivery', 'Payment', 'Review', 'Confirmation'];

function CheckoutProgress({ stage }) {
  return <nav aria-label="Checkout progress">
    <ol className="checkout-stepper">
      {checkoutStages.map((label, index) =>
        <li key={label} data-complete={index < stage} aria-current={index === stage ? 'step' : undefined}>
          <span className="checkout-step-number" aria-hidden="true">{index < stage ? <Check size={15}/> : index + 1}</span>
          <span>{label}{index < stage && <span className="checkout-sr-only"> completed</span>}</span>
        </li>)}
    </ol>
  </nav>;
}

function PaymentMethods({ value, onChange, total, demoCardReady, onFillDemoCard, active }) {
  return <div className="payment-methods">
    <label className="payment-option">
      <span className="payment-option-icon"><Wallet size={23} aria-hidden="true"/></span>
      <span className="payment-option-copy">
        <strong>{paymentLabels.cash}</strong>
        <span>Pay for your order when it arrives at your doorstep.</span>
        <span className="payment-amount">Due on delivery <strong>{storefrontMoney(total)}</strong></span>
      </span>
      <input type="radio" name="payment_method" value="cash" checked={value === 'cash'}
        onChange={() => onChange('cash')} required/>
    </label>
    <label className="payment-option">
      <span className="payment-option-icon"><CreditCard size={23} aria-hidden="true"/></span>
      <span className="payment-option-copy">
        <strong>{paymentLabels.card}</strong>
        <span>Choose card on delivery for this test order.</span>
        <span className="payment-test" id="card-payment-status">School project (no charge)</span>
      </span>
      <input type="radio" name="payment_method" value="card" checked={value === 'card'}
        onChange={() => onChange('card')} aria-describedby="card-payment-status" required/>
    </label>
    {active && value === 'card' && <section className="demo-card-fields" aria-label="Test card details">
      <div className="demo-card-heading">
        <strong>Test card details</strong>
        <span className="demo-card-brand">VISA</span>
      </div>
      <p>Use the sample card for this school project.</p>
      <div className="form-grid">
        <label>Cardholder name<input readOnly placeholder="Sample cardholder" value={demoCardReady ? 'Retail Studio Demo' : ''}/></label>
        <label>Card number<input readOnly placeholder="0000 0000 0000 0000" value={demoCardReady ? '4242 4242 4242 4242' : ''}/></label>
        <label>CVV (CVC)<input readOnly placeholder="000" value={demoCardReady ? '123' : ''}/></label>
        <label>Expiration date<input readOnly placeholder="MM / YY" value={demoCardReady ? '12 / 30' : ''}/></label>
      </div>
      <button type="button" className="button secondary" disabled={demoCardReady} onClick={onFillDemoCard}>
        {demoCardReady ? 'Test card ready' : 'Use sample card'}
      </button>
    </section>}
    <p className="payment-security"><LockKeyhole size={16} aria-hidden="true"/>
      Checkout saves your order and payment preference. Sample card details stay on this screen. No payment is taken.
    </p>
  </div>;
}

function OrderProducts({ cart }) {
  return <ul className="review-products">
    {cart.map(({ product, quantity }) => <li key={product.product_id}>
      <ProductArt product={product} small index={product.product_id}/>
      <div>
        <strong>{product.description || product.stock_code}</strong>
        <small>Qty {quantity} &middot; {storefrontMoney(product.current_price)} each</small>
      </div>
      <strong>{storefrontMoney(cartTotal([{ product, quantity }]) / 100)}</strong>
    </li>)}
  </ul>;
}

function ReviewCard({ id, title, icon: Icon, onEdit, busy, children }) {
  return <section id={id} className="review-card">
    <div className="review-card-heading">
      <span className="payment-option-icon"><Icon size={21} aria-hidden="true"/></span>
      <h2>{title}</h2>
      {onEdit && <button type="button" className="text-link" disabled={busy}
        aria-label={`Edit ${title.toLowerCase()}`} onClick={onEdit}><Pencil size={14} aria-hidden="true"/> Edit</button>}
    </div>
    {children}
  </section>;
}

function DeliveryAddress({ delivery }) {
  return <address className="review-address">
    <strong>{delivery.first_name} {delivery.last_name}</strong>
    <span>{delivery.address}{delivery.address_details?.house_number && ` ${delivery.address_details.house_number}`}</span>
    {delivery.address_details?.neighborhood && <span>{delivery.address_details.neighborhood}</span>}
    {delivery.address_details?.municipality && <span>{delivery.address_details.municipality}</span>}
    <span>{delivery.city}, {delivery.postal_code}</span>
    <span>{delivery.country}</span>
  </address>;
}

function CheckoutConfirmation({ receipt }) {
  const { delivery, cart, courier, payment_method: method } = receipt;
  return <div className="checkout-finish">
    <section className="store-section">
      <CheckoutProgress stage={5}/>
      <div className="checkout-finish-hero">
        <span className="checkout-success-icon"><Check size={34} aria-hidden="true"/></span>
        <h1 tabIndex={-1} ref={heading => heading?.focus()}>Thank you for your order!</h1>
        <p>{delivery.first_name}, your order has been placed.</p>
        <strong className="checkout-order-number">Order #{receipt.order_id}</strong>
      </div>
      <div className="checkout-grid review-layout">
        <div className="review-stack">
          <ReviewCard title="Delivery information" icon={MapPin}>
            <DeliveryAddress delivery={delivery}/>
            {courier && <p>{couriers[courier]} &middot; Estimated {courierEstimates[courier]} business days (demo)</p>}
          </ReviewCard>
          <ReviewCard title="Purchased items" icon={ShoppingBag}><OrderProducts cart={cart}/></ReviewCard>
        </div>
        <ReviewCard title="Order summary" icon={method === 'cash' ? Wallet : CreditCard}>
          <dl className="review-facts">
            <dt>Order date</dt><dd>{orderDate(receipt.placedAt)}</dd>
            <dt>Payment</dt><dd>{paymentLabels[method]}</dd>
            <dt>Total (EUR)</dt><dd>{money(receipt.total, receipt.currency ?? 'EUR')}</dd>
          </dl>
          {method === 'card' && <p className="muted">Test card selected. No online charge.</p>}
          <div className="checkout-finish-actions">
            <Link className="button primary" to="/store/orders">View my order <ArrowRight size={16}/></Link>
            <Link className="button secondary" to="/store/catalog">Continue shopping</Link>
          </div>
        </ReviewCard>
      </div>
    </section>
  </div>;
}

export function Checkout() {
  const { api, cart, setCart, user } = useApp();
  const [step, setStep] = useState(2);
  const [paymentMethod, setPaymentMethod] = useState('cash');
  const [demoCardReady, setDemoCardReady] = useState(false);
  const [review, setReview] = useState(null);
  const [receipt, setReceipt] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [addressFieldsValue, setAddressFieldsValue] = useState(addressFields);
  const [phone, setPhone] = useState('');
  const [recipient, setRecipient] = useState({ first_name: user.first_name ?? '', last_name: user.last_name ?? '' });
  const addresses = useResource('account/preferences').data?.addresses ?? [];
  const [savedAddressId, setSavedAddressId] = useState('');
  const [courier, setCourier] = useState('');
  const history = useResource('my/orders');
  const lastOrderId = history.data?.items?.[0]?.order_id;
  const { data: lastOrder } = useResource('my/orders', { id: lastOrderId, enabled: Boolean(lastOrderId) });
  const [addressConfirmed, setAddressConfirmed] = useState(false);
  const [location, setLocation] = useState('');
  const [locationMessage, setLocationMessage] = useState('');
  const [locating, setLocating] = useState(false);
  const [catalogError, setCatalogError] = useState('');
  const [catalogAttempt, setCatalogAttempt] = useState(0);
  const submission = useRef(null);
  const inFlight = useRef(false);
  const addressParts = ['address', 'city', 'postal_code', 'country', 'municipality', 'house_number']
    .map(key => (addressFieldsValue[key] ?? '').trim());
  const addressLabel = addressParts.filter(Boolean).join(', ');
  const mapUrl = googleMapsSearch(location || addressLabel);
  const addressComplete = ['address', 'city', 'postal_code', 'municipality', 'house_number'].every(key => addressFieldsValue[key]?.trim());
  const needsLivePrices = cart.some(row => row.preview);
  const hasInactiveItems = cart.some(row => !row.preview && !canBuy(row.product));

  useEffect(() => {
    if (!needsLivePrices) return;
    const controller = new AbortController();
    const previewRows = cart.filter(row => row.preview);
    setCatalogError('');
    Promise.all(previewRows.map(async ({ product, quantity }) => {
      const { items } = await api.list('public/products', { search: product.stock_code, signal: controller.signal });
      const match = items.find(item => item.stock_code === product.stock_code);
      if (!match?.is_active || !cartCompatiblePrice(match.current_price)) {
        throw new Error(`${product.description || product.stock_code} is unavailable. Remove it from the bag and try again.`);
      }
      return { product: match, quantity };
    })).then(rows => {
      if (controller.signal.aborted) return;
      const merged = new Map();
      for (const row of [...cart.filter(item => !item.preview), ...rows]) {
        const id = row.product.product_id;
        merged.set(id, { ...row, quantity: Math.min(99, (merged.get(id)?.quantity || 0) + row.quantity) });
      }
      setCart([...merged.values()]);
    }).catch(failure => {
      if (!controller.signal.aborted) setCatalogError(failure.status === undefined ? failure.message :
        'Unable to check live prices. Retry before placing your order.');
    });
    return () => controller.abort();
  }, [api, cart, catalogAttempt, needsLivePrices, setCart]);

  function useSavedAddress(id) {
    setSavedAddressId(id);
    const saved = addresses.find(address => address.id === id);
    if (!saved) return;
    setRecipient({ first_name: saved.first_name, last_name: saved.last_name });
    setAddressFieldsValue({
      address: saved.address,
      city: saved.city, postal_code: saved.postal_code, country: 'Kosovo', ...saved.address_details,
    });
    setPhone(saved.phone);
    setLocation(saved.location ? `${saved.location.latitude},${saved.location.longitude}` : '');
    setLocationMessage(saved.location ? 'Saved location selected.' : '');
    setAddressConfirmed(false);
  }

  function useLastDeliveryAddress() {
    setSavedAddressId('');
    const { address, city, postal_code, phone: savedPhone, delivery_address_details } = lastOrder;
    setAddressFieldsValue({ ...addressFields, address, city, postal_code, ...delivery_address_details });
    setPhone(savedPhone);
    setLocation('');
    setLocationMessage('');
    setAddressConfirmed(false);
  }

  function updateAddress(event) {
    const { name, value } = event.currentTarget;
    if (savedAddressId) {
      setLocation('');
      setLocationMessage('');
    }
    setSavedAddressId('');
    setAddressFieldsValue(current => ({ ...current, [name]: value }));
    setAddressConfirmed(false);
  }

  function useCurrentLocation() {
    if (!navigator.geolocation) {
      setLocationMessage('Location is unavailable. You can look up your delivery address instead.');
      return;
    }
    setLocating(true);
    setLocationMessage('Finding your location…');
    navigator.geolocation.getCurrentPosition(({ coords }) => {
      setLocation(`${coords.latitude.toFixed(6)},${coords.longitude.toFixed(6)}`);
      setAddressConfirmed(false);
      setLocationMessage('Current location selected.');
      setLocating(false);
    }, () => {
      setLocationMessage('Could not get your location. Check your browser permissions or use your delivery address.');
      setLocating(false);
    }, { enableHighAccuracy: true, timeout: 10000 });
  }

  async function submit(event) {
    event.preventDefault();
    if (inFlight.current || (paymentMethod === 'card' && !demoCardReady)) return;
    const stage = event.currentTarget.querySelector('fieldset:not([hidden])');
    for (const field of stage?.elements ?? []) {
      if (field.willValidate && !field.reportValidity()) return;
    }
    if (locating || needsLivePrices || hasInactiveItems) return;
    if (!addressComplete || !addressConfirmed) {
      setError('Complete and confirm the delivery address to place your order.');
      return;
    }
    const fields = new FormData(event.currentTarget);
    const { first_name, last_name, courier, municipality, neighborhood, house_number, entrance, floor, apartment, instructions, ...details } =
      Object.fromEntries(Array.from(fields, ([key, value]) => [key, value.trim()]));
    if (step < 4) {
      if (step === 3) setReview({ first_name, last_name, ...details, country: 'Kosovo', courier,
        address_details: { municipality, neighborhood, house_number, entrance, floor, apartment, instructions } });
      setStep(step + 1);
      setError('');
      return;
    }
    const items = cart.map(({ product, quantity }) => ({
      product_id: product.product_id, unit_price: product.current_price, quantity,
    }));
    const [latitude, longitude] = location ? location.split(',').map(Number) : [];
    const payload = { ...details, country: 'Kosovo', items, delivery: { first_name, last_name, courier },
      address_details: { municipality, neighborhood, house_number, entrance, floor, apartment, instructions },
      ...(location ? { location: { latitude, longitude } } : {}) };
    const fingerprint = JSON.stringify(payload);
    if (submission.current?.fingerprint !== fingerprint) {
      submission.current = { fingerprint, id: crypto.randomUUID() };
    }
    inFlight.current = true;
    setBusy(true);
    setError('');
    try {
      const result = await api.placeOrder({ ...payload, request_id: submission.current.id });
      setReceipt({
        ...result,
        cart,
        delivery: { first_name, last_name, ...details, country: 'Kosovo', address_details: payload.address_details },
        courier: result.courier ?? courier,
        placedAt: new Date().toISOString(),
      });
      setCart([]);
    } catch (failure) {
      setError(failure.status === 409
        ? 'The price or availability may have changed. Review the items in your bag.'
        : failure.message);
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  if (receipt) return <CheckoutConfirmation receipt={receipt}/>;

  const isReview = step === 4;
  const submissionBlocked = busy || locating || needsLivePrices || hasInactiveItems;
  function editStep(nextStep) {
    setError('');
    setStep(nextStep);
  }

  const priceCheck = <>
    {hasInactiveItems && <p role="alert">Remove unavailable products from your bag to place an order.</p>}
    {needsLivePrices && !catalogError && <p role="status">Checking availability and live prices…</p>}
    {catalogError && <>
      <p role="alert">{catalogError}</p>
      <button className="button secondary" onClick={() => setCatalogAttempt(value => value + 1)}>Retry price check</button>
      <p><Link to="/store/cart">Back to bag</Link></p>
    </>}
  </>;

  return <div className={isReview ? 'checkout-review' : undefined}><section className="store-section">
    <CheckoutProgress stage={step}/>
    {isReview ? <header className="review-intro">
      <h1>Review your order</h1>
      <p>You're almost there. Please review your details before placing your order.</p>
    </header> : <PageHeading title="Checkout"/>}
    {!cart.length ? <Empty title="Your bag is empty"><Link to="/store/catalog">Browse the collection</Link></Empty>
      : <form className={`checkout-grid${isReview ? ' review-layout' : ''}`} noValidate onSubmit={submit}
          onChange={() => { if (error) setError(''); }}>
        <div className={isReview ? 'review-stack' : 'panel'}>
          <fieldset disabled={busy} hidden={step !== 2}>
            <legend>Delivery details</legend>
            {!!addresses.length && <label>Use a saved address
              <select value={savedAddressId} onChange={event => useSavedAddress(event.target.value)}>
                <option value="">Choose an address</option>
                {addresses.map(address => <option key={address.id} value={address.id}>
                  {address.label}, {address.city}{address.default_shipping ? ' (default shipping)' : ''}
                </option>)}
              </select>
            </label>}
            {lastOrder && <button type="button" className="button secondary" onClick={useLastDeliveryAddress}>
              Use address from my last order
            </button>}
            <div className="form-grid">
              <label>First name<input name="first_name" autoComplete="shipping given-name" value={recipient.first_name} onChange={event => {
                setSavedAddressId('');
                setRecipient({ ...recipient, first_name: event.target.value });
              }} maxLength={100} required/></label>
              <label>Last name<input name="last_name" autoComplete="shipping family-name" value={recipient.last_name} onChange={event => {
                setSavedAddressId('');
                setRecipient({ ...recipient, last_name: event.target.value });
              }} maxLength={100} required/></label>
            </div>
            <label>Phone number<input name="phone" type="tel" placeholder="+383 44 123456" pattern="\+383 ?(?:[0-9] ?){8}" autoComplete="shipping tel" value={phone} onChange={event => { setSavedAddressId(''); setPhone(event.target.value); }} minLength={6} maxLength={31} required/></label>
            <label>Street address<input name="address" autoComplete="shipping address-line1" value={addressFieldsValue.address} maxLength={200} required onChange={updateAddress}/></label>
            <div className="form-grid">
              <label>City or village<input name="city" autoComplete="shipping address-level2" value={addressFieldsValue.city} maxLength={200} required onChange={updateAddress}/></label>
              <label>Postal code<input name="postal_code" pattern="[1-7][0-9]{4}" inputMode="numeric" autoComplete="shipping postal-code" value={addressFieldsValue.postal_code} maxLength={200} required onChange={updateAddress}/></label>
            </div>
            <div className="form-grid">
              <label>Country<input value="Kosovo" readOnly/></label>
              <label>Municipality<select name="municipality" value={addressFieldsValue.municipality} required onChange={updateAddress}>
                <option value="">Choose a municipality</option>{municipalities.map(name => <option key={name}>{name}</option>)}
              </select></label>
              {[['neighborhood','Neighborhood'],['house_number','House or building number'],['entrance','Entrance'],
                ['floor','Floor'],['apartment','Apartment number'],['instructions','Delivery instructions']].map(([key,label]) =>
                <label key={key}>{label}<input name={key} value={addressFieldsValue[key] ?? ''} required={key === 'house_number'}
                  maxLength={key === 'instructions' ? 300 : key === 'house_number' ? 40 : 120} onChange={updateAddress}/></label>)}
            </div>
            <div className="notice checkout-address">
              <button type="button" className="button secondary" disabled={locating} onClick={useCurrentLocation}>Use my current location</button>
              {locationMessage && <p role="status">{locationMessage}</p>}
              {location && <button type="button" className="text-link" onClick={() => {
                setLocation('');
                setLocationMessage('');
                setAddressConfirmed(false);
              }}>Remove location pin</button>}
              {addressComplete && <p>{addressLabel}</p>}
              {(location || addressLabel) && mapUrl.length <= 2048 && <a className="text-link" href={mapUrl} target="_blank" rel="noreferrer">
                <MapPin size={16}/> {location ? 'View selected location in Google Maps' : 'Check address in Google Maps'}
              </a>}
              {addressComplete && <label className="checkout-address-confirm">
                <input type="checkbox" checked={addressConfirmed} onChange={event => setAddressConfirmed(event.target.checked)}/>
                Use this delivery address
              </label>}
            </div>
            <label>Delivery courier (test)<select name="courier" value={courier} onChange={event => setCourier(event.target.value)} required>
              <option value="" disabled>Choose a courier</option>
              {Object.entries(couriers).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select></label>
            {courier && <p role="status">Estimated delivery (demo): {courierEstimates[courier]} business days.</p>}
          </fieldset>
          <fieldset disabled={busy} hidden={step !== 3}>
            <legend>Payment method</legend>
            <PaymentMethods value={paymentMethod} onChange={setPaymentMethod} total={cartTotal(cart) / 100}
              active={step === 3} demoCardReady={demoCardReady} onFillDemoCard={() => setDemoCardReady(true)}/>
          </fieldset>
          {isReview && review && <>
            <ReviewCard title="Delivery information" icon={MapPin} busy={busy} onEdit={() => editStep(2)}>
              <DeliveryAddress delivery={review}/>
              <dl className="review-facts">
                <dt>Phone number</dt><dd>{review.phone}</dd>
                <dt>Email address</dt><dd>{user.email}</dd>
              </dl>
            </ReviewCard>
            <ReviewCard title="Shipping method" icon={Truck} busy={busy} onEdit={() => editStep(2)}>
              <p><strong>{couriers[review.courier]}</strong> <span className="review-free">Free delivery</span></p>
              <p>Estimated delivery: {courierEstimates[review.courier]} business days (demo)</p>
            </ReviewCard>
            <ReviewCard title="Payment method" icon={paymentMethod === 'cash' ? Wallet : CreditCard}
              busy={busy} onEdit={() => editStep(3)}>
              <p><strong>{paymentLabels[paymentMethod]}</strong></p>
              {paymentMethod === 'cash'
                ? <p>Pay when your order arrives. <strong>{storefrontMoney(cartTotal(cart) / 100)} due on delivery.</strong></p>
                : <p><span className="demo-card-brand">VISA</span> &bull;&bull;&bull;&bull; 4242 &middot; Retail Studio Demo (sample card)</p>}
            </ReviewCard>
            <ReviewCard title="Order items" icon={ShoppingBag}><OrderProducts cart={cart}/></ReviewCard>
          </>}
          {!isReview && <div className="checkout-actions">
            {step === 2 ? <Link to="/store/cart" className="back-link">Back to bag</Link>
              : <button type="button" className="button secondary" onClick={() => editStep(2)}>
                <ArrowLeft size={16} aria-hidden="true"/> Back to Delivery
              </button>}
            <button className="button primary" disabled={submissionBlocked || (step === 3 && paymentMethod === 'card' && !demoCardReady)}>
              {step === 2 ? 'Continue to payment' : 'Review Order'} <ArrowRight size={16} aria-hidden="true"/>
            </button>
          </div>}
          {!isReview && error && <p className="field-error" role="alert">{error}</p>}
        </div>
        <OrderSummary cart={cart} paymentMethod={paymentMethod}>
          {priceCheck}
          {isReview && <>
            <button type="submit" className="button primary full" disabled={submissionBlocked}>
              {busy ? 'Placing order…' : 'Place order'} <ArrowRight size={17} aria-hidden="true"/>
            </button>
            {error && <p className="field-error" role="alert">{error}</p>}
            <ul className="review-assurance">
              <li><LockKeyhole size={16} aria-hidden="true"/> Secure checkout</li>
              <li><Mail size={16} aria-hidden="true"/> Confirmation email to {user.email}</li>
              <li>{paymentMethod === 'cash' ? <Wallet size={16} aria-hidden="true"/> : <CreditCard size={16} aria-hidden="true"/>}
                {paymentMethod === 'cash' ? 'Payment due on delivery' : 'Sample card (no online charge)'}
              </li>
            </ul>
          </>}
        </OrderSummary>
      </form>}
  </section></div>;
}

export const customerAccountLinks = [
  ['Overview', '/store/account', LayoutGrid],
  ['My Profile', '/store/account?view=profile', UserRound],
  ['My Addresses', '/store/account?view=addresses', MapPin],
  ['My Orders', '/store/orders', ShoppingBag],
  ['Purchase History', '/store/orders/purchases', Package],
  ['My Wishlist', '/store/account?view=wishlist', Heart],
  ['Account Settings', '/store/account?view=settings', Settings],
  ['Help Center', '/store/account?view=help', LifeBuoy],
  ['Recently Viewed', '/store/account?view=recent', Clock3],
  ['My Reviews', '/store/account?view=reviews', Star],
  ['Notifications', '/store/account?view=notifications', Bell],
];

export function CustomerAccountLayout() {
  const { logout } = useApp();
  const { pathname, search } = useLocation();
  const view = new URLSearchParams(search).get('view') || 'overview';
  const notifications = useResource('account/notifications', { enabled: view === 'notifications' });
  const [logoutError, setLogoutError] = useState('');

  return <div className="checkout-review"><section className="store-section">
    <PageHeading title="My account"/>
    <div className="account-layout">
      <details className="review-card account-menu-frame" open>
      <summary>Account navigation</summary>
      <nav className="account-menu" aria-label="Customer account">
        {[
          ['Account', [0, 1, 2]], ['Shopping', [3, 4, 5, 8, 9]], ['Preferences', [10, 6]], ['Support', [7]],
        ].map(([group, links]) => <div key={group}>
          <strong>{group}</strong>
          {links.map(index => {
            const [label, path, Icon] = customerAccountLinks[index];
            const active = path === pathname + search || (pathname === '/store/account' && path === (view === 'overview' ? '/store/account' : `/store/account?view=${view}`));
            return <Link key={path} to={path} aria-current={active ? 'page' : undefined}>
              <Icon size={17} aria-hidden="true"/> {label}
              {label === 'Notifications' && notifications.data?.unread > 0 && <span className="history-status" data-status="pending">
                {notifications.data.unread}</span>}
            </Link>;
          })}
        </div>)}
        <button className="text-link" type="button" onClick={async () => {
          try { await logout(); } catch { setLogoutError('Unable to sign out. Please try again.'); }
        }}><LogOut size={17} aria-hidden="true"/> Sign out</button>
        {logoutError && <p role="alert">{logoutError}</p>}
      </nav>
      </details>
      <div className="review-stack account-content">
        <Outlet/>
      </div>
    </div>
  </section></div>;
}

export function Account() {
  const { user } = useApp();
  const { search } = useLocation();
  const query = new URLSearchParams(search);
  const view = query.get('view') || 'overview';
  const overview = useResource('account/overview', { enabled: view === 'overview' });
  const preferences = useResource('account/preferences');
  const initials = [user.first_name, user.last_name].map(name => name?.trim()[0]).join('').toUpperCase();
  return <>
        {view === 'overview' && <>
          <section className="review-card account-welcome">
            <span className="account-avatar" aria-hidden="true">{initials}</span>
            <div>
              <h2>Welcome back, {user.first_name}</h2>
              <p>{user.first_name} {user.last_name} / {user.email}</p>
              {overview.data && <p>Member since {new Date(overview.data.member_since).toLocaleDateString(undefined,
                { month: 'long', year: 'numeric' })}</p>}
              <p>Your personal space to manage orders, discover favourites, and enjoy a seamless shopping experience.</p>
              <Link className="button secondary" to="/store/account?view=profile">Edit profile</Link>
            </div>
          </section>
          <AccountOrders state={overview}/>
          {preferences.data?.profile.remember_views && <RecentlyViewed enabled={preferences.data.enabled} tracking addToCart={addToBag}/>}
        </>}
        {view === 'profile' && <AccountProfile state={preferences}/>}
        {view === 'addresses' && <AddressBook state={preferences} user={user}/>}
        {view === 'wishlist' && <ResourceState state={preferences}>
          <Wishlist enabled={preferences.data?.enabled === true} addToCart={addToBag}/>
        </ResourceState>}
        {view === 'recent' && <ResourceState state={preferences}>
          <RecentlyViewed enabled={preferences.data?.enabled === true}
            tracking={preferences.data?.profile.remember_views === true} addToCart={addToBag}/>
        </ResourceState>}
        {view === 'reviews' && <ResourceState state={preferences}>
          <PurchaseReviews key={search} enabled={preferences.data?.enabled === true}
            orderId={query.get('order')} productId={query.get('product')}/>
        </ResourceState>}
        {view === 'notifications' && <ResourceState state={preferences}>
          {preferences.data?.enabled ? <OrderNotifications state={notifications}/>
            : <ReviewCard title="Notifications" icon={Bell}><p>Order notifications are unavailable in this environment.</p></ReviewCard>}
        </ResourceState>}
        {view === 'settings' && <>
          <ReviewCard title="Personal information" icon={UserRound}>
            <p>{user.first_name} {user.last_name}<br/>{user.email}</p>
            {preferences.data?.profile.phone && <p>{preferences.data.profile.phone}</p>}
            <Link className="button secondary account-profile-edit" to="/store/account?view=profile">Edit personal information</Link>
          </ReviewCard>
          <ReviewCard title="Password and security" icon={LockKeyhole}>
            <p>Confirm your current password to set a new one.</p>
            <Link className="button secondary account-profile-edit" to="/change-password">Change password</Link>
          </ReviewCard>
          <ReviewCard title="Preferences" icon={Settings}>
            <p>Manage your preferred language and recently viewed history.</p>
            <Link className="button secondary account-profile-edit" to="/store/account?view=profile">Manage preferences</Link>
          </ReviewCard>
        </>}
        {view === 'help' && <ShoppingAssistant/>}
        {!['overview', 'profile', 'addresses', 'wishlist', 'recent', 'reviews', 'notifications', 'settings', 'help'].includes(view) &&
          <Empty title="Account section unavailable"><Link to="/store/account">Back to overview</Link></Empty>}
  </>;
}

function AccountOrders({ state }) {
  const categories = [
    ['All orders', '', ShoppingBag], ['Pending', 'pending', Clock3], ['Confirmed', 'confirmed', Check],
    ['Processing', 'processing', Package], ['Shipped', 'shipped', Truck],
    ['Delivered', 'delivered', Check], ['Cancelled', 'cancelled', CircleX],
  ];
  if (state.loading) return <div role="status" aria-label="Loading account orders" className="history-skeleton"><div/><div/></div>;
  return <ResourceState state={state}>{state.data && <>
    <ReviewCard title="My orders" icon={ShoppingBag}>
      <div className="account-status-grid">{categories.map(([label, status, Icon]) =>
        <Link key={label} to={status ? `/store/orders?status=${status}` : '/store/orders'}>
          <Icon size={18} aria-hidden="true"/><strong>{status ? state.data.counts[status] ?? 0 :
            Object.values(state.data.counts).reduce((sum, value) => sum + value, 0)}</strong>
          <span>{label}</span>
        </Link>)}</div>
    </ReviewCard>
    <ReviewCard title="Recent orders" icon={Package}>
      {state.data.recent_orders.length ? <div className="review-stack">
        {state.data.recent_orders.map(order => <article className="account-recent-order" key={order.order_id}>
          <header className="history-order-header">
            <div><h3>Order #{order.order_id}</h3><time dateTime={order.created_at}>{orderDate(order.created_at)}</time></div>
            <OrderStatus status={order.status}/>
          </header>
          <HistoricalProducts order={order} showActions/>
          <p><strong>Total {money(order.total, order.currency)}</strong></p>
          <OrderPayment order={order}/>
          <div className="history-actions">
            <Link className="button primary" to={`/store/orders/${order.order_id}`}>View details</Link>
            <Link className="button secondary" to={`/store/orders/${order.order_id}#tracking`}>Track order</Link>
            <Link to={`/store/orders/${order.order_id}#receipt`}>Receipt</Link>
          </div>
        </article>)}
      </div> : <Empty title="No recent orders"><Link to="/store/catalog">Browse the collection</Link></Empty>}
    </ReviewCard>
  </>}</ResourceState>;
}

function AccountProfile({ state }) {
  const { user, updateProfile } = useApp();
  const [editing, setEditing] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function save(event) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    setBusy(true);
    setError('');
    setMessage('');
    try {
      await updateProfile({
        first_name: fields.get('first_name').trim(),
        last_name: fields.get('last_name').trim(),
      }, fields.has('language') ? { phone: fields.get('phone').trim() || null,
        birth_date: fields.get('birth_date') || null, language: fields.get('language'),
        remember_views: fields.has('remember_views') } : undefined);
      if (fields.has('language')) state.retry();
      setEditing(false);
      setMessage('Profile saved.');
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  const profile = state.data?.profile;
  return <ReviewCard title="My profile" icon={UserRound}>
    {message && <p role="status">{message}</p>}
    {error && <p role="alert" className="field-error">{error}</p>}
    <dl className="review-facts">
      <dt>Email</dt><dd>{user.email}</dd>
      {!editing && <><dt>Name</dt><dd>{user.first_name} {user.last_name}</dd>
        {profile?.phone && <><dt>Phone</dt><dd>{profile.phone}</dd></>}
        {profile?.birth_date && <><dt>Date of birth</dt><dd>{profile.birth_date}</dd></>}
        {profile && state.data.enabled && <><dt>Preferred language</dt><dd>{profile.language === 'sq' ? 'Albanian' : 'English'}</dd></>}
      </>}
    </dl>
    {editing ? <form className="account-edit-form" onSubmit={save}>
      <fieldset disabled={busy}>
        <div className="form-grid">
          <label>First name<input name="first_name" defaultValue={user.first_name} maxLength={100} required/></label>
          <label>Last name<input name="last_name" defaultValue={user.last_name} maxLength={100} required/></label>
        </div>
        {state.data?.enabled && <div className="form-grid">
          <label>Phone number<input name="phone" type="tel" defaultValue={profile?.phone ?? ''} maxLength={30}/></label>
          <label>Date of birth (optional)<input name="birth_date" type="date" min="1900-01-01" defaultValue={profile?.birth_date ?? ''}/></label>
          <label>Preferred language<select name="language" defaultValue={profile?.language ?? 'en'}>
            <option value="en">English</option><option value="sq">Albanian</option>
          </select></label>
          <label className="checkout-address-confirm"><input type="checkbox" name="remember_views"
            defaultChecked={profile?.remember_views}/> Remember recently viewed products</label>
        </div>}
        <div className="history-actions">
          <button className="button primary">{busy ? 'Saving profile' : 'Save changes'}</button>
          <button className="button secondary" type="button" onClick={() => {
            setEditing(false); setError('');
          }}>Cancel</button>
        </div>
      </fieldset>
    </form> : <button className="button primary account-profile-edit" disabled={state.loading} onClick={() => {
      setMessage(''); setEditing(true);
    }}>Edit profile</button>}
  </ReviewCard>;
}

export function Invoices() {
  const [page,setPage] = useState(1);
  const state = useResource('my/invoices',{page});
  const [selected,setSelected] = useState(null);
  // Own-invoice API is the only live customer data source. It has no detail route.
  return <section className="store-section"><PageHeading eyebrow="YOUR ACCOUNT" title="My invoices" description="Invoices returned for your authenticated identity. Historical invoices are not newly placed orders."/><ResourceState state={state}>{state.data?.items.length ? <section className="panel">{state.data.items.map(row => <div className="rank-row" key={row.invoice_id}><div><strong>{row.invoice_no}</strong><small>{row.invoice_date.slice(0,10)}</small></div><strong>{money(row.total)}</strong><button className="text-link" onClick={() => setSelected(row)}>View summary</button></div>)}<Pagination page={page} total={state.data.total} onPage={value => {setPage(value);setSelected(null);}}/></section> : <Empty title="No linked invoices">No customer link or historical invoices are available for this account.</Empty>}</ResourceState>{selected && <section className="panel"><h2>Invoice {selected.invoice_no}</h2><p>{selected.invoice_date.slice(0,10)} · {money(selected.total)}</p><p className="muted">The customer API does not expose an invoice-detail endpoint. No staff-only invoice request is made.</p><button onClick={() => setSelected(null)} className="text-link">Close summary</button></section>}</section>;
}

const nextStatuses = {
  pending: ['confirmed', 'cancelled'],
  confirmed: ['processing', 'cancelled'],
  processing: ['shipped', 'cancelled'],
  shipped: ['delivered'],
  delivered: [],
  cancelled: [],
};
const statusLabel = status => status[0].toUpperCase() + status.slice(1);
const orderDate = value => new Date(value).toLocaleString();

export function StaffOrders() {
  const { api, user } = useApp();
  const [page, setPage] = useState(1);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState('');
  const state = useResource('staff/orders', { page });

  async function setStatus(id, status) {
    if (!status || busy) return;
    setBusy(id);
    setError('');
    try {
      await api.updateOrderStatus(id, status);
      state.retry();
    } catch (failure) {
      setError(failure.status === 409 ? 'The order status changed. Reload the list before trying again.' : failure.message);
    } finally {
      setBusy(null);
    }
  }

  return <section className="store-section">
    <PageHeading title="Orders"/>
    {error && <p className="field-error" role="alert">{error}</p>}
    <ResourceState state={state}>
      {state.data?.items.length ? <section className="panel">
        {state.data.items.map(order => <div className="rank-row" key={order.order_id}>
          <div><strong>Order #{order.order_id}</strong><small>{orderDate(order.created_at)}</small></div>
          <Badge>{statusLabel(order.status)}</Badge>
          <strong>{money(order.total, order.currency)}</strong>
          <div>
            <small>Customer #{order.user_id}</small>
            {user.role === 'super_admin' && !!nextStatuses[order.status].length && <form onSubmit={event => {
              event.preventDefault();
              setStatus(order.order_id, new FormData(event.currentTarget).get('status'));
            }}>
              <select name="status" defaultValue="" required aria-label={`New status for order ${order.order_id}`}>
                <option value="" disabled>Choose status</option>
                {nextStatuses[order.status].map(status => <option key={status} value={status}>{statusLabel(status)}</option>)}
              </select>
              <button className="button secondary" disabled={busy !== null}>Update</button>
            </form>}
          </div>
        </div>)}
        <Pagination page={page} total={state.data.total} onPage={setPage}/>
      </section> : <Empty title="No orders yet"/>}
    </ResourceState>
  </section>;
}

function OrderStatus({ status }) {
  return <span className="history-status" data-status={status}>{statusLabel(status)}</span>;
}

function OrderTracking({ order }) {
  const events = order.status_history?.length ? order.status_history :
    [{ status: 'pending', occurred_at: order.created_at }];
  return <ol className="history-timeline" aria-label="Order tracking">
    {events.map(({ status, occurred_at }) => <li key={status}>
      <strong>{status === 'pending' ? 'Order placed' : statusLabel(status)}</strong>
      <time dateTime={occurred_at}>{orderDate(occurred_at)}</time>
    </li>)}
  </ol>;
}

function OrderPayment({ order }) {
  return <>
    <strong>{paymentLabels[order.payment_method]}</strong>
    <p>{order.status === 'cancelled' ? 'Cancelled' : order.status === 'delivered'
      ? 'Payment not recorded' : 'Due on delivery'}</p>
  </>;
}

function SavedDelivery({ order }) {
  return <>
    <DeliveryAddress delivery={{ ...order, first_name: order.recipient_first_name, last_name: order.recipient_last_name }}/>
    {order.courier && <p>{couriers[order.courier]}</p>}
  </>;
}

function HistoricalProducts({ order, showActions = false, purchase = false, reviewsEnabled = false }) {
  return <ul className="review-products history-products">
    {order.items.map(item => <li key={item.product_id}>
      <ProductArt product={item} small index={item.product_id}/>
      <div>
        <strong>{item.description || item.stock_code}</strong>
        <small>Qty {item.quantity} &middot; {money(item.unit_price, order.currency)} each</small>
        {purchase && <small><Link to={`/store/orders/${order.order_id}`}>Order #{order.order_id}</Link>
          {' '} &middot; {orderDate(order.created_at)}</small>}
        {purchase && order.status && <OrderStatus status={order.status}/>}
        {showActions && <div className="history-actions">
          <Link className="button secondary" to={`/store/products/${item.product_id}`}>View product</Link>
          <BuyAgain orderId={order.order_id} item={item}/>
          {reviewsEnabled && order.status === 'delivered' && <Link className="text-link"
            to={`/store/account?view=reviews&order=${order.order_id}&product=${item.product_id}`}>Write a review</Link>}
        </div>}
      </div>
      <strong>{money(cartTotal([{ product: { current_price: item.unit_price }, quantity: item.quantity }]) / 100, order.currency)}</strong>
    </li>)}
  </ul>;
}

function BuyAgain({ orderId, item }) {
  const { api, setCart } = useApp();
  const [state, setState] = useState('idle');
  async function buy() {
    setState('loading');
    try {
      const product = await api.reorderProduct(orderId, item.product_id);
      if (!product.is_active || !cartCompatiblePrice(product.current_price)) {
        setState('unavailable');
        return;
      }
      addToBag(setCart, product, 1);
      setState('added');
    } catch (failure) {
      setState(failure.status === 404 ? 'unavailable' : 'error');
    }
  }
  return <>
    <button className="button primary" type="button" onClick={buy}
      disabled={state === 'loading' || state === 'unavailable'}>
      {state === 'loading' ? 'Checking availability' : 'Buy again'}
    </button>
    {state === 'added' && <span role="status"><Link to="/store/cart">Added. View bag</Link></span>}
    {state === 'unavailable' && <span role="status">Currently unavailable</span>}
    {state === 'error' && <span role="alert">Unable to check availability. Try again.</span>}
  </>;
}

export function Orders() {
  const { pathname, search } = useLocation();
  const purchases = pathname.endsWith('/purchases');
  const requested = new URLSearchParams(search).get('status');
  const initialStatus = Object.hasOwn(nextStatuses, requested) ? requested : '';
  return <CustomerHistory key={pathname + search} purchases={purchases} initialStatus={initialStatus}/>;
}

function CustomerHistory({ purchases, initialStatus }) {
  const [filters, setFilters] = useState({ status: initialStatus });
  const [page, setPage] = useState(1);
  const [filterError, setFilterError] = useState('');
  const resource = purchases ? 'my/orders/purchases' : 'my/orders';
  const state = useResource(resource, { page, filters });
  const overview = useResource('account/overview', { enabled: !purchases });
  const preferences = useResource('account/preferences', { enabled: purchases });

  function applyFilters(event) {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    values.search = values.search.trim();
    if (values.from_date && values.to_date && values.from_date > values.to_date) {
      setFilterError('Start date must be on or before the end date.');
      return;
    }
    setFilterError('');
    setFilters(values);
    setPage(1);
  }

  return <div className="checkout-review"><section className="store-section">
    <PageHeading title={purchases ? 'Purchase history' : 'My orders'}/>
    <nav aria-label="Order history" className="history-tabs">
      <Link to="/store/orders" aria-current={!purchases ? 'page' : undefined}>My orders</Link>
      <Link to="/store/orders/purchases" aria-current={purchases ? 'page' : undefined}>Purchase history</Link>
    </nav>
    {!purchases && overview.data && <div className="account-status-grid history-status-tabs" aria-label="Filter by order status">
      {[['', 'All orders'], ...Object.keys(nextStatuses).map(status => [status, statusLabel(status)])].map(([status, label]) =>
        <Link key={label} aria-current={initialStatus === status ? 'page' : undefined}
          to={status ? `/store/orders?status=${status}` : '/store/orders'}>
          <strong>{status ? overview.data.counts[status] ?? 0 : Object.values(overview.data.counts)
            .reduce((sum, count) => sum + count, 0)}</strong><span>{label}</span>
        </Link>)}
    </div>}
    <form className="history-filters review-card" onSubmit={applyFilters} onReset={event => {
      if (initialStatus) {
        event.preventDefault();
        for (const field of event.currentTarget.elements) {
          if (field.name) field.value = '';
        }
      }
      setFilters({}); setFilterError(''); setPage(1);
    }}>
      <label>Product name<input name="search" type="search" maxLength={150}/></label>
      <details className="history-filter-panel"><summary>More filters</summary><div className="form-grid">
      <label>Order number<input name="order_number" inputMode="numeric" pattern="[0-9]+" maxLength={19}/></label>
      <label>From date<input name="from_date" type="date"/></label>
      <label>To date<input name="to_date" type="date"/></label>
      <label>Order status<select name="status" defaultValue={initialStatus}><option value="">All statuses</option>
        {Object.keys(nextStatuses).map(status => <option key={status} value={status}>{statusLabel(status)}</option>)}
      </select></label>
      <label>Payment method<select name="payment_method"><option value="">All methods</option>
        {Object.entries(paymentLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></label>
      <label>Sort by<select name="sort"><option value="">Newest first</option><option value="oldest">Oldest first</option></select></label>
      </div></details>
      <div className="history-actions"><button className="button primary">Apply filters</button>
        <button className="button secondary" type="reset">Clear</button></div>
      {filterError && <p role="alert" className="field-error">{filterError}</p>}
    </form>
    {state.loading ? <div className="history-skeleton" role="status" aria-label="Loading order history">
      <div/><div/><div/>
    </div> : <ResourceState state={state}>{state.data && <>
      {state.data.items.length ? <div className="review-stack">
        {purchases ? state.data.items.map(entry => <section className="review-card" key={`${entry.order_id}-${entry.product.product_id}`}>
          <HistoricalProducts order={{ ...entry, items: [entry.product] }} purchase showActions
            reviewsEnabled={preferences.data?.enabled === true}/>
        </section>) : state.data.items.map(order => <section className="review-card" key={order.order_id}>
          <header className="history-order-header">
            <div><h2>Order #{order.order_id}</h2><time dateTime={order.created_at}>{orderDate(order.created_at)}</time></div>
            <OrderStatus status={order.status}/>
          </header>
          <div className="history-order-info">
            <div><h3>Delivery</h3><SavedDelivery order={order}/></div>
            <div><h3>Payment</h3><OrderPayment order={order}/></div>
          </div>
          <HistoricalProducts order={order} showActions/>
          <footer className="history-order-header"><strong>Total {money(order.total, order.currency)}</strong>
            <div className="history-actions">
              <Link className="button secondary" to={`/store/orders/${order.order_id}`}>View order</Link>
              <Link to={`/store/orders/${order.order_id}#tracking`}>Track order</Link>
            </div></footer>
        </section>)}
      </div> : <Empty title={Object.values(filters).some(Boolean) ? 'No results match these filters' : purchases ? 'No purchases yet' : 'No orders yet'}>
        <Link to="/store/catalog">Browse the collection</Link>
      </Empty>}
      <Pagination page={page} total={state.data.total} onPage={setPage}/>
    </>}</ResourceState>}
  </section></div>;
}

export function OrderDetails() {
  const { id } = useParams();
  const { hash } = useLocation();
  const { api } = useApp();
  const state = useResource('my/orders', { id });
  const [cancelling, setCancelling] = useState(false);
  const [cancelError, setCancelError] = useState('');
  const order = state.data;
  useEffect(() => {
    if (order && ['#tracking', '#receipt'].includes(hash)) {
      document.getElementById(hash.slice(1))?.scrollIntoView();
    }
  }, [hash, order]);

  async function cancel() {
    if (cancelling || !window.confirm('Cancel this pending order?')) return;
    setCancelling(true);
    setCancelError('');
    try {
      await api.cancelOrder(id);
      state.retry();
    } catch (failure) {
      setCancelError(failure.status === 409 ? 'This order can no longer be cancelled.' : failure.message);
      if (failure.status === 409) state.retry();
    } finally {
      setCancelling(false);
    }
  }

  return <div className="checkout-review"><section className="store-section order-receipt">
    <Link className="back-link history-no-print" to="/store/orders">Back to my orders</Link>
    <PageHeading title={`Order #${id}`}/>
    {cancelError && <p className="field-error" role="alert">{cancelError}</p>}
    <ResourceState state={state}>{order && <div className="checkout-grid review-layout">
      <div className="review-stack">
        <ReviewCard title="Purchased items" icon={ShoppingBag}>
          <HistoricalProducts order={order} showActions/>
        </ReviewCard>
        <ReviewCard title="Delivery information" icon={MapPin}>
          <SavedDelivery order={order}/>
          <p>{order.phone}</p>
          <a className="history-no-print" href={googleMapsSearch(order.delivery_latitude != null && order.delivery_longitude != null
            ? `${order.delivery_latitude},${order.delivery_longitude}` : [order.address, order.city, order.postal_code, order.country].join(', '))}
            target="_blank" rel="noreferrer">View delivery location in Google Maps</a>
        </ReviewCard>
        <ReviewCard id="tracking" title="Order tracking" icon={Truck}>
          <OrderStatus status={order.status}/>
          <OrderTracking order={order}/>
          {order.shipment && <>
            <p><strong>{order.shipment.courier}</strong> · {order.shipment.status.replaceAll('_', ' ')}</p>
            <p>Tracking code <code>{order.shipment.tracking_code}</code></p>
            <ol className="history-timeline" aria-label="Shipment tracking">{order.shipment.history.map(event =>
              <li key={event.at}><strong>{event.status.replaceAll('_', ' ')}</strong>
                <time dateTime={event.at}>{orderDate(event.at)}</time></li>)}</ol>
          </>}
        </ReviewCard>
      </div>
      <ReviewCard id="receipt" title="Order summary" icon={Wallet}>
        <dl className="review-facts">
          <dt>Order date</dt><dd>{orderDate(order.created_at)}</dd>
          <dt>Payment</dt><dd><OrderPayment order={order}/></dd>
          <dt>Subtotal</dt><dd>{money(order.total, order.currency)}</dd>
          <dt>Shipping</dt><dd>{money(0)}</dd>
          <dt>Total ({order.currency || 'GBP'})</dt><dd>{money(order.total, order.currency)}</dd>
        </dl>
        <div className="history-actions">
          <button className="button secondary" type="button" onClick={() => window.print()}>Print / save receipt as PDF</button>
          {order.status === 'pending' && <button className="button secondary" type="button" disabled={cancelling}
            onClick={cancel}>{cancelling ? 'Cancelling order' : 'Cancel order'}</button>}
        </div>
      </ReviewCard>
    </div>}</ResourceState>
  </section></div>;
}
