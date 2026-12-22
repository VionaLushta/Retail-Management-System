import React, { useSyncExternalStore } from 'react';
import { Moon, Sun } from 'lucide-react';

function preference(key, fallback, active) {
  let value = fallback;
  try { if (localStorage.getItem(key) === active) value = active; } catch {}
  const listeners = new Set();
  const subscribe = fn => { listeners.add(fn); return () => listeners.delete(fn); };
  const read = () => value;
  function apply() {
    if (key === 'retail.language') document.documentElement.lang = value;
    else document.documentElement.dataset.theme = value;
  }
  apply();
  return {
    useValue: () => useSyncExternalStore(subscribe, read),
    toggle() {
      value = value === active ? fallback : active;
      try { localStorage.setItem(key, value); } catch {}
      apply();
      listeners.forEach(fn => fn());
    },
  };
}

const language = preference('retail.language', 'en', 'sq');
const theme = preference('retail.theme', 'light', 'dark');

export function useTranslation() {
  const lang = language.useValue();
  return (en, sq) => lang === 'sq' ? sq : en;
}

export default function Preferences({ bilingual = false }) {
  const t = useTranslation();
  const dark = theme.useValue() === 'dark';
  return <div className="preferences">
    {bilingual && <button type="button" aria-label={t('Shqip', 'English')} onClick={language.toggle}>{t('SQ', 'EN')}</button>}
    <button type="button" aria-label={t('Dark mode', 'Pamja e errët')} aria-pressed={dark} onClick={theme.toggle}>
      {dark ? <Sun size={16}/> : <Moon size={16}/>}
    </button>
  </div>;
}
