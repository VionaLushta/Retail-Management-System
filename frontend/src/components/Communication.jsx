import React, { useEffect, useRef, useState } from 'react';
import { Archive, Bell, MessageSquare, Plus, Reply, Send } from 'lucide-react';
import { Link, useSearchParams } from 'react-router-dom';
import { useApp } from '../contexts/AppContext';
import { roles } from '../services/policy';
import './communication.css';

const intervals = 8000;
const stamp = value => new Date(value).toLocaleString();
const shortName = name => name.split(' ').filter(Boolean).slice(0, 2).map(part => part[0]).join('');
const titleFor = role => roles[role]?.title ?? role;
export function communicationPath(role, page) {
  if (role === 'logistics_manager') return '/logistics-manager/' + page;
  if (role === 'customer') return '/store/account/' + (page === 'messages' ? 'support' : page);
  return '/admin/' + page;
}

function usePolling(load, dependencies) {
  const [state, setState] = useState({ loading: true });
  useEffect(() => {
    const controller = new AbortController();
    let timer;
    setState({ loading: true });
    async function update() {
      try {
        const data = await load(controller.signal);
        if (!controller.signal.aborted) setState({ data });
      } catch (error) {
        if (!controller.signal.aborted) setState(previous => ({ data: previous.data, error: error.status === 503 ? 'Communication storage is unavailable.' : error.message }));
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(update, intervals);
      }
    }
    void update();
    return () => { controller.abort(); clearTimeout(timer); };
  }, dependencies);
  return state;
}

function orderPath(role, id, category) {
  if (role === 'customer') return '/store/orders/' + id;
  if (role === 'logistics_manager') return '/logistics-manager/' + (category === 'order' ? 'orders' : 'shipments') + '?order=' + id;
  return '/app/orders/' + id;
}

function NoticeList({ items, role, onRead }) {
  return <ul className="comm-notices">{items.map(item => {
    const href = item.thread_id ? communicationPath(role, 'messages') + '?thread=' + item.thread_id
      : item.order_id ? orderPath(role, item.order_id, item.category) : null;
    return <li key={item.event_key}>
      <div><strong>{href ? <Link to={href}>{item.title}</Link> : item.title}</strong>
        <small>{item.category} · {stamp(item.created_at)}</small></div>
      {!item.read_at && <button type="button" className="button secondary" onClick={() => onRead(item.event_key)}>Mark read</button>}
    </li>;
  })}</ul>;
}

export function NotificationBell() {
  const { api, user, demo } = useApp();
  if (!['customer', 'super_admin', 'logistics_manager'].includes(user?.role)) return null;
  if (demo) return <div className="comm-header-actions">
    <Link className="comm-message-link" to={communicationPath(user.role, 'messages')} aria-label="Messages" title="Messages"><MessageSquare size={19}/></Link>
    <Link className="comm-message-link" to={communicationPath(user.role, 'notifications')} aria-label="Notifications" title="Notifications"><Bell size={19}/></Link>
  </div>;
  if (!api.communicationList) return null;
  return <LiveBell key={user.user_id} api={api} role={user.role}/>;
}

function LiveBell({ api, role }) {
  const [revision, refresh] = useState(0);
  const [error, setError] = useState('');
  const state = usePolling(signal => api.communicationList('notifications', {}, signal), [api, revision]);
  async function read(key) {
    setError('');
    try { await api.markNotificationsRead(key); refresh(value => value + 1); }
    catch (failure) { setError(failure.message); }
  }
  const messageLabel = role === 'customer' ? 'Support messages' : 'Messages';
  return <div className="comm-header-actions">
  <Link className="comm-message-link" to={communicationPath(role, 'messages')} aria-label={messageLabel} title={messageLabel}>
    <MessageSquare size={19}/>{state.data?.unread_messages > 0 && <span className="comm-count" aria-label={`${state.data.unread_messages} unread messages`}>{state.data.unread_messages}</span>}
  </Link>
  <details className="comm-bell"><summary aria-label="Notifications" title="Notifications"><Bell size={19}/>{state.data?.unread > 0 && <span>{state.data.unread}</span>}</summary>
    <div className="comm-bell-panel"><strong>Notifications</strong>
      {(error || state.error) && <p role="alert">{error || state.error}</p>}
      {state.loading && <p role="status">Loading notifications…</p>}
      {state.data?.items?.length ? <NoticeList items={state.data.items.slice(0, 5)} role={role} onRead={read}/>
        : state.data && <p>No notifications yet.</p>}
      <Link to={communicationPath(role, 'notifications')}>View notification history</Link>
    </div>
  </details>
  </div>;
}

export function NotificationCenter() {
  const { demo } = useApp();
  return demo ? <DemoCommunicationUnavailable title="Notifications"/> : <LiveNotificationCenter/>;
}

function LiveNotificationCenter() {
  const { api, user } = useApp();
  const [unread, setUnread] = useState(false);
  const [page, setPage] = useState(1);
  const [revision, refresh] = useState(0);
  const [error, setError] = useState('');
  const state = usePolling(signal => api.communicationList('notifications', { unread, page }, signal), [api, unread, page, revision]);
  async function read(key) {
    try { await api.markNotificationsRead(key); setError(''); refresh(value => value + 1); }
    catch (failure) { setError(failure.message); }
  }
  return <section className="comm-root comm-notification-page">
    <h1>Notifications</h1><div className="comm-actions">
      <label>Show<select value={unread ? 'unread' : 'all'} onChange={event => { setUnread(event.target.value === 'unread'); setPage(1); }}>
        <option value="all">All notifications</option><option value="unread">Unread</option></select></label>
      <button className="button secondary" disabled={!state.data?.unread} onClick={() => read(null)}>Mark all as read</button>
    </div>
    {(error || state.error) && <p role="alert">{error || state.error}</p>}
    {state.loading && <p role="status">Loading notifications…</p>}
    {state.data && (state.data.items.length ? <NoticeList items={state.data.items.slice(0, 25)} role={user.role} onRead={read}/> : <p>No notifications in this view.</p>)}
    <Pager page={page} next={state.data?.items.length > 25} update={setPage}/>
  </section>;
}

function Pager({ page, next, update }) {
  if (page === 1 && !next) return null;
  return <div className="comm-actions">
    <button className="button secondary" disabled={page === 1} onClick={() => update(page - 1)}>Previous</button>
    <span>Page {page}</span>
    <button className="button secondary" disabled={!next || page === 10000} onClick={() => update(page + 1)}>Next</button>
  </div>;
}

export default function CommunicationCenter() {
  const { demo } = useApp();
  return demo ? <DemoCommunicationUnavailable title="Communication Center"/> : <LiveCommunicationCenter/>;
}

function DemoCommunicationUnavailable({ title }) {
  const { exitDemo } = useApp();
  return <section className="comm-root comm-demo-unavailable">
    <header className="comm-heading"><h1>{title}</h1></header>
    <div className="comm-placeholder" role="status">
      <MessageSquare size={28}/>
      <p>This synthetic workspace has no real messages or notification history.</p>
      <button className="button secondary" onClick={exitDemo}>Return to live sign-in</button>
    </div>
  </section>;
}

function LiveCommunicationCenter() {
  const { api, user } = useApp();
  const [params, setParams] = useSearchParams();
  const selected = params.get('thread');
  const [term, setTerm] = useState('');
  const [archived, setArchived] = useState(false);
  const [page, setPage] = useState(1);
  const [revision, refresh] = useState(0);
  const [compose, setCompose] = useState(() => Boolean(params.get('order')));
  const update = () => refresh(value => value + 1);
  const state = usePolling(signal => api.communicationList('threads', { archived, page, search: term.trim() }, signal), [api, archived, page, term, revision]);
  const threads = state.data?.slice(0, 25) ?? [];
  const thread = threads.find(row => row.id === selected);
  function select(id) {
    setCompose(false); setParams(id ? { thread: id } : {});
  }
  return <section className="comm-root">
    <header className="comm-heading"><h1>{user.role === 'customer' ? 'Customer support' : 'Messages'}</h1>
      <button className="button primary" onClick={() => { setCompose(true); setParams({}); }}><Plus size={16}/> New conversation</button>
    </header>
    <div className="comm-grid">
      <aside className="comm-sidebar" aria-label="Conversations">
        <input type="search" aria-label="Search conversations" placeholder="Search conversations" maxLength={100} value={term} onChange={event => { setTerm(event.target.value); setPage(1); }}/>
        <label className="comm-toggle"><input type="checkbox" checked={archived} onChange={event => { setArchived(event.target.checked); setPage(1); select(null); }}/> Archived</label>
        {state.loading && <p role="status">Loading conversations…</p>}
        {state.error && <p role="alert">{state.error}</p>}
        {state.data && !threads.length && <p>No conversations in this view.</p>}
        {threads.map(row => <button key={row.id} className="comm-thread" aria-pressed={selected === row.id} onClick={() => select(row.id)}>
          <span className="comm-avatar">{shortName(row.peer_name)}</span><span><strong>{row.subject}</strong><small>{row.peer_name} · {titleFor(row.peer_role)}</small></span>
          {row.unread > 0 && <b aria-label={row.unread + ' unread messages'}>{row.unread}</b>}
        </button>)}
        <Pager page={page} next={state.data?.length > 25} update={setPage}/>
      </aside>
      {compose ? <Compose key={params.get('order') || 'new'} api={api} role={user.role} initialOrder={params.get('order')} initialSubject={params.get('subject')} onCreated={id => { setArchived(false); setPage(1); setTerm(''); select(id); update(); }}/>
        : selected ? <Thread key={selected} api={api} user={user} id={selected} thread={thread} archived={archived} update={update} close={() => select(null)}/>
        : <div className="comm-placeholder"><MessageSquare size={28}/><p>Select a conversation or start a new one.</p></div>}
    </div>
  </section>;
}

async function readAttachment(file) {
  if (!file?.size) return null;
  if (file.size > 1048576 || !['image/png', 'image/jpeg', 'application/pdf'].includes(file.type)) {
    throw new Error('Choose a PNG, JPEG or PDF up to 1 MB.');
  }
  const base64 = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(',')[1]);
    reader.onerror = () => reject(new Error('Unable to read attachment.'));
    reader.readAsDataURL(file);
  });
  return { media_type: file.type, base64 };
}

function AttachmentInput() {
  return <label>Attachment (optional)<input type="file" name="attachment" accept="image/png,image/jpeg,application/pdf"/></label>;
}

function Compose({ api, role, initialOrder, initialSubject, onCreated }) {
  const customer = role === 'customer';
  const [staff, setStaff] = useState([]);
  const [search, setSearch] = useState('');
  const [recipient, setRecipient] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const attempt = useRef(null);
  useEffect(() => {
    if (customer) return;
    const controller = new AbortController();
    api.communicationList('staff', {}, controller.signal).then(setStaff).catch(failure => {
      if (!controller.signal.aborted) setError(failure.message);
    });
    return () => controller.abort();
  }, [api, customer]);
  async function submit(event) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const values = { subject: fields.get('subject'), body: fields.get('message'),
      ...(fields.get('order') && { order_id: fields.get('order') }),
      ...(!customer && { recipient_id: recipient }) };
    setBusy(true); setError('');
    try {
      const attachment = await readAttachment(fields.get('attachment'));
      if (attachment) values.attachment = attachment;
      const key = JSON.stringify(values);
      if (attempt.current?.key !== key) attempt.current = { key, id: crypto.randomUUID(), thread_id: crypto.randomUUID() };
      const { id } = await api.createConversation({ ...values, id: attempt.current.id, thread_id: attempt.current.thread_id });
      onCreated(id);
    } catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  return <form className="comm-compose" onSubmit={submit}>
    <h2>{customer ? 'Contact support' : 'New staff conversation'}</h2>
    {!customer && <>
      <label>Find staff<input type="search" value={search} onChange={event => setSearch(event.target.value)}/></label>
      <label>Recipient<select required value={recipient} onChange={event => setRecipient(event.target.value)}>
        <option value="">Select a staff member</option>{staff.filter(row => row.user_id === recipient ||
          (row.first_name + ' ' + row.last_name + ' ' + titleFor(row.role)).toLowerCase().includes(search.trim().toLowerCase()))
          .map(row => <option key={row.user_id} value={row.user_id}>{row.first_name} {row.last_name} · {titleFor(row.role)}</option>)}
      </select></label>
    </>}
    <label>Subject<input name="subject" maxLength={120} required defaultValue={initialSubject || ''}/></label>
    <label>Order number (optional)<input name="order" inputMode="numeric" pattern="[0-9]{1,19}" defaultValue={initialOrder || ''}/></label>
    <label>Message<textarea name="message" maxLength={4000} required/></label>
    <AttachmentInput/>
    {error && <p role="alert">{error}</p>}
    <button className="button primary" disabled={busy}><Send size={16}/> Send message</button>
  </form>;
}

function Thread({ api, user, id, thread, archived, update, close }) {
  const [page, setPage] = useState(1);
  const [revision, refresh] = useState(0);
  const [replyTo, setReplyTo] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const attempt = useRef(null);
  const state = usePolling(signal => api.communicationThread(id, 'list', { page, signal }), [api, id, page, revision]);
  const unread = state.data?.some(row => row.sender_id !== String(user.user_id) && !row.read_at);
  useEffect(() => {
    if (!unread || page !== 1) return;
    api.communicationThread(id, 'read').then(update).catch(failure => setError(failure.message));
  }, [api, id, page, unread]);
  async function send(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    setBusy(true); setError('');
    try {
      const body = fields.get('message');
      const attachment = await readAttachment(fields.get('attachment'));
      const key = JSON.stringify([body, replyTo?.id, attachment]);
      if (attempt.current?.key !== key) attempt.current = { key, id: crypto.randomUUID() };
      await api.communicationThread(id, 'reply', { body: { id: attempt.current.id, body, reply_to: replyTo?.id ?? null, attachment } });
      attempt.current = null; form.reset(); setReplyTo(null); setPage(1); refresh(value => value + 1); update();
    } catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  return <div className="comm-chat">
    <header className="comm-heading"><div><h2>{thread?.subject ?? 'Conversation'}</h2>
      {thread?.order_id && <Link className="comm-reference" to={orderPath(user.role, thread.order_id, 'order')}>Order #{thread.order_id}</Link>}</div>
      {thread && <button className="button secondary" onClick={async () => {
        try { await api.communicationThread(id, 'archive', { body: { archived: !archived } }); close(); update(); }
        catch (failure) { setError(failure.message); }
      }}><Archive size={16}/> {archived ? 'Reopen' : 'Archive'}</button>}
    </header>
    {state.loading && <p role="status">Loading messages…</p>}
    {(state.error || error) && <p role="alert">{state.error || error}</p>}
    <ol className="comm-timeline">{state.data?.slice(0, 50).reverse().map(row => {
      const own = row.sender_id === String(user.user_id);
      return <li key={row.id} className={own ? 'comm-own' : ''}><span className="comm-avatar">{shortName(row.sender_name)}</span><article>
        <strong>{row.sender_name} · {titleFor(row.sender_role)}</strong>
        {row.reply_to && <small>Reply to {state.data.find(message => message.id === row.reply_to)?.sender_name || 'an earlier message'}</small>}
        <p>{row.body}</p>{row.attachment_type && <a href={`/api/communication/threads/${id}/attachments/${row.id}`} download>Download attachment</a>}<small>{stamp(row.created_at)}{own && ' · ' + (row.read_at ? 'Read' : 'Sent')}</small>
        <button type="button" className="text-link" onClick={() => setReplyTo(row)}><Reply size={14}/> Reply</button>
      </article></li>;
    })}</ol>
    <Pager page={page} next={state.data?.length > 50} update={setPage}/>
    {state.data && <form className="comm-compose" onSubmit={send}>
      {replyTo && <p>Replying to {replyTo.sender_name} <button type="button" onClick={() => setReplyTo(null)}>Cancel reply</button></p>}
      <label>Message<textarea name="message" maxLength={4000} required/></label>
      <AttachmentInput/>
      <button className="button primary" disabled={busy}><Send size={16}/> Send message</button>
    </form>}
  </div>;
}
