import React from 'react';
import { ChevronDown, UserRound } from 'lucide-react';
import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom';
import { useApp } from '../contexts/AppContext';
import { roles } from '../services/policy';

export default function RecordsLayout() {
  const { user, logout } = useApp();
  const navigate = useNavigate();

  async function signOut() {
    try {
      await logout();
      navigate('/login');
    } catch {
      // The session provider presents the server error.
    }
  }

  return <div className="records-shell">
    <header className="records-header">
      <div className="records-header-inner">
        <Link className="brand" to={roles[user.role].home}><span className="brand-mark">r.</span><span>retail<span className="brand-light">studio</span></span></Link>
        <span className="records-workspace-name">Records Explorer</span>
        <details className="records-profile">
          <summary><UserRound size={17}/><span>Profile</span><ChevronDown size={15}/></summary>
          <div className="records-profile-menu">
            <strong>{user.first_name} {user.last_name}</strong>
            <small>{roles[user.role].title}</small>
            <Link to="/notification-settings">Notification preferences</Link>
            <Link to="/change-password">Change password</Link>
            <button type="button" onClick={signOut}>Sign out</button>
          </div>
        </details>
      </div>
      <nav className="records-tabs" aria-label="Records navigation">
        {roles[user.role].pages.map(page => <NavLink key={page} to={`/app/${page}`}>
          {page[0].toUpperCase() + page.slice(1)}
        </NavLink>)}
      </nav>
    </header>
    <main id="main-content" className="records-content"><Outlet/></main>
  </div>;
}
