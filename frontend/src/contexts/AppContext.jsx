import React, { createContext, useContext, useEffect, useMemo, useState } from 'react';
import { createApi } from '../services/api';
import { roles, cartCompatiblePrice } from '../services/policy';

const Context = createContext(null);
export const useApp = () => useContext(Context);
const acceptedUser = value => value?.is_active && Object.hasOwn(roles, value.role);

// Store only catalog data, never account details or delivery information.
function restoreShopping(key) {
  try {
    const items = JSON.parse(window.sessionStorage.getItem(key) || '[]');
    if (!Array.isArray(items)) return [];
    return items.filter(row => Number.isSafeInteger(row?.product?.product_id) &&
      typeof row.product.stock_code === 'string' && (row.product.description == null || typeof row.product.description === 'string') &&
      (key === 'retail.wishlist' || cartCompatiblePrice(row.product.current_price)) && Number.isInteger(row.quantity) &&
      row.quantity > 0 && row.quantity <= 99).map(row => ({...row, preview: true}));
  } catch { return []; }
}

function useShopping(key) {
  const [items, setItems] = useState(() => restoreShopping(key));
  useEffect(() => {
    try {
      if (items.length) window.sessionStorage.setItem(key, JSON.stringify(items));
      else window.sessionStorage.removeItem(key);
    } catch { /* Private browsing can disable storage. Keep the in-memory bag. */ }
  }, [items, key]);
  return [items, setItems];
}

export function AppProvider({ children, apiFactory = createApi }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState('');
  const [cart, setCart] = useShopping('retail.bag');
  const [wishlist, setWishlist] = useShopping('retail.wishlist');
  function toggleWishlist(product) {
    setWishlist(rows => rows.some(item => item.product.product_id === product.product_id)
      ? rows.filter(item => item.product.product_id !== product.product_id)
      : [...rows, {product, quantity: 1}]);
  }
  const api = useMemo(() => apiFactory({
    base: import.meta.env?.VITE_API_BASE || '/api',
    onExpired: () => {
      setUser(null);
      setCart([]); setWishlist([]);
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
  async function login(email, password) {
    const value = await api.login(email, password);
    if (!acceptedUser(value)) throw new Error('This account is not supported.');
    if (value.role !== 'customer') { setCart([]); setWishlist([]); }
    setUser(value);
    setNotice('');
    return value;
  }
  function clearSession() { setUser(null); setCart([]); setWishlist([]); }
  async function logout() {
    try { await api.logout(); clearSession(); setNotice(''); }
    catch (error) { setNotice('Sign-out was not confirmed by the server. Please retry.'); throw error; }
  }
  async function updateProfile(details) {
    const updated = await api.updateProfile(details);
    setUser(current => current?.user_id === updated.user_id ? updated : current);
  }
  return <Context.Provider value={{ user, loading, notice, setNotice, api, accountApi: api, login, logout, clearSession, updateProfile,
    cart, setCart, wishlist, toggleWishlist }}>{children}</Context.Provider>;
}
