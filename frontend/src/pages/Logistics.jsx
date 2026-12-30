import React, { useEffect, useState } from 'react';
import { Link, NavLink, Navigate, Outlet, useLocation, useNavigate, useParams } from 'react-router-dom';
import { Activity, ArrowLeft, Bell, ChevronDown, ChevronsLeft, ChevronsRight, CircleDollarSign, ClipboardList, LayoutDashboard, LogOut, Map, MapPin, Menu, MessageSquare, Package, RotateCcw, Search, Settings, Truck, TriangleAlert, X, ChartNoAxesCombined } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import CommunicationCenter, { NotificationBell, NotificationCenter } from '../components/Communication';
import LogisticsSection, { sections } from './logistics/Workspace';
import './logistics/workspace.css';

const groups = [
  ['Operations', [['overview', 'Overview', LayoutDashboard], ['orders', 'Incoming Orders', ClipboardList], ['shipments', 'All Shipments', Package], ['map', 'Delivery Map', Map]]],
  ['Network', [['couriers', 'Courier Companies', Truck], ['zones', 'Coverage Zones', MapPin]]],
  ['Management', [['payments', 'Payment Collection', CircleDollarSign], ['failed', 'Failed Deliveries', TriangleAlert], ['returns', 'Returns', RotateCcw], ['reports', 'Reports', ChartNoAxesCombined], ['activity', 'Activity Log', Activity]]],
  ['Workspace', [['messages', 'Messages', MessageSquare], ['notifications', 'Notifications', Bell], ['settings', 'Account Settings', Settings]]],
];

const route = id => id === 'overview' ? '/logistics-manager' : '/logistics-manager/' + id;

export function LogisticsLayout() {
  const { user, loading, logout, demo } = useApp();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const [collapsed, setCollapsed] = useState(false);
  const [mobile, setMobile] = useState(false);
  const [popup, setPopup] = useState('');
  const [search, setSearch] = useState('');
  const [error, setError] = useState('');
  useEffect(() => { setPopup(''); setMobile(false); setSearch(''); }, [pathname]);
  if (loading) return <p className="loading" role="status">Checking your session…</p>;
  if (!user) return <Navigate to="/login/logistics-manager" replace/>;
  if (demo || !['logistics_manager', 'super_admin'].includes(user.role)) return <Navigate to="/unauthorized" replace/>;
  const name = [user.first_name, user.last_name].filter(Boolean).join(' ');
  const initials = [user.first_name, user.last_name].map(part => part?.[0]).join('');
  const matches = Object.entries(sections).filter(([, [label]]) => label.toLowerCase().includes(search.trim().toLowerCase()));
  const toggle = key => setPopup(value => value === key ? '' : key);
  return <div className={`lg-shell ${collapsed ? 'lg-collapsed' : ''} ${mobile ? 'lg-mobile-open' : ''}`}
    onPointerDown={event => { if (popup && !event.target.closest('.lg-global, .lg-pop-anchor')) setPopup(''); }}
    onKeyDown={event => { if (event.key === 'Escape') { setPopup(''); setMobile(false); } }}>
    {mobile && <button className="lg-overlay" aria-label="Close navigation" onClick={() => setMobile(false)}/>}
    <aside className="lg-sidebar">
      <Link className="lg-brand" to={route('overview')} aria-label="Retail Studio Logistics overview"><span><Truck size={21}/></span><div>Retail Studio<small>Logistics workspace</small></div></Link>
      <nav aria-label="Logistics workspace">{groups.map(([label, items]) => <div className="lg-nav-group" key={label}>
        <div className="lg-group-label">{label}</div>
        {items.map(([id, title, Icon]) => <NavLink key={id} end to={route(id)} title={title} aria-label={title} onClick={() => setMobile(false)}><Icon size={18}/><span>{title}</span></NavLink>)}
      </div>)}</nav>
      <button className="lg-sidebar-toggle" onClick={() => setCollapsed(value => !value)} aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}>{collapsed ? <ChevronsRight size={18}/> : <ChevronsLeft size={18}/>}<span>Collapse sidebar</span></button>
    </aside>
    <div className="lg-body">
      <header className="lg-topbar">
        <button className="lg-icon lg-menu" aria-label={mobile ? 'Close menu' : 'Open menu'} aria-expanded={mobile} onClick={() => setMobile(value => !value)}>{mobile ? <X size={20}/> : <Menu size={20}/>}</button>
        <div className="lg-global"><form role="search" onSubmit={event => { event.preventDefault(); if (matches[0]) { navigate(route(matches[0][0])); setPopup(''); } }}>
          <Search size={17}/><input type="search" aria-label="Search logistics pages" placeholder="Search workspace…" value={search} onKeyDown={event => { if (event.key === 'Escape') event.preventDefault(); }}
            onFocus={() => setPopup('search')} onChange={event => { setSearch(event.target.value); setPopup('search'); }}/>
        </form>
        {popup === 'search' && <div className="lg-popover lg-search-results">{matches.length ? matches.map(([id, [title]]) => <Link key={id} to={route(id)} onClick={() => setPopup('')}>{title}</Link>) : <p>No matching pages.</p>}</div>}</div>
        <div className="lg-tools">
          <NotificationBell/>
          <div className="lg-pop-anchor"><button className="lg-profile" aria-label="Account menu" aria-expanded={popup === 'account'} onClick={() => toggle('account')}><span className="lg-avatar">{initials}</span><span className="lg-profile-name">{name}<small>{user.role === 'super_admin' ? 'Super Admin' : 'Logistics Manager'}</small></span><ChevronDown size={15}/></button>
          {popup === 'account' && <div className="lg-popover"><Link to={route('settings')}>Account settings</Link><button onClick={async () => {
            try { await logout(); navigate('/login', { replace: true }); } catch { setError('Unable to sign out. Try again.'); }
          }}><LogOut size={16}/> Sign out</button>{error && <p role="alert">{error}</p>}</div>}</div>
        </div>
      </header>
      {user.role === 'super_admin' && <div className="lg-workspace-return"><Link className="lg-button secondary" to="/admin"><ArrowLeft size={16}/> Back to Super Admin</Link><Link className="lg-button secondary" to="/app/orders">Order history</Link></div>}
      <main id="main-content" className="lg-main" tabIndex={-1}><Outlet/></main>
    </div>
  </div>;
}

export function LogisticsPage() {
  const { section = 'overview' } = useParams();
  if (section === 'messages') return <CommunicationCenter/>;
  if (section === 'notifications') return <NotificationCenter/>;
  if (!Object.hasOwn(sections, section)) return <Navigate to={route('overview')} replace/>;
  return <LogisticsSection key={section} section={section}/>;
}
