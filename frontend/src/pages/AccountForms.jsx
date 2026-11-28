import React, { useEffect, useState } from 'react';
import { Link, Navigate, useNavigate, useLocation } from 'react-router-dom';
import { useApp } from '../contexts/AppContext';
import { assignableRoles, roles } from '../services/policy';
import AuthLayout from '../components/AuthLayout';

const titles = { register: 'Create an account', staff: 'Create a team account', forgot: 'Forgot password', reset: 'Reset password', change: 'Change password' };
export default function AccountForm({ mode }) {
  const { accountApi, user, loading, demo, exitDemo, setNotice, clearSession } = useApp();
  const navigate = useNavigate();
  const location = useLocation();
  const [token] = useState(() => mode === 'reset' ? new URLSearchParams(location.hash.slice(1)).get('token') || '' : '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  useEffect(() => {
    if (mode === 'reset' && location.hash) navigate(location.pathname, { replace: true });
  }, [mode, location.hash, location.pathname, navigate]);
  if ((mode === 'change' || mode === 'staff') && loading) return <p role="status">Checking your session…</p>;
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
        const response = await accountApi.forgotPassword(data.get('email'));
        setMessage(response.message);
      } else if (mode === 'reset') {
        await accountApi.resetPassword(token, data.get('password'));
        // A reset invalidates all old sessions, including any current tab session.
        clearSession();
        setNotice('Password reset. Sign in with your new password.'); navigate('/login');
      } else {
        await accountApi.changePassword(data.get('current_password'), data.get('password'));
        clearSession(); setNotice('Password changed. Sign in again.'); navigate('/login');
      }
      form.reset();
    } catch (failure) { setError(failure.message); }
    finally {
      // Clear secret form fields after either outcome; never persist passwords/tokens.
      for (const input of form.querySelectorAll('input[type="password"]')) input.value = '';
      setBusy(false);
    }
  }
  const creation = mode === 'register' || mode === 'staff';
  const invalidLink = mode === 'reset' && !/^[A-Za-z0-9_-]{43}$/.test(token);
  const content = <>
    <h1>{titles[mode]}</h1>
    {demo ? <p className="notice">Account changes require a real connection. <button onClick={exitDemo}>Return to real sign-in</button></p> : <>
      {invalidLink ? <p role="alert" className="field-error">This reset link is missing or invalid. Request a new one.</p> : <form onSubmit={submit}>
        <fieldset disabled={busy}>
          {creation && <div className="form-grid"><label>First name<input name="first_name" autoComplete="given-name" maxLength={100} required/></label><label>Last name<input name="last_name" autoComplete="family-name" maxLength={100} required/></label></div>}
          {(creation || mode === 'forgot') && <label>Email address<input name="email" type="email" autoComplete="email" maxLength={255} required/></label>}
          {mode === 'staff' && <label>Role<select name="role">{assignableRoles.map(role => <option key={role} value={role}>{roles[role].title}</option>)}</select></label>}
          {mode === 'change' && <label>Current password<input name="current_password" type="password" autoComplete="current-password" maxLength={128} required/></label>}
          {mode !== 'forgot' && <><label>{creation ? 'Password' : 'New password'}<input name="password" type="password" autoComplete="new-password" minLength={12} maxLength={128} required/></label><label>Confirm password<input name="confirmation" type="password" autoComplete="new-password" minLength={12} maxLength={128} required/></label><p className="muted">Use 12–128 characters. Password changes sign out existing sessions.</p></>}
          <button className="button primary" disabled={busy}>{busy ? 'Please wait…' : mode === 'forgot' ? 'Send reset link' : titles[mode]}</button>
        </fieldset>
      </form>}
      {error && <p role="alert" className="field-error">{error}</p>}{message && <p role="status" className="notice">{message}</p>}
    </>}
    <p><Link className="text-link" to="/login">Back to sign-in</Link>{(mode === 'reset' || mode === 'change') && <> · <Link className="text-link" to="/forgot-password">Request a reset link</Link></>}</p>
    {mode === 'staff' && <p><Link className="text-link" to="/app/users">Back to Team &amp; access</Link></p>}
  </>;
  if (mode === 'staff') return <section className="panel account-management-form">{content}</section>;
  if (creation) return <AuthLayout>{content}</AuthLayout>;
  return <main id="main-content" className="standalone"><section className="panel">{content}</section></main>;
}
