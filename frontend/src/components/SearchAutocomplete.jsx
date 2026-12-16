import React, { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Search } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { customerLabel, customerEmail } from '../services/customer';
import './SearchAutocomplete.css';

const DEBOUNCE_MS = 275;
const SUGGESTION_LIMIT = 6;

export function SearchForm({ className = '', onViewAll, ...props }) {
  return <form className={`entity-search ${className}`} onSubmit={event => {
    event.preventDefault();
    onViewAll(props.value.trim());
  }}>
    <SearchAutocomplete {...props} onViewAll={onViewAll}/>
    <button className="button secondary">Search</button>
  </form>;
}

function highlight(value, query) {
  const text = String(value ?? '');
  const start = text.toLowerCase().indexOf(query.toLowerCase());
  if (start < 0) return text;
  const end = start + query.length;
  return <>{text.slice(0, start)}<mark>{text.slice(start, end)}</mark>{text.slice(end)}</>;
}

function suggestion(resource, item) {
  if (resource === 'customers') {
    return {
      title: customerLabel(item),
      detail: [customerEmail(item), item.original_customer_id, item.country, 'Record #' + item.customer_id].filter(Boolean).join(' · '),
    };
  }
  if (resource === 'accounts') {
    return {
      title: [item.first_name, item.last_name].filter(Boolean).join(' ') || item.email || 'Name unavailable',
      detail: [item.email, item.original_customer_id, '#' + (item.user_id ?? item.customer_id)].filter(Boolean).join(' · '),
    };
  }
  if (resource.endsWith('/orders')) {
    const detail = resource === 'staff/orders' ? `${item.status} · Customer #${item.user_id}` : item.status;
    return { title: `Order #${item.order_id}`, detail };
  }
  if (resource === 'invoices' || resource === 'my/invoices') {
    return { title: `Invoice ${item.invoice_no}`, detail: `#${item.invoice_id} · ${item.invoice_date.slice(0, 10)}` };
  }
  return { title: item.description || item.stock_code, detail: `${item.stock_code} · #${item.product_id}` };
}

export default function SearchAutocomplete({
  resource, value, onChange, onSelect, onViewAll, label, placeholder, stockStatus, catalogStatus,
  country, year, availableOnly, category, minPrice, maxPrice, orderStatus, operationalStatus, getMeta, name, required, type = 'search', disabled, maxLength = 200,
}) {
  const { api } = useApp();
  const id = useId();
  const input = useRef(null);
  const popup = useRef(null);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [position, setPosition] = useState(null);
  const [result, setResult] = useState({ query: '', items: [] });
  const query = value.trim();
  const visible = open && !disabled && query.length >= 2 && query.length <= 200;
  const current = result.query === query ? result : { loading: true, items: [] };
  const options = current.items.length + Number(Boolean(onViewAll && !current.error && !current.loading));
  const popupId = `${id}-suggestions`;

  useEffect(() => {
    if (!visible) return;
    const controller = new AbortController();
    setActive(-1);
    setResult({ query, loading: true, items: [] });
    const timer = setTimeout(async () => {
      try {
        const options = { pageSize: SUGGESTION_LIMIT, signal: controller.signal };
        const { items } = resource === 'accounts'
          ? await api.searchAccounts(query, options)
          : await api.list(resource, { ...options, search: query, stockStatus, catalogStatus, country, year,
            availableOnly, category, minPrice, maxPrice, orderStatus, operationalStatus });
        if (!controller.signal.aborted) setResult({ query, items: items.slice(0, SUGGESTION_LIMIT) });
      } catch {
        if (!controller.signal.aborted) setResult({ query, error: true, items: [] });
      }
    }, DEBOUNCE_MS);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [visible, api, resource, query, stockStatus, catalogStatus, country, year, availableOnly, category, minPrice, maxPrice, orderStatus, operationalStatus]);

  useLayoutEffect(() => {
    if (!visible) return;
    const viewport = window.visualViewport;
    function reposition(event) {
      if (event?.target?.nodeType && popup.current?.contains(event.target)) return;
      const rect = input.current.getBoundingClientRect();
      const viewportTop = viewport?.offsetTop ?? 0;
      const viewportBottom = viewportTop + (viewport?.height ?? window.innerHeight);
      const below = viewportBottom - rect.bottom - 8;
      const above = rect.top - viewportTop - 8;
      const useAbove = below < 200 && above > below;
      const width = Math.min(Math.max(rect.width, 280), window.innerWidth - 16);
      setPosition({
        left: Math.max(8, Math.min(rect.left, window.innerWidth - width - 8)),
        width, maxHeight: Math.max(0, Math.min(330, useAbove ? above : below)),
        ...(useAbove ? { bottom: window.innerHeight - rect.top + 4 } : { top: rect.bottom + 4 }),
      });
    }
    function closeOutside(event) {
      if (event.target !== input.current && !popup.current?.contains(event.target)) setOpen(false);
    }
    reposition();
    window.addEventListener('resize', reposition);
    window.addEventListener('scroll', reposition, true);
    viewport?.addEventListener('resize', reposition);
    viewport?.addEventListener('scroll', reposition);
    document.addEventListener('pointerdown', closeOutside);
    return () => {
      window.removeEventListener('resize', reposition);
      window.removeEventListener('scroll', reposition, true);
      viewport?.removeEventListener('resize', reposition);
      viewport?.removeEventListener('scroll', reposition);
      document.removeEventListener('pointerdown', closeOutside);
    };
  }, [visible]);

  useEffect(() => {
    popup.current?.querySelector('[aria-selected="true"]')?.scrollIntoView?.({ block: 'nearest' });
  }, [active]);

  function choose(index) {
    setOpen(false);
    setActive(-1);
    if (index === current.items.length) onViewAll(query);
    else onSelect(current.items[index]);
  }

  function onKeyDown(event) {
    if (event.nativeEvent.isComposing) return;
    if (event.key === 'Tab') setOpen(false);
    if (event.key === 'Escape' && visible) {
      event.preventDefault();
      setOpen(false);
    }
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      if (query.length < 2) return;
      event.preventDefault();
      setOpen(true);
      if (options) setActive(index => event.key === 'ArrowDown'
        ? (index + 1) % options : index <= 0 ? options - 1 : index - 1);
    }
    if (event.key === 'Enter') {
      setOpen(false);
      if (visible && (active >= 0 || (onViewAll && (type !== 'email' || !input.current.checkValidity())))) {
        event.preventDefault();
        if (active >= 0 && active < options) choose(active);
        else onViewAll?.(query);
      }
    }
  }

  return <div className="entity-autocomplete">
    <Search size={17} aria-hidden="true"/>
    <input ref={input} type={type} name={name} aria-label={label} placeholder={placeholder} value={value}
      disabled={disabled} required={required} maxLength={maxLength} role="combobox" autoComplete="off"
      aria-autocomplete="list" aria-expanded={visible} aria-controls={visible ? popupId : undefined}
      aria-activedescendant={visible && active >= 0 && active < options ? `${id}-option-${active}` : undefined}
      onFocus={() => setOpen(true)} onBlur={() => setOpen(false)} onClick={() => setOpen(true)} onKeyDown={onKeyDown}
      onChange={event => { setActive(-1); setOpen(true); onChange(event.target.value); }}/>
    {visible && position && createPortal(<div className="entity-suggestions" style={position} ref={popup}
      onMouseDown={event => event.preventDefault()}>
      {current.loading && <p role="status">Searching…</p>}
      {current.error && <p role="status">Suggestions are unavailable. Try searching again.</p>}
      {!current.loading && !current.error && !current.items.length && <p role="status">No results found</p>}
      <ul id={popupId} role="listbox" aria-label={`${label} suggestions`} aria-busy={Boolean(current.loading)}>
        {current.items.map((item, index) => {
          const { title, detail } = suggestion(resource, item);
          const meta = getMeta?.(item);
          const key = item.product_id ?? item.customer_id ?? item.order_id ?? item.invoice_id ?? item.user_id;
          return <li role="option" key={key} id={`${id}-option-${index}`} aria-selected={active === index}
            aria-label={[title, detail, meta].filter(Boolean).join(' · ')}
            onClick={() => choose(index)}><strong>{highlight(title, query)}</strong>
            <small>{highlight(detail, query)}</small>{meta && <small>{meta}</small>}</li>;
        })}
        {onViewAll && !current.loading && !current.error && <li role="option" className="entity-view-all"
          id={`${id}-option-${current.items.length}`} aria-selected={active === current.items.length}
          onClick={() => choose(current.items.length)}>View all matching results</li>}
      </ul>
    </div>, document.body)}
  </div>;
}
