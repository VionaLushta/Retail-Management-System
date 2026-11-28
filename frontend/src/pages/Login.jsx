import React, { useState } from 'react';
import { Link, useNavigate, useLocation } from 'react-router-dom';
import { ArrowRight, ShieldCheck, ChartNoAxesCombined, Package, LockKeyhole } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { roles } from '../services/policy';
export default function Login() {
  const { login, enterDemo, demo, exitDemo, notice, loading } = useApp();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();
  const { state } = useLocation();
  async function submit(event) {
    event.preventDefault();
    if (busy || loading) return;
    setBusy(true); setError('');
    const form = event.currentTarget;
    const data = new FormData(form);
    try {
      const user = await login(data.get('email'), data.get('password'));
      form.reset();
      if (user.role === 'customer' && state?.checkout === true) {
        navigate('/store/cart', { state: { reviewCheckout: true } });
      } else {
        navigate(roles[user.role].home);
      }
    }
    catch (error) { setError(error.status === 401 ? 'The email or password was not accepted.' : error.message); form.elements.password.value = ''; }
    finally { setBusy(false); }
  }
  return <main className="login-page" id="main-content"><section className="login-story"><Link to="/login" className="brand"><span className="brand-mark">r.</span>retailstudio</Link><div><div className="eyebrow">A CLEARER VIEW OF COMMERCE</div><h1>Good business.<br/>Great perspective.</h1><p>Bring your products, people and performance into one thoughtfully connected workspace.</p><div className="story-chart"><span>YOUR NEXT CHAPTER</span><div>{[24,46,39,65,58,83,100].map((v, i) => <i key={i} style={{ height: `${v}%` }}/>)}</div><small>Illustration only · not business metrics</small></div></div><small>Designed for clarity. Built around trust.</small></section>
    <section className="login-form"><div className="login-inner"><span className="login-icon"><LockKeyhole/></span><h2>Welcome back</h2><p>Sign in to your retail workspace.</p>{notice && <div role="status" className="notice">{notice}</div>}
      {demo ? <div className="notice">You are in isolated demo mode. <button onClick={exitDemo}>Return to real sign-in</button></div> : <form onSubmit={submit}><label>Email address<input name="email" type="email" autoComplete="username" placeholder="you@company.com" maxLength={255} required/></label><label>Password<input name="password" type="password" autoComplete="current-password" maxLength={128} required/></label>{error && <p role="alert" className="field-error">{error}</p>}<button className="button primary full" disabled={busy}>{busy ? 'Signing in…' : 'Sign in securely'}<ArrowRight size={18}/></button></form>}
      {!demo && <p><Link className="text-link" to="/forgot-password">Forgot password?</Link></p>}<p className="secure-note"><ShieldCheck size={15}/> Existing accounts only. No default credentials.</p><div className="divider"><span>OR EXPLORE THE EXPERIENCE</span></div><p className="demo-intro">No account needed for a clearly labelled, preview: source products and synthetic business records.</p><div className="demo-roles">{['super_admin','supervisor','expense_demo','customer'].map(role => <button key={role} disabled={busy} onClick={() => { enterDemo(role); navigate(roles[role].home); }}><span>{roles[role].title}</span><ArrowRight size={16}/></button>)}</div><Link className="text-link" to="/register" state={state}>Need an account?</Link><p><Link to="/store/catalog">Browse products as a guest</Link></p></div></section></main>;
}
