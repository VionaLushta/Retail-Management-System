import React, { createContext, useContext, useEffect, useMemo, useState } from 'react';
import { createApi } from '../services/api';
import { cartTotal, roles } from '../services/policy';

const Context = createContext(null);
export const useApp = () => useContext(Context);
const acceptedUser = value => value?.is_active && Object.hasOwn(roles, value.role);

const bagStorageKey = 'retail-studio-shopping-bag';

function restoreBag() {
  try {
    const rows = JSON.parse(window.localStorage.getItem(bagStorageKey) || '[]');
    if (!Array.isArray(rows) || rows.length > 100 ||
        rows.some(row => !Number.isSafeInteger(row?.product?.product_id) || row.product.product_id < 1) ||
        new Set(rows.map(row => row.product.product_id)).size !== rows.length) return [];
    cartTotal(rows);
    return rows;
  } catch {
    return [];
  }
}

export function AppProvider({ children, apiFactory = createApi }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState('');
  const [wishlistRevision, setWishlistRevision] = useState(0);
  const [cart, setCart] = useState(restoreBag);
  useEffect(() => {
    try {
      window.localStorage.setItem(bagStorageKey, JSON.stringify(cart));
    } catch {
      // The bag remains usable when browser storage is unavailable.
    }
  }, [cart]);
  const api = useMemo(() => apiFactory({
    base: import.meta.env?.VITE_API_BASE || '/api',
    onExpired: () => {
      setUser(null);
      setNotice('Your session has expired. Sign in again.');
    },
  }), [apiFactory]);
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    api.me().then(value => {
      if (!cancelled) { setUser(acceptedUser(value) ? value : null); setNotice(''); }
    }).catch(error => {
      if (!cancelled) { setUser(null); if (error.status !== 401) setNotice(error.message); }
    }).finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [api]);
  async function login(email, password, rememberMe) {
    const value = await api.login(email, password, rememberMe);
    if (!acceptedUser(value)) throw new Error('This account is not supported.');
    setUser(value);
    setNotice('');
    return value;
  }
  function clearSession() { setUser(null); }
  async function logout() {
    try { await api.logout(); clearSession(); }
    catch (error) { setNotice('Sign-out was not confirmed by the server. Please retry.'); throw error; }
  }
  async function updateProfile(details, preferences) {
    const updated = preferences ? await api.updatePreferences({ ...details, ...preferences })
      : await api.updateProfile(details);
    setUser(current => current?.user_id === updated.user_id ? updated : current);
  }
  async function setWishlistProduct(id, saved) {
    await api.setWishlistProduct(id, saved);
    setWishlistRevision(value => value + 1);
  }
  return <Context.Provider value={{ user, loading, notice, setNotice, api, accountApi: api, login, logout, clearSession, updateProfile,
    wishlistRevision, setWishlistProduct,
    cart, setCart }}>{children}</Context.Provider>;
}
