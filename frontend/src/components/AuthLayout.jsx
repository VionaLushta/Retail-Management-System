import Preferences from './Preferences';
import React from 'react';
import { Link } from 'react-router-dom';

export default function AuthLayout({ children }) {
  return <main className="auth-page" id="main-content">
    <aside className="auth-brand">
      <Link to="/login" className="brand"><span className="brand-mark">r.</span>retailstudio</Link>
    </aside>
    <section className="auth-main">
      <div className="auth-panel"><Preferences/>{children}</div>
    </section>
  </main>;
}
