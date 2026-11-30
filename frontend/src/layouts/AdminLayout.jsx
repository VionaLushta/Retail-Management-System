import React, { useState } from 'react';
import { NavLink, Outlet, Link, useNavigate } from 'react-router-dom';
import { LayoutDashboard, Package, Users, Receipt, ChartNoAxesCombined, ShieldCheck, Wallet, PanelLeftClose, Menu, LogOut } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { roles } from '../services/policy';
import { Badge } from '../components/UI';
const items = { overview: ['Overview', LayoutDashboard], products: ['Products', Package], customers: ['Customers', Users], invoices: ['Invoices', Receipt], users: ['Team & access', ShieldCheck], expenses: ['Expenses', Wallet], reports: ['Reports & analytics', ChartNoAxesCombined] };
export default function AdminLayout() {
  const { user, logout } = useApp();
  const [collapsed, collapse] = useState(false);
  const [mobile, setMobile] = useState(false);
  const navigate = useNavigate();
  return <div className={`admin-shell ${collapsed ? 'collapsed' : ''} ${mobile ? 'mobile-open' : ''}`}>
    {mobile && <button className="sidebar-scrim" aria-label="Close navigation" onClick={() => setMobile(false)}/>}
    <aside className="sidebar"><Link className="brand" to={roles[user.role].home}><span className="brand-mark">r.</span><span>retail<span className="brand-light">studio</span><small>YOUR BUSINESS, IN FOCUS</small></span></Link>
      <div className="workspace"><span className="workspace-icon">RS</span><div>Retail workspace<small>{roles[user.role].title}</small></div></div>
      <div className="nav-label">WORKSPACE</div><nav aria-label="Workspace navigation">{roles[user.role].pages.map(key => { const [label, Icon] = items[key]; return <NavLink key={key} title={label} to={`/app/${key}`} onClick={() => setMobile(false)}><Icon size={19}/><span>{label}</span></NavLink>; })}{user?.role === 'super_admin' && <NavLink to="/app/orders" onClick={() => setMobile(false)}>Orders</NavLink>}{user.role === 'super_admin' && <NavLink to="/logistics-manager">Logistics</NavLink>}</nav>
      <div className="sidebar-bottom"><div className="connection-card"><ShieldCheck size={20}/><strong>Protected connection</strong><p>Read-only API. Your permissions are checked by the server.</p></div><button className="collapse-button" onClick={() => collapse(!collapsed)} aria-label="Toggle compact sidebar"><PanelLeftClose size={18}/><span>Collapse sidebar</span></button></div>
    </aside>
    <div className="admin-body"><header className="topbar"><button className="mobile-toggle" aria-label="Open navigation" onClick={() => setMobile(true)}><Menu/></button><div className="breadcrumb">Workspace <span>/</span> {roles[user.role].title}</div><div className="topbar-right"><Badge tone="green">Read-only runtime</Badge><Link to="/change-password" className="text-link">Change password</Link>{user.role === 'super_admin' && <Link to="/create-account" className="text-link">Create account</Link>}<span className="avatar">{user.first_name[0]}{user.last_name[0]}</span><button title="Sign out" aria-label="Sign out" onClick={async () => { try { await logout(); navigate('/login'); } catch {} }}><LogOut size={19}/></button></div></header>
      <main id="main-content" className="admin-content"><Outlet/></main><footer className="app-footer">Retail Studio <span>Data Processing Systems · Development workspace</span></footer>
    </div>
  </div>;
}
