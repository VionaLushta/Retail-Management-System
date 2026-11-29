import React, { createContext, useContext, useEffect, useMemo, useState } from 'react';
import { createApi } from '../services/api';
import { roles } from '../services/policy';

const Context = createContext(null);
export const useApp = () => useContext(Context);
const acceptedUser = value => value?.is_active && Object.hasOwn(roles, value.role);

export function AppProvider({ children, apiFactory = createApi }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState('');
  const [cart, setCart] = useState([]);
  const api = useMemo(() => apiFactory({
    base: import.meta.env?.VITE_API_BASE || '/api',
    onExpired: () => {
      setUser(null);
      setCart([]);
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
  function clearSession() { setUser(null); setCart([]); }
  async function logout() {
    try { await api.logout(); clearSession(); }
    catch (error) { setNotice('Sign-out was not confirmed by the server. Please retry.'); throw error; }
  }
  async function updateProfile(details) {
    const updated = await api.updateProfile(details);
    setUser(current => current?.user_id === updated.user_id ? updated : current);
  }
  return <Context.Provider value={{ user, loading, notice, setNotice, api, accountApi: api, login, logout, clearSession, updateProfile,
    cart, setCart }}>{children}</Context.Provider>;
}
