import React, { useEffect, useState } from 'react';
import { useApp } from '../contexts/AppContext';
import { money, pence } from '../services/policy';
import { useTranslation } from './Preferences';

export function Ratings({ id }) {
  const { api, user } = useApp();
  const t = useTranslation();
  const [data, setData] = useState(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let live = true;
    api.ratings?.(id).then(result => { if (live) setData(result); }).catch(() => {});
    return () => { live = false; };
  }, [api, id]);
  if (!data) return null;
  async function rate(stars) {
    setBusy(true);
    try {
      setData(await api.rate(id, stars));
      setMessage(t('Rating saved.', 'Vlerësimi u ruajt.'));
    } catch (error) { setMessage(error.message); }
    finally { setBusy(false); }
  }
  return <section className="store-extras">
    <strong>{data.votes ? '★ ' + data.score + ' / 5 (' + data.votes + ')' : t('No ratings yet', 'Ende pa vlerësime')}</strong>
    {user?.role === 'customer' && <>
      <p>{t('Rate after delivery', 'Vlerëso pas dorëzimit')}</p>
      <div>{[1,2,3,4,5].map(n => <button key={n} type="button" className="button secondary"
        disabled={busy || !data} onClick={() => rate(n)}>{n} ★</button>)}</div>
    </>}
    <span role="status">{message}</span>
  </section>;
}

export function CouponInput({ discount, onChange, cart }) {
  const { api } = useApp();
  const t = useTranslation();
  const [code, setCode] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  if (!api.coupon) return null;
  async function apply() {
    setBusy(true);
    setError('');
    try { onChange(await api.coupon(code)); }
    catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  const total = discount && cart.reduce((sum, row) => sum + row.quantity *
    Math.max(1, Math.round(pence(row.product.current_price) * (100 - discount.percent) / 100)), 0);
  return <div className="store-extras">
    {discount ? <>
      <strong>{discount.code} −{discount.percent}% · Total {money(total / 100)}</strong>
      <button type="button" className="text-link" onClick={() => onChange(null)}>{t('Remove', 'Hiq')}</button>
    </> : <>
      <label>{t('Coupon code', 'Kodi i kuponit')}<input value={code} disabled={busy} maxLength={20}
        onChange={event => setCode(event.target.value.trim().toUpperCase())}/></label>
      <button type="button" className="button secondary" disabled={busy || !/^[A-Z0-9]{3,20}$/.test(code)}
        onClick={apply}>{t('Apply coupon', 'Apliko kuponin')}</button>
    </>}
    {error && <p role="alert">{error}</p>}
  </div>;
}

export function AdminExtras() {
  const { api } = useApp();
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function refresh(coupon) {
    setBusy(true);
    setError('');
    try {
      if (coupon) await api.saveCoupon(coupon);
      setData(await api.extras());
    } catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  if (!api.extras) return null;
  return <details className="store-extras" onToggle={e => { if (e.currentTarget.open) refresh(); }}>
    <summary>Coupons and admin activity</summary>
    <form onSubmit={event => {
      event.preventDefault();
      const fields = new FormData(event.currentTarget);
      refresh({ code: fields.get('code').toUpperCase(), percent: Number(fields.get('percent')), active: true });
    }}>
      <label>New coupon<input required name="code" pattern="[a-zA-Z0-9]{3,20}" placeholder="3–20 letters or digits"/></label>
      <label>Discount (%)<input required type="number" min="1" max="90" name="percent"/></label>
      <button className="button primary" disabled={busy}>Activate coupon</button>
    </form>
    {error && <p role="alert">{error}</p>}
    {data?.coupons?.map(row => <div key={row.code}>{row.code} · {row.percent}%
      <button className="button secondary" disabled={busy} onClick={() => refresh({...row, active: !row.active})}>
        {row.active ? 'Disable' : 'Activate'}</button></div>)}
    <h3>Recent admin actions (UTC)</h3>
    <button className="text-link" disabled={busy} onClick={() => refresh()}>Refresh</button>
    {data?.activity?.map((row,i) => <div key={i}>{row.created} · Admin #{row.actor} · {row.action}</div>)}
  </details>;
}
