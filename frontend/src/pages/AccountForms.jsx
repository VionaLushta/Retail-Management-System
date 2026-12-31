import React, { useEffect, useState } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { ArrowLeft, CheckCircle2, Eye, EyeOff, MailCheck } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { assignableRoles, roles } from '../services/policy';
import AuthLayout from '../components/AuthLayout';

const titles = { register: 'Create an account', staff: 'Create a team account', forgot: 'Forgot password', reset: 'Reset password', change: 'Change password' };

export function AuthBack({ to = '/login', state, children = 'Back to sign in' }) {
  return <Link className="back-link auth-back" to={to} state={state}><ArrowLeft size={17} aria-hidden="true"/>{children}</Link>;
}

function PasswordField({ label, name, autoComplete = 'new-password', visible, onToggle }) {
  return <label>{label}<span className="password-field">
    <input name={name} type={visible ? 'text' : 'password'} autoComplete={autoComplete}
      minLength={12} maxLength={128} required/>
    <button type="button" className="password-visibility" aria-label={`${visible ? 'Hide' : 'Show'} ${label.toLowerCase()}`}
      aria-pressed={visible} onClick={onToggle}>{visible ? <EyeOff size={18}/> : <Eye size={18}/>}</button>
  </span></label>;
}

export function EmailConfirmation() {
  const { accountApi, demo, exitDemo } = useApp();
  const navigate = useNavigate();
  const location = useLocation();
  const email = typeof location.state?.email === 'string' ? location.state.email : '';
  const [until, setUntil] = useState(() => Number(location.state?.resendAt) || 0);
  const [seconds, setSeconds] = useState(() => Math.max(0, Math.ceil((until - Date.now()) / 1000)));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const update = () => setSeconds(Math.max(0, Math.ceil((until - Date.now()) / 1000)));
    update();
    const timer = window.setInterval(update, 250);
    return () => window.clearInterval(timer);
  }, [until]);

  if (!email) return <Navigate to="/forgot-password" replace/>;

  async function resend() {
    if (busy || seconds > 0 || demo) return;
    setBusy(true);
    setError('');
    try {
      await accountApi.forgotPassword(email);
      const next = Date.now() + 60_000;
      setUntil(next);
      setSeconds(60);
    } catch (failure) {
      setError(failure.message || 'We could not submit the request. Try again.');
    } finally {
      setBusy(false);
    }
  }

  return <AuthLayout><div className="auth-confirmation">
    <AuthBack to="/forgot-password" state={{ email }}>Back to email address</AuthBack>
    {demo ? <div className="notice">Account changes require a real connection. <button type="button" onClick={exitDemo}>Return to real sign-in</button></div> : <>
      <span className="auth-confirmation-icon"><MailCheck size={28} aria-hidden="true"/></span>
      <h1>Check your email</h1>
      <p>If an account exists with this email address, you will receive a password reset link shortly.</p>
      <p className="field-hint">This generic screen does not confirm email delivery. If the email provider is unavailable, the link may not arrive.</p>
      <p className="auth-confirmation-email" aria-label="Submitted email address">{email}</p>
      <button type="button" className="button secondary full" disabled={busy || seconds > 0} onClick={resend}>
        {busy ? 'Sending...' : seconds > 0 ? `Resend email · ${seconds}s` : 'Resend email'}
      </button>
      {error && <p className="field-error" role="alert">{error}</p>}
      <Link className="button secondary full auth-change-email" to="/forgot-password" state={{ email }}>Change email address</Link>
      <Link className="button primary full auth-confirmation-signin" to="/login">Back to sign in</Link>
    </>}
  </div></AuthLayout>;
}

export function PasswordResetSuccess() {
  return <AuthLayout><div className="auth-confirmation">
    <AuthBack to="/login"/>
    <span className="auth-confirmation-icon"><CheckCircle2 size={28} aria-hidden="true"/></span>
    <h1>Password reset successful</h1>
    <p>Your password has been changed. Sign in with your new password.</p>
    <Link className="button primary full auth-confirmation-signin" to="/login">Back to sign in</Link>
  </div></AuthLayout>;
}

export default function AccountForm({ mode }) {
  const { accountApi, user, loading, demo, exitDemo, setNotice, clearSession } = useApp();
  const navigate = useNavigate();
  const location = useLocation();
  const [token] = useState(() => mode === 'reset' ? new URLSearchParams(location.hash.slice(1)).get('token') || '' : '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmation, setShowConfirmation] = useState(false);
  useEffect(() => {
    if (mode === 'reset' && location.hash) navigate(location.pathname, { replace: true });
  }, [mode, location.hash, location.pathname, navigate]);
  if ((mode === 'change' || mode === 'staff') && loading) return <p role="status">Checking your session...</p>;
  if ((mode === 'change' || mode === 'staff') && !user) return <Navigate to="/login" replace/>;
  if (mode === 'staff' && user?.role !== 'super_admin') return <Navigate to="/unauthorized" replace/>;

  async function submit(event) {
    event.preventDefault();
    if (busy || demo) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    if (mode !== 'forgot' && data.get('password') !== data.get('confirmation')) {
      setError('The new passwords must match.'); return;
    }
    setBusy(true); setError('');
    try {
      if (mode === 'register' || mode === 'staff') {
        const body = { first_name: data.get('first_name'), last_name: data.get('last_name'), email: data.get('email'), password: data.get('password') };
        if (mode === 'staff') { body.role = data.get('role'); await accountApi.createAccount(body); setMessage('Account created. A welcome email will be attempted.'); }
        else { await accountApi.register(body); setNotice('Account created. You can now sign in.'); navigate('/login/customer', { state: location.state }); }
      } else if (mode === 'forgot') {
        const email = String(data.get('email') || '').trim();
        await accountApi.forgotPassword(email);
        navigate('/email-confirmation', { state: { email, resendAt: Date.now() + 60_000 } });
      } else if (mode === 'reset') {
        await accountApi.resetPassword(token, data.get('password'));
        clearSession();
        navigate('/password-reset-success', { replace: true });
      } else {
        await accountApi.changePassword(data.get('current_password'), data.get('password'));
        clearSession(); setNotice('Password changed. Sign in again.'); navigate('/login');
      }
      form.reset();
    } catch (failure) { setError(failure.message); }
    finally {
      for (const input of form.querySelectorAll('input[type="password"], input[type="text"][name="password"], input[type="text"][name="confirmation"]')) input.value = '';
      setShowPassword(false);
      setShowConfirmation(false);
      setBusy(false);
    }
  }

  const creation = mode === 'register' || mode === 'staff';
  const invalidLink = mode === 'reset' && !/^[A-Za-z0-9_-]{43}$/.test(token);
  const backTo = mode === 'register' ? '/login/customer' : mode === 'forgot' ? '/login' : '/login';
  const backLabel = mode === 'register' ? 'Back to sign in' : mode === 'forgot' ? 'Back to sign in' : 'Back to sign in';
  const content = <>
    <AuthBack to={mode === 'staff' ? '/app/users' : backTo}>{mode === 'staff' ? 'Back to Team & access' : backLabel}</AuthBack>
    <h1>{titles[mode]}</h1>
    {demo ? <p className="notice">Account changes require a real connection. <button type="button" onClick={exitDemo}>Return to real sign-in</button></p> : <>
      {invalidLink ? <p role="alert" className="field-error">This reset link is missing or invalid. Request a new one.</p> : <form onSubmit={submit}>
        <fieldset disabled={busy}>
          {creation && <div className="form-grid"><label>First name<input name="first_name" autoComplete="given-name" maxLength={100} required/></label><label>Last name<input name="last_name" autoComplete="family-name" maxLength={100} required/></label></div>}
          {(creation || mode === 'forgot') && <label>Email address<input name="email" type="email" autoComplete="email" maxLength={255} defaultValue={mode === 'forgot' ? location.state?.email || '' : ''} required/></label>}
          {mode === 'staff' && <label>Role<select name="role">{assignableRoles.map(role => <option key={role} value={role}>{roles[role].title}</option>)}</select></label>}
          {mode === 'change' && <label>Current password<input name="current_password" type="password" autoComplete="current-password" maxLength={128} required/></label>}
          {mode !== 'forgot' && <>
            <PasswordField label={creation ? 'Password' : 'New password'} name="password" autoComplete={mode === 'change' ? 'current-password' : 'new-password'} visible={showPassword} onToggle={() => setShowPassword(value => !value)}/>
            <PasswordField label="Confirm password" name="confirmation" visible={showConfirmation} onToggle={() => setShowConfirmation(value => !value)}/>
            <p className="muted">Use 12-128 characters. Password changes sign out existing sessions.</p>
          </>}
          <button className="button primary full" disabled={busy}>{busy ? 'Please wait...' : mode === 'forgot' ? 'Send reset link' : titles[mode]}</button>
        </fieldset>
      </form>}
      {error && <p role="alert" className="field-error">{error}</p>}{message && <p role="status" className="notice">{message}</p>}
    </>}
    {mode === 'reset' && <p><Link className="text-link" to="/forgot-password">Request a reset link</Link></p>}
  </>;
  if (mode === 'staff') return <section className="panel account-management-form">{content}</section>;
  if (mode === 'change') return <main id="main-content" className="standalone"><section className="panel">{content}</section></main>;
  return <AuthLayout>{content}</AuthLayout>;
}
