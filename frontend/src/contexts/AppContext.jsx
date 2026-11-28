import React, { createContext, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { createApi } from '../services/api';
import { createDemoApi, demoUser } from '../demo/fixtures';
import { roles } from '../services/policy';

const Context = createContext(null);
export const useApp = () => useContext(Context);
export function AppProvider({ children, initialDemo = false, apiFactory = createApi }) {
  const [demo, setDemo] = useState(initialDemo);
  const demoRef = useRef(initialDemo);
  const [user, setUser] = useState(initialDemo ? demoUser('super_admin') : null);
  const [loading, setLoading] = useState(!initialDemo);
  const [notice, setNotice] = useState('');
  const [cart, setCart] = useState([]);
  const [generation, setGeneration] = useState(0);
  const real = useMemo(() => apiFactory({ base: import.meta.env?.VITE_API_BASE || '/api',
    onExpired: () => { if (!demoRef.current) { setUser(null); setNotice('Your session has expired. Sign in again.'); } } }), [apiFactory]);
  const api = useMemo(() => demo ? createDemoApi() : real, [demo, real]);
  useEffect(() => {
    if (demo) return;
    let cancelled = false;
    setLoading(true);
    real.me().then(value => {
      if (!cancelled) { setUser(value.is_active && roles[value.role] && value.role !== 'expense_demo' ? value : null); setNotice(''); }
    }).catch(error => { if (!cancelled) { setUser(null); if (error.status !== 401) setNotice(error.message); } })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [real, demo, generation]);
  function enterDemo(role) {
    if (!roles[role]) return;
    demoRef.current = true;
    setCart([]); setDemo(true); setUser(demoUser(role)); setLoading(false); setNotice('');
  }
  function exitDemo() {
    demoRef.current = false;
    setUser(null); setCart([]); setDemo(false); setLoading(true); setNotice(''); setGeneration(value => value + 1);
  }
  async function login(email, password) {
    const value = await real.login(email, password);
    if (!value.is_active || !roles[value.role] || value.role === 'expense_demo') throw new Error('This account is not supported.');
    setUser(value); setNotice('');
    return value;
  }
  async function logout() {
    if (demo) { setUser(null); setCart([]); return; }
    try { await real.logout(); setUser(null); setCart([]); }
    catch (error) { setNotice('Sign-out was not confirmed by the server. Please retry.'); throw error; }
  }
  function clearSession() { setUser(null); setCart([]); }
  async function updateProfile(details) {
    const updated = await real.updateProfile(details);
    setUser(current => current?.user_id === updated.user_id ? updated : current);
  }
  return <Context.Provider value={{ demo, user, loading, notice, setNotice, api, accountApi: real, login, logout, clearSession, updateProfile,
    enterDemo, exitDemo, cart, setCart }}>{children}</Context.Provider>;
}
