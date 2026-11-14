import React from 'react';
import { Navigate, Route, Routes, Link } from 'react-router-dom';
import { useApp } from '../contexts/AppContext';
import { allowed, roles } from '../services/policy';
import AdminLayout from '../layouts/AdminLayout';
import StoreLayout from '../layouts/StoreLayout';
import Login from '../pages/Login';
import { Overview, RecordList, RecordDetail, Reports } from '../pages/AdminPages';
import Expenses from '../pages/Expenses';
import { StoreHome, Catalog, StoreProduct, Cart, Checkout, Account, Orders } from '../pages/StorePages';
import { Empty } from '../components/UI';

export function RequireSession({ store = false, children }) {
  const { user, loading, demo } = useApp();
  if (loading) return <main className="loading" role="status">Checking your session…</main>;
  if (!user) return <Navigate to="/login" replace/>;
  if (!roles[user.role] || (!demo && user.role === 'expense_demo') || (store ? user.role !== 'customer' : user.role === 'customer')) return <Navigate to="/unauthorized" replace/>;
  return children;
}
export function Access({ page, children }) {
  const { user, demo } = useApp();
  return allowed(user?.role,page,demo) ? children : <Navigate to="/unauthorized" replace/>;
}
function Home() {
  const { user,loading } = useApp();
  if (loading) return <p role="status" className="loading">Checking your session…</p>;
  return <Navigate to={roles[user?.role]?.home || '/login'} replace/>;
}
function UnavailableAccount() {
  return <main id="main-content" className="standalone"><section className="panel"><h1>Create an account</h1><p className="notice">Registration is not available yet. No registration or password-reset endpoint is exposed. These fields do not collect information.</p><form onSubmit={event=>event.preventDefault()}><fieldset disabled><div className="form-grid"><label>First name<input placeholder="Unavailable"/></label><label>Last name<input placeholder="Unavailable"/></label></div><label>Email address<input type="email" placeholder="Unavailable"/></label><label>Password<input type="password" placeholder="Unavailable"/></label><button className="button primary" disabled>Registration unavailable</button></fieldset></form><p><Link to="/login" className="text-link">Back to sign-in</Link></p></section></main>;
}
export default function AppRoutes() {
  const { notice, user } = useApp();
  return <><a className="skip-link" href="#main-content">Skip to content</a>{notice && user && <div role="status" className="global-notice">{notice}</div>}<Routes>
    <Route path="/" element={<Home/>}/><Route path="/login" element={<Login/>}/><Route path="/register" element={<UnavailableAccount/>}/>
    <Route path="/app" element={<RequireSession><AdminLayout/></RequireSession>}>
      <Route index element={<Home/>}/><Route path="overview" element={<Access page="overview"><Overview/></Access>}/>
      {['products','customers','invoices','users'].map(resource => <React.Fragment key={resource}><Route path={resource} element={<Access page={resource}><RecordList key={resource} resource={resource}/></Access>}/>{resource !== 'users' && <Route path={`${resource}/:id`} element={<Access page={resource}><RecordDetail key={resource} resource={resource}/></Access>}/>}</React.Fragment>)}
      <Route path="reports" element={<Access page="reports"><Reports/></Access>}/><Route path="expenses" element={<Access page="expenses"><Expenses/></Access>}/>
    </Route>
    <Route path="/store" element={<RequireSession store><StoreLayout/></RequireSession>}>
      <Route index element={<StoreHome/>}/><Route path="catalog" element={<Catalog/>}/><Route path="products/:id" element={<StoreProduct/>}/><Route path="cart" element={<Cart/>}/><Route path="checkout" element={<Checkout/>}/><Route path="account" element={<Account/>}/><Route path="orders" element={<Orders/>}/>
    </Route>
    <Route path="/unauthorized" element={<main id="main-content" className="standalone"><Empty title="This space is not available to your account">The server remains the authority for permissions.<p><Link to="/" className="button primary">Back to my workspace</Link></p></Empty></main>}/>
    <Route path="*" element={<main id="main-content" className="standalone"><Empty title="Page not found"><Link to="/">Return to your workspace</Link></Empty></main>}/>
  </Routes></>;
}
