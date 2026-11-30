import React, { useState } from 'react';
import { Link, Navigate, useLocation, useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, ArrowRight, Eye, LockKeyhole, ShieldCheck, ShoppingBag } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { roles } from '../services/policy';
import AuthLayout from '../components/AuthLayout';

const choices = [
  { slug: 'super-admin', role: 'super_admin', icon: ShieldCheck, description: 'Manage team accounts and view business records.' },
  { slug: 'logistics-manager', role: 'logistics_manager', icon: Eye, description: 'Manage couriers, shipments and payment collection.' },
  { slug: 'expense-manager', role: 'payment_admin', icon: Eye, description: 'Open the expense management workspace.' },
  { slug: 'customer', role: 'customer', icon: ShoppingBag, description: 'Browse the catalog and view your invoices.' },
];

function RoleSignIn({ choice, loading }) {
  const { login } = useApp();
  const navigate = useNavigate();
  const { state } = useLocation();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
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
      const user = await login(data.get('email'), data.get('password'), data.has('remember_me'));
      const productId = state?.wishlistProduct;
      const destination = user.role === 'customer' && /^\d+$/.test(String(productId))
        ? `/store/products/${productId}`
        : user.role === 'customer' && state?.checkout ? '/store/checkout' : roles[user.role].home;
      navigate(destination, { replace: true });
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
      <label>Password<input name="password" type={showPassword ? "text" : "password"} autoComplete="current-password" maxLength={128} required/></label>
      <button type="button" className="text-link" onClick={() => setShowPassword(value => !value)}>
        {showPassword ? 'Hide password' : 'Show password'}
      </button>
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
  </>;
}

export default function Login() {
  const { user, notice, loading } = useApp();
  const { role } = useParams();
  const { state } = useLocation();
  const choice = choices.find(item => item.slug === role);
  if (user) {
    const productId = state?.wishlistProduct;
    const destination = user.role === 'customer' && /^\d+$/.test(String(productId))
      ? `/store/products/${productId}`
      : user.role === 'customer' && state?.checkout ? '/store/checkout' : roles[user.role].home;
    return <Navigate to={destination} replace/>;
  }
  if (role && !choice) return <Navigate to="/login" replace/>;

  return <AuthLayout>
        <span className="login-icon"><LockKeyhole aria-hidden="true"/></span>
        {notice && <p role="status" className="notice">{notice}</p>}
        {choice ? <RoleSignIn key={choice.role} choice={choice} loading={loading}/> : <>
          <h1>Choose your role</h1>
          <p>Sign in to shop or open your staff workspace.</p>
          <div className="auth-role-grid">
            {choices.map(({slug, role, icon: Icon, description}) => <Link className="auth-role" key={role} to={`/login/${slug}`}
                aria-labelledby={`role-${slug}`} aria-describedby={`description-${slug}`}>
              <span className="auth-role-top"><span className="auth-role-icon"><Icon size={19} aria-hidden="true"/></span>
                <ArrowRight size={16} aria-hidden="true"/></span>
              <strong id={`role-${slug}`}>{roles[role].title}</strong>
              <span className="auth-role-description" id={`description-${slug}`}>{description}</span>
            </Link>)}
          </div>
          <Link className="text-link" to="/forgot-password">Forgot password?</Link>
        </>}
  </AuthLayout>;
}
