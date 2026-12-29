import React, { useEffect, useRef, useState } from 'react';
import { X, Package, ChevronLeft, ChevronRight, ArrowUpDown, AlertCircle } from 'lucide-react';
import { money } from '../services/policy';
import { imageFor } from '../services/product-images';
import { useApp } from '../contexts/AppContext';

export const Badge = ({ children, tone = '' }) => <span className={`badge ${tone}`}>{children}</span>;
export function Empty({ title = 'Nothing here yet', children }) { return <div className="empty"><Package size={34}/><h3>{title}</h3><div className="empty-description">{children || 'Try a different search or come back later.'}</div></div>; }
export function ResourceState({ state, children }) {
  if (state.loading) return <div role="status" className="loading"><span className="spinner"/> Loading records…</div>;
  if (state.error) return <div role="alert" className="error-box"><AlertCircle/><div><strong>We couldn’t load this view</strong><p>{state.error}</p><button className="button secondary" onClick={state.retry}>Try again</button></div></div>;
  return children;
}
export function PageHeading({ eyebrow, title, description, action }) {
  return <header className="page-heading"><div><div className="eyebrow">{eyebrow}</div><h1>{title}</h1><p>{description}</p></div>{action}</header>;
}
export function Stat({ title, value, icon: Icon, note }) {
  return <article className="stat"><span className="stat-icon">{Icon && <Icon size={20}/>}</span><p>{title}</p><strong>{value}</strong><small>{note}</small></article>;
}
export function ProductArt({ product, index = 0, small = false, priority = false }) {
  const app = useApp();
  const localDemo = app?.demo && ['127.0.0.1', 'localhost', '[::1]'].includes(window.location.hostname);
  const supplied = product.catalog_metadata?.images?.[0];
  const image = supplied ? { src: supplied, alt: product.catalog_metadata.name || product.description || product.stock_code, kind: 'catalog' } : imageFor(product, { localDemo });
  const [failed, setFailed] = useState(null);
  return <div className={`product-art art-${index % 4} ${small ? 'small' : ''} ${image && failed !== image.src ? 'has-photo' : ''}`}>
      {image && failed !== image.src ? <><img src={image.src} alt={image.alt} loading={priority ? 'eager' : 'lazy'} decoding="async" referrerPolicy="no-referrer" onError={() => setFailed(image.src)}/><span className="image-disclosure">{image.kind === 'catalog' ? 'Catalog image' : image.kind === 'reference' ? 'Reference photo' : 'AI illustration'}</span></> : <><Package aria-label="Product photo unavailable" size={small ? 25 : 62} strokeWidth={1}/><span>PHOTO NOT AVAILABLE</span></>}
  </div>;
}
export function Pagination({ page, total, onPage, size = 12 }) {
  if (!total) return null;
  const pages = Math.max(1, Math.ceil(total / size));
  return <div className="pagination"><span>{total.toLocaleString()} {total === 1 ? 'record' : 'records'} · Page {page} of {pages}</span><div><button aria-label="Previous page" disabled={page <= 1} onClick={() => onPage(page - 1)}><ChevronLeft size={17}/></button><button aria-label="Next page" disabled={page >= pages} onClick={() => onPage(page + 1)}><ChevronRight size={17}/></button></div></div>;
}
export function DataTable({ columns, rows, rowKey, sort, setSort, label }) {
  if (!rows.length) return <Empty title="No matching records"/>;
  return <div className="table-scroll"><table aria-label={label}>
    <thead><tr>{columns.map(col => <th key={col.key} scope="col"
      aria-sort={sort.key === col.key ? (sort.reverse ? 'descending' : 'ascending') : undefined}>
      {col.sortable ? <button className="sort-button" onClick={() => setSort({
        key: col.key, reverse: sort.key === col.key ? !sort.reverse : false,
      })}>{col.label}<ArrowUpDown size={13}/></button> : col.label}
    </th>)}</tr></thead>
    <tbody>{rows.map(row => <tr key={row[rowKey]}>{columns.map(col =>
      <td key={col.key}>{col.render ? col.render(row) : row[col.key] ?? 'Not provided'}</td>
    )}</tr>)}</tbody>
  </table></div>;
}
export function Modal({ title, onClose, children, className = '' }) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    const previous = document.activeElement;
    dialog.showModal();
    return () => { dialog.close(); previous?.focus(); };
  }, []);
  return <dialog ref={ref} className={`modal ${className}`.trim()} onCancel={event => { event.preventDefault(); onClose(); }} aria-labelledby="modal-title"><header><h2 id="modal-title">{title}</h2><button aria-label="Close dialog" onClick={onClose}><X/></button></header>{children}</dialog>;
}
// Accessible SVG plus a text equivalent; no chart requests or third-party assets.
export function Bars({ title, values, currency = true, color = 'blue', source = 'Demo analytics', scroll = false }) {
  const max = Math.max(1, ...values.map(row => Number(row.value)));
  return <section className="panel chart" style={scroll ? {minWidth:0} : undefined}>
    <div className="panel-heading"><h2>{title}</h2><Badge>{source}</Badge></div>
    <div className={scroll ? 'table-scroll' : undefined}>
      <div className="bar-chart" role="img" style={scroll ? {minWidth:values.length * 86} : undefined}
        aria-label={values.map(row => `${row.label}: ${currency ? money(row.value) : row.value}`).join('; ')}>
        {values.map(row => <div className="bar-column" key={row.label}>
          <span>{currency ? money(row.value) : row.value}</span>
          <div className={`bar ${color}`} style={{ height: `${Math.max(3, Number(row.value) / max * 145)}px` }}/>
          <small>{row.label}</small>
        </div>)}
      </div>
    </div>
  </section>;
}
