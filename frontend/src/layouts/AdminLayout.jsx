import React, { useState } from 'react';
import { NavLink, Outlet, Link, useNavigate } from 'react-router-dom';
import { LayoutDashboard, Package, Users, Receipt, ClipboardList, ShieldCheck, PanelLeftClose, Menu, LogOut } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { allowed, roles } from '../services/policy';
const items = { overview: ['Overview', LayoutDashboard], products: ['Products', Package], customers: ['Customers', Users], invoices: ['Invoices', Receipt], users: ['Team Accounts', ShieldCheck], inventory: ['Inventory', Package], orders: ['Orders', ClipboardList] };
const navGroups = [
  { pages: ['overview'] },
  { label: 'Management', pages: ['users', 'inventory', 'orders'] },
  { label: 'Business Records', pages: ['products', 'customers', 'invoices'] },
];
import Preferences from '../components/Preferences';
export default function AdminLayout() {
  const { user, logout } = useApp();
  const [collapsed, collapse] = useState(false);
  const [mobile, setMobile] = useState(false);
  const navigate = useNavigate();
  return <div className={`admin-shell ${collapsed ? 'collapsed' : ''} ${mobile ? 'mobile-open' : ''}`}>
    {mobile && <button className="sidebar-scrim" aria-label="Close navigation" onClick={() => setMobile(false)}/>}
    <aside className="sidebar"><Link className="brand" to={roles[user.role].home}><span className="brand-mark">r.</span><span>retail<span className="brand-light">studio</span><small>YOUR BUSINESS, IN FOCUS</small></span></Link>
      <div className="workspace"><span className="workspace-icon">RS</span><div>{user.role === 'super_admin' ? 'Management Dashboard' : 'Retail workspace'}<small>{roles[user.role].title}</small></div></div>
      <nav aria-label="Workspace navigation">
        {navGroups.map(({ label, pages }) => {
          const links = pages.filter(page => allowed(user.role, page));
          return links.length > 0 && <div className="sidebar-nav-group" key={pages[0]}>
            {label && <div className="nav-label">{label}</div>}
            {links.map(key => {
              const [name, Icon] = items[key];
              return <NavLink key={key} aria-label={name} title={name} to={`/app/${key}`} onClick={() => setMobile(false)}>
                <Icon size={19}/><span>{name}</span>
              </NavLink>;
            })}
          </div>;
        })}
      </nav>
      <div className="sidebar-bottom"><button className="collapse-button" onClick={() => collapse(!collapsed)} aria-label="Toggle compact sidebar"><PanelLeftClose size={18}/><span>Collapse sidebar</span></button></div>
    </aside>
    <div className="admin-body"><header className="topbar"><button className="mobile-toggle" aria-label="Open navigation" onClick={() => setMobile(true)}><Menu/></button><div className="breadcrumb">Workspace <span>/</span> {roles[user.role].title}</div><div className="topbar-right"><Preferences/><Link to="/change-password" className="text-link">Change password</Link><span className="avatar">{user.first_name[0]}{user.last_name[0]}</span><button title="Sign out" aria-label="Sign out" onClick={async () => { try { await logout(); navigate('/login'); } catch {} }}><LogOut size={19}/></button></div></header>
      <main id="main-content" className="admin-content"><Outlet/></main><footer className="app-footer">Retail Studio <span>Data Processing Systems · Development workspace</span></footer>
    </div>
  </div>;
}
