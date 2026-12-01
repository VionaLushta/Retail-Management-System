import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { createApi } from '../services/api';
import { createDemoApi, demoUser } from '../demo/fixtures';
import { roles } from '../services/policy';
import { mergeGuestBag, readBag, saveBag } from '../services/cart-storage';

const acceptedUser = value => value?.is_active && Object.hasOwn(roles, value.role) && value.role !== 'expense_demo';
const accountBag = user => `customer:${user.user_id}`;
const persistentBag = scope => scope === 'guest' || scope.startsWith('customer:');

const Context = createContext(null);
export const useApp = () => useContext(Context);
export function AppProvider({ children, initialDemo = false, apiFactory = createApi }) {
  const [demo, setDemo] = useState(initialDemo);
  const demoRef = useRef(initialDemo);
  const [user, setUser] = useState(initialDemo ? demoUser('super_admin') : null);
  const [loading, setLoading] = useState(!initialDemo);
  const [notice, setNotice] = useState('');
  const [bags, setBags] = useState({});
  const scope = demo ? 'demo' : loading ? 'loading' : user?.role === 'customer'
    ? accountBag(user) : user ? 'staff' : 'guest';
  const restoredBag = useMemo(() => persistentBag(scope) ? readBag(scope) : [], [scope]);
  const cart = bags[scope] ?? restoredBag;
  const setCart = useCallback(update => {
    if (scope === 'loading') return;
    setBags(current => {
      const previous = current[scope] ?? restoredBag;
      const next = typeof update === 'function' ? update(previous) : update;
      return next === previous ? current : { ...current, [scope]: next };
    });
  }, [scope, restoredBag]);
  useEffect(() => {
    for (const [key, rows] of Object.entries(bags)) {
      if (persistentBag(key)) saveBag(key, rows);
    }
  }, [bags]);
  const [generation, setGeneration] = useState(0);
  const real = useMemo(() => apiFactory({ base: import.meta.env?.VITE_API_BASE || '/api',
    onExpired: () => { if (!demoRef.current) { setUser(null); setNotice('Your session has expired. Sign in again.'); } } }), [apiFactory]);
  const api = useMemo(() => demo ? createDemoApi() : real, [demo, real]);
  useEffect(() => {
    if (demo) return;
    let cancelled = false;
    setLoading(true);
    real.me().then(value => {
      if (!cancelled) { setUser(acceptedUser(value) ? value : null); setNotice(''); }
    }).catch(async error => {
      if (cancelled) return;
      setUser(null);
      if (error.status !== 401) {
        setNotice(error.message);
        return;
      }
      try {
        await real.readiness();
      } catch (failure) {
        if (!cancelled) setNotice(failure.status === 503
          ? 'The database is unavailable. Live sign-in requires a database connection.'
          : 'Unable to verify the connection to the data service.');
      }
    })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [real, demo, generation]);
  function enterDemo(role) {
    if (!Object.hasOwn(roles, role)) return;
    demoRef.current = true;
    setBags(current => ({ ...current, demo: [] }));
    setDemo(true); setUser(demoUser(role)); setLoading(false); setNotice('');
  }
  function exitDemo() {
    demoRef.current = false;
    setUser(null); setDemo(false); setLoading(true); setNotice(''); setGeneration(value => value + 1);
  }
  async function login(email, password, rememberMe) {
    const value = await real.login(email, password, rememberMe);
    if (!acceptedUser(value)) throw new Error('This account is not supported.');
    if (scope === 'guest' && value.role === 'customer' && cart.length) {
      const key = accountBag(value);
      const stored = readBag(key);
      setBags(current => ({ ...current, guest: [],
        [key]: mergeGuestBag(current[key] ?? stored, current.guest ?? cart) }));
    }
    setUser(value);
    setNotice('');
    return value;
  }
  async function logout() {
    if (demo) { exitDemo(); return; }
    try {
      await real.logout();
      setBags(current => ({ ...current, staff: [] }));
      setUser(null); setNotice('');
    }
    catch (error) { setNotice('Sign-out was not confirmed by the server. Please retry.'); throw error; }
  }
  function clearSession() { setUser(null); }
  async function updateProfile(details) {
    const updated = await api.updateProfile(details);
    setUser(current => current?.user_id === updated.user_id ? updated : current);
  }
  return <Context.Provider value={{ demo, user, loading, notice, setNotice, api, accountApi: real, login, logout, clearSession, updateProfile,
    enterDemo, exitDemo, cart, setCart }}>{children}</Context.Provider>;
}
