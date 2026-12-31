import Preferences from './Preferences';
import React from 'react';
import { Link, useLocation } from 'react-router-dom';
import './auth-registration.css';

export default function AuthLayout({ children }) {
  const location = useLocation();
  const registration = location.pathname.replace(/\/$/, '') === '/register';
  return <main className="auth-page" id="main-content">
    <aside className="auth-brand">
      <Link to="/login" className="brand"><span className="brand-mark">r.</span>retailstudio</Link>
    </aside>
    <section className="auth-main">
      <div className={`auth-panel${registration ? ' auth-panel--registration' : ''}`}><Preferences/>{children}</div>
    </section>
  </main>;
}
