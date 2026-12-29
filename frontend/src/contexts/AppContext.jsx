import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { useStream } from '../hooks/useStream';
import { createApi } from '../services/api';
import { demoUser } from '../demo/user';
import { roles } from '../services/policy';
import { mergeGuestBag, readBag, saveBag } from '../services/cart-storage';

const acceptedUser = value => value?.is_active && Object.hasOwn(roles, value.role) && value.role !== 'expense_demo';
const accountBag = user => `customer:${user.user_id}`;
const persistentBag = scope => scope === 'guest' || scope.startsWith('customer:');

const Context = createContext(null);
const workspaceKey = 'retail-workspace-mode';

export function startsInDemo(configuredMode, pathname) {
  if (configuredMode !== 'demo' || /^\/login(?:\/|$)/.test(pathname)) return false;
  try { return window.sessionStorage.getItem(workspaceKey) !== 'live'; }
  catch { return true; }
}

function rememberWorkspace(mode) {
  try { window.sessionStorage.setItem(workspaceKey, mode); }
  catch { /* Live sign-in paths also start in live mode when storage is unavailable. */ }
}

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
  const [streamEnabled, setStreamEnabled] = useState(false);
  const real = useMemo(() => apiFactory({ base: import.meta.env?.VITE_API_BASE || '/api',
    onStream: setStreamEnabled,
    onExpired: () => { if (!demoRef.current) { setUser(null); setNotice('Your session has expired. Sign in again.'); } } }), [apiFactory]);
  const [demoApi, setDemoApi] = useState(null);
  const [demoError, setDemoError] = useState(false);
  useEffect(() => {
    if (!demo || demoApi) return;
    let active = true;
    import('../demo/fixtures').then(({ createDemoApi }) => {
      if (active) setDemoApi(createDemoApi());
    }).catch(() => { if (active) setDemoError(true); });
    return () => { active = false; };
  }, [demo, demoApi]);
  const stream = useStream(user, demo, streamEnabled);
  const api = useMemo(() => demo ? demoApi : stream.revision ? {...real} : real,
    [demo, demoApi, real, stream.revision]);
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
    rememberWorkspace('demo');
    demoRef.current = true;
    setDemoError(false);
    setBags(current => ({ ...current, demo: [] }));
    setDemo(true); setUser(demoUser(role)); setLoading(false); setNotice('');
  }
  function exitDemo() {
    rememberWorkspace('live');
    demoRef.current = false;
    setUser(null); setDemo(false); setLoading(true); setNotice(''); setGeneration(value => value + 1);
  }
  async function login(email, password, rememberMe) {
    const value = await real.login(email, password, rememberMe);
    if (!acceptedUser(value)) throw new Error('This account is not supported.');
    rememberWorkspace('live');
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
  const [favorites, setFavorites] = useState(null);
  const [favoriteError, setFavoriteError] = useState('');
  const favoriteOwner = !demo && user?.role === 'customer' ? user.user_id : null;
  useEffect(() => {
    setFavorites(null); setFavoriteError('');
    if (!favoriteOwner || !api?.favorites) return;
    const controller = new AbortController();
    api.favorites(controller.signal).then(ids => {
      if (!controller.signal.aborted) setFavorites({ owner: favoriteOwner, ids: new Set(ids) });
    }).catch(() => {
      if (!controller.signal.aborted) setFavoriteError('Wishlist is temporarily unavailable.');
    });
    return () => controller.abort();
  }, [api, favoriteOwner]);
  async function setFavorite(id, saved) {
    await api.setFavorite(id, saved);
    setFavorites(previous => {
      if (previous?.owner !== favoriteOwner) return previous;
      const ids = new Set(previous.ids);
      if (saved) ids.add(String(id)); else ids.delete(String(id));
      return { owner: favoriteOwner, ids };
    });
  }
  if (demo && !demoApi) return <main className="loading" role={demoError ? 'alert' : 'status'}>
    {demoError ? <>Could not load the demo. <button type="button" onClick={exitDemo}>Return to sign-in</button></>
      : 'Loading demo workspace?'}
  </main>;
  return <Context.Provider value={{ demo, stream, user, loading, notice, setNotice, api, accountApi: real, login, logout, clearSession, updateProfile,
    enterDemo, exitDemo, cart, setCart, setFavorite, favoriteError, favorites: favorites?.owner === favoriteOwner ? favorites?.ids : null }}>{children}</Context.Provider>;
}
