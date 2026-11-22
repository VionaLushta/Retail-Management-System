import React, { useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowRight, ArrowLeft, ShoppingBag, Plus, Minus, Trash2, ShieldCheck, MapPin, Package, Search } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { useResource } from '../hooks/useResource';
import { Badge, Empty, PageHeading, Pagination, ProductArt, ResourceState } from '../components/UI';
import { money, cartTotal, unavailable, cartCompatiblePrice } from '../services/policy';
import { provenance } from '../services/product-images';
export function StoreHome() {
  const { demo } = useApp();
  return <><section className="store-hero"><div><div className="eyebrow">THE EVERYDAY, RECONSIDERED</div><h1>Little things.<br/><em>Lasting impressions.</em></h1><p>Discover a considered collection of simple objects for the way you live, work and give.</p><Link className="button primary" to="/store/catalog">Explore the collection <ArrowRight size={18}/></Link>{demo && <span className="hero-note">Preview catalog</span>}</div><div className="hero-composition" role="img" aria-label="Abstract product illustration, not a product photograph"><div className="hero-circle"/><div className="hero-vase"/><div className="hero-bowl"/><div className="hero-card">THE DAILY EDIT<small>Objects with a little more intention.</small></div></div></section><section className="store-promise"><span><Package size={20}/> Thoughtfully presented</span><span><ShieldCheck size={20}/> Transparent catalog experience</span><span><ShoppingBag size={20}/> Your bag, in your browser memory</span></section><Catalog featured/></>;
}
export function Catalog({ featured = false }) {
  const { demo } = useApp();
  const [page,setPage] = useState(1);
  const [search,setSearch] = useState('');
  const [query,setQuery] = useState('');
  const [sort,setSort] = useState('default');
  const state = useResource('catalog/products',{ page,search });
  let rows = [...(state.data?.items || [])];
  if (sort !== 'default') rows.sort((a,b) => sort === 'name' ? (a.description || '').localeCompare(b.description || '') : (Number(a.current_price)-Number(b.current_price)) * (sort === 'high' ? -1 : 1));
  if (featured) rows = rows.slice(0,4);
  return <section className="store-section"><PageHeading eyebrow={featured ? 'A FEW GOOD FINDS' : 'THE COLLECTION'} title={featured ? 'Made for the everyday' : 'Find your next favourite'} description={demo ? 'Complete Online Retail source catalog - historical prices - GBP' : 'Database catalog - API prices in GBP - AI illustrations where available'} action={featured && <Link className="text-link" to="/store/catalog">View all {state.data?.total?.toLocaleString() || ''} products <ArrowRight size={16}/></Link>}/><><div className="catalog-toolbar"><form className="search-field" onSubmit={e => { e.preventDefault(); setSearch(query); setPage(1); }}><Search size={17}/><input aria-label="Search collection" placeholder="Find something lovely…" value={query} onChange={e => setQuery(e.target.value)}/><button>Search</button></form><select aria-label="Sort products on current page" value={sort} onChange={e => setSort(e.target.value)}><option value="default">Source catalog order</option><option value="low">Price: low to high</option><option value="high">Price: high to low</option><option value="name">Name</option></select></div><p className="table-note">Sorting applies to the displayed page. Product origin and stock quantities are not supplied by the source. Images are illustrative, not verified product photos.</p><ResourceState state={state}>{rows.length ? <div className="product-grid">{rows.map(row => <Link className="product-card" key={row.product_id} to={`/store/products/${row.product_id}`}><ProductArt product={row} index={row.product_id}/><div className="product-card-info"><div><small>{row.stock_code}</small><h3>{row.description || 'Description not provided'}</h3></div><strong>{money(row.current_price)}</strong></div><span className="product-view">Discover product <ArrowUpRightIcon/></span></Link>)}</div> : <Empty title="No products found"/>}{!featured && <Pagination page={page} total={state.data?.total || 0} onPage={setPage}/>}</ResourceState></></section>;
}
function ArrowUpRightIcon() { return <ArrowRight size={15} className="diagonal-arrow"/>; }
export function StoreProduct() {
  const { id } = useParams();
  const { demo, setCart } = useApp();
  const state = useResource('catalog/products',{id});
  const [quantity,setQuantity] = useState(1);
  const [notice,setNotice] = useState('');
  function add(product) {
    setCart(current => {
      const existing = current.find(row => row.product.product_id === product.product_id);
      return existing ? current.map(row => row === existing ? {...row,quantity:Math.min(99,row.quantity+quantity)} : row) : [...current,{product,quantity}];
    });
    setNotice(demo ? 'Added to the preview bag.' : 'Added to your shopping bag.');
  }
  return <section className="store-section"><Link className="back-link" to="/store/catalog"><ArrowLeft size={16}/> The collection</Link><ResourceState state={state}>{state.data && <div className="product-detail"><ProductArt product={state.data} index={state.data.product_id}/><div><Badge>{demo ? 'SOURCE CATALOG - PREVIEW' : 'DATABASE PRODUCT'}</Badge><h1>{state.data.description || state.data.stock_code}</h1><p className="product-price">{money(state.data.current_price)}</p><p className="muted">Stock code {state.data.stock_code}. {demo ? 'Price: first positive historical source row, not a current offer.' : 'Price: current_price returned by the approved API, not a guaranteed checkout quote.'} No inventory count is available. {!cartCompatiblePrice(state.data.current_price) && 'A valid price is required to add this product to the bag.'}</p><dl className="product-provenance"><dt>Source</dt><dd>{provenance.source}</dd><dt>Country of manufacture</dt><dd>{provenance.origin}</dd></dl><p className="muted">{provenance.countryNote}</p><label>Quantity<input aria-label="Quantity" type="number" min="1" max="99" value={quantity} onChange={e => setQuantity(Math.min(99,Math.max(1,Number(e.target.value)||1)))}/></label><button className="button primary full" disabled={(!demo && !state.data.is_active) || !cartCompatiblePrice(state.data.current_price)} onClick={() => add(state.data)}><ShoppingBag size={18}/> {demo ? 'Add to preview bag' : 'Add to bag'}</button>{!demo && !state.data.is_active && <p className="notice">This product is inactive and cannot be ordered.</p>}{notice && <p className="success-box" role="status">{notice} <Link to="/store/cart">View bag</Link></p>}</div></div>}</ResourceState></section>;
}
export function Cart() {
  const { cart,setCart,demo } = useApp();
  function update(id,quantity) { if (Number.isInteger(quantity) && quantity >= 1 && quantity <= 99) setCart(items => items.map(row => row.product.product_id === id ? {...row,quantity} : row)); }
  return <section className="store-section"><PageHeading eyebrow="A FEW GOOD CHOICES" title="Your shopping bag" description="Stored in this tab’s memory only. No order has been created."/>{!cart.length ? <Empty title="Your bag is waiting"><Link to="/store/catalog" className="button primary">Explore the collection</Link></Empty> : <div className="checkout-grid"><section className="panel">{cart.map(row => <div className="cart-row" key={row.product.product_id}><ProductArt product={row.product} small index={row.product.product_id}/><div><Link to={`/store/products/${row.product.product_id}`}>{row.product.description}</Link><small>{money(row.product.current_price)} each</small><div className="quantity-control"><button aria-label={`Decrease ${row.product.description}`} disabled={row.quantity===1} onClick={() => update(row.product.product_id,row.quantity-1)}><Minus size={14}/></button><span>{row.quantity}</span><button aria-label={`Increase ${row.product.description}`} disabled={row.quantity===99} onClick={() => update(row.product.product_id,row.quantity+1)}><Plus size={14}/></button></div></div><button aria-label={`Remove ${row.product.description}`} onClick={() => setCart(items => items.filter(item => item !== row))}><Trash2 size={18}/></button></div>)}</section><OrderSummary cart={cart}><Link className="button primary full" to="/store/checkout">Review checkout <ArrowRight size={17}/></Link></OrderSummary></div>}</section>;
}
export function OrderSummary({ cart,children }) {
  return <aside className="panel order-summary"><h2>Bag summary</h2><div><span>Subtotal</span><strong>{money(cartTotal(cart)/100)}</strong></div>{children}</aside>;
}
export function Checkout() {
  const { demo } = useApp();
  return demo ? <CheckoutPreview/> : <CustomerCheckout/>;
}

const couriers = { lumi: 'Posta Lumi', mali: 'Posta Mali', ylli: 'Posta Ylli' };
const addressFields = { address: '', city: '', postal_code: '', country: '' };

function CustomerCheckout() {
  const { api, cart, setCart, user } = useApp();
  const [receipt, setReceipt] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [addressFieldsValue, setAddressFieldsValue] = useState(addressFields);
  const [addressConfirmed, setAddressConfirmed] = useState(false);
  const submission = useRef(null);
  const inFlight = useRef(false);
  const addressParts = Object.values(addressFieldsValue).map(value => value.trim());
  const addressLabel = addressParts.filter(Boolean).join(', ');
  const mapQuery = new URLSearchParams({ api: '1', query: addressLabel });
  const mapUrl = `https://www.google.com/maps/search/?${mapQuery}`;
  const addressComplete = addressParts.every(Boolean);

  function updateAddress(event) {
    const { name, value } = event.currentTarget;
    setAddressFieldsValue(current => ({ ...current, [name]: value }));
    setAddressConfirmed(false);
  }

  async function submit(event) {
    event.preventDefault();
    if (inFlight.current || !addressConfirmed) return;
    const fields = new FormData(event.currentTarget);
    const { first_name, last_name, courier, ...details } =
      Object.fromEntries(Array.from(fields, ([key, value]) => [key, value.trim()]));
    const items = cart.map(({ product, quantity }) => ({
      product_id: product.product_id, unit_price: product.current_price, quantity,
    }));
    const payload = { ...details, items, delivery: { first_name, last_name, courier } };
    const fingerprint = JSON.stringify(payload);
    if (submission.current?.fingerprint !== fingerprint) {
      submission.current = { fingerprint, id: crypto.randomUUID() };
    }
    inFlight.current = true;
    setBusy(true);
    setError('');
    try {
      const result = await api.placeOrder({ ...payload, request_id: submission.current.id });
      setReceipt({ ...result, recipient: `${first_name} ${last_name}`, addressLabel });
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

  if (receipt) return <section className="store-section">
    <PageHeading title="Order confirmed"/>
    <section className="panel" role="status">
      <p>Order #{receipt.order_id} · Customer #{receipt.customer_id}</p>
      <p>{money(receipt.total)} · {receipt.payment_method === 'cash' ? 'Cash' : 'Card'} on delivery</p>
      <p>{receipt.recipient}<br/>{receipt.addressLabel}</p>
      {receipt.courier && <p>Test courier · {couriers[receipt.courier]}</p>}
      <Link to="/store/catalog">Continue shopping</Link>
    </section>
  </section>;

  return <section className="store-section">
    <PageHeading title="Checkout" description={`Customer #${user.user_id}`}/>
    {!cart.length ? <Empty title="Your bag is empty"><Link to="/store/catalog">Browse the collection</Link></Empty>
      : <div className="checkout-grid">
        <section className="panel">
          <form onSubmit={submit}>
            <fieldset disabled={busy}>
              <legend>Delivery details</legend>
              <div className="form-grid">
                <label>First name<input name="first_name" autoComplete="shipping given-name" defaultValue={user.first_name} maxLength={100} required/></label>
                <label>Last name<input name="last_name" autoComplete="shipping family-name" defaultValue={user.last_name} maxLength={100} required/></label>
              </div>
              <label>Phone number<input name="phone" type="tel" autoComplete="shipping tel" minLength={6} maxLength={31} required/></label>
              <label>Street address<input name="address" autoComplete="shipping address-line1" maxLength={200} required onChange={updateAddress}/></label>
              <div className="form-grid">
                <label>City<input name="city" autoComplete="shipping address-level2" maxLength={200} required onChange={updateAddress}/></label>
                <label>Postal code<input name="postal_code" autoComplete="shipping postal-code" maxLength={200} required onChange={updateAddress}/></label>
              </div>
              <label>Country<input name="country" autoComplete="shipping country-name" maxLength={200} required onChange={updateAddress}/></label>
              {addressComplete && <div className="notice checkout-address">
                <p>{addressLabel}</p>
                {mapUrl.length <= 2048 && <a className="text-link" href={mapUrl} target="_blank" rel="noreferrer">
                  <MapPin size={16}/> Check address in Google Maps
                </a>}
                <label className="checkout-address-confirm">
                  <input type="checkbox" checked={addressConfirmed} onChange={event => setAddressConfirmed(event.target.checked)} required/>
                  Use this delivery address
                </label>
              </div>}
              <label>Delivery courier (test)<select name="courier" defaultValue="" required>
                <option value="" disabled>Choose a courier</option>
                {Object.entries(couriers).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select></label>
              <label>Payment on delivery<select name="payment_method" defaultValue="cash">
                <option value="cash">Cash</option>
                <option value="card">Card</option>
              </select></label>
              <button className="button primary full" disabled={!addressConfirmed}>{busy ? 'Placing order…' : 'Place order'}</button>
            </fieldset>
          </form>
          {error && <p className="field-error" role="alert">{error}</p>}
        </section>
        <OrderSummary cart={cart}/>
      </div>}
  </section>;
}

function CheckoutPreview() {
  const { cart } = useApp();
  const [step,setStep] = useState(1);
  return <section className="store-section"><PageHeading eyebrow="REVIEW ONLY · NO ORDER SUBMISSION" title="Checkout preview" description="Checkout is not yet supported by the backend. Do not enter real personal or payment information."/>{!cart.length ? <Empty title="Your bag is empty"><Link to="/store/catalog">Browse the collection</Link></Empty> : <div className="checkout-grid"><section className="panel"><div className="stepper"><Badge tone={step===1 ? 'green' : ''}>1 · Details</Badge><span>—</span><Badge tone={step===2 ? 'green' : ''}>2 · Review</Badge></div>{step === 1 ? <form onSubmit={event => { event.preventDefault(); setStep(2); }}><h2>Delivery details preview</h2><fieldset disabled><div className="form-grid"><label>First name<input placeholder="Not collected"/></label><label>Last name<input placeholder="Not collected"/></label></div><label>Email<input type="email" placeholder="Not collected"/></label><label>Delivery address<input placeholder="Not collected"/></label><div className="form-grid"><label>City<input placeholder="Not collected"/></label><label>Postal code<input placeholder="Not collected"/></label></div></fieldset><p className="notice">Fields are disabled: no supported checkout endpoint exists.</p><button className="button secondary">Review unavailable submission</button></form> : <><h2>Order review</h2><p>Your bag contains {cart.reduce((total,row) => total+row.quantity,0)} preview items. No address or payment information was collected.</p><p className="notice">No order-creation or payment endpoint exists. We cannot confirm an order, delivery or payment.</p><button className="text-link" onClick={() => setStep(1)}>Back to details preview</button></>}</section><OrderSummary cart={cart}><button className="button primary full" disabled title="No approved order-creation endpoint exists">Place order — unavailable</button></OrderSummary></div>}</section>;
}
export function Account() {
  const { user,demo } = useApp();
  return <section className="store-section"><PageHeading eyebrow="YOUR SPACE" title="My account" description={demo ? 'DEMO DATA · Synthetic customer profile' : 'Your authenticated account'}/><div className="chart-grid"><section className="panel"><h2>Profile</h2><dl><dt>Name</dt><dd>{user.first_name} {user.last_name}</dd><dt>Email</dt><dd>{user.email}</dd>{!demo && <><dt>Customer ID</dt><dd>{user.user_id}</dd></>}<dt>Account status</dt><dd>{user.is_active ? 'Active' : 'Inactive'}</dd></dl></section><section className="panel"><h2>Account settings</h2><p className="muted">Enter your delivery address and phone number when you place an order.</p>{!demo && <Link className="button secondary" to="/change-password">Change password</Link>}<p><Link to="/store/orders">View my invoices <ArrowRight size={15}/></Link></p></section></div></section>;
}
export function Orders() {
  const [page,setPage] = useState(1);
  const state = useResource('my/invoices',{page});
  const [selected,setSelected] = useState(null);
  // Own-invoice API is the only live customer data source. It has no detail route.
  return <section className="store-section"><PageHeading eyebrow="YOUR ACCOUNT" title="My invoices" description="Invoices returned for your authenticated identity. Historical invoices are not newly placed orders."/><ResourceState state={state}>{state.data?.items.length ? <section className="panel">{state.data.items.map(row => <div className="rank-row" key={row.invoice_id}><div><strong>{row.invoice_no}</strong><small>{row.invoice_date.slice(0,10)}</small></div><strong>{money(row.total)}</strong><button className="text-link" onClick={() => setSelected(row)}>View summary</button></div>)}<Pagination page={page} total={state.data.total} onPage={value => {setPage(value);setSelected(null);}}/></section> : <Empty title="No linked invoices">No customer link or historical invoices are available for this account.</Empty>}</ResourceState>{selected && <section className="panel"><h2>Invoice {selected.invoice_no}</h2><p>{selected.invoice_date.slice(0,10)} · {money(selected.total)}</p><p className="muted">The customer API does not expose an invoice-detail endpoint. No staff-only invoice request is made.</p><button onClick={() => setSelected(null)} className="text-link">Close summary</button></section>}</section>;
}
