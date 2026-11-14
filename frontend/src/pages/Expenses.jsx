import React, { useState } from 'react';
import { Plus, Pencil, Trash2, Eye, Search, Wallet } from 'lucide-react';
import { expenses as baseline } from '../demo/fixtures';
import { useApp } from '../contexts/AppContext';
import { Badge, Bars, Empty, Modal, PageHeading, Stat } from '../components/UI';
import { money, pence } from '../services/policy';
export default function Expenses() {
  const { demo, user } = useApp();
  const [rows, setRows] = useState(() => baseline.map(row => ({ ...row })));
  const [query, setQuery] = useState('');
  const [modal, setModal] = useState(null);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  if (!demo || user.role !== 'expense_demo') return <Empty title="Expense workspace unavailable">No approved expense model or endpoint exists.</Empty>;
  function open(kind,row = null) { setError(''); setModal({kind,row}); }
  function save(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    try {
      if (pence(form.get('amount')) <= 0) throw new Error();
      const date = form.get('date');
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) throw new Error();
      const row = { id: modal.row?.id ?? Math.max(0,...rows.map(r => r.id))+1,
        title: form.get('title').trim(), amount: form.get('amount'), date, category: form.get('category'), note: form.get('note').trim() };
      if (!row.title) throw new Error();
      setRows(current => modal.row ? current.map(item => item.id === row.id ? row : item) : [...current,row]);
      setModal(null); setNotice('Demo expense updated in this page’s memory only. Nothing was saved to PostgreSQL.');
    } catch { setError('Enter a title, a valid date and a positive amount with at most two decimal places.'); }
  }
  const categories = ['Premises','Logistics','Software','Other'].map(label => ({ label, value: rows.filter(r => r.category === label).reduce((total,r) => total+pence(r.amount),0)/100 }));
  const shown = rows.filter(r => `${r.title} ${r.category}`.toLowerCase().includes(query.toLowerCase()));
  return <><PageHeading eyebrow="FINANCE · ISOLATED DEMO" title="Expense workspace" description="A clear view of costs, without touching your business data." action={<button className="button primary" onClick={() => open('add')}><Plus size={17}/> Add demo expense</button>}/><div className="notice">DEMO DATA · Add, edit and delete only affect this page’s memory. Leaving the page resets these records.</div>{notice && <p role="status" className="success-box">{notice}</p>}<div className="stats-grid"><Stat title="Demo expenses" value={money(rows.reduce((t,r) => t+pence(r.amount),0)/100)} icon={Wallet} note="Current in-memory workspace"/><Stat title="Expense records" value={rows.length} note="Never persisted"/></div><Bars title="Current demo expense distribution" values={categories} color="mint"/><section className="panel"><div className="table-toolbar"><div className="search-field"><Search size={17}/><input aria-label="Search expenses" placeholder="Search title or category…" value={query} onChange={e => setQuery(e.target.value)}/></div></div><div className="table-scroll"><table><thead><tr><th>Expense</th><th>Category</th><th>Date</th><th>Amount</th><th>Demo actions</th></tr></thead><tbody>{shown.map(row => <tr key={row.id}><td><strong>{row.title}</strong></td><td><Badge>{row.category}</Badge></td><td>{row.date}</td><td>{money(row.amount)}</td><td><div className="button-group"><button aria-label={`View ${row.title}`} onClick={() => open('view',row)}><Eye size={17}/></button><button aria-label={`Edit ${row.title}`} onClick={() => open('edit',row)}><Pencil size={17}/></button><button aria-label={`Delete ${row.title}`} onClick={() => open('delete',row)}><Trash2 size={17}/></button></div></td></tr>)}</tbody></table>{!shown.length && <Empty/>}</div></section>{modal && <Modal title={modal.kind === 'add' ? 'Add demo expense' : `${modal.kind[0].toUpperCase()+modal.kind.slice(1)} demo expense`} onClose={() => setModal(null)}>{modal.kind === 'delete' ? <><p>Remove this synthetic record from page memory? No database operation is performed.</p><button className="button danger" onClick={() => { setRows(items => items.filter(r => r.id !== modal.row.id)); setModal(null); setNotice('Demo expense removed from page memory only.'); }}>Remove demo expense</button></> : modal.kind === 'view' ? <dl>{['title','category','date','amount','note'].map(field => <React.Fragment key={field}><dt>{field}</dt><dd>{modal.row[field] || 'Not provided'}</dd></React.Fragment>)}</dl> : <form onSubmit={save}><label>Title<input name="title" defaultValue={modal.row?.title} maxLength={100} required/></label><div className="form-grid"><label>Amount (GBP)<input name="amount" type="number" min="0.01" step="0.01" defaultValue={modal.row?.amount} required/></label><label>Date<input name="date" type="date" defaultValue={modal.row?.date} required/></label></div><label>Category<select name="category" defaultValue={modal.row?.category || 'Other'}>{categories.map(c => <option key={c.label}>{c.label}</option>)}</select></label><label>Notes<textarea name="note" maxLength={400} defaultValue={modal.row?.note}/></label>{error && <p role="alert" className="field-error">{error}</p>}<p className="muted">Synthetic demo only. Do not enter real financial or personal information.</p><button className="button primary">Save in demo memory</button></form>}</Modal>}</>;
}
