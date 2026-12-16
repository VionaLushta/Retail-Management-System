import React from 'react';
import { Navigate, Route, Routes, Link, useLocation, useParams } from 'react-router-dom';
import { useApp } from '../contexts/AppContext';
import { allowed, roles } from '../services/policy';
import AdminLayout from '../layouts/AdminLayout';
import RecordsLayout from '../layouts/RecordsLayout';
import StoreLayout from '../layouts/StoreLayout';
import Login from '../pages/Login';
import AccountForm from '../pages/AccountForms';
import Inventory from '../pages/Inventory';
import ChangeAccountRole from '../pages/ChangeAccountRole';
import { Overview, RecordList, RecordDetail, TeamAccounts } from '../pages/AdminPages';
import { StoreHome, Wishlist, Catalog, StoreProduct, Cart, Checkout, Account, Orders, OrderDetails, StaffOrders, Invoices } from '../pages/StorePages';
import { Empty } from '../components/UI';

export function RequireSession({ store = false, children }) {
  const { user, loading } = useApp();
  const location = useLocation();
  if (loading) return <main className="loading" role="status">Checking your session…</main>;
  if (!user) return <Navigate to={store && location.pathname !== "/store/checkout" ? "/login/customer" : "/login"} state={{ checkout: location.pathname === "/store/checkout" }} replace/>;
  if (!Object.hasOwn(roles, user.role) || (store ? user.role !== 'customer' : user.role === 'customer')) return <Navigate to="/unauthorized" replace/>;
  return children;
}
export function Access({ page, children }) {
  const { user } = useApp();
  return allowed(user?.role, page) ? children : <Navigate to="/unauthorized" replace/>;
}
function Home() {
  const { user,loading } = useApp();
  if (loading) return <p role="status" className="loading">Checking your session…</p>;
  return <Navigate to={roles[user?.role]?.home || '/store'} replace/>;
}
function StorefrontAccess() {
  const { user, loading } = useApp();
  if (loading) return <p role="status" className="loading">Checking your session…</p>;
  if (user && user.role !== 'customer') return <Navigate to="/unauthorized" replace/>;
  return <StoreLayout/>;
}
function WorkspaceLayout() {
  const { user } = useApp();
  return user.role === 'supervisor' ? <RecordsLayout/> : <AdminLayout/>;
}
function RecordRoute({ resource }) {
  const { user } = useApp();
  const { id } = useParams();
  if (user.role !== 'supervisor' && id) return <RecordDetail resource={resource}/>;
  return <RecordList resource={resource} selectedId={id}/>;
}
export default function AppRoutes() {
  const { notice, user } = useApp();
  return <><a className="skip-link" href="#main-content">Skip to content</a>{notice && user && <div role="status" className="global-notice">{notice}</div>}<Routes>
    <Route path="/" element={<Home/>}/><Route path="/login/:role?" element={<Login/>}/><Route path="/register" element={<AccountForm key="register" mode="register"/>}/>
    <Route path="/forgot-password" element={<AccountForm key="forgot" mode="forgot"/>}/><Route path="/reset-password" element={<AccountForm key="reset" mode="reset"/>}/>
    <Route path="/change-password" element={<AccountForm key="change" mode="change"/>}/><Route path="/create-account" element={<Navigate to="/app/users/create" replace/>}/>
    <Route path="/app" element={<RequireSession><WorkspaceLayout/></RequireSession>}>
      <Route index element={<Home/>}/><Route path="overview" element={<Access page="overview"><Overview/></Access>}/>
      <Route path="users" element={<Access page="users"><TeamAccounts/></Access>}/>
      <Route path="users/create" element={<Access page="users"><AccountForm key="staff" mode="staff"/></Access>}/>
      <Route path="users/change-role" element={<Access page="users"><ChangeAccountRole/></Access>}/>
      {['products','customers','invoices'].map(resource => <Route key={resource} path={`${resource}/:id?`}
        element={<Access page={resource}><RecordRoute key={resource} resource={resource}/></Access>}/>)}
      <Route path="inventory" element={<Access page="inventory"><Inventory/></Access>}/>
      <Route path="orders" element={<Access page="orders"><StaffOrders/></Access>}/>
      <Route path="orders/:id" element={<Access page="orders"><OrderDetails staff/></Access>}/>
      <Route path="reports" element={<Access page="overview"><Navigate to="/app/overview" replace/></Access>}/>
      <Route path="expenses" element={<Access page="expenses"><Empty title="Expense workspace unavailable"/></Access>}/>
    </Route>
    <Route path="/store" element={<StorefrontAccess/>}>
      <Route index element={<StoreHome/>}/><Route path="wishlist" element={<Wishlist/>}/><Route path="catalog" element={<Catalog/>}/><Route path="products/:id" element={<StoreProduct/>}/><Route path="cart" element={<Cart/>}/><Route path="checkout" element={<RequireSession store><Checkout/></RequireSession>}/><Route path="account" element={<RequireSession store><Account/></RequireSession>}/><Route path="orders" element={<RequireSession store><Orders/></RequireSession>}/><Route path="orders/:id" element={<RequireSession store><OrderDetails/></RequireSession>}/><Route path="invoices" element={<RequireSession store><Invoices/></RequireSession>}/>
    </Route>
    <Route path="/unauthorized" element={<main id="main-content" className="standalone"><Empty title="This space is not available to your account">The server remains the authority for permissions.<p><Link to="/" className="button primary">Back to my workspace</Link></p></Empty></main>}/>
    <Route path="*" element={<main id="main-content" className="standalone"><Empty title="Page not found"><Link to="/">Return to your workspace</Link></Empty></main>}/>
  </Routes></>;
}
