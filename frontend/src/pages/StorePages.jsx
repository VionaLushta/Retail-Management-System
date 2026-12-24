import React, { useEffect, useRef, useState } from 'react';
import { Link, useLocation, useParams } from 'react-router-dom';
import { ArrowRight, ArrowLeft, ShoppingBag, Plus, Minus, Trash2, ShieldCheck, MapPin, Package, Search } from 'lucide-react';
import { LifecycleDetails, LifecycleOrders } from './OrderLifecycle';
import { FavoriteButton, OrderTracking } from './CustomerExperience';
import { AssignCourier, NativePriceForm } from './OperationalOrders';
import { useApp } from '../contexts/AppContext';
import { useResource } from '../hooks/useResource';
import { Badge, Empty, PageHeading, Pagination, ProductArt, ResourceState } from '../components/UI';
import { money, cartTotal, cartCompatiblePrice, productCanBeOrdered, orderQuantityLimit } from '../services/policy';
import { provenance, productName } from '../services/product-images';
import municipalities from '../services/kosovo-municipalities.json';
import { applyQuote, checkoutFingerprint, forgetCheckout, pendingCheckout, rememberCheckout } from '../services/checkout';
import { Ratings, CouponInput } from '../components/StoreExtras';
import { useTranslation } from '../components/Preferences';
export function StoreHome() {
  const t = useTranslation();
  return <><section className="store-hero"><div><div className="eyebrow">{t("THE EVERYDAY, RECONSIDERED", "NJË TJETËR PAMJE E PËRDITSHMËRISË")}</div><h1>{t("Little things.", "Gjëra të vogla.")}<br/><em>{t("Lasting impressions.", "Mbresa të paharrueshme.")}</em></h1><p>{t("Discover a considered collection of simple objects for the way you live, work and give.", "Zbulo produkte të zgjedhura me kujdes për shtëpi, punë dhe dhurata.")}</p><Link className="button primary" to="/store/catalog">{t("Explore the collection", "Shfleto koleksionin")} <ArrowRight size={18}/></Link></div><img className="store-hero-photo" src="/images/store-aisle.jpg" alt=""/></section><section className="store-promise"><span><Package size={20}/> {t("Thoughtfully presented", "Zgjedhur me kujdes")}</span><span><ShieldCheck size={20}/> {t("Transparent catalog experience", "Katalog i hapur")}</span><span><ShoppingBag size={20}/> {t("Your bag, in your browser memory", "Shporta ruhet në shfletues")}</span></section><Catalog featured/></>;
}
export function canAddToBag(product, cart, demo) {
  return productCanBeOrdered(demo ? { ...product, is_active: true } : product) &&
    (cart.length < 100 || cart.some(row => row.product.product_id === product.product_id));
}

export function addToBag(setCart, product, quantity, demo, guest) {
  setCart(current => {
    if (!canAddToBag(product, current, demo)) return current;
    const existing = current.find(row => row.product.product_id === product.product_id);
    const limit = orderQuantityLimit(product);
    if (!existing) return [...current, { product, quantity: Math.min(limit, Math.trunc(quantity)),
      ...(guest && !demo ? { preview: true } : {}) }];
    return current.map(row => row === existing
      ? { ...row, product, quantity: Math.min(limit, row.quantity + Math.trunc(quantity)) }
      : row);
  });
}

export function CatalogPrice({ product, showEnd = false }) {
  const regular = Number(product.regular_price);
  const final = Number(product.current_price);
  if (regular <= final || !Number.isFinite(regular)) return <strong>{money(product.current_price)}</strong>;
  return <span className="catalog-sale"><del>{money(product.regular_price)}</del> <strong>{money(product.current_price)}</strong>
    <Badge tone="green">Sale · {Math.round((regular-final)/regular*100)}% off</Badge>
    {showEnd && product.sale_ends_at && <small>Ends {new Date(product.sale_ends_at).toLocaleString()}</small>}
  </span>;
}

export function Catalog({ featured = false }) {
  const t = useTranslation();
  const { user, loading, setCart, cart, demo } = useApp();
  const [added, setAdded] = useState('');
  const [page,setPage] = useState(1);
  const [search,setSearch] = useState('');
  const [query,setQuery] = useState('');
  const [availableOnly, setAvailableOnly] = useState(false);
  const [sort,setSort] = useState('default');
  const state = useResource(user?.role === 'customer' ? 'catalog/products' : 'public/products',{ page,search,availableOnly,enabled: !loading });
  let rows = [...(state.data?.items || [])];
  if (sort !== 'default') rows.sort((a,b) => sort === 'name' ? (productName(a) || '').localeCompare(productName(b) || '') : (Number(a.current_price)-Number(b.current_price)) * (sort === 'high' ? -1 : 1));
  if (featured) rows = rows.slice(0,4);
  return <section className="store-section"><PageHeading eyebrow={featured ? t("A FEW GOOD FINDS", "PRODUKTE TË ZGJEDHURA") : t("THE COLLECTION", "KOLEKSIONI")} title={featured ? t("Made for the everyday", "Për çdo ditë") : t("Find your next favourite", "Gjej produktin tënd të preferuar")} description={demo ? 'Complete Online Retail source catalog - historical prices - GBP' : 'Database catalog - API prices in GBP - AI illustrations where available'} action={featured && <Link className="text-link" to="/store/catalog">{t("View all", "Shiko të gjitha")} {state.data?.total?.toLocaleString() || ''} products <ArrowRight size={16}/></Link>}/><><div className="catalog-toolbar"><form className="search-field" onSubmit={e => { e.preventDefault(); setSearch(query); setPage(1); }}><Search size={17}/><input aria-label={t("Search collection", "Kërko në koleksion")} placeholder="Find something lovely…" value={query} onChange={e => setQuery(e.target.value)}/><button>Search</button></form><select aria-label="Sort products on current page" value={sort} onChange={e => setSort(e.target.value)}><option value="default">Illustrated products first</option><option value="low">{t("Price: low to high", "Çmimi në rritje")}</option><option value="high">{t("Price: high to low", "Çmimi në zbritje")}</option><option value="name">{t("Name", "Emri")}</option></select>{demo && <label className="catalog-availability"><input type="checkbox" checked={availableOnly} onChange={event => { setAvailableOnly(event.target.checked); setPage(1); }}/> {t("Available to order", "Në dispozicion për porosi")}</label>}</div><p className="table-note">Sorting applies to the displayed page. Product origin and stock quantities are not supplied by the source. Images are illustrative, not verified product photos.</p><ResourceState state={state}>{rows.length ? <>
    <p className="muted" role="status">{added && <>{added} added to your bag. <Link to="/store/cart">View bag</Link></>}</p>
    <div className="product-grid">{rows.map(row => <article className="product-card" key={row.product_id}>
      <Link to={`/store/products/${row.product_id}`}><ProductArt product={row} index={row.product_id}/><div className="product-card-info"><div><small>{row.stock_code}</small><h3>{(row.catalog_metadata?.name || productName(row)) || 'Description not provided'}</h3></div><CatalogPrice product={row}/></div><span className="product-view">{t("Discover product", "Shiko produktin")} <ArrowUpRightIcon/></span>
      </Link>
      <FavoriteButton product={row}/>
      <button type="button" className="button primary full" style={{ marginTop: 8 }}
        disabled={!canAddToBag(row, cart, demo)}
        aria-label={`Add ${(row.catalog_metadata?.name || productName(row))} to bag`}
        onClick={() => {
          addToBag(setCart, row, 1, demo, !user || user.role !== 'customer');
          setAdded((row.catalog_metadata?.name || productName(row)));
        }}>{t("Add to bag", "Shto në shportë")}</button>
    </article>)}</div></> : <Empty title={t("No products found", "Nuk u gjet asnjë produkt")}/>}{!featured && <Pagination page={page} total={state.data?.total || 0} onPage={setPage}/>}</ResourceState></></section>;
}
function ArrowUpRightIcon() { return <ArrowRight size={15} className="diagonal-arrow"/>; }
export function StoreProduct({ preview = false }) {
  const t = useTranslation();
  const { id } = useParams();
  const { cart, demo, setCart, user, loading } = useApp();
  const state = useResource(user?.role === 'customer' ? 'catalog/products' : 'public/products',{id,enabled: !loading});
  const [quantity,setQuantity] = useState(1);
  const [notice,setNotice] = useState('');
  const canAdd = product => canAddToBag(product, cart, demo);
  function add(product) {
    if (!canAddToBag(product, cart, demo)) {
      setNotice('This product cannot be added to the bag.');
      return;
    }
    addToBag(setCart, product, quantity, demo, user?.role !== 'customer');
    setNotice(demo ? 'Added to the preview bag.' : 'Added to your shopping bag.');
  }
  return <section className="store-section"><Link className="back-link" to={preview ? "/app/products" : "/store/catalog"}><ArrowLeft size={16}/> {preview ? "Back to Products" : "The collection"}</Link><ResourceState state={state}>{state.data && <div className="product-detail"><div><ProductArt product={state.data} index={state.data.product_id}/>
    {state.data.catalog_metadata?.images?.length > 1 && <div className="catalog-gallery">
      {state.data.catalog_metadata.images.slice(1).map((url,index) => <img key={index} src={url} alt={`Product image ${index + 2}`} loading="lazy" referrerPolicy="no-referrer"/>)}
    </div>}{!demo && !preview && import.meta.env?.DEV && <Ratings key={id} id={id}/>}</div><div><Badge>{demo ? 'SOURCE CATALOG - PREVIEW' : 'DATABASE PRODUCT'}</Badge><h1>{(state.data.catalog_metadata?.name || productName(state.data))}</h1><p className="product-price"><CatalogPrice product={state.data} showEnd/></p><p className="muted">Stock code {state.data.stock_code}. Prices come from the API and are checked at checkout. {!cartCompatiblePrice(state.data.current_price) && 'A valid price is required to add this product to the bag.'}</p><dl className="product-provenance"><dt>Source</dt><dd>{provenance.source}</dd><dt>Country of manufacture</dt><dd>{provenance.origin}</dd></dl><p className="muted">{provenance.countryNote}</p>{state.data.stock_quantity != null && <p>{state.data.stock_quantity > 0 ? `${state.data.stock_quantity} in stock` : 'Out of stock'}</p>}{preview && user?.role==='super_admin' && <NativePriceForm id={state.data.product_id}/>}{!preview && <><label>{t("Quantity", "Sasia")}<input aria-label={t("Quantity", "Sasia")} type="number" min="1" max={Math.max(1, orderQuantityLimit(state.data))} value={Math.min(quantity, Math.max(1, orderQuantityLimit(state.data)))} disabled={!canAdd(state.data)} onChange={e => setQuantity(Math.min(orderQuantityLimit(state.data),Math.max(1,Math.trunc(Number(e.target.value))||1)))}/></label><button className="button primary full" disabled={!canAdd(state.data)} onClick={() => add(state.data)}><ShoppingBag size={18}/> {demo ? 'Add to preview bag' : 'Add to bag'}</button>{!canAdd(state.data) && <p className="notice">This product is unavailable to order.</p>}{notice && <p className="success-box" role="status">{notice} <Link to="/store/cart">View bag</Link></p>}</>}</div></div>}</ResourceState></section>;
}
export function Cart() {
  const t = useTranslation();
  const { cart, demo, loading, setCart, user } = useApp();
  const { state } = useLocation();
  const [reviewing, setReviewing] = useState(state?.reviewCheckout === true);
  const [accountMode, setAccountMode] = useState(null);
  const hasInactiveItems = !demo && cart.some(({ product }) => product.is_active === false);
  const showCheckout = reviewing && user?.role === 'customer';

  function update(id, quantity) {
    setCart(items => items.map(row => row.product.product_id === id ? { ...row, quantity: Math.min(quantity, orderQuantityLimit(row.product)) } : row));
  }

  function openAccount(mode) {
    setAccountMode(mode);
    setReviewing(true);
  }

  if (loading) return <section className="store-section">
    <PageHeading title={t("Your shopping bag", "Shporta jote")}/>
    <p role="status">Loading your bag…</p>
  </section>;

  return <section className="store-section">
    <PageHeading title={t("Your shopping bag", "Shporta jote")}/>
    {!cart.length && !showCheckout && <Empty title={t("Your bag is waiting", "Shporta është bosh")}>
      <Link to="/store/catalog" className="button primary">{t("Explore the collection", "Shfleto koleksionin")}</Link>
    </Empty>}
    <div className={cart.length ? 'checkout-grid' : undefined}>
      {!!cart.length &&
      <section className="panel">
        {cart.map(({ product, quantity }) => <div className="cart-row" key={product.product_id}>
          <ProductArt product={product} small index={product.product_id}/>
          <div>
            <Link to={`/store/products/${product.product_id}`}>{productName(product)}</Link>
            <small>{money(product.current_price)} each</small>
            {product.is_active === false && <small>Unavailable for checkout</small>}
            <div className="quantity-control">
              <button aria-label={`Decrease ${product.description}`} disabled={quantity === 1} onClick={() => update(product.product_id, quantity - 1)}><Minus size={14}/></button>
              <span>{quantity}</span>
              <button aria-label={`Increase ${product.description}`} disabled={quantity >= orderQuantityLimit(product)} onClick={() => update(product.product_id, quantity + 1)}><Plus size={14}/></button>
            </div>
          </div>
          <button aria-label={`Remove ${product.description}`} onClick={() => {
            setCart(items => items.filter(row => row.product.product_id !== product.product_id));
          }}><Trash2 size={18}/></button>
        </div>)}
      </section>}
      <div className="bag-checkout">
      {!!cart.length && <OrderSummary cart={cart}>
        {hasInactiveItems && <p>You can review delivery details now. Remove unavailable products before placing your order.</p>}
        {!showCheckout && (demo ? <Link className="button primary full" to="/store/checkout">{t("Review checkout", "Kontrollo porosinë")} <ArrowRight size={17}/></Link> : user?.role === 'customer'
          ? <button className="button primary full" onClick={() => setReviewing(true)}>
            Review checkout <ArrowRight size={17}/>
          </button>
          : accountMode ? <BagAccount mode={accountMode} setMode={setAccountMode}/> : <>
            <Link className="button primary full" to="/login/customer" state={{checkout:true}}>{t("Checkout", "Vazhdo me porosinë")}</Link>
            <button className="button secondary full" onClick={() => openAccount('register')}>Create account</button>
            <p><button className="text-link" onClick={() => openAccount('login')}>Already have an account? Sign in</button></p>
          </>)}
      </OrderSummary>}
      {showCheckout && <Checkout inline/>}
      </div>
    </div>
  </section>;
}

function BagAccount({ mode, setMode }) {
  const t = useTranslation();
  const { accountApi, login, loading } = useApp();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [email, setEmail] = useState('');
  const creating = mode === 'register';

  async function submit(event) {
    event.preventDefault();
    if (busy || loading) return;
    const form = event.currentTarget;
    const fields = new FormData(form);
    const password = fields.get('password');
    if (creating && password !== fields.get('confirmation')) {
      setError('Passwords must match.');
      return;
    }
    setBusy(true);
    setError('');
    let registered = false;
    try {
      if (creating) {
        await accountApi.register({
          first_name: fields.get('first_name').trim(),
          last_name: fields.get('last_name').trim(),
          email, password,
        });
        registered = true;
      }
      const account = await login(email, password, fields.has('remember_me'));
      if (account.role !== 'customer') setError('Sign in with a customer account to place an order.');
    } catch (failure) {
      if (registered) {
        setMode('login');
        setError('Account created. Sign in to continue checkout.');
      } else {
        setError(!creating && failure.status === 401 ? 'The email or password was not accepted.' : failure.message);
      }
    } finally {
      for (const input of form.querySelectorAll('input[type="password"]')) input.value = '';
      setBusy(false);
    }
  }

  return <form className="bag-account" key={mode} onSubmit={submit}>
    <fieldset disabled={busy || loading}>
      <legend>{creating ? 'Create account' : 'Sign in'}</legend>
      {creating && <div className="form-grid">
        <label>{t("First name", "Emri")}<input name="first_name" autoComplete="given-name" maxLength={100} required/></label>
        <label>{t("Last name", "Mbiemri")}<input name="last_name" autoComplete="family-name" maxLength={100} required/></label>
      </div>}
      <label>Email address<input name="email" type="email" autoComplete="email" maxLength={255}
        value={email} onChange={event => setEmail(event.target.value)} required/></label>
      <label>Password<input name="password" type="password" autoComplete={creating ? 'new-password' : 'current-password'}
        minLength={creating ? 12 : undefined} maxLength={128}
        aria-describedby={creating ? 'bag-password-hint' : undefined} required/></label>
      {creating && <p className="bag-account-hint" id="bag-password-hint">Use at least 12 characters.</p>}
      {creating && <label>Confirm password<input name="confirmation" type="password" autoComplete="new-password"
        minLength={12} maxLength={128} required/></label>}
      <label className="checkout-address-confirm">
        <input name="remember_me" type="checkbox"/> Keep me signed in for 7 days
      </label>
      {error && <p className="field-error" role="alert">{error}</p>}
      <button className="button primary full">{busy ? 'Please wait…' : creating ? 'Create account' : 'Sign in'}</button>
      <button type="button" className="text-link bag-account-switch" onClick={() => {
        setError('');
        setMode(creating ? 'login' : 'register');
      }}>{creating ? 'Already have an account? Sign in' : 'Create an account instead'}</button>
    </fieldset>
  </form>;
}

export function OrderSummary({ cart, children }) {
  const t = useTranslation();
  const quantity = cart.reduce((total, row) => total + row.quantity, 0);
  return <aside className="panel order-summary" aria-label={t("Bag summary", "Përmbledhja e shportës")}>
    <h2>{t("Bag summary", "Përmbledhja e shportës")}</h2>
    <div><span>{t("Items", "Artikuj")}</span><span>{quantity}</span></div>
    <div><span>{t("Subtotal", "Nëntotali")}</span><strong>{money(cartTotal(cart) / 100)}</strong></div>
    {children}
  </aside>;
}

export function Checkout({ inline = false }) {
  const { demo } = useApp();
  return demo ? <CheckoutPreview/> : <CustomerCheckout inline={inline}/>;
}

const carriers = { dhl:'DHL Express', posta_ks:'Posta e Kosovës', eds:'Express Postë e Shpejtë', albanian_courier:'Albanian Courier' };
const couriers = { lumi: 'Posta Lumi', mali: 'Posta Mali', ylli: 'Posta Ylli' };
const courierEstimates = { lumi: '1?2', mali: '2?3', ylli: '3?5' };
const addressFields = { address: '', city: '', postal_code: '', country: '' };
function googleMapsSearch(query) {
  return `https://www.google.com/maps/search/?${new URLSearchParams({ api: '1', query })}`;
}

function CustomerCheckout({ inline }) {
  const t = useTranslation();
  const { api, cart, setCart, user } = useApp();
  const [discount, setDiscount] = useState(() => pendingCheckout(user.user_id)?.discount || null);
  const [hasCarriers, setHasCarriers] = useState(false);
  useEffect(() => {
    if (import.meta.env?.DEV) api.carrierOptions?.().then(r => setHasCarriers(r.enabled === true)).catch(() => {});
  }, [api]);
  const [receipt, setReceipt] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [addressFieldsValue, setAddressFieldsValue] = useState(addressFields);
  const [phone, setPhone] = useState('');
  const [courier, setCourier] = useState('');
  const history = useResource('my/orders');
  const lastOrderId = history.data?.items?.[0]?.order_id;
  const { data: lastOrder } = useResource('my/orders', { id: lastOrderId, enabled: Boolean(lastOrderId) });
  const [addressConfirmed, setAddressConfirmed] = useState(false);
  const [checkoutCurrency,setCheckoutCurrency]=useState(() => pendingCheckout(user.user_id)?.currency || 'GBP');
  const [eurReview,setEurReview]=useState(null);
  const [houseNumber,setHouseNumber]=useState('');
  const bagKey=JSON.stringify(cart.map(row=>[row.product.product_id,row.quantity]));
  const [location, setLocation] = useState('');
  const [locationMessage, setLocationMessage] = useState('');
  const [locating, setLocating] = useState(false);
  const [catalogError, setCatalogError] = useState('');
  const [catalogAttempt, setCatalogAttempt] = useState(0);
  const [changes, setChanges] = useState([]);
  const [pending, setPending] = useState(() => pendingCheckout(user.user_id));
  const inFlight = useRef(false);
  const addressParts = Object.values(addressFieldsValue).map(value => value.trim());
  const addressLabel = [...addressParts, ...(checkoutCurrency==='EUR' && houseNumber.trim() ? ['House '+houseNumber.trim()] : [])].filter(Boolean).join(', ');
  const mapUrl = googleMapsSearch(location || addressLabel);
  const addressComplete = addressParts.every(Boolean) && (checkoutCurrency!=='EUR' || Boolean(houseNumber.trim()));
  const needsLivePrices = cart.some(row => row.preview);
  const hasInactiveItems = cart.some(row => !row.preview && row.product.is_active === false);

  useEffect(() => {
    if (!needsLivePrices) return;
    const controller = new AbortController();
    const previewRows = cart.filter(row => row.preview);
    setCatalogError('');
    Promise.all(previewRows.map(async ({ product, quantity }) => {
      const { items } = await api.list('public/products', { search: product.stock_code, signal: controller.signal });
      const match = items.find(item => item.stock_code === product.stock_code);
      if (!productCanBeOrdered(match) || quantity > orderQuantityLimit(match)) {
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

  function useLastDeliveryAddress() {
    const { address, city, postal_code, country, phone: savedPhone } = lastOrder;
    const savedHouse = lastOrder.delivery_address_details?.house_number || '';
    const suffix = ', House '+savedHouse;
    const street = savedHouse && address.endsWith(suffix) && checkoutCurrency==='EUR' ? address.slice(0,-suffix.length) : address;
    setAddressFieldsValue({ address:street, city, postal_code, country: checkoutCurrency==='EUR' ? 'Kosovo' : country });
    setHouseNumber(savedHouse);
    setPhone(savedPhone);
    setLocation('');
    setLocationMessage('');
    setAddressConfirmed(false);
  }

  useEffect(() => {
    if (!pending) return;
    const controller = new AbortController();
    setCart(current => current.length ? current : pending.cart);
    api.orderByRequest(pending.id, { signal: controller.signal }).then(order => {
      if (controller.signal.aborted) return;
      forgetCheckout(user.user_id);
      setPending(null);
      setReceipt(order);
      setCart([]);
    }).catch(() => {});
    return () => controller.abort();
  }, [api, pending, setCart, user.user_id]);

  function updateAddress(event) {
    const { name, value } = event.currentTarget;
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
    if (inFlight.current || locating || needsLivePrices || hasInactiveItems || !cart.length) return;
    if (!addressComplete || !addressConfirmed) {
      setError('Complete and confirm the delivery address to place your order.');
      return;
    }
    if (cart.length > 100) {
      setError('An order can contain up to 100 different products. Remove items from your bag.');
      return;
    }
    const fields = new FormData(event.currentTarget);
    const { first_name, last_name, courier, ...details } =
      Object.fromEntries(Array.from(fields, ([key, value]) => [key, value.trim()]));
    let items = cart.map(({ product, quantity }) => ({
      product_id: product.product_id, unit_price: product.current_price, quantity,
    }));
    const [latitude, longitude] = location ? location.split(',').map(Number) : [];
    const payload = { ...details, items, delivery: { first_name, last_name, courier },
      ...(location ? { location: { latitude, longitude } } : {}) };
    inFlight.current = true;
    setBusy(true);
    setError('');
    let attempt;
    let submitted = false;
    try {
      if (checkoutCurrency==='EUR') {
        if (eurReview?.key!==bagKey) {
          const quote=await api.eurQuote(items);
          setEurReview({key:bagKey,quote});
          return;
        }
        payload.items=eurReview.quote.items.map(({product_id,quantity,unit_price})=>({product_id,quantity,unit_price}));
        payload.currency='EUR';
        payload.address_details={municipality:details.city,house_number:houseNumber.trim()};
        payload.expected_delivery_fee=eurReview.quote.delivery_fee;
      }
      if (discount) payload.discount = discount;
      const fingerprint = await checkoutFingerprint(payload);
      const existing = pendingCheckout(user.user_id);
      if (existing && existing.fingerprint !== fingerprint) {
        setError('A previous submission is still pending. Check order history, or retry with the same bag and delivery details.');
        return;
      }
      attempt = existing || { fingerprint, id: crypto.randomUUID(), cart, discount, currency:checkoutCurrency };
      rememberCheckout(user.user_id, attempt);
      submitted = true;
      const result = await api.placeOrder({ ...payload, request_id: attempt.id });
      forgetCheckout(user.user_id);
      setPending(null);
      setReceipt({ ...result, recipient: `${first_name} ${last_name}`, addressLabel, mapUrl });
      setCart([]);
    } catch (failure) {
      if (submitted && [400, 409, 422].includes(failure.status)) {
        forgetCheckout(user.user_id);
        setPending(null);
        if (failure.status === 409 && checkoutCurrency==='EUR') {
          setEurReview(null);
          setError('EUR price or availability changed. Request a new quote.');
        } else if (failure.status === 409) {
          try {
            const quote = applyQuote(cart, await api.quoteOrder(items));
            setCart(quote.updated);
            setChanges(quote.changes);
            setError('Review the updated bag and total before placing your order again.');
          } catch {
            setError('Prices or availability changed. The bag could not be refreshed. Try again to refresh it.');
          }
        } else {
          setError(failure.message);
        }
      } else if (submitted) {
        setPending(attempt);
        setError('We could not confirm the submission. Retry with the same details or check order history before ordering again.');
      } else if (checkoutCurrency==='EUR' && !attempt) {
        setError(failure.message);
      } else {
        setError('Checkout could not save a retry reference in this browser. No order was sent.');
      }
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  if (receipt) return <section className={inline ? 'inline-checkout' : 'store-section'}>
    {inline ? <h2>Order placed</h2> : <PageHeading title={receipt.mapUrl ? "Order placed" : "Order confirmed"}/>}
    <section className="panel" role="status">
      <p>Order #{receipt.order_id}{receipt.customer_id && ` · Customer #${receipt.customer_id}`}</p>
      <p>Your order was saved. Open the order to see its current status.</p>
      <p><strong>{money(receipt.total,receipt.currency)} due on delivery</strong> · {receipt.payment_method === 'cash' ? 'Cash' : 'Card'}</p>
      {receipt.recipient && <p>{receipt.recipient}<br/>{receipt.addressLabel}</p>}
      {receipt.mapUrl && receipt.mapUrl.length <= 2048 && <a className="text-link" href={receipt.mapUrl} target="_blank" rel="noreferrer">
        <MapPin size={16}/> View delivery location in Google Maps
      </a>}
      {receipt.courier && <p>{carriers[receipt.courier] ? 'Courier' : 'Test courier'} · {carriers[receipt.courier] || couriers[receipt.courier]}</p>}
      <p><Link to={receipt.mapUrl ? `/store/orders/${receipt.order_id}` : `/store/order-history/${receipt.order_id}`}>{receipt.mapUrl ? "View order and status" : "View order receipt"}</Link></p>
      <Link to="/store/catalog">Continue shopping</Link>
    </section>
  </section>;

  const priceCheck = <>
    {hasInactiveItems && <p role="alert">Remove unavailable products from your bag to place an order.</p>}
    {needsLivePrices && !catalogError && <p role="status">Checking availability and live prices…</p>}
    {catalogError && <>
      <p role="alert">{catalogError}</p>
      <button className="button secondary" onClick={() => setCatalogAttempt(value => value + 1)}>Retry price check</button>
      {!inline && <p><Link to="/store/cart">Back to bag</Link></p>}
    </>}
  </>;

  return <section className={inline ? 'inline-checkout' : 'store-section'}>
    {inline ? <h2>{t("Checkout", "Vazhdo me porosinë")}</h2> : <PageHeading title={t("Checkout", "Vazhdo me porosinë")} description={`Customer #${user.user_id}`}/>}
    {pending && <p className="notice" role="status">An order submission is pending. <Link to="/store/order-history">Check order history</Link> or retry with the same details. <button type="button" onClick={() => setCart(pending.cart)}>Restore submitted bag</button></p>}
    {!cart.length && !changes.length ? <Empty title="Your bag is empty"><Link to="/store/catalog">Browse the collection</Link></Empty>
      : <div className={inline ? undefined : 'checkout-grid'}>
        <section className="panel">
          {inline && priceCheck}
          <label>Checkout currency<select value={checkoutCurrency} disabled={busy || Boolean(pending)}
            onChange={event=>{const currency=event.target.value;setCheckoutCurrency(currency);setEurReview(null);setDiscount(null);
              setAddressConfirmed(false); if(currency==='EUR')setAddressFieldsValue(current=>({...current,country:'Kosovo'}));}}>
            <option value="GBP">GBP</option><option value="EUR">EUR · Kosovo</option>
          </select></label>
          {checkoutCurrency==='EUR' && eurReview?.key===bagKey && <section className="notice" aria-label="EUR quote">
            {eurReview.quote.items.map(item=><p key={item.product_id}>{productName(cart.find(row=>row.product.product_id===item.product_id).product)}: {item.quantity} × {money(item.unit_price,'EUR')}
              {Number(item.regular_eur)>Number(item.unit_price) && <> · regular {money(item.regular_eur,'EUR')}</>}</p>)}
            <p>Delivery {money(eurReview.quote.delivery_fee,'EUR')}</p>
            <strong>{discount ? 'Before coupon' : 'Total'} {money(eurReview.quote.total,'EUR')}</strong>
          </section>}
          {import.meta.env?.DEV && !needsLivePrices && (checkoutCurrency==='GBP' || eurReview?.key===bagKey) &&
            <fieldset disabled={busy || Boolean(pending)}>
              <CouponInput discount={discount} onChange={setDiscount} cart={cart}
                quote={checkoutCurrency==='EUR' ? eurReview.quote : null}/>
            </fieldset>}
          <form onSubmit={submit} onChange={() => { if (error) setError(''); }}>
            <fieldset disabled={busy}>
              <legend>{t("Delivery details", "Të dhënat e dorëzimit")}</legend>
              {lastOrder && <button type="button" className="button secondary" onClick={useLastDeliveryAddress}>
                Use address from my last order
              </button>}
              <div className="form-grid">
                <label>{t("First name", "Emri")}<input name="first_name" autoComplete="shipping given-name" defaultValue={user.first_name} maxLength={100} required/></label>
                <label>{t("Last name", "Mbiemri")}<input name="last_name" autoComplete="shipping family-name" defaultValue={user.last_name} maxLength={100} required/></label>
              </div>
              <label>{t("Phone number", "Numri i telefonit")}<input name="phone" type="tel" autoComplete="shipping tel" value={phone} onChange={event => setPhone(event.target.value)} minLength={6} maxLength={31} pattern="\+?[0-9][0-9 .\(\)\-]{5,29}" required/></label>
              <label>{t("Street address", "Adresa")}<input name="address" autoComplete="shipping address-line1" value={addressFieldsValue.address} maxLength={200} required onChange={updateAddress}/></label>
              <div className="form-grid">
                 {checkoutCurrency==='EUR' ? <label>{t("Municipality", "Komuna")}<select name="city" value={addressFieldsValue.city} required onChange={updateAddress}>
                  <option value="">{t("Choose a municipality", "Zgjidh komunën")}</option>{municipalities.map(name=><option key={name}>{name}</option>)}
                </select></label> : <label>{t("City", "Qyteti")}<input name="city" autoComplete="shipping address-level2" value={addressFieldsValue.city} maxLength={200} required onChange={updateAddress}/></label>}
                <label>{t("Postal code", "Kodi postar")}<input name="postal_code" autoComplete="shipping postal-code" value={addressFieldsValue.postal_code} maxLength={200} required onChange={updateAddress}/></label>
              </div>
              <label>{t("Country", "Shteti")}<input name="country" readOnly={checkoutCurrency==='EUR'} autoComplete="shipping country-name" value={addressFieldsValue.country} maxLength={200} required onChange={updateAddress}/></label>
              {checkoutCurrency==='EUR' && <label>{t("House number", "Numri i shtëpisë")}<input value={houseNumber} maxLength={40} required onChange={event=>{setHouseNumber(event.target.value);setAddressConfirmed(false);}}/></label>}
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
              <label>{hasCarriers ? 'Delivery courier preference' : 'Delivery courier (test)'}<select name="courier" value={courier} onChange={event => setCourier(event.target.value)} required>
                <option value="" disabled>{t("Choose a courier", "Zgjidh kompaninë")}</option>
                {Object.entries(hasCarriers ? {...couriers, ...carriers} : couriers).map(([value, label]) => <option key={value} value={value}>{hasCarriers && couriers[value] ? label + ' (test)' : label}</option>)}
              </select></label>
              {courier && courierEstimates[courier] && <p role="status">Estimated delivery (demo): {courierEstimates[courier]} business days.</p>}
              <label>{t("Payment on delivery", "Pagesa në dorëzim")}<select name="payment_method" defaultValue="cash">
                <option value="cash">{t("Cash on delivery", "Me para në dorë")}</option>
                <option value="card">{t("Card on delivery", "Me kartë")}</option>
              </select></label>
              <button className="button primary full" disabled={locating || needsLivePrices || hasInactiveItems || !addressConfirmed || !cart.length}>{busy ? 'Working...' : checkoutCurrency==='EUR' && eurReview?.key!==bagKey ? 'Review EUR total' : t("Place order", "Konfirmo porosinë")}</button>
            </fieldset>
          </form>
          {error && <p className="field-error" role="alert">{error}</p>}
          {!!changes.length && <ul aria-label="Changes in your bag">
            {changes.map((change, index) => <li key={index}>{change.title} {change.removed
              ? 'was removed because it is unavailable.' : `changed from ${money(change.before)} to ${money(change.after)}.`}</li>)}
          </ul>}
          {!cart.length && <Link to="/store/catalog">Browse the collection</Link>}
        </section>
        {inline || checkoutCurrency==='EUR' ? priceCheck : <OrderSummary cart={cart}>{priceCheck}</OrderSummary>}
      </div>}
  </section>;
}

function CheckoutPreview() {
  const t = useTranslation();
  const { cart } = useApp();
  const [step,setStep] = useState(1);
  const [details,setDetails] = useState({firstName:'',lastName:'',email:'',address:'',city:'',postalCode:''});
  const [error,setError] = useState('');
  function update(event) {
    const {name,value} = event.target;
    setDetails(current => ({...current,[name]:value}));
  }
  function review(event) {
    event.preventDefault();
    if (Object.values(details).some(value => !value.trim())) {
      setError('Complete each preview field to review the delivery details.');
      return;
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(details.email.trim())) {
      setError('Enter a valid email address for this preview.');
      return;
    }
    setError('');
    setStep(2);
  }
  return <section className="store-section"><PageHeading eyebrow="REVIEW ONLY · NO ORDER SUBMISSION" title="Checkout preview" description="Try the demo checkout flow. Demo details stay in this page and no order is submitted."/>{!cart.length ? <Empty title="Your bag is empty"><Link to="/store/catalog">Browse the collection</Link></Empty> : <div className="checkout-grid"><section className="panel"><div className="stepper"><Badge tone={step===1 ? 'green' : ''}>1 · Details</Badge><span>—</span><Badge tone={step===2 ? 'green' : ''}>2 · Review</Badge></div>{step === 1 ? <form autoComplete="off" onSubmit={review}><h2>Delivery details preview</h2><div className="form-grid"><label>First name<input name="firstName" autoComplete="off" maxLength={100} required value={details.firstName} onChange={update}/></label><label>Last name<input name="lastName" autoComplete="off" maxLength={100} required value={details.lastName} onChange={update}/></label></div><label>Email<input name="email" type="email" autoComplete="off" maxLength={254} required value={details.email} onChange={update}/></label><label>Delivery address<input name="address" autoComplete="off" maxLength={250} required value={details.address} onChange={update}/></label><div className="form-grid"><label>City<input name="city" autoComplete="off" maxLength={100} required value={details.city} onChange={update}/></label><label>Postal code<input name="postalCode" autoComplete="off" maxLength={20} required value={details.postalCode} onChange={update}/></label></div>{error && <p role="alert" className="field-error">{error}</p>}<p className="notice">Preview only: these details are held in page memory, are not saved or sent, and cannot be used to place an order.</p><button type="submit" className="button secondary">Review delivery details</button><p><Link className="text-link" to="/login/customer" state={{checkout:true}}>Continue to live customer checkout</Link></p></form> : <><h2>Order review preview</h2><p>Your bag contains {cart.reduce((total,row) => total+row.quantity,0)} preview items. No order was created.</p><dl><dt>Recipient</dt><dd>{details.firstName} {details.lastName}</dd><dt>Email</dt><dd>{details.email}</dd><dt>Delivery address</dt><dd>{details.address}, {details.city} {details.postalCode}</dd></dl><p className="notice">This demo cannot place or confirm an order. Sign in to the live customer workspace and add live catalog products to place a real order.</p><Link className="button secondary" to="/login/customer" state={{checkout:true}}>Continue to live customer checkout</Link><p><button type="button" className="text-link" onClick={() => setStep(1)}>Back to edit details</button></p></>}</section><OrderSummary cart={cart}><button className="button primary full" disabled title="Order submission is disabled in demo mode">Place order — unavailable</button></OrderSummary></div>}</section>;
}
export function Account() {
  const t = useTranslation();
  const { user, demo, updateProfile } = useApp();
  const [error, setError] = useState('');
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  async function save(event) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    setError('');
    setSaved(false);
    setBusy(true);
    try {
      await updateProfile({
        first_name: fields.get('first_name').trim(),
        last_name: fields.get('last_name').trim(),
      });
      setSaved(true);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }
  return <section className="store-section">
    <PageHeading title="My Account" action={!demo && <Link className="button secondary" to="/store/account/support">Contact support</Link>}/>
    <div className="chart-grid">
      <section className="panel">
        <h2>Profile</h2>
        <p>{user.email}</p>
        {demo && <p>{user.first_name} {user.last_name} (Demo profile)</p>}
        {!demo && <form onSubmit={save}>
          <label>{t("First name", "Emri")}<input name="first_name" defaultValue={user.first_name} maxLength={100} required/></label>
          <label>{t("Last name", "Mbiemri")}<input name="last_name" defaultValue={user.last_name} maxLength={100} required/></label>
          <button className="button primary" disabled={busy}>Save profile</button>
          {saved && <p role="status">Profile saved.</p>}
          {error && <p role="alert">{error}</p>}
        </form>}
      </section>
      <section className="panel">
        <h2>Account settings</h2>
        <p><Link to="/store/orders">{t("My orders", "Porositë e mia")}</Link></p>{!demo && <p><Link to="/store/wishlist">{t("Wishlist", "Të preferuarat")}</Link> &middot; <Link to="/notification-settings">Notification preferences</Link></p>}{!demo && <p><Link to="/change-password">Change password</Link></p>}
        <p><Link to="/store/invoices">My invoices</Link></p>
      </section>
    </div>
  </section>;
}

export function Invoices() {
  const [page,setPage] = useState(1);
  const state = useResource('my/invoices',{page});
  const [selected,setSelected] = useState(null);
  // Own-invoice API is the only live customer data source. It has no detail route.
  return <section className="store-section"><PageHeading eyebrow="YOUR ACCOUNT" title="My invoices" description="Invoices returned for your authenticated identity. Historical invoices are not newly placed orders."/><p><Link to="/operational-invoices">Operational invoices</Link></p><ResourceState state={state}>{state.data?.items.length ? <section className="panel">{state.data.items.map(row => <div className="rank-row" key={row.invoice_id}><div><strong>{row.invoice_no}</strong><small>{row.invoice_date.slice(0,10)}</small></div><strong>{money(row.total)}</strong><button className="text-link" onClick={() => setSelected(row)}>View summary</button></div>)}<Pagination page={page} total={state.data.total} onPage={value => {setPage(value);setSelected(null);}}/></section> : <Empty title="No linked invoices">No customer link or historical invoices are available for this account.</Empty>}</ResourceState>{selected && <section className="panel"><h2>Invoice {selected.invoice_no}</h2><p>{selected.invoice_date.slice(0,10)} · {money(selected.total)}</p><p className="muted">The customer API does not expose an invoice-detail endpoint. No staff-only invoice request is made.</p><button onClick={() => setSelected(null)} className="text-link">Close summary</button></section>}</section>;
}

const nextStatuses = {
  pending: ['confirmed', 'cancelled'],
  confirmed: ['processing', 'cancelled'],
  processing: ['cancelled'],
  shipped: [],
  delivered: [],
  cancelled: [],
};
const statusLabel = status => status[0].toUpperCase() + status.slice(1);
const orderDate = value => new Date(value).toLocaleString();

export function Orders({ staff = false }) {
  const { api,demo } = useApp();
  return !demo && api.lifecycleList ? <LifecycleOrders staff={staff}/> : <LegacyOrders staff={staff}/>;
}

function LegacyOrders({ staff }) {
  const { api } = useApp();
  const [page, setPage] = useState(1);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState('');
  const [orderStatus, setOrderStatus] = useState('');
  const [ordering, setOrdering] = useState('order_id:desc');
  const [sort, direction] = ordering.split(':');
  const state = useResource(staff ? 'staff/orders' : 'my/orders', {
    page, ...(staff ? { orderStatus, sort, direction } : {}),
  });

  async function setStatus(id, status) {
    if (!status || busy) return;
    setBusy(id);
    setError('');
    try {
      await api.updateOrderStatus(id, status);
      if (orderStatus && status !== orderStatus && page > 1 && state.data?.items.length === 1) {
        setPage(page - 1);
      } else {
        state.retry();
      }
    } catch (failure) {
      setError(failure.status === 409 ? 'The order status changed. Reload the list before trying again.' : failure.message);
    } finally {
      setBusy(null);
    }
  }

  return <section className="store-section">
    <PageHeading title={staff ? 'Orders' : 'My orders'}/>
    {staff && <div className="catalog-toolbar">
      <select aria-label="Order status" value={orderStatus} onChange={event => {
        setOrderStatus(event.target.value);
        setPage(1);
      }}>
        <option value="">All order statuses</option>
        {Object.keys(nextStatuses).map(status => <option key={status} value={status}>{statusLabel(status)}</option>)}
      </select>
      <select aria-label="Sort all orders" value={ordering} onChange={event => {
        setOrdering(event.target.value);
        setPage(1);
      }}>
        <option value="order_id:desc">Newest orders first</option>
        <option value="created_at:asc">Oldest orders first</option>
        <option value="total:desc">Highest total first</option>
        <option value="total:asc">Lowest total first</option>
      </select>
    </div>}
    {error && <p className="field-error" role="alert">{error}</p>}
    <ResourceState state={state}>
      {state.data?.items.length ? <section className="panel">
        {state.data.items.map(order => <div className="rank-row order-history-row" key={order.order_id}>
          <div><strong>Order #{order.order_id}</strong><small>{orderDate(order.created_at)}</small></div>
          <Badge>{statusLabel(order.status)}</Badge>
          <strong>{money(order.total,order.currency)}</strong>
          {staff ? <div>
            <small>Customer #{order.user_id}</small>
            <Link to={`/app/orders/${order.order_id}`} aria-label={`View order ${order.order_id}`}>View order</Link>
            {!!nextStatuses[order.status].length && <form onSubmit={event => {
              event.preventDefault();
              setStatus(order.order_id, new FormData(event.currentTarget).get('status'));
            }}>
              <select name="status" defaultValue="" required aria-label={`New status for order ${order.order_id}`}>
                <option value="" disabled>Choose status</option>
                {nextStatuses[order.status].map(status => <option key={status} value={status}>{statusLabel(status)}</option>)}
              </select>
              <button className="button secondary" disabled={busy !== null}>Update</button>
            </form>}
          </div> : <Link to={`/store/orders/${order.order_id}`}>View order</Link>}
        </div>)}
        <Pagination page={page} total={state.data.total} onPage={setPage}/>
      </section> : <Empty title={orderStatus ? 'No orders match this status' : 'No orders yet'}/>}
    </ResourceState>
  </section>;
}

export function StaffOrders() {
  return <Orders staff/>;
}

function ReturnForm({ order, id }) {
  const { api } = useApp();
  const [product, setProduct] = useState(String(order.items[0]?.product_id ?? ''));
  const [quantity, setQuantity] = useState('1');
  const [restock, setRestock] = useState(false);
  const [status, setStatus] = useState('');
  const [busy, setBusy] = useState(false);
  const [recorded, setRecorded] = useState(false);
  const pending = useRef(null);
  const selected = order.items.find(item => String(item.product_id) === product);

  async function submit(event) {
    event.preventDefault();
    const payload = { product_id: Number(product), quantity: Number(quantity), restock };
    const key = JSON.stringify(payload);
    if (pending.current?.key !== key) pending.current = { key, id: crypto.randomUUID() };
    setBusy(true);
    setStatus('');
    try {
      await api.recordOrderReturn(id, { ...payload, request_id: pending.current.id });
      setRecorded(true);
      setStatus('Return received. Review the live order report for updated return totals.');
    } catch (error) {
      setStatus(error.status === 409 ? 'The return exceeds remaining delivered units or conflicts with a prior request.' : error.message);
    } finally { setBusy(false); }
  }

  return <form className="catalog-toolbar" onSubmit={submit}>
    <h2>Record received return</h2>
    <label>Product <select value={product} onChange={event => setProduct(event.target.value)} required>
      {order.items.map(item => <option key={item.product_id} value={item.product_id}>{productName(item)}</option>)}
    </select></label>
    <label>Units <input type="number" min="1" max={selected?.quantity} value={quantity} required
      onChange={event => setQuantity(event.target.value)}/></label>
    <label><input type="checkbox" checked={restock} onChange={event => setRestock(event.target.checked)}/> Return to available stock</label>
    {recorded ? <button className="button" type="button" onClick={() => {
      pending.current = null;
      setRecorded(false);
      setStatus('');
    }}>Record another return</button> : <button className="button primary" disabled={busy || !selected} type="submit">Record return</button>}
    {status && <p role="status">{status}</p>}
  </form>;
}
export function OrderDetails({ staff = false }) {
  const t = useTranslation();
  const { id } = useParams();
  const state = useResource(staff ? 'staff/orders' : 'my/orders', { id, poll:10000 });
  const order = state.data;
  const address = order && [order.address, order.city, order.postal_code, order.country].filter(Boolean).join(', ');
  const mapQuery = order?.delivery_latitude != null && order?.delivery_longitude != null
    ? `${order.delivery_latitude},${order.delivery_longitude}` : address;
  return <section className="store-section">
    <Link to={staff ? '/app/orders' : '/store/orders'}>{staff ? 'Back to orders' : 'Back to my orders'}</Link>
    <PageHeading title={`Order #${id}`}/>
    {order && <><OrderTracking id={id} estimateEditable={staff}/><LifecycleDetails id={id} staff={staff}/></>}
    <ResourceState state={state}>{order && <section className="panel">
      <p><Badge>{statusLabel(order.status)}</Badge> {orderDate(order.created_at)}</p>
      <h2>{t("Items", "Artikuj")}</h2>
      {order.items.map(item => <div className="rank-row" key={item.product_id}>
        <strong>{productName(item)}</strong>
        <span>{item.quantity} × {money(item.unit_price,order.currency)}</span>
      </div>)}
      <p><strong>Total {money(order.total,order.currency)}</strong></p>
      <p>{order.payment_method === 'cash' ? 'Cash' : 'Card'} on delivery</p>
      <h2>Delivery</h2>
      {order.recipient_first_name && <p>{order.recipient_first_name} {order.recipient_last_name}</p>}
      <p>{address || 'Delivery address unavailable'}</p>
      {order.phone && <p>{order.phone}</p>}
      {order.tracking_id && <p>DHL Express · {order.tracking_id}</p>}
      {order.courier && <p>Courier · {carriers[order.courier] || couriers[order.courier]}</p>}
      {mapQuery && <a href={googleMapsSearch(mapQuery)} target="_blank" rel="noreferrer">View delivery location in Google Maps</a>}
      {order.status !== 'pending' && <p><Link to={'/operational-invoices/'+id}>Operational invoice</Link></p>}
      {staff && ['confirmed','processing','shipped'].includes(order.status) && <AssignCourier id={id}/>}
      {staff && order.status === 'delivered' && <ReturnForm key={id} order={order} id={id}/>}
    </section>}</ResourceState>
  </section>;
}


export function Wishlist() {
  const t = useTranslation();
  const {api,cart,setCart,favorites}=useApp();
  const [before,setBefore]=useState('');
  const [result,setResult]=useState(null);
  const [message,setMessage]=useState('');
  useEffect(() => {
    const controller=new AbortController();
    setResult(null);
    api.wishlist(before,controller.signal).then(data=>{
      if (!controller.signal.aborted) setResult({data});
    }).catch(error=>{if (!controller.signal.aborted) setResult({error:error.message});});
    return ()=>controller.abort();
  },[api,before,favorites]);
  return <section className="store-section">
    <PageHeading title={t("Wishlist", "Të preferuarat")} action={<Link to="/store/cart">View bag</Link>}/>
    {!result && <p role="status">Loading wishlist...</p>}
    {result?.error && <p role="alert">{result.error}</p>}
    {message && <p role="status">{message}</p>}
    {result?.data?.items.length===0 && <Empty title="No saved products"><Link to="/store/catalog">Browse products</Link></Empty>}
    <div className="wishlist-grid">{result?.data?.items.map(product => {
      const available=productCanBeOrdered(product);
      return <article className="panel" key={product.product_id}>
        <h2>{product.description || product.stock_code}</h2>
        <CatalogPrice product={product}/>
        {product.saved_price != null && Number(product.saved_price)!==Number(product.current_price) &&
          <p>Price when saved: {money(product.saved_price)}</p>}
        <p>{!available ? 'Unavailable' : product.stock_quantity==null ? 'Stock checked at checkout' : product.stock_quantity+' in stock'}</p>
        <FavoriteButton product={product}/>
        <button className="button primary" disabled={!canAddToBag(product,cart,false)} onClick={()=>{
          addToBag(setCart,product,1,false,false);setMessage('Added to your bag.');
        }}>{t("Add to bag", "Shto në shportë")}</button>
      </article>;
    })}</div>
    {result?.data?.next && <button className="button secondary" onClick={()=>setBefore(result.data.next)}>More saved products</button>}
    {before && <button className="button secondary" onClick={()=>setBefore('')}>First page</button>}
  </section>;
}
