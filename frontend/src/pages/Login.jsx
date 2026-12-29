import React, { useState } from 'react';
import { Link, Navigate, useLocation, useParams } from 'react-router-dom';
import { ArrowLeft, ArrowRight, Eye, LockKeyhole, Receipt, ShieldCheck, ShoppingBag, Truck } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { roles, superAdminReturn } from '../services/policy';
import AuthLayout from '../components/AuthLayout';

const choices = [
  { slug: 'super-admin', role: 'super_admin', icon: ShieldCheck, description: 'Manage team accounts and view business records.' },
  { slug: 'read-only-admin', role: 'supervisor', icon: Eye, description: 'View products, customers and invoices.' },
  { slug: 'finance', role: 'payment_admin', icon: ShieldCheck, description: 'Review invoices and payment history.' },
  { slug: 'expense-manager', role: 'expense_manager', icon: Receipt, description: 'Manage your submitted expenses and budgets.' },
  { slug: 'courier', role: 'courier', icon: Truck, description: 'Update your assigned deliveries.' },
  { slug: 'logistics-manager', role: 'logistics_manager', icon: Truck, description: 'Manage couriers, shipments and payment collection.' },
  { slug: 'customer', role: 'customer', icon: ShoppingBag, description: 'Browse the catalog and view your invoices.' },
];

function CustomerLoginLink() {
  return <Link className="text-link" to="/login/customer">
    <ArrowLeft size={15} aria-hidden="true"/>Back to Customer Login
  </Link>;
}

function RoleSignIn({ choice, loading }) {
  const { login } = useApp();
  const { state } = useLocation();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [showAccess, setShowAccess] = useState(false);
  const title = roles[choice.role].title;

  async function submit(event) {
    event.preventDefault();
    if (busy || loading) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    setBusy(true);
    setError('');
    try {
      await login(data.get('email'), data.get('password'), data.has('remember_me'));
    } catch (failure) {
      setError(failure.message);
    } finally {
      form.elements.password.value = '';
      setBusy(false);
    }
  }

  return <>
    <Link className="back-link auth-back" to="/login"><ArrowLeft size={16}/> Change role</Link>
    <h1>{title} sign in</h1>
    <form onSubmit={submit}>
      <label>Email address<input name="email" type="email" autoComplete="username" maxLength={255} required/></label>
      <label>Password<input name="password" type="password" autoComplete="current-password" maxLength={128} required/></label>
      {choice.role === 'customer' && <label className="checkout-address-confirm">
        <input name="remember_me" type="checkbox"/> Keep me signed in for 7 days
      </label>}
      <Link className="text-link auth-forgot" to="/forgot-password">Forgot password?</Link>
      {error && <p role="alert" className="field-error">{error}</p>}
      <button className="button primary full" disabled={busy || loading}>
        {busy ? 'Signing in...' : 'Sign in securely'}<ArrowRight size={18}/>
      </button>
    </form>
    <div className="auth-links">
      {choice.role === 'customer'
        ? <Link className="text-link" to="/register" state={state}>Create an account</Link>
        : <button type="button" className="text-link" aria-expanded={showAccess}
            aria-controls="staff-sign-up" onClick={() => setShowAccess(!showAccess)}>Sign up</button>}
    </div>
    {choice.role !== 'customer' && <div id="staff-sign-up" className="notice" hidden={!showAccess}>
      Ask your Retail Studio administrator to create a {title} account for your work email.
    </div>}
    <div className="auth-portal-links">
      {choice.role === 'customer' ? <>
        <span>Are you a staff member?</span>
        <Link className="button secondary full" to="/staff/login">
          <ShieldCheck size={18} aria-hidden="true"/>Staff Login
        </Link>
      </> : <CustomerLoginLink/>}
    </div>
  </>;
}

function SwitchAccount({ user, choice }) {
  const { logout } = useApp();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const current = roles[user.role];
  return <>
    <h1>{choice ? roles[choice.role].title + ' sign in' : 'Choose your workspace'}</h1>
    <p>You’re signed in as {current.title}. {choice && 'Sign out to use an account for this workspace.'}</p>
    <div className="auth-links">
      <button type="button" className="button primary" disabled={busy} onClick={async () => {
        setBusy(true);
        setError('');
        try { await logout(); }
        catch { setError('Unable to sign out. Try again.'); }
        finally { setBusy(false); }
      }}>Sign out</button>
      <Link className="text-link" to={current.home}>Continue as {current.title}</Link>
    </div>
    {error && <p role="alert" className="field-error">{error}</p>}
  </>;
}

export default function Login({ staffOnly = false }) {
  const { user, notice, loading, demo, enterDemo, exitDemo } = useApp();
  const { state } = useLocation();
  const { role } = useParams();
  const choice = choices.find(item => item.slug === role);
  if (role && !choice) return <Navigate to="/login" replace/>;
  if (demo && choice) return <AuthLayout>
    <h1>{roles[choice.role].title} sign in</h1>
    <p>You are browsing the isolated demonstration.</p>
    <button className="button primary" onClick={exitDemo}>Continue to live sign-in</button>
  </AuthLayout>;
  if (user?.role === 'super_admin' && !demo) {
    return <Navigate to={superAdminReturn(state?.staffReturn) || roles.super_admin.home} replace/>;
  }
  if (user && (choice?.role === user.role || (!choice && user.role !== 'logistics_manager'))) {
    const checkout = user.role === 'customer' && state?.checkout;
    return <Navigate to={checkout ? '/store/cart' : roles[user.role].home}
      state={checkout ? { reviewCheckout: true } : undefined} replace/>;
  }

  return <AuthLayout>
        <span className="login-icon"><LockKeyhole aria-hidden="true"/></span>
        {notice && <p role="status" className="notice">{notice}</p>}
        {user ? <SwitchAccount user={user} choice={choice}/> : choice ? <RoleSignIn key={choice.role} choice={choice} loading={loading}/> : <>
          {!staffOnly && <Link className="back-link auth-back" to="/store"><ArrowLeft size={16} aria-hidden="true"/> Back to store</Link>}
          <h1>{staffOnly ? 'Staff Login' : 'Choose your role'}</h1>
          <p>{staffOnly ? 'Choose your staff role to sign in.' : 'Sign in to shop or open your staff workspace.'}</p>
          <div className="auth-role-grid">
            {choices.filter(item => !staffOnly || item.role !== 'customer').map(({slug, role, icon: Icon, description}) => <Link className="auth-role" key={role} to={`/login/${slug}`}
                aria-labelledby={`role-${slug}`} aria-describedby={`description-${slug}`}>
              <span className="auth-role-top"><span className="auth-role-icon"><Icon size={19} aria-hidden="true"/></span>
                <ArrowRight size={16} aria-hidden="true"/></span>
              <strong id={`role-${slug}`}>{roles[role].title}</strong>
              <span className="auth-role-description" id={`description-${slug}`}>{description}</span>
            </Link>)}
          </div>
          {staffOnly && <div className="auth-portal-links"><CustomerLoginLink/></div>}
          <Link className="text-link" to="/forgot-password">Forgot password?</Link>
          <details className="demo-preview">
            <summary>Explore the isolated demo</summary>
            <p>Source products and synthetic records. No database changes.</p>
            <div className="demo-roles">
              {['super_admin','supervisor','expense_demo','customer'].map(role => <button key={role}
                type="button" onClick={() => enterDemo(role)}>{roles[role].title}</button>)}
            </div>
          </details>
        </>}
  </AuthLayout>;
}
