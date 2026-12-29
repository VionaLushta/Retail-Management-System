import React, { useEffect, useState } from 'react';
import { NavLink, Outlet, Link, useLocation, useNavigate } from 'react-router-dom';
import { LayoutDashboard, Package, Users, Receipt, ChartNoAxesCombined, ShieldCheck, Wallet, PanelLeftClose, Menu, LogOut, ArrowUpRight, ClipboardList, Truck, Moon, Sun, MessageSquare } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { allowed, roles, workspacePath } from '../services/policy';
import { Badge } from '../components/UI';
import { NotificationBell } from '../components/Communication';
import AdminSearch from '../components/AdminSearch';
import './admin-workspace.css';
const items = { overview: ['Overview', LayoutDashboard], products: ['Products', Package], customers: ['Customers', Users], invoices: ['Invoices', Receipt], users: ['Team & access', ShieldCheck], inventory: ['Inventory', Package], orders: ['Orders', ClipboardList], expenses: ['Expenses', Wallet], reports: ['Reports & analytics', ChartNoAxesCombined], intelligence: ['AI & Business Intelligence', ChartNoAxesCombined] };
const navGroups = [
  { pages: ['overview'] },
  { label: 'Management', pages: ['users', 'inventory', 'orders'] },
  { label: 'Business Records', pages: ['products', 'customers', 'invoices', 'reports', 'intelligence', 'expenses'] },
];
import Preferences from '../components/Preferences';
export default function AdminLayout() {
  const { user, demo, exitDemo, logout } = useApp();
  const [collapsed, collapse] = useState(false);
  const [mobile, setMobile] = useState(false);
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const [dark, setDark] = useState(() => {
    try { return window.localStorage.getItem('retail-admin-theme') === 'dark'; } catch { return false; }
  });
  useEffect(() => {
    try { window.localStorage.setItem('retail-admin-theme', dark ? 'dark' : 'light'); } catch { /* Browser storage is optional. */ }
  }, [dark]);
  const module = items[pathname.split('/')[2]]?.[0] ?? ({
    '/admin/security': 'Account security', '/admin/messages': 'Communication Center', '/admin/notifications': 'Notifications',
  }[pathname] || 'Overview');
  return <div data-workspace={user.role} className={`admin-shell ${collapsed ? 'collapsed' : ''} ${mobile ? 'mobile-open' : ''} ${dark ? 'admin-dark' : ''}`}>
    {mobile && <button className="sidebar-scrim" aria-label="Close navigation" onClick={() => setMobile(false)}/>}
    <aside className="sidebar"><Link className="brand" to={roles[user.role].home}><span className="brand-mark">r.</span><span>retail<span className="brand-light">studio</span><small>YOUR BUSINESS, IN FOCUS</small></span></Link>
      <div className="workspace"><span className="workspace-icon">RS</span><div>{user.role === 'super_admin' ? 'Management Dashboard' : 'Retail workspace'}<small>{roles[user.role].title}</small></div></div>
      <nav aria-label="Workspace navigation">
        {navGroups.map(({ label, pages }) => {
          const links = pages.filter(page => allowed(user.role, page, demo));
          return links.length > 0 && <div className="sidebar-nav-group" key={pages[0]}>
            {label && <div className="nav-label">{label}</div>}
            {links.map(key => {
              const [name, Icon] = items[key];
              const target = key === 'overview' ? roles[user.role].home : user.role === 'expense_manager' ? workspacePath(user.role, key) : `/app/${key}`;
              return <NavLink key={key} aria-label={name} title={name} end={key === 'overview'} to={target} onClick={() => setMobile(false)}>
                <Icon size={19}/><span>{name}</span>
              </NavLink>;
            })}
          </div>;
        })}
        {user.role === "super_admin" && <NavLink to="/admin/messages" title="Communication Center" aria-label="Communication Center" onClick={() => setMobile(false)}><MessageSquare size={19}/><span>Communication Center</span></NavLink>}
        {user.role === "super_admin" && <NavLink to={demo ? "/app/logistics" : "/logistics-manager"} title="Logistics" aria-label="Logistics" onClick={() => setMobile(false)}><Truck size={19}/><span>Logistics</span></NavLink>}
      </nav>
      <div className="sidebar-bottom"><button className="collapse-button" onClick={() => collapse(!collapsed)} aria-label="Toggle compact sidebar"><PanelLeftClose size={18}/><span>Collapse sidebar</span></button></div>
    </aside>
    <div className="admin-body">
      <header className="topbar admin-workspace-header">
        <button className="mobile-toggle" aria-label="Open navigation" aria-expanded={mobile} onClick={() => setMobile(true)}><Menu/></button>
        {user.role === 'super_admin' && <AdminSearch/>}
        <div className="topbar-right"><Preferences/>
          <NotificationBell/>
          {!demo && <Link className="text-link" to="/notification-settings">Notification preferences</Link>}
          {demo && <Badge tone="amber">DEMO DATA</Badge>}
          <button aria-label={dark ? 'Use light mode' : 'Use dark mode'} onClick={() => setDark(value => !value)}>{dark ? <Sun size={19}/> : <Moon size={19}/>}</button>
          {!demo && user.role === 'super_admin' && <Link to="/create-account" className="text-link admin-create-account">Create account</Link>}
          {!demo && user.role === 'super_admin' ? <Link to="/admin/security" className="admin-account" aria-label="Account security">
            <span className="avatar">{user.first_name[0]}{user.last_name[0]}</span><span>{user.first_name} {user.last_name}</span>
          </Link> : !demo && <Link to="/change-password" className="text-link">Change password</Link>}
          <button title="Sign out" aria-label="Sign out" onClick={async () => { try { await logout(); navigate('/login'); } catch {} }}><LogOut size={19}/></button>
        </div>
      </header>
      <nav className="admin-breadcrumb" aria-label="Breadcrumb"><Link to={roles[user.role].home}>{roles[user.role].title}</Link><span aria-hidden="true">/</span><span aria-current="page">{module}</span></nav>
      {demo && <div className="demo-banner"><span><strong>DEMO DATA</strong> · Full product catalog: Online Retail. Customers, transactions and metrics are synthetic.</span><button onClick={exitDemo}>Return to live sign-in <ArrowUpRight size={14}/></button></div>}
      <main id="main-content" className="admin-content"><Outlet/></main><footer className="app-footer">Retail Studio <span>Data Processing Systems · Development workspace</span></footer>
    </div>
  </div>;
}
