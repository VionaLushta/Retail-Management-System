import { Ratings, CouponInput } from '../components/StoreExtras';
import React, { useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import { ArrowRight, ArrowLeft, ShoppingBag, Plus, Minus, Trash2, ShieldCheck, MapPin, Package } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { useResource } from '../hooks/useResource';
import { Badge, Empty, PageHeading, Pagination, ProductArt, ResourceState } from '../components/UI';
import { money, cartTotal, cartCompatiblePrice, productCanBeOrdered, orderQuantityLimit } from '../services/policy';
import { SearchForm } from '../components/SearchAutocomplete';
import PaymentStatus from '../components/PaymentStatus';
import { provenance, productName } from '../services/product-images';
import { useTranslation } from '../components/Preferences';
export function StoreHome() {
  const t = useTranslation();
  return <><section className="store-hero"><div><div className="eyebrow">{t("THE EVERYDAY, RECONSIDERED", "NJË TJETËR PAMJE E PËRDITSHMËRISË")}</div><h1>{t("Little things.", "Gjëra të vogla.")}<br/><em>{t("Lasting impressions.", "Mbresa të paharrueshme.")}</em></h1><p>{t("Discover a considered collection of simple objects for the way you live, work and give.", "Zbulo produkte të zgjedhura me kujdes për shtëpi, punë dhe dhurata.")}</p><Link className="button primary" to="/store/catalog">{t("Explore the collection", "Shfleto koleksionin")} <ArrowRight size={18}/></Link></div><img className="store-hero-photo" src="/images/store-aisle.jpg" alt=""/></section><section className="store-promise"><span><Package size={20}/> {t("Thoughtfully presented", "Zgjedhur me kujdes")}</span><span><ShieldCheck size={20}/> {t("Pay on delivery", "Paguaj në dorëzim")}</span><span><ShoppingBag size={20}/> {t("Sign in at checkout", "Hyr për të porositur")}</span></section><Catalog featured/></>;
}
export function Wishlist() {
  const t = useTranslation();
  const { wishlist, toggleWishlist } = useApp();
  return <section className="store-section"><PageHeading title={t("Wishlist", "Të preferuarat")}/>
    {wishlist.length ? wishlist.map(({product}) => <div className="rank-row" key={product.product_id}>
      <ProductArt product={product} small index={product.product_id}/>
      <Link to={`/store/products/${product.product_id}`}>{productName(product)}</Link>
      <button className="text-link" onClick={() => toggleWishlist(product)}>{t("Remove", "Hiq")}</button>
    </div>) : <Empty title={t("Your wishlist is empty", "Nuk ke produkte të preferuara")}><Link to="/store/catalog">{t("Explore the collection", "Shfleto koleksionin")}</Link></Empty>}
  </section>;
}

export function Catalog({ featured = false }) {
  const t = useTranslation();
  const { user, loading } = useApp();
  const navigate = useNavigate();
  const { state: locationState } = useLocation();
  const [page,setPage] = useState(1);
  const [search,setSearch] = useState(locationState?.catalogSearch || '');
  const [query,setQuery] = useState(locationState?.catalogSearch || '');
  const [availableOnly, setAvailableOnly] = useState(true);
  const [filters, setFilters] = useState({});
  const [filterError, setFilterError] = useState('');
  const [sort,setSort] = useState('default');
  const resource = user?.role === 'customer' ? 'catalog/products' : 'public/products';
  const state = useResource(resource, { page, search, availableOnly, ...filters, enabled: !loading });
  function applySearch(term) {
    if (featured) navigate('/store/catalog', { state: { catalogSearch: term } });
    else { setSearch(term); setPage(1); }
  }
  let rows = [...(state.data?.items || [])];
  if (sort !== 'default') rows.sort((a,b) => sort === 'name' ? (productName(a) || '').localeCompare(productName(b) || '') : (Number(a.current_price)-Number(b.current_price)) * (sort === 'high' ? -1 : 1));
  if (featured) rows = rows.slice(0,4);
  return <section className="store-section"><PageHeading eyebrow={featured ? t('A FEW GOOD FINDS', 'PRODUKTE TË ZGJEDHURA') : t('THE COLLECTION', 'KOLEKSIONI')} title={featured ? t('Made for the everyday', 'Për çdo ditë') : t('Find your next favourite', 'Gjej produktin tënd të preferuar')} description={t("All prices in GBP.", "Të gjitha çmimet janë në GBP.")} action={featured && <Link className="text-link" to="/store/catalog">{t("View all", "Shiko të gjitha")} {state.data?.total?.toLocaleString() || ''} {t('products', 'produktet')} <ArrowRight size={16}/></Link>}/><><div className="catalog-toolbar"><SearchForm resource={resource} label={t("Search collection", "Kërko në koleksion")} placeholder={t("Search product name, SKU or ID", "Kërko sipas emrit, SKU ose ID")}
    value={query} onChange={setQuery} onViewAll={applySearch} availableOnly={availableOnly} {...filters}
    onSelect={row => navigate('/store/products/' + row.product_id)}/><select aria-label="Sort products on current page" value={sort} onChange={e => setSort(e.target.value)}><option value="default">{t("Featured first", "Të përzgjedhurat së pari")}</option><option value="low">{t("Price: low to high", "Çmimi në rritje")}</option><option value="high">{t("Price: high to low", "Çmimi në zbritje")}</option><option value="name">{t("Name", "Emri")}</option></select><label className="catalog-availability"><input type="checkbox" checked={availableOnly} onChange={event => { setAvailableOnly(event.target.checked); setPage(1); }}/> {t("Available to order", "Në dispozicion për porosi")}</label></div>
    {!featured && <form className="shop-filters" onSubmit={event => {
      event.preventDefault();
      const fields = Object.fromEntries(new FormData(event.currentTarget));
      if (fields.maxPrice && Number(fields.minPrice) > Number(fields.maxPrice)) {
        setFilterError('Minimum price exceeds maximum price.'); return;
      }
      setFilterError(''); setFilters(fields); setPage(1);
    }} onReset={() => { setFilters({}); setFilterError(''); setPage(1); }}>
      <label>{t("Category", "Kategoria")}<select name="category">
        <option value="">{t("All categories", "Të gjitha kategoritë")}</option>
        <option value="lighting">{t("Lighting", "Ndriçim")}</option><option value="kitchen">{t("Kitchen", "Kuzhinë")}</option>
        <option value="decor">{t("Home decor", "Dekor")}</option><option value="accessories">{t("Accessories", "Aksesorë")}</option>
        <option value="other">{t("Other", "Të tjera")}</option>
      </select></label>
      <label>Min GBP<input type="number" min="0" step="0.01" name="minPrice"/></label>
      <label>Max GBP<input type="number" min="0" step="0.01" name="maxPrice"/></label>
      <button className="button secondary">{t("Apply filters", "Apliko filtrat")}</button>
      <button className="text-link" type="reset">{t("Reset filters", "Pastro filtrat")}</button>
      {filterError && <span role="alert">{filterError}</span>}
    </form>}
    <p className="table-note">{t("Sorting applies to this page. Images are illustrative.", "Renditja vlen për këtë faqe. Imazhet janë ilustruese.")}</p><ResourceState state={state}>{rows.length ? <div className="product-grid">{rows.map(row => <Link className="product-card" key={row.product_id} to={`/store/products/${row.product_id}`}><ProductArt product={row} index={row.product_id}/><div className="product-card-info"><div><small>{row.stock_code}</small><h3>{productName(row) || 'Description not provided'}</h3></div><strong>{money(row.current_price)}</strong></div><span className="product-view">{t("Discover product", "Shiko produktin")} <ArrowUpRightIcon/></span></Link>)}</div> : <Empty title={t("No products found", "Nuk u gjet asnjë produkt")}/>}{!featured && <Pagination page={page} total={state.data?.total || 0} onPage={setPage}/>}</ResourceState></></section>;
}
function ArrowUpRightIcon() { return <ArrowRight size={15} className="diagonal-arrow"/>; }
export function StoreProduct() {
  const t = useTranslation();
  const { id } = useParams();
  const { setCart, user, loading, wishlist, toggleWishlist } = useApp();
  const state = useResource(user?.role === 'customer' ? 'catalog/products' : 'public/products',{id,enabled: !loading});
  const [quantity,setQuantity] = useState(1);
  const [notice,setNotice] = useState('');
  function add(product) {
    if (!productCanBeOrdered(product)) return;
    const limit = orderQuantityLimit(product);
    setCart(current => {
      const existing = current.find(row => row.product.product_id === product.product_id);
      return existing ? current.map(row => row === existing ? {...row,quantity:Math.min(limit,row.quantity+quantity),product} : row) : [...current,{product,quantity:Math.min(limit,quantity)}];
    });
    setNotice('Added to your shopping bag.');
  }
  return <section className="store-section"><Link className="back-link" to="/store/catalog"><ArrowLeft size={16}/> {t("The collection", "Koleksioni")}</Link><ResourceState state={state}>{state.data && <div className="product-detail"><ProductArt product={state.data} index={state.data.product_id}/><div><h1>{productName(state.data)}</h1><p className="product-price">{money(state.data.current_price)}</p><p className="muted">Stock code {state.data.stock_code}. Prices are confirmed at checkout. {!cartCompatiblePrice(state.data.current_price) && 'A valid price is required to add this product to the bag.'}</p><dl className="product-provenance"><dt>Source</dt><dd>{provenance.source}</dd><dt>Country of manufacture</dt><dd>{provenance.origin}</dd></dl><p className="muted">{provenance.countryNote}</p>{state.data.stock_quantity != null && <p>{state.data.stock_quantity > 0 ? `${state.data.stock_quantity} in stock` : 'Out of stock'}</p>}<label>{t("Quantity", "Sasia")}<input aria-label={t("Quantity", "Sasia")} type="number" min="1" max={Math.max(1, orderQuantityLimit(state.data))} value={Math.min(quantity, Math.max(1, orderQuantityLimit(state.data)))} disabled={!productCanBeOrdered(state.data)} onChange={e => setQuantity(Math.min(orderQuantityLimit(state.data),Math.max(1,Math.trunc(Number(e.target.value))||1)))}/></label><button className="button primary full" disabled={!productCanBeOrdered(state.data)} onClick={() => add(state.data)}><ShoppingBag size={18}/> {t("Add to bag", "Shto në shportë")}</button>
    <button className="button secondary full" onClick={() => toggleWishlist(state.data)}>
      {wishlist.some(item => item.product.product_id === state.data.product_id) ? 'Remove from wishlist' : 'Save to wishlist'}
    </button>{!productCanBeOrdered(state.data) && <p className="notice">This product is unavailable to order.</p>}{notice && <p className="success-box" role="status">{notice} <Link to="/store/cart">View bag</Link></p>}<Ratings key={id} id={id}/></div></div>}</ResourceState></section>;
}
export function Cart() {
  const t = useTranslation();
  const { cart, setCart, user } = useApp();
  const { state } = useLocation();
  const [reviewing, setReviewing] = useState(state?.reviewCheckout === true);
  const showCheckout = reviewing && user?.role === 'customer';

  function update(id, quantity) {
    setCart(items => items.map(row => row.product.product_id === id ? { ...row, quantity } : row));
  }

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
        {!showCheckout && (user?.role === 'customer'
          ? <button className="button primary full" onClick={() => setReviewing(true)}>
            {t('Review checkout', 'Kontrollo porosinë')} <ArrowRight size={17}/>
          </button>
          : <Link className="button primary full" to="/login" state={{ checkout: true }}>
            {t('Checkout', 'Vazhdo me porosinë')} <ArrowRight size={17}/>
          </Link>)}
      </OrderSummary>}
      {showCheckout && <Checkout inline/>}
      </div>
    </div>
  </section>;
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

const couriers = { dhl: 'DHL Express', posta_ks: 'Posta e Kosovës', eds: 'Express Postë e Shpejtë', albanian_courier: 'Albanian Courier' };
const addressFields = { address: '', city: '', postal_code: '', country: '' };
function googleMapsSearch(query) {
  return `https://www.google.com/maps/search/?${new URLSearchParams({ api: '1', query })}`;
}

export function Checkout({ inline = false }) {
  const t = useTranslation();
  const { api, cart, setCart, user } = useApp();
  const [discount, setDiscount] = useState(null);
  const [receipt, setReceipt] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [addressFieldsValue, setAddressFieldsValue] = useState(addressFields);
  const [addressConfirmed, setAddressConfirmed] = useState(false);
  const [location, setLocation] = useState('');
  const [locationMessage, setLocationMessage] = useState('');
  const [locating, setLocating] = useState(false);
  const [catalogError, setCatalogError] = useState('');
  const [catalogAttempt, setCatalogAttempt] = useState(0);
  const submission = useRef(null);
  const inFlight = useRef(false);
  const addressParts = Object.values(addressFieldsValue).map(value => value.trim());
  const addressLabel = addressParts.filter(Boolean).join(', ');
  const mapUrl = googleMapsSearch(location || addressLabel);
  const addressComplete = addressParts.every(Boolean);
  const needsLivePrices = cart.some(row => row.preview);

  useEffect(() => {
    if (!needsLivePrices) return;
    const controller = new AbortController();
    const previewRows = cart.filter(row => row.preview);
    setCatalogError('');
    Promise.all(previewRows.map(async ({ product, quantity }) => {
      const match = await api.detail('catalog/products', product.product_id, { signal: controller.signal });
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
    if (inFlight.current || locating || needsLivePrices) return;
    if (!addressComplete || !addressConfirmed) {
      setError('Complete and confirm the delivery address to place your order.');
      return;
    }
    const fields = new FormData(event.currentTarget);
    const { first_name, last_name, courier, ...details } =
      Object.fromEntries(Array.from(fields, ([key, value]) => [key, value.trim()]));
    const items = cart.map(({ product, quantity }) => ({
      product_id: product.product_id, unit_price: product.current_price, quantity,
    }));
    const [latitude, longitude] = location ? location.split(',').map(Number) : [];
    const payload = { ...details, items, ...(discount ? { discount } : {}), delivery: { first_name, last_name, courier },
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
      setReceipt({ ...result, recipient: `${first_name} ${last_name}`, addressLabel, mapUrl });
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

  if (receipt) return <section className={inline ? 'inline-checkout' : 'store-section'}>
    {inline ? <h2>Order placed</h2> : <PageHeading title="Order placed"/>}
    <section className="panel" role="status">
      <p>Order #{receipt.order_id} · Customer #{receipt.customer_id}</p>
      <p>Your order was saved. Open the order to see its current status.</p>
      <p><strong>{money(receipt.total)} due on delivery</strong> · {receipt.payment_method === 'cash' ? 'Cash' : 'Card'}</p>
      <p>{receipt.recipient}<br/>{receipt.addressLabel}</p>
      {receipt.mapUrl.length <= 2048 && <a className="text-link" href={receipt.mapUrl} target="_blank" rel="noreferrer">
        <MapPin size={16}/> View delivery location in Google Maps
      </a>}
      {receipt.courier && <p>Courier · {couriers[receipt.courier]}</p>}
      <p><Link to={`/store/orders/${receipt.order_id}`}>View order and status</Link></p>
      <Link to="/store/catalog">Continue shopping</Link>
    </section>
  </section>;

  const priceCheck = <>
    {needsLivePrices && !catalogError && <p role="status">Checking availability and live prices…</p>}
    {catalogError && <>
      <p role="alert">{catalogError}</p>
      <button className="button secondary" onClick={() => setCatalogAttempt(value => value + 1)}>Retry price check</button>
      {!inline && <p><Link to="/store/cart">Back to bag</Link></p>}
    </>}
  </>;

  return <section className={inline ? 'inline-checkout' : 'store-section'}>
    {inline ? <h2>Checkout</h2> : <PageHeading title="Checkout" description={`Customer #${user.user_id}`}/>}
    {!cart.length ? <Empty title="Your bag is empty"><Link to="/store/catalog">Browse the collection</Link></Empty>
      : <div className={inline ? undefined : 'checkout-grid'}>
        <section className="panel">
          {inline && priceCheck}
          {!needsLivePrices && <CouponInput cart={cart} discount={discount} onChange={setDiscount}/>}
          <form onSubmit={submit} onChange={() => { if (error) setError(''); }}>
            <fieldset disabled={busy}>
              <legend>{t("Delivery details", "Të dhënat e dorëzimit")}</legend>
              <div className="form-grid">
                <label>{t("First name", "Emri")}<input name="first_name" autoComplete="shipping given-name" defaultValue={user.first_name} maxLength={100} required/></label>
                <label>{t("Last name", "Mbiemri")}<input name="last_name" autoComplete="shipping family-name" defaultValue={user.last_name} maxLength={100} required/></label>
              </div>
              <label>{t("Phone number", "Numri i telefonit")}<input name="phone" type="tel" autoComplete="shipping tel" minLength={6} maxLength={31} required/></label>
              <label>{t("Street address", "Adresa")}<input name="address" autoComplete="shipping address-line1" value={addressFieldsValue.address} maxLength={200} required onChange={updateAddress}/></label>
              <div className="form-grid">
                <label>{t("City", "Qyteti")}<input name="city" autoComplete="shipping address-level2" value={addressFieldsValue.city} maxLength={200} required onChange={updateAddress}/></label>
                <label>{t("Postal code", "Kodi postar")}<input name="postal_code" autoComplete="shipping postal-code" value={addressFieldsValue.postal_code} maxLength={200} required onChange={updateAddress}/></label>
              </div>
              <label>{t("Country", "Shteti")}<input name="country" autoComplete="shipping country-name" value={addressFieldsValue.country} maxLength={200} required onChange={updateAddress}/></label>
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
              <small>Carrier requests are subject to availability. Staff arrange shipping manually unless DHL automation is configured.</small>
              <label>{t("Delivery courier", "Kompania e transportit")}<select name="courier" defaultValue="" required>
                <option value="" disabled>{t("Choose a courier", "Zgjidh kompaninë")}</option>
                {Object.entries(couriers).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select></label>
              <label>{t("Payment on delivery", "Pagesa në dorëzim")}<select name="payment_method" defaultValue="cash">
                <option value="cash">{t("Cash on delivery", "Me para në dorë")}</option>
                <option value="card">{t("Card on delivery", "Me kartë")}</option>
              </select></label>
              <button className="button primary full" disabled={locating || needsLivePrices || !addressConfirmed}>{busy ? 'Placing order…' : t('Place order', 'Konfirmo porosinë')}</button>
            </fieldset>
          </form>
          {error && <p className="field-error" role="alert">{error}</p>}
        </section>
        {!inline && <OrderSummary cart={cart}>{priceCheck}</OrderSummary>}
      </div>}
  </section>;
}

export function Account() {
  const t = useTranslation();
  const { user, updateProfile } = useApp();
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
    <PageHeading title="My Account"/>
    <div className="chart-grid">
      <section className="panel">
        <h2>Profile</h2>
        <p>{user.email}</p>
        <form onSubmit={save}>
          <label>{t("First name", "Emri")}<input name="first_name" defaultValue={user.first_name} maxLength={100} required/></label>
          <label>{t("Last name", "Mbiemri")}<input name="last_name" defaultValue={user.last_name} maxLength={100} required/></label>
          <button className="button primary" disabled={busy}>Save profile</button>
          {saved && <p role="status">Profile saved.</p>}
          {error && <p role="alert">{error}</p>}
        </form>
      </section>
      <section className="panel">
        <h2>Account settings</h2>
        <p><Link to="/store/orders">My orders</Link></p><p><Link to="/change-password">Change password</Link></p>
        <p><Link to="/store/invoices">My invoices</Link></p>
      </section>
    </div>
  </section>;
}

export function Invoices() {
  const [page,setPage] = useState(1);
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  const state = useResource('my/invoices', { page, search });
  const [selected,setSelected] = useState(null);
  // Own-invoice API is the only live customer data source. It has no detail route.
  return <section className="store-section"><PageHeading eyebrow="YOUR ACCOUNT" title="My invoices" description="Invoices returned for your authenticated identity. New orders appear here once invoicing is enabled."/>
    <div className="catalog-toolbar">
      <SearchForm resource="my/invoices" label="Search my invoices" placeholder="Search invoice number or ID"
        value={query} onChange={setQuery} onViewAll={term => { setSearch(term); setPage(1); setSelected(null); }}
        onSelect={setSelected}/>
    </div><ResourceState state={state}>{state.data?.items.length ? <section className="panel">{state.data.items.map(row => <div className="rank-row" key={row.invoice_id}><div><strong>{row.invoice_no}</strong><small>{row.invoice_date.slice(0,10)}</small><PaymentStatus invoice={row}/></div><strong>{money(row.total)}</strong><button className="text-link" onClick={() => setSelected(row)}>View summary</button></div>)}<Pagination page={page} total={state.data.total} onPage={value => {setPage(value);setSelected(null);}}/></section> : <Empty title={search ? 'No matching invoices' : 'No linked invoices'}>{search ? 'Try a different invoice number or ID.' : 'No customer link or historical invoices are available for this account.'}</Empty>}</ResourceState>{selected && <section className="panel"><h2>Invoice {selected.invoice_no}</h2><p>{selected.invoice_date.slice(0,10)} · {money(selected.total)}</p><p>Payment status <PaymentStatus invoice={selected}/></p><p><a className="button secondary" href={`/api/my/invoices/${selected.invoice_id}/pdf`} download>Download PDF</a></p><button onClick={() => setSelected(null)} className="text-link">Close summary</button></section>}</section>;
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

export function Orders({ staff = false }) {
  const { api } = useApp();
  const navigate = useNavigate();
  const [page, setPage] = useState(1);
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState('');
  const initialStatus = useLocation().state?.status;
  const [orderStatus, setOrderStatus] = useState(staff ? initialStatus || '' : '');
  const [ordering, setOrdering] = useState('order_id:desc');
  const [sort, direction] = ordering.split(':');
  const resource = staff ? 'staff/orders' : 'my/orders';
  const state = useResource(resource, {
    page, search, ...(staff ? { orderStatus, sort, direction } : {}),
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
    <div className="catalog-toolbar">
      <SearchForm resource={resource} label={staff ? 'Search orders' : 'Search my orders'}
        placeholder={staff ? 'Search order ID, customer ID or status' : 'Search order ID or status'}
        value={query} onChange={setQuery} orderStatus={staff ? orderStatus : undefined}
        onViewAll={term => { setSearch(term); setPage(1); }}
        onSelect={row => navigate((staff ? '/app' : '/store') + '/orders/' + row.order_id)}/>
      {staff && <><select aria-label="Order status" value={orderStatus} onChange={event => {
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
      </select></>}
    </div>
    {error && <p className="field-error" role="alert">{error}</p>}
    <ResourceState state={state}>
      {state.data?.items.length ? <section className="panel">
        {state.data.items.map(order => <div className="rank-row order-history-row" key={order.order_id}>
          <div><strong>Order #{order.order_id}</strong><small>{orderDate(order.created_at)}</small></div>
          <Badge>{statusLabel(order.status)}</Badge>
          <strong>{money(order.total)}</strong>
          {staff ? <div>
            <small>Customer #{order.user_id}</small>
            <Link to={`/app/orders/${order.order_id}`} aria-label={`View order ${order.order_id}`}>View order</Link>
            {!order.carrier_managed && !!nextStatuses[order.status].length && <form onSubmit={event => {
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
      </section> : <Empty title={orderStatus || search ? 'No matching orders' : 'No orders yet'}/>}
    </ResourceState>
  </section>;
}

export function StaffOrders() {
  return <Orders staff/>;
}

export function OrderDetails({ staff = false }) {
  const t = useTranslation();
  const { id } = useParams();
  const state = useResource(staff ? 'staff/orders' : 'my/orders', { id });
  const order = state.data;
  async function dispatch(event) {
    event.preventDefault();
    if (pending || !window.confirm('Create a real DHL Express shipment? Charges may apply.')) return;
    const values = Object.fromEntries(new FormData(event.currentTarget));
    setPending(true);
    try {
      await api.dispatchOrder(id, { ...values, planned: new Date(values.planned).toISOString() });
      setMessage('Queued for DHL Express.');
      state.retry();
    } catch (error) {
      setMessage(error.message);
    } finally { setPending(false); }
  }
  const { api } = useApp();
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState('');
  async function act(collect) {
    if (pending || !window.confirm(collect ? `Confirm receipt of ${money(order.total)} for order #${id}?` : `Cancel order #${id}?`)) return;
    setPending(true);
    try {
      if (collect) await api.collectPayment(id);
      else await api.cancelOrder(id);
      setMessage(collect ? 'Payment recorded.' : 'Order cancelled.');
      state.retry();
    } catch (error) {
      setMessage(error.status === 409 ? 'This action is no longer available. Refresh the order.' : error.message);
    } finally { setPending(false); }
  }
  const address = order && [order.address, order.city, order.postal_code, order.country].filter(Boolean).join(', ');
  const mapQuery = order?.delivery_latitude != null && order?.delivery_longitude != null
    ? `${order.delivery_latitude},${order.delivery_longitude}` : address;
  return <section className="store-section">
    <Link to={staff ? '/app/orders' : '/store/orders'}>{staff ? 'Back to orders' : 'Back to my orders'}</Link>
    <PageHeading title={`Order #${id}`}/>
    <ResourceState state={state}>{order && <section className="panel">
      <p><Badge>{statusLabel(order.status)}</Badge> {orderDate(order.created_at)}</p>
      {order.status !== 'cancelled' && <ol className="delivery-steps" aria-label="Order progress">
        {Object.keys(nextStatuses).slice(0,5).map((step, index) =>
          <li key={step} className={index <= Object.keys(nextStatuses).indexOf(order.status) ? 'reached' : ''}
            aria-current={step === order.status ? 'step' : undefined}>{statusLabel(step)}</li>)}
      </ol>}
      {!staff && order.status === 'pending' && <button disabled={pending} className="button secondary" onClick={() => act(false)}>Cancel order</button>}
      {staff && order.status === 'delivered' && order.payment_status === 'pending' &&
        <button className="button primary" disabled={pending} onClick={() => act(true)}>Confirm payment received</button>}
      {order.invoice_id && <p>Invoice WEB-{order.order_id} <PaymentStatus invoice={order}/> <a className="text-link"
        href={`/api/${staff ? '' : 'my/'}invoices/${order.invoice_id}/pdf`} download>Download PDF</a></p>}
      {message && <p role="status">{message}</p>}
      <h2>{t("Items", "Artikuj")}</h2>
      {order.items.map(item => <div className="rank-row" key={item.product_id}>
        <strong>{productName(item)}</strong>
        <span>{item.quantity} × {money(item.unit_price)}</span>
      </div>)}
      <p><strong>Total {money(order.total)}</strong></p>
      <p>{order.payment_method === 'cash' ? 'Cash' : 'Card'} on delivery</p>
      <h2>Delivery</h2>
      {order.recipient_first_name && <p>{order.recipient_first_name} {order.recipient_last_name}</p>}
      <p>{address || 'Delivery address unavailable'}</p>
      {order.phone && <p>{order.phone}</p>}
      {order.tracking_id && <p>DHL Express tracking ID · <strong>{order.tracking_id}</strong></p>}
      {order.carrier_managed && !order.tracking_id && <p>Awaiting DHL confirmation</p>}
      {order.courier && <p>Courier · {couriers[order.courier]}</p>}
      {staff && order.can_dispatch && <form onSubmit={dispatch}>
        <h3>DHL Express · Domestic shipment</h3>
        <label>Package contents<input name="description" required maxLength={70}/></label>
        <label>Weight (kg)<input type="number" name="weight" step="0.001" min="0.001" required/></label>
        {['length', 'width', 'height'].map(key => <label key={key}>{key} (cm)
          <input type="number" name={key} min="1" required/></label>)}
        <label>Shipping time (local)<input type="datetime-local" name="planned" required/></label>
        <button className="button primary" disabled={pending}>Create real DHL shipment</button>
      </form>}
      {mapQuery && <a href={googleMapsSearch(mapQuery)} target="_blank" rel="noreferrer">View delivery location in Google Maps</a>}
    </section>}</ResourceState>
  </section>;
}
