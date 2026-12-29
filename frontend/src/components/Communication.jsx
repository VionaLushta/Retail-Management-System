import React, { useEffect, useRef, useState } from 'react';
import { Archive, ArrowLeft, Bell, FileText, Inbox, Mail, MailCheck, MessageSquare, Paperclip, Plus, Reply, Search, Send, Star } from 'lucide-react';
import { Link, useLocation, useSearchParams } from 'react-router-dom';
import { useApp } from '../contexts/AppContext';
import { roles } from '../services/policy';
import { Modal } from './UI';
import './communication.css';

const intervals = 10000;
const stamp = value => new Date(value).toLocaleString();
const shortName = name => name.split(' ').filter(Boolean).slice(0, 2).map(part => part[0]).join('');
const titleFor = role => roles[role]?.title ?? role;
export function communicationPath(role, page) {
  if (role === 'courier') return '/courier/' + page;
  if (role === 'logistics_manager') return '/logistics-manager/' + page;
  if (role === 'customer') return '/store/account/' + (page === 'messages' ? 'support' : page);
  return '/admin/' + page;
}

function usePolling(load, dependencies, interval = intervals) {
  const [state, setState] = useState({ loading: true });
  useEffect(() => {
    const controller = new AbortController();
    let timer;
    setState(previous => ({ ...previous, loading: previous.data == null }));
    async function update() {
      try {
        const data = await load(controller.signal);
        if (!controller.signal.aborted) setState({ data });
      } catch (error) {
        if (!controller.signal.aborted) setState(previous => ({ data: previous.data, error: error.status === 503 ? 'Communication storage is unavailable.' : error.message }));
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(update, interval);
      }
    }
    void update();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [...dependencies, interval]);
  return state;
}

function orderPath(role, id, category) {
  if (role === 'customer') return '/store/orders/' + id;
  if (role === 'courier') return '/courier?order=' + encodeURIComponent(id);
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
  const { api, user, demo, accountApi, stream } = useApp();
  if (!['customer', 'super_admin', 'logistics_manager', 'courier'].includes(user?.role)) return null;
  if (demo) return <div className="comm-header-actions">
    <Link className="comm-message-link" to={communicationPath(user.role, 'messages')} aria-label="Messages" title="Messages"><MessageSquare size={19}/></Link>
    <Link className="comm-message-link" to={communicationPath(user.role, 'notifications')} aria-label="Notifications" title="Notifications"><Bell size={19}/></Link>
  </div>;
  if (!api.communicationList) return null;
  return <LiveBell key={user.user_id} api={accountApi ?? api} role={user.role} noticeVersion={stream?.notificationRevision} connection={stream?.connection}/>;
}

function LiveBell({ api, role, connection, noticeVersion }) {
  const panel = useRef(null);
  const { key } = useLocation();
  useEffect(() => { panel.current.open = false; }, [key]);
  useEffect(() => {
    function dismissOutside(event) {
      if (panel.current.open && !panel.current.contains(event.target)) panel.current.open = false;
    }
    function dismissOnEscape(event) {
      if (event.key !== 'Escape' || !panel.current.open) return;
      panel.current.open = false;
      panel.current.querySelector('summary')?.focus();
    }
    document.addEventListener('pointerdown', dismissOutside);
    document.addEventListener('keydown', dismissOnEscape);
    return () => {
      document.removeEventListener('pointerdown', dismissOutside);
      document.removeEventListener('keydown', dismissOnEscape);
    };
  }, []);
  const [revision, refresh] = useState(0);
  const [error, setError] = useState('');
  const state = usePolling(signal => api.communicationList('notifications', {}, signal), [api, revision, noticeVersion], connection === 'Live' ? 60000 : intervals);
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
  <details ref={panel} className="comm-bell"><summary aria-label="Notifications" title="Notifications"><Bell size={19}/>{state.data?.unread > 0 && <span>{state.data.unread}</span>}</summary>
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
    <h1>Notifications</h1><Link to="/notification-settings">Notification preferences</Link><div className="comm-actions">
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
  const { demo, user } = useApp();
  if (!demo) return <LiveCommunicationCenter/>;
  return user.role === 'super_admin' ? <DemoConversationComposer/> : <DemoCommunicationUnavailable title="Communication Center"/>;
}

function DemoConversationComposer() {
  const [sent, setSent] = useState(false);
  const [compose, setCompose] = useState(false);
  const api = useRef({
    communicationList: async () => [
      { user_id: '801', first_name: 'Arta', last_name: 'Demo', role: 'customer' },
      { user_id: '802', first_name: 'Dren', last_name: 'Demo', role: 'customer' },
      { user_id: '803', first_name: 'Lira', last_name: 'Demo', role: 'courier' },
    ],
    createConversation: async message => ({ id: message.thread_id }),
  }).current;
  return <section className="comm-root comm-workspace">
    <header className="comm-heading"><h1>Communication Center</h1>
      <button className="button primary" onClick={() => { setSent(false); setCompose(true); }}><Plus size={16}/> New Message</button>
    </header>
    <div className="comm-placeholder comm-demo-panel">
      <MessageSquare size={32} aria-hidden="true"/>
      <p>This synthetic workspace has no real messages or notification history.</p>
      {sent && <p role="status">Demo message recorded locally.</p>}
    </div>
    {compose && <Modal title="New Message" className="comm-compose-dialog" onClose={() => setCompose(false)}>
      <Compose api={api} role="super_admin" onCreated={() => { setCompose(false); setSent(true); }}/>
    </Modal>}
  </section>;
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

const folders = [
  { id: 'inbox', label: 'Inbox', Icon: Inbox },
  { id: 'sent', label: 'Sent', Icon: Send },
  { id: 'unread', label: 'Unread', Icon: Mail },
  { id: 'starred', label: 'Starred', Icon: Star },
  { id: 'archived', label: 'Archived', Icon: Archive },
];

function LiveCommunicationCenter() {
  const { api, user } = useApp();
  const [params, setParams] = useSearchParams();
  const selected = params.get('thread');
  const draftOrder = params.get('order');
  const [term, setTerm] = useState('');
  const [settledTerm, setSettledTerm] = useState('');
  const [folder, setFolder] = useState('inbox');
  const [page, setPage] = useState(1);
  const [revision, refresh] = useState(0);
  const [compose, setCompose] = useState(false);
  const [error, setError] = useState('');
  const update = () => refresh(value => value + 1);
  useEffect(() => {
    const timer = setTimeout(() => setSettledTerm(term.trim()), 250);
    return () => clearTimeout(timer);
  }, [term]);
  const archived = folder === 'archived';
  const state = usePolling(signal => api.communicationList('threads', {
    archived, page, search: settledTerm, mailbox: archived ? 'all' : folder,
  }, signal), [api, archived, page, settledTerm, revision, folder]);
  const threads = state.data?.slice(0, 25) ?? [];
  const thread = threads.find(row => row.id === selected);
  function select(id) {
    setParams(id ? { thread: id } : {});
  }
  function changeFolder(id) {
    setFolder(id); setPage(1); setError(''); select(null);
  }
  function closeCompose() {
    setCompose(false);
    if (draftOrder) setParams({});
  }
  async function actOnConversation(id, action, body) {
    setError('');
    try {
      await api.communicationThread(id, action, { body });
      update();
    } catch (failure) { setError(failure.message); }
  }
  return <section className="comm-root comm-workspace">
    <header className="comm-heading comm-workspace-header">
      <h1>{user.role === 'customer' ? 'Customer support' : 'Messages'}</h1>
      <button className="button primary" onClick={() => setCompose(true)}><Plus size={16}/> New Message</button>
    </header>
    <div className="comm-grid" data-thread-open={Boolean(selected)}>
      <nav className="comm-folders" aria-label="Mailbox">
        {folders.map(({ id, label, Icon }) =>
          <button type="button" key={id} aria-current={folder === id ? 'page' : undefined}
            onClick={() => changeFolder(id)}><Icon size={17} aria-hidden="true"/>{label}</button>)}
      </nav>
      <aside className="comm-sidebar" aria-label="Conversations">
        <div className="comm-list-heading">
          <h2>{folders.find(item => item.id === folder).label}</h2>
          <label className="comm-search"><Search size={16} aria-hidden="true"/>
            <input type="search" aria-label="Search conversations" placeholder="Search conversations" maxLength={100}
              value={term} onChange={event => { setTerm(event.target.value); setPage(1); }}/></label>
        </div>
        {state.loading && <p className="comm-list-status" role="status">Loading conversations…</p>}
        {(state.error || error) && <div className="comm-list-status" role="alert">
          <p>{state.error || error}</p><button type="button" className="text-link" onClick={() => { setError(''); update(); }}>Refresh</button>
        </div>}
        {state.data && !threads.length && <div className="comm-list-status">
          <Inbox size={22} aria-hidden="true"/><p>{term.trim() ? 'No matching conversations.' : 'No conversations in this folder.'}</p>
        </div>}
        {threads.map(row => <div key={row.id} className="comm-list-row" data-selected={selected === row.id} data-unread={row.unread > 0}>
          <button type="button" className="comm-thread" aria-label={row.subject} aria-pressed={selected === row.id} onClick={() => select(row.id)}>
            <span className="comm-avatar" aria-hidden="true">{shortName(row.peer_name)}</span>
            <span className="comm-thread-content">
              <span className="comm-thread-top"><strong>{row.peer_name}</strong><time dateTime={row.latest_at}>{new Date(row.latest_at).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}</time></span>
              <span className="comm-role">{titleFor(row.peer_role)}</span>
              <strong>{row.subject}</strong>
              {row.preview && <small className="comm-snippet">{row.preview}</small>}
            </span>
          </button>
          <div className="comm-row-actions">
            <button type="button" className="comm-icon" aria-label={row.starred ? 'Remove star' : 'Star conversation'} aria-pressed={row.starred}
              onClick={() => actOnConversation(row.id, 'star', { starred: !row.starred })}><Star size={16} fill={row.starred ? 'currentColor' : 'none'} aria-hidden="true"/></button>
            {row.unread > 0 && <button type="button" className="comm-unread" title="Mark as read" aria-label={`Mark as read (${row.unread} unread)`}
              onClick={() => actOnConversation(row.id, 'read')}>{row.unread}</button>}
          </div>
        </div>)}
        <Pager page={page} next={state.data?.length > 25} update={setPage}/>
      </aside>
      <div className="comm-reading-pane">
        {selected ? <Thread key={selected} api={api} user={user} id={selected} thread={thread}
          archived={archived} update={update} close={() => select(null)}/>
          : <div className="comm-placeholder"><MessageSquare size={32} aria-hidden="true"/><h2>Select a conversation</h2><p>Your messages and attachments will appear here.</p></div>}
      </div>
    </div>
    {(compose || draftOrder) && <Modal title="New Message" className="comm-compose-dialog" onClose={closeCompose}>
      <Compose key={draftOrder || 'new'} api={api} role={user.role} initialOrder={draftOrder}
        initialSubject={params.get('subject')} onCreated={id => {
          setCompose(false); setFolder('sent'); setPage(1); setTerm(''); select(id); update();
        }}/>
    </Modal>}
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
  const input = useRef(null);
  const [file, setFile] = useState(null);
  useEffect(() => {
    const form = input.current?.form;
    const reset = () => setFile(null);
    form?.addEventListener('reset', reset);
    return () => form?.removeEventListener('reset', reset);
  }, []);
  return <div className="comm-upload">
    <label>Attachment (optional)<input ref={input} type="file" name="attachment" accept="image/png,image/jpeg,application/pdf"
      onChange={event => setFile(event.target.files[0] ?? null)}/></label>
    <small>PNG, JPEG or PDF · up to 1 MB</small>
    {file && <div className="comm-attachment"><Paperclip size={16} aria-hidden="true"/>
      <span>{file.name} · {Math.ceil(file.size / 1024)} KB</span>
      <button type="button" className="text-link" onClick={() => { input.current.value = ''; setFile(null); }}>Remove</button>
    </div>}
  </div>;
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
    api.communicationList('staff', { search: search.trim() }, controller.signal).then(rows => {
      if (!controller.signal.aborted) setStaff(previous => [
        ...previous.filter(row => row.user_id === recipient && !rows.some(item => item.user_id === recipient)),
        ...rows,
      ]);
    }).catch(failure => {
      if (!controller.signal.aborted) setError(failure.message);
    });
    return () => controller.abort();
  }, [api, customer, search, recipient]);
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
    {customer && <p className="comm-compose-note">Your message goes to Retail Studio Administration. For delivery updates, open the order from My Orders.</p>}
    {!customer && <>
      <label>Find recipient<input type="search" maxLength={100} value={search} onChange={event => setSearch(event.target.value)}/></label>
      <label>Recipient<select aria-label="Recipient" required value={recipient} onChange={event => setRecipient(event.target.value)}>
        <option value="">Select a recipient</option>{staff.filter(row => row.user_id === recipient ||
          (row.first_name + ' ' + row.last_name + ' ' + (row.email || '') + ' ' + titleFor(row.role)).toLowerCase().includes(search.trim().toLowerCase()))
          .map(row => <option key={row.user_id} value={row.user_id}>{row.first_name} {row.last_name}{row.email ? ` · ${row.email}` : ''} · {titleFor(row.role)}</option>)}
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
  const [details, setDetails] = useState(null);
  useEffect(() => {
    if (thread) return;
    const controller = new AbortController();
    api.communicationThread(id, 'details', { signal: controller.signal }).then(row => {
      if (!controller.signal.aborted) setDetails(row);
    }).catch(failure => { if (!controller.signal.aborted) setError(failure.message); });
    return () => controller.abort();
  }, [api, id, Boolean(thread)]);
  const conversation = thread ?? details;
  const isArchived = details?.archived ?? archived;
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
    <button type="button" className="text-link comm-back" onClick={close}><ArrowLeft size={16}/> Back to folders</button>
    <header className="comm-heading comm-chat-header"><div><h2>{conversation?.subject ?? 'Conversation'}</h2>
      {thread?.peer_name && <small className="comm-peer">{thread.peer_name} · {titleFor(thread.peer_role)}</small>}
      {conversation?.order_id && <Link className="comm-reference" to={orderPath(user.role, conversation.order_id, 'order')}>Order #{conversation.order_id}</Link>}</div>
      {conversation && <div className="comm-chat-actions">
        <button type="button" className="button secondary" onClick={async () => {
          try { await api.communicationThread(id, 'read'); refresh(value => value + 1); update(); }
          catch (failure) { setError(failure.message); }
        }}><MailCheck size={16}/> Mark as read</button>
        <button type="button" className="button secondary" onClick={async () => {
          try { await api.communicationThread(id, 'archive', { body: { archived: !isArchived } }); close(); update(); }
          catch (failure) { setError(failure.message); }
        }}><Archive size={16}/> {isArchived ? 'Reopen' : 'Archive'}</button>
      </div>}
    </header>
    {state.loading && <p role="status">Loading messages…</p>}
    {(state.error || error) && <p role="alert">{state.error || error}</p>}
    <ol className="comm-timeline">{state.data?.slice(0, 50).reverse().map(row => {
      const own = row.sender_id === String(user.user_id);
      return <li key={row.id} className={own ? 'comm-own' : ''}><span className="comm-avatar">{shortName(row.sender_name)}</span><article>
        <strong>{row.sender_name} · {titleFor(row.sender_role)}</strong>
        {row.reply_to && <blockquote className="comm-quote">
          {row.reply_preview || 'Reply to an earlier message'}
        </blockquote>}
        <p>{row.body}</p>
        {row.attachment_type && <div className="comm-attachment">
          <FileText size={18} aria-hidden="true"/>
          <span>{row.attachment_type.split('/')[1].toUpperCase()} · {Math.ceil(row.attachment_size / 1024)} KB</span>
          <a href={'/api/communication/threads/' + id + '/attachments/' + row.id} download>Download attachment</a>
        </div>}
        <small><time dateTime={row.created_at}>{stamp(row.created_at)}</time>{own && ' · ' + (row.read_at ? 'Read' : 'Sent')}</small>
        <button type="button" className="text-link" onClick={() => setReplyTo(row)}><Reply size={14}/> Reply</button>
      </article></li>;
    })}</ol>
    <Pager page={page} next={state.data?.length > 50} update={setPage}/>
    {state.data && <form className="comm-compose" onSubmit={send}>
      {replyTo && <blockquote className="comm-quote">
        <strong>Replying to {replyTo.sender_name}</strong><p>{replyTo.body.slice(0, 160)}</p>
        <button type="button" className="text-link" onClick={() => setReplyTo(null)}>Cancel reply</button>
      </blockquote>}
      <label>Message<textarea name="message" maxLength={4000} required/></label>
      <AttachmentInput/>
      <button className="button primary" disabled={busy}><Send size={16}/> Send message</button>
    </form>}
  </div>;
}
