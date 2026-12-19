import React, { useEffect, useState } from 'react';
import { Link, Navigate } from 'react-router-dom';
import { Check, Heart, MapPin } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { PageHeading } from '../components/UI';
import './customer-experience.css';

export function FavoriteButton({ product, onChange }) {
  const { user, demo, favorites, setFavorite, favoriteError } = useApp();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  if (demo || user?.role !== 'customer') return null;
  const saved = favorites?.has(String(product.product_id)) ?? false;
  const name = product.description || product.stock_code;
  async function toggle() {
    setBusy(true); setError('');
    try {
      await setFavorite(product.product_id, !saved);
      onChange?.();
    } catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  return <div className="favorite-control">
    <button type="button" className="button secondary favorite-button" disabled={busy || !favorites}
      aria-label={(saved ? 'Remove from wishlist: ' : 'Save to wishlist: ') + name}
      aria-pressed={saved} onClick={toggle}><Heart size={18} fill={saved ? 'currentColor' : 'none'} aria-hidden="true"/></button>
    {(error || favoriteError) && <small role="alert">{error || favoriteError}</small>}
  </div>;
}

const preferences = [
  ['order','Order notifications'], ['delivery','Delivery updates'], ['message','Communication Center messages'],
  ['promotion','Promotional notifications'], ['email','Email notifications'], ['in_app','In-app notifications'],
];

export function NotificationSettings() {
  const { api, user, loading, demo } = useApp();
  const [settings,setSettings] = useState(null);
  const [error,setError] = useState('');
  const [saved,setSaved] = useState(false);
  const [busy,setBusy] = useState(false);
  const [revision,retry] = useState(0);
  useEffect(() => {
    if (!user || demo) return;
    const controller = new AbortController();
    setSettings(null); setError('');
    api.notificationPreferences(controller.signal).then(data => {
      if (!controller.signal.aborted) setSettings(data);
    }).catch(failure => { if (!controller.signal.aborted) setError(failure.message); });
    return () => controller.abort();
  },[api,user,demo,revision]);
  if (loading) return <p role="status">Checking your session...</p>;
  if (!user) return <Navigate to="/login" replace/>;
  if (demo) return <Navigate to="/unauthorized" replace/>;
  return <main id="main-content" className="store-section experience-page">
    <Link to={user.role==='customer'?'/store/account':'/'}>Back to workspace</Link>
    <PageHeading title="Notification preferences"/>
    <section className="panel">
      <p>Essential security notifications, including password resets and sign-in alerts, stay enabled.</p>
      {error && <p role="alert">{error}</p>}
      {!settings && (error
        ? <button className="button secondary" onClick={() => retry(value => value+1)}>Retry</button>
        : <p role="status">Loading preferences...</p>)}
      {settings && <form onSubmit={async event => {
        event.preventDefault(); setBusy(true); setSaved(false); setError('');
        try { setSettings(await api.saveNotificationPreferences(settings)); setSaved(true); }
        catch (failure) { setError(failure.message); }
        finally { setBusy(false); }
      }}>
        <fieldset disabled={busy} className="notification-options">
          <legend>Categories and delivery channels</legend>
          {preferences.map(([key,title]) => <label key={key}>
            <input type="checkbox" checked={settings[key]} onChange={event => {
              setSaved(false); setSettings({ ...settings, [key]:event.target.checked });
            }}/>{title}
          </label>)}
          <p className="muted">A notification needs its category and delivery channel enabled. Promotional notices for saved products appear in the app.</p>
          <button className="button primary">Save preferences</button>
        </fieldset>
        {saved && <p role="status">Preferences saved.</p>}
      </form>}
    </section>
  </main>;
}

const stages = [['pending','Order placed'], ['confirmed','Confirmed'], ['processing','Processing'],
  ['ready','Ready for Dispatch'], ['picked_up','Handed to Courier'], ['out_for_delivery','Out for Delivery'], ['delivered','Delivered']];
const showDate = value => new Date(value).toLocaleString();

export function OrderTracking({ id, estimateEditable = false }) {
  const { api,demo } = useApp();
  const [result,setResult] = useState(null);
  const [saveError,setSaveError] = useState('');
  useEffect(() => {
    if (demo || !api.orderTracking) return;
    setResult(null);
    const controller = new AbortController();
    async function load() {
      try {
        const data=await api.orderTracking(id,controller.signal);
        if (!controller.signal.aborted) setResult({data});
      } catch (error) {
        if (!controller.signal.aborted) setResult({error:error.message});
      }
    }
    load();
    const timer=setInterval(load,15000);
    return () => {controller.abort(); clearInterval(timer);};
  },[api,id,demo]);
  if (demo || !api.orderTracking) return null;
  const tracking=result?.data;
  const currentStatus=tracking?.status==='cancelled'?'cancelled':tracking?.shipment_status || tracking?.status;
  const currentKey={registered:'processing',accepted:'ready',in_transit:'picked_up',shipped:'picked_up'}[currentStatus] || currentStatus;
  const current=stages.findIndex(([key])=>key===currentKey);
  const exception={cancelled:'Order cancelled',failed:'Delivery attempt failed',rescheduled:'Delivery rescheduled',returned:'Shipment returned'}[currentStatus];
  const shipmentStageDates=tracking?.shipment_stages || {};
  const latestKnown=Math.max(current,...stages.map(([key],index)=>
    tracking?.tracking_stages?.[key] || shipmentStageDates[key] ? index : -1));
  return <section className="panel delivery-tracking">
    <h2>Delivery tracking</h2>
    {!result && <p role="status">Loading tracking...</p>}
    {result?.error && <p role="alert">{result.error}</p>}
    {tracking && <>
      <ol className="tracking-steps">{stages.map(([key,name],index) => {
        const time=key==='pending' ? tracking.created_at : tracking.tracking_stages?.[key] || shipmentStageDates[key] ||
          (key==='picked_up' && tracking.tracking_stages?.shipped) || null;
        const reached=index===0 || Boolean(time) || index<=latestKnown;
        return <li key={key} data-reached={reached} aria-current={index===current?'step':undefined}>
          {reached ? <Check size={17} aria-hidden="true"/> : <span className="tracking-dot"/>}
          <div><strong>{name}</strong>{time && <time dateTime={time}>{showDate(time)}</time>}</div>
        </li>;
      })}{exception && <li data-reached="true" aria-current="step"><span className="tracking-dot"/><div><strong>{exception}</strong>
        {(shipmentStageDates[currentStatus] || tracking.tracking_stages?.[currentStatus]) &&
          <time>{showDate(shipmentStageDates[currentStatus] || tracking.tracking_stages[currentStatus])}</time>}
      </div></li>}</ol>
      <p>Current shipment status: {(tracking.shipment_status || tracking.status).replaceAll('_',' ')}{tracking.status==='cancelled' && ' (order cancelled)'}</p>
      {tracking.estimated_delivery_at && <p>Estimated delivery: <time dateTime={tracking.estimated_delivery_at}>{showDate(tracking.estimated_delivery_at)}</time></p>}
      {tracking.location && <p><MapPin size={16} aria-hidden="true"/> Latest approximate position:{' '}
        <a target="_blank" rel="noreferrer" href={'https://www.openstreetmap.org/?mlat='+tracking.location.latitude+'&mlon='+tracking.location.longitude}>Open map</a>
      </p>}
      {estimateEditable && tracking.shipment_status && !['delivered','cancelled'].includes(tracking.status) &&
        <form onSubmit={async event => {
          event.preventDefault(); setSaveError('');
          const value=new FormData(event.currentTarget).get('estimate');
          try {
            const estimate=value ? new Date(value).toISOString() : null;
            await api.saveEstimate(id,{estimated_delivery_at:estimate});
            setResult({data:{...tracking,estimated_delivery_at:estimate}});
          } catch (error) {setSaveError(error.message);}
        }}>
          <label>Estimated delivery (local time)<input name="estimate" type="datetime-local"/></label>
          <button className="button secondary">Save estimate</button>
        </form>}
      {saveError && <p role="alert">{saveError}</p>}
    </>}
  </section>;
}

export function CourierLocation({ id }) {
  const { api }=useApp();
  const [consent,setConsent]=useState(false);
  const [status,setStatus]=useState(null);
  const [busy,setBusy]=useState(false);
  const active=React.useRef(true);
  useEffect(() => { active.current=true; return () => {active.current=false;}; },[id]);
  async function share() {
    if (!consent || !navigator.geolocation) return;
    setBusy(true); setStatus(null);
    try {
      const position=await new Promise((resolve,reject) => navigator.geolocation.getCurrentPosition(resolve,reject,
        { enableHighAccuracy:false, maximumAge:0, timeout:12000 }));
      if (!active.current) return;
      await api.shareLocation(id,{latitude:position.coords.latitude,longitude:position.coords.longitude,consent:true});
      setStatus({text:'Approximate location shared for up to two minutes.'});
    } catch { if (active.current) setStatus({error:'Location was not shared. Check browser permissions and delivery status.'}); }
    finally { if (active.current) setBusy(false); }
  }
  return <section className="courier-location">
    <h3>Share delivery location</h3>
    <p>Share one approximate position for this delivery. Continuous tracking is off.</p>
    {!navigator.geolocation && <p role="status">Location sharing requires a browser with geolocation on a secure connection.</p>}
    <label><input type="checkbox" disabled={busy} checked={consent} onChange={event => setConsent(event.target.checked)}/>
      I agree to share my current position with the customer and dispatch staff.</label>
    <button type="button" className="button secondary" disabled={busy || !consent || !navigator.geolocation} onClick={share}>Share current location</button>{' '}
    <button type="button" className="button secondary" disabled={busy} onClick={async () => {
      try { await api.stopSharing(id); setConsent(false); setStatus({text:'Location sharing stopped.'}); }
      catch (error) {setStatus({error:error.message});}
    }}>Stop sharing</button>
    {status && <p role={status.error?'alert':'status'}>{status.error || status.text}</p>}
  </section>;
}
