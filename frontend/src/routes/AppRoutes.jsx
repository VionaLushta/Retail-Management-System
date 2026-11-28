import React from 'react';
import { Navigate, Route, Routes, Link, useLocation } from 'react-router-dom';
import { useApp } from '../contexts/AppContext';
import { allowed, roles } from '../services/policy';
import AdminLayout from '../layouts/AdminLayout';
import StoreLayout from '../layouts/StoreLayout';
import Expenses from '../pages/Expenses';
import Login from '../pages/Login';
import AccountForm from '../pages/AccountForms';
import ChangeAccountRole from '../pages/ChangeAccountRole';
import { Overview, RecordList, RecordDetail, Reports } from '../pages/AdminPages';
import { StoreHome, Catalog, StoreProduct, Cart, Checkout, Account, Orders, OrderDetails, StaffOrders, Invoices } from '../pages/StorePages';
import { OrderHistory, OrderDetails as ReceiptDetails } from '../pages/OrderHistory';
import { Empty } from '../components/UI';

export function RequireSession({ store = false, children }) {
  const { user, loading } = useApp();
  const location = useLocation();
  if (loading) return <main className="loading" role="status">Checking your session…</main>;
  if (!user) return <Navigate to={store ? "/login/customer" : "/login"} state={{ checkout: location.pathname === "/store/checkout" }} replace/>;
  if (!Object.hasOwn(roles, user.role) || (store ? user.role !== 'customer' : user.role === 'customer')) return <Navigate to="/unauthorized" replace/>;
  return children;
}
export function Access({ page, liveOnly = false, children }) {
  const { user, demo } = useApp();
  return !(liveOnly && demo) && allowed(user?.role, page, demo) ? children : <Navigate to="/unauthorized" replace/>;
}
function Home() {
  const { user,loading } = useApp();
  if (loading) return <p role="status" className="loading">Checking your session…</p>;
  return <Navigate to={roles[user?.role]?.home || '/login'} replace/>;
}
export default function AppRoutes() {
  const { notice, user, demo } = useApp();
  return <><a className="skip-link" href="#main-content">Skip to content</a>{notice && user && <div role="status" className="global-notice">{notice}</div>}<Routes>
    <Route path="/" element={<Home/>}/><Route path="/login/:role?" element={<Login/>}/><Route path="/register" element={<AccountForm key="register" mode="register"/>}/>
    <Route path="/forgot-password" element={<AccountForm key="forgot" mode="forgot"/>}/><Route path="/reset-password" element={<AccountForm key="reset" mode="reset"/>}/>
    <Route path="/change-password" element={<AccountForm key="change" mode="change"/>}/><Route path="/create-account" element={<AccountForm key="staff" mode="staff"/>}/>
    <Route path="/app" element={<RequireSession><AdminLayout/></RequireSession>}>
      <Route index element={<Home/>}/><Route path="overview" element={<Access page="overview"><Overview/></Access>}/>
      <Route path="users/change-role" element={<Access page="users" liveOnly><ChangeAccountRole/></Access>}/>
      {['products','customers','invoices','users'].map(resource => <React.Fragment key={resource}><Route path={resource} element={<Access page={resource}><RecordList key={resource} resource={resource}/></Access>}/>{resource !== 'users' && <Route path={`${resource}/:id`} element={<Access page={resource}><RecordDetail key={resource} resource={resource}/></Access>}/>}</React.Fragment>)}
      <Route path="orders" element={!demo && user?.role === "super_admin" ? <StaffOrders/> : <Navigate to="/unauthorized" replace/>}/><Route path="reports" element={<Access page="reports"><Reports/></Access>}/><Route path="expenses" element={<Access page="expenses"><Expenses/></Access>}/>
    </Route>
    <Route path="/store" element={<StoreLayout/>}>
      <Route index element={<StoreHome/>}/><Route path="catalog" element={<Catalog/>}/><Route path="products/:id" element={<StoreProduct/>}/><Route path="cart" element={<Cart/>}/><Route path="checkout" element={<RequireSession store><Checkout/></RequireSession>}/><Route path="account" element={<RequireSession store><Account/></RequireSession>}/><Route path="orders" element={<RequireSession store><Orders/></RequireSession>}/><Route path="orders/:id" element={<RequireSession store><OrderDetails/></RequireSession>}/><Route path="invoices" element={<RequireSession store><Invoices/></RequireSession>}/>
      <Route path="order-history" element={<RequireSession store><OrderHistory/></RequireSession>}/><Route path="order-history/:id" element={<RequireSession store><ReceiptDetails/></RequireSession>}/>
    </Route>
    <Route path="/unauthorized" element={<main id="main-content" className="standalone"><Empty title="This space is not available to your account">The server remains the authority for permissions.<p><Link to="/" className="button primary">Back to my workspace</Link></p></Empty></main>}/>
    <Route path="*" element={<main id="main-content" className="standalone"><Empty title="Page not found"><Link to="/">Return to your workspace</Link></Empty></main>}/>
  </Routes></>;
}
