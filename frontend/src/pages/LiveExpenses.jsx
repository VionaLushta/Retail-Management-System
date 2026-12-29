import React, { useEffect, useState } from 'react';
import { Badge, Empty, Modal, PageHeading, Pagination, ResourceState } from '../components/UI';
import { useApp } from '../contexts/AppContext';

const stages = ['draft', 'submitted', 'approved', 'rejected'];
const amount = (value, currency) => new Intl.NumberFormat('en-GB', {
  style: 'currency', currency, minimumFractionDigits: 2, maximumFractionDigits: 2,
}).format(value);
const dateOnly = value => value?.slice(0, 10) || '—';
const actionTitle = {
  edit: 'Edit expense', create: 'Add expense', archive: 'Archive expense',
  submit: 'Submit for approval', approved: 'Approve expense', rejected: 'Reject expense',
  payment: 'Record payment', category: 'Add expense category', supplier: 'Add supplier',
  budget: 'Add budget',
};

function fields(form) {
  return Object.fromEntries(new FormData(form));
}

function CategoryField({ categories, initial }) {
  return <label>Category<select name="category_id" defaultValue={initial || ''} required>
    <option value="" disabled>Select category</option>
    {categories.map(row => <option key={row.category_id} value={row.category_id}>{row.name}</option>)}
  </select></label>;
}

function AmountFields({ row }) {
  return <div className="form-grid">
    <label>Amount<input name="amount" type="number" min="0.01" step="0.01" defaultValue={row?.amount} required/></label>
    <label>Currency<input name="currency" pattern="[A-Z]{3}" maxLength={3} defaultValue={row?.currency || 'GBP'} required/></label>
  </div>;
}

function ExpenseModal({ modal, lookup, close, save, busy, error }) {
  const { kind, row } = modal;
  return <Modal title={actionTitle[kind]} onClose={() => { if (!busy) close(); }}>
    <form onSubmit={event => { event.preventDefault(); save(fields(event.currentTarget)); }}>
      {['edit', 'create'].includes(kind) && <>
        <label>Title<input name="title" maxLength={200} defaultValue={row?.title} required/></label>
        <label>Description<textarea name="description" maxLength={4000} defaultValue={row?.description || ''}/></label>
        <CategoryField categories={lookup.categories} initial={row?.category_id}/>
        <label>Supplier<select name="supplier_id" defaultValue={row?.supplier_id || ''}>
          <option value="">No supplier</option>
          {lookup.suppliers.map(item => <option key={item.supplier_id} value={item.supplier_id}>{item.name}</option>)}
        </select></label>
        <AmountFields row={row}/>
        <label>Expense date<input name="expense_date" type="date" defaultValue={row?.expense_date} required/></label>
      </>}
      {['category', 'supplier'].includes(kind) && <label>Name<input name="name" required maxLength={kind === 'category' ? 120 : 200}/></label>}
      {kind === 'budget' && <>
        <CategoryField categories={lookup.categories}/>
        <AmountFields/>
        <label>Period<select name="period_kind"><option value="monthly">Monthly</option><option value="annual">Annual</option></select></label>
        <label>Period start<input name="period_start" type="date" required/></label>
      </>}
      {['approved', 'rejected'].includes(kind) && <label>{kind === 'rejected' ? 'Reason for rejection' : 'Decision note'}
        <textarea name="note" maxLength={2000} required={kind === 'rejected'}/></label>}
      {kind === 'payment' && <label>Payment method<input name="method" maxLength={100} required/></label>}
      {['archive', 'submit', 'approved', 'rejected', 'payment'].includes(kind) && <p>{row.title} · {amount(row.amount, row.currency)}</p>}
      {error && <p role="alert">{error}</p>}
      <div className="button-group">
        <button className="button secondary" type="button" disabled={busy} onClick={close}>Cancel</button>
        <button className="button primary" disabled={busy}>{busy ? 'Saving…' : actionTitle[kind]}</button>
      </div>
    </form>
  </Modal>;
}

function ExpenseTable({ items, user, open, showHistory }) {
  const manager = user.role === 'expense_manager';
  const admin = user.role === 'super_admin';
  return <div className="table-scroll"><table>
    <thead><tr><th>Expense</th><th>Category</th><th>Date</th><th>Amount</th><th>Approval</th><th>Payment</th><th>Actions</th></tr></thead>
    <tbody>{items.map(row => <tr key={row.expense_id}>
      <td><strong>{row.title}</strong><small>{row.supplier || ''}</small></td>
      <td>{row.category}</td><td>{row.expense_date}</td><td>{amount(row.amount, row.currency)}</td>
      <td><Badge>{row.approval_status}</Badge></td><td>{row.paid_at ? 'Paid' : 'Unpaid'}</td>
      <td><div className="button-group">
        <button onClick={() => showHistory(row.expense_id)}>History</button>
        {manager && row.approval_status === 'draft' && <>
          <button onClick={() => open('edit', row)}>Edit</button>
          <button onClick={() => open('submit', row)}>Submit</button>
        </>}
        {manager && ['draft', 'rejected'].includes(row.approval_status) && <button onClick={() => open('archive', row)}>Archive</button>}
        {admin && row.approval_status === 'submitted' && <>
          <button onClick={() => open('approved', row)}>Approve</button>
          <button onClick={() => open('rejected', row)}>Reject</button>
        </>}
        {(manager || admin) && row.approval_status === 'approved' && !row.paid_at && <button onClick={() => open('payment', row)}>Record payment</button>}
      </div></td>
    </tr>)}</tbody>
  </table></div>;
}

function BudgetTable({ budgets }) {
  return <div className="table-scroll"><table>
    <thead><tr><th>Category</th><th>Period</th><th>Budget</th><th>Approved expenses</th><th>Remaining</th><th>Utilization</th></tr></thead>
    <tbody>{budgets.map(row => <tr key={row.budget_id}>
      <td>{row.category}</td><td>{row.period_start} · {row.period_kind}</td>
      <td>{amount(row.amount, row.currency)}</td><td>{amount(row.actual, row.currency)}</td>
      <td>{amount(row.remaining, row.currency)}</td>
      <td>{row.utilization}%{Number(row.remaining) < 0 && <strong> · Over budget</strong>}</td>
    </tr>)}</tbody>
  </table></div>;
}

export default function LiveExpenses() {
  const { api, demo, user } = useApp();
  if (demo) return <Empty title="Expenses require a live staff session"/>;
  return <ExpenseWorkspace api={api} user={user}/>;
}

function ExpenseWorkspace({ api, user }) {
  const manager = user.role === 'expense_manager';
  const admin = user.role === 'super_admin';
  const [filters, setFilters] = useState({});
  const [page, setPage] = useState(1);
  const [revision, setRevision] = useState(0);
  const [state, setState] = useState({ loading: true });
  const [modal, setModal] = useState(null);
  const [history, setHistory] = useState(null);
  const [audit, setAudit] = useState(null);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const reload = () => setRevision(value => value + 1);
  useEffect(() => {
    const controller = new AbortController();
    const request = { signal: controller.signal };
    setState({ loading: true });
    Promise.all([
      api.expenseList({ ...filters, page }, request),
      manager ? api.expenseLookups(request) : null,
      api.expenseBudgets(request),
    ]).then(([list, lookup, budgets]) => {
      if (!controller.signal.aborted) setState({ list, lookup, budgets });
    }).catch(failure => { if (!controller.signal.aborted) setState({ error: failure.message }); });
    return () => controller.abort();
  }, [api, filters, manager, page, revision]);

  function open(kind, row) {
    setError('');
    setNotice('');
    setModal({ kind, row });
  }

  async function save(body) {
    if (busy) return;
    setBusy(true);
    setError('');
    const { kind, row } = modal;
    try {
      if (['create', 'edit'].includes(kind)) {
        await api.saveExpense({ ...body, category_id: Number(body.category_id), supplier_id: Number(body.supplier_id) || null }, row?.expense_id);
      } else if (kind === 'category' || kind === 'supplier') {
        await api.addExpenseLookup(kind === 'category' ? 'categories' : 'suppliers', body.name);
      } else if (kind === 'budget') {
        await api.addExpenseBudget({ ...body, category_id: Number(body.category_id) });
      } else if (kind === 'approved' || kind === 'rejected') {
        await api.expenseAction(row.expense_id, 'decision', { status: kind, note: body.note });
      } else {
        await api.expenseAction(row.expense_id, kind, kind === 'payment' ? body : undefined);
      }
      setModal(null);
      setNotice('Changes saved.');
      reload();
    } catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }

  async function showHistory(id) {
    setHistory({ loading: true });
    try { setHistory({ data: await api.expenseDetail(id) }); }
    catch (failure) { setHistory({ error: failure.message }); }
  }

  async function showAudit() {
    setAudit({ loading: true });
    try { setAudit({ data: await api.expenseAudit() }); }
    catch (failure) { setAudit({ error: failure.message }); }
  }

  return <>
    <PageHeading title={admin ? 'Expense approvals' : 'Expenses'} eyebrow="FINANCE"
      description="Review operating expenses, payment status and approved spending by budget."/>
    <form className="panel sales-filters" onSubmit={event => {
      event.preventDefault();
      setFilters(Object.fromEntries(Object.entries(fields(event.currentTarget)).filter(([, value]) => value)));
      setPage(1);
    }}>
      <label>Search expenses<input name="search" maxLength={200}/></label>
      <label>Approval<select name="status"><option value="">All</option>{stages.map(stage => <option key={stage}>{stage}</option>)}</select></label>
      <label>From<input name="start" type="date"/></label><label>Through<input name="end" type="date"/></label>
      <button className="button primary">Apply filters</button>
    </form>
    <div className="button-group expense-controls">
      <button className="button secondary" onClick={reload}>Refresh</button>
      <a className="button secondary" href={`/api/expenses/export.csv?${new URLSearchParams(filters)}`}>Export CSV</a>
      <button className="button secondary" onClick={() => window.print()}>Print / Save PDF</button>
      {admin && <button className="button secondary" onClick={showAudit}>Audit log</button>}
      {manager && state.lookup && <>
        <button className="button primary" onClick={() => open('create')} disabled={!state.lookup.categories.length}>Add expense</button>
        <button className="button secondary" onClick={() => open('category')}>Add category</button>
        <button className="button secondary" onClick={() => open('supplier')}>Add supplier</button>
        <button className="button secondary" onClick={() => open('budget')} disabled={!state.lookup.categories.length}>Add budget</button>
      </>}
    </div>
    {notice && <p role="status">{notice}</p>}
    <ResourceState state={{ ...state, retry: reload }}>
      {state.list && <>
        {manager && !state.lookup.categories.length && <p>Create a category to add your first expense.</p>}
        <section className="panel"><h2>Expense totals</h2>
          {state.list.summary.length ? <ul>{state.list.summary.map(row => <li key={`${row.currency}-${row.approval_status}-${row.paid}`}>
            {row.approval_status} · {row.paid ? 'Paid' : 'Unpaid'} · {row.count} · {amount(row.amount, row.currency)}
          </li>)}</ul> : <p>No expense records match the filters.</p>}
        </section>
        <section className="panel"><h2>Expense records</h2>
          <ExpenseTable items={state.list.items} user={user} open={open} showHistory={showHistory}/>
          <Pagination total={state.list.total} page={page} onPage={setPage}/>
        </section>
        <section className="panel"><h2>Budgets</h2>
          {state.budgets.length ? <BudgetTable budgets={state.budgets}/> : <p>No budgets have been recorded.</p>}
        </section>
      </>}
    </ResourceState>
    {modal && <ExpenseModal modal={modal} lookup={state.lookup} close={() => setModal(null)} save={save} busy={busy} error={error}/>}
    {history && <Modal title="Expense history" onClose={() => setHistory(null)}>
      {history.loading && <p role="status">Loading history…</p>}{history.error && <p role="alert">{history.error}</p>}
      {history.data && <><p>{history.data.title} · {history.data.approval_status}</p><p>{history.data.description}</p>
        <ul>{history.data.history.map((row, index) => <li key={index}>{dateOnly(row.occurred_at)} · {row.status}{row.note && ` · ${row.note}`}</li>)}</ul>
      </>}
    </Modal>}
    {audit && <Modal title="Expense audit log" onClose={() => setAudit(null)}>
      {audit.loading && <p role="status">Loading audit log…</p>}{audit.error && <p role="alert">{audit.error}</p>}
      {audit.data && <ul>{audit.data.map(row => <li key={row.audit_id}>{row.occurred_at} · User {row.actor_id} · {row.action} · {row.resource} {row.resource_id}</li>)}</ul>}
    </Modal>}
  </>;
}
