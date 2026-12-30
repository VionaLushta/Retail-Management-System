import React, { lazy, Suspense } from 'react';
import { Navigate, Route, Routes, Link, NavLink, useLocation, useNavigate, useParams } from 'react-router-dom';
import { useApp } from '../contexts/AppContext';
import { allowed, roles, superAdminReturn } from '../services/policy';
import AdminLayout from '../layouts/AdminLayout';
import RecordsLayout from '../layouts/RecordsLayout';
import StoreLayout from '../layouts/StoreLayout';
import Login from '../pages/Login';
import AccountForm, { EmailConfirmation, PasswordResetSuccess } from '../pages/AccountForms';
import ChangeAccountRole from '../pages/ChangeAccountRole';
import { StoreHome, Wishlist, Catalog, StoreProduct, Cart, Checkout, Account, Orders, OrderDetails, StaffOrders, Invoices } from '../pages/StorePages';
import { OrderHistory, OrderDetails as ReceiptDetails } from '../pages/OrderHistory';
import { Badge, Empty, PageHeading } from '../components/UI';
import CommunicationCenter, { NotificationCenter } from '../components/Communication';
import { NotificationSettings } from '../pages/CustomerExperience';
import { ActivityTimeline, CustomerAccountOverview, InternalAdminNotes } from '../components/EntityProfileSections';
import SalesSummary from '../pages/SalesSummary';

const Expenses = lazy(() => import('../pages/Expenses'));
const LiveExpenses = lazy(() => import('../pages/LiveExpenses'));
const ProductMovements = lazy(() => import('../pages/ProductMovements'));
const RealTime = lazy(() => import('../pages/RealTime'));
const Inventory = lazy(() => import('../pages/Inventory'));
const BusinessIntelligence = lazy(() => import('../pages/BusinessIntelligence'));
const AccountSecurity = lazy(() => import('../pages/AccountSecurity'));
const admin = () => import('../pages/AdminPages');
const Overview = lazy(() => admin().then(module => ({ default: module.Overview })));
const RecordList = lazy(() => admin().then(module => ({ default: module.RecordList })));
const RecordDetail = lazy(() => admin().then(module => ({ default: module.RecordDetail })));
const TeamAccounts = lazy(() => admin().then(module => ({ default: module.TeamAccounts })));
const Reports = lazy(() => admin().then(module => ({ default: module.Reports })));
const logistics = () => import('../pages/Logistics');
const LogisticsLayout = lazy(() => logistics().then(module => ({ default: module.LogisticsLayout })));
const LogisticsPage = lazy(() => logistics().then(module => ({ default: module.LogisticsPage })));
const operations = () => import('../pages/OperationalOrders');
const CourierWorkspace = lazy(() => operations().then(module => ({ default: module.CourierWorkspace })));
const OperationalInvoice = lazy(() => operations().then(module => ({ default: module.OperationalInvoice })));
const OperationalInvoiceList = lazy(() => operations().then(module => ({ default: module.OperationalInvoiceList })));

export function RequireSession({ store = false, administrator = false, liveOnly = false, role, children }) {
  const { user, loading, demo } = useApp();
  const location = useLocation();
  if (loading) return <main className="loading" role="status">Checking your session…</main>;
  if (administrator) return user?.role === 'super_admin' ? children : <Navigate to="/login/super-admin" replace/>;
  const staffReturn = !store && superAdminReturn(location.pathname);
  if (!user && staffReturn) return <Navigate to="/login/super-admin" state={{staffReturn}} replace/>;
  if (!user) return <Navigate to={store ? "/login/customer" : "/login"} state={{ checkout: location.pathname === "/store/checkout" }} replace/>;
  if (role && user.role !== role) return <Navigate to="/unauthorized" replace/>;
  const permitted = store ? user.role === 'customer' : roles[user.role]?.pages.length > 0;
  if (!permitted || (liveOnly && demo)) return <Navigate to="/unauthorized" replace/>;
  return children;
}
export function Access({ page, liveOnly = false, children }) {
  const { user, demo } = useApp();
  return !(liveOnly && demo) && allowed(user?.role, page, demo) ? children : <Navigate to="/unauthorized" replace/>;
}
const operationalModules = {
  inventory: ['Inventory', ['Product', 'Available', 'Last stock event'], [
    ['Sample ceramic mug', '18', 'Replenished by 12 units'],
    ['Sample cotton tote', '3', 'Reserved for a sample order'],
  ]],
  intelligence: ['AI & Business Intelligence', ['Analysis', 'Illustrative output'], [
    ['Sales forecasting', '7-day example: 24 units'],
    ['Customer segmentation', 'RFM example: high-value customer'],
    ['Market basket', 'Example pair: ceramic mug and cotton tote'],
  ]],
  logistics: ['Logistics', ['Order', 'Assignment', 'Shipment stage'], [
    ['DEMO-101', 'Sample courier', 'Delivered'],
    ['DEMO-102', 'Sample courier', 'Out for delivery'],
    ['DEMO-103', 'Sample courier', 'Failed delivery'],
  ]],
};

function OperationalAccess({ page, children }) {
  const { user, demo, exitDemo } = useApp();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const { id } = useParams();
  if (!allowed(user?.role, page, demo)) return <Navigate to="/unauthorized" replace/>;
  if (!demo) return children;
  if (page === 'orders') return <>
    <PageHeading title="Orders" description="Order records and profiles are available after Super Admin live sign-in. This demo workspace has no order data."
      action={<button className="button primary" onClick={() => {
        exitDemo();
        navigate('/login/super-admin', { state: { staffReturn: '/app/orders' } });
      }}>Open live Orders</button>}/>
    {id && <p role="status">Order #{id} was not loaded. Sign in to open its real profile.</p>}
    <Empty title="Live order history is not loaded in demo mode">Sign in to view PostgreSQL orders, customers, products, payments and delivery history.</Empty>
  </>;
  const [title, columns, rows] = operationalModules[page];
  const openLive = () => {
    exitDemo();
    navigate('/login/super-admin', { state: { staffReturn: pathname } });
  };
  return <>
    <PageHeading title={title} description="Synthetic demonstration. Live records and changes require an authorized account."
      action={<button className="button primary" onClick={openLive}>Open live {title}</button>}/>
    <section className="panel table-scroll">
      <table aria-label={title + ' demo sample'}>
        <thead><tr>{columns.map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{rows.map(row => <tr key={row[0]}>{row.map((value, index) =>
          <td key={columns[index]}>{value}</td>)}</tr>)}</tbody>
      </table>
    </section>
  </>;
}

function MovementRoute() {
  const { search } = useLocation();
  return <OperationalAccess page="inventory"><ProductMovements key={search}/></OperationalAccess>;
}

function AccountHome({ entry = false }) {
  const { user,loading } = useApp();
  if (loading) return <p role="status" className="loading">Checking your session…</p>;
  return <Navigate to={roles[user?.role]?.home || (entry ? '/store' : '/login')} replace/>;
}
function LegacyOverview() {
  const { user } = useApp();
  return user.role === 'super_admin' ? <Navigate to="/admin" replace/> : <Access page="overview"><Overview/></Access>;
}
function StorefrontAccess() {
  const { user, loading } = useApp();
  if (loading) return <p role="status" className="loading">Checking your session…</p>;
  if (user && user.role !== 'customer') return <Navigate to="/unauthorized" replace/>;
  return <StoreLayout/>;
}
function WorkspaceLayout() {
  const { user, demo } = useApp();
  const { pathname } = useLocation();
  const path = pathname.replace(/\/+$/, '');
  if (path === '/app') return <AccountHome/>;
  if (path === '/app/overview' && user.role === 'super_admin') return <LegacyOverview/>;
  if (path === '/app/logistics' && !demo) {
    return <OperationalAccess page="logistics"><Navigate to="/logistics-manager" replace/></OperationalAccess>;
  }
  return user.role === 'supervisor' ? <RecordsLayout/> : <AdminLayout/>;
}
function RecordRoute({ resource }) {
  const { user } = useApp();
  const { id } = useParams();
  if (user.role !== 'supervisor' && id) return <RecordDetail resource={resource}/>;
  return <RecordList resource={resource} selectedId={id}/>;
}
function CustomerAccountProfile() {
  const { id } = useParams();
  return <>
    <PageHeading eyebrow="CUSTOMER PROFILE" title={`Customer account #${id}`} description="Account overview and recorded customer activity."/>
    <CustomerAccountOverview userId={id}/>
    <ActivityTimeline entityType="customer_account" entityId={id}/>
    <InternalAdminNotes entityType="customer_account" entityId={id}/>
  </>;
}
function StreamLab(){
  const {stream,user,loading}=useApp();
  const [dark,toggle]=React.useState(false);
  if(loading) return <p role="status">Checking lab session…</p>;
  if(user?.role!=='super_admin') return <p role="alert">Lab session expired. Restart the local Kafka lab.</p>;
  return <div className={'admin-shell'+(dark?' admin-dark':'')} style={{display:'block'}}>
    <div className="admin-body" style={{marginLeft:0,width:'100%'}}>
      <header className="panel" style={{display:'flex',alignItems:'center',gap:16,flexWrap:'wrap',padding:18}}>
        <strong>Retail Studio · Kafka Lab</strong>
        <Badge tone="amber">TEST · PostgreSQL local</Badge>
        <span>{stream.connection}</span>
        <button className="button secondary" onClick={()=>toggle(!dark)}>{dark?'Light mode':'Dark mode'}</button>
      </header>
      <nav aria-label="Kafka lab" style={{display:'flex',flexWrap:'wrap',gap:10,padding:18}}>
        {[['/admin','Overview'],['/app/inventory','Inventory'],['/app/intelligence/live','Real-Time Analytics']].map(([path,title])=>
          <NavLink key={path} to={path} className={({isActive})=>'button '+(isActive?'primary':'secondary')}>{title}</NavLink>)}
        <a className="button secondary" href="http://127.0.0.1:8080/" target="_blank" rel="noopener noreferrer">Kafka UI ↗</a>
        <a className="button secondary" href="http://127.0.0.1:5173/admin" target="_blank" rel="noopener noreferrer">Full Retail Studio ↗</a>
      </nav>
      <div className="admin-content">
        <Suspense fallback={<p>Loading…</p>}><Routes>
          <Route path="/admin" element={<RealTime overview lab/>}/>
          <Route path="/app/inventory" element={<Inventory/>}/>
          <Route path="/app/intelligence/live" element={<RealTime lab/>}/>
          <Route path="*" element={<Navigate replace to="/app/intelligence/live"/>}/>
        </Routes></Suspense>
      </div>
    </div>
  </div>;
}

export default function AppRoutes() {
  const { notice, user } = useApp();
  if (document.querySelector('meta[name="retail-stream"][content="enabled"]')) return <StreamLab/>;
  return <><a className="skip-link" href="#main-content">Skip to content</a>{notice && user && <div role="status" className="global-notice">{notice}</div>}<Suspense fallback={<main className="loading" role="status">Loading workspace?</main>}><Routes>
    <Route path="/" element={<AccountHome entry/>}/><Route path="/login/:role?" element={<Login/>}/><Route path="/register" element={<AccountForm key="register" mode="register"/>}/>
    <Route path="/staff/login" element={<Login staffOnly/>}/>
    <Route path="/forgot-password" element={<AccountForm key="forgot" mode="forgot"/>}/><Route path="/email-confirmation" element={<EmailConfirmation/>}/><Route path="/reset-password" element={<AccountForm key="reset" mode="reset"/>}/><Route path="/password-reset-success" element={<PasswordResetSuccess/>}/>
    <Route path="/change-password" element={<AccountForm key="change" mode="change"/>}/><Route path="/create-account" element={<Navigate to="/app/users/create" replace/>}/>
    <Route path="/notification-settings" element={<NotificationSettings/>}/>
    <Route path="/courier" element={<CourierWorkspace/>}/>
    <Route path="/courier/messages" element={<CourierWorkspace messages/>}/>
    <Route path="/courier/notifications" element={<CourierWorkspace notifications/>}/>
    <Route path="/operational-invoices" element={<OperationalInvoiceList/>}/>
    <Route path="/operational-invoices/:id" element={<OperationalInvoice/>}/>
    <Route path="/logistics-manager" element={<LogisticsLayout/>}>
      <Route index element={<LogisticsPage/>}/><Route path=":section" element={<LogisticsPage/>}/>
    </Route>
    <Route path="/admin" element={<RequireSession administrator><AdminLayout/></RequireSession>}>
      <Route index element={<Access page="overview"><Overview/></Access>}/>
      <Route path="messages" element={<Access page="overview"><CommunicationCenter/></Access>}/>
      <Route path="notifications" element={<Access page="overview"><NotificationCenter/></Access>}/>
      <Route path="security" element={<Access page="overview" liveOnly><AccountSecurity/></Access>}/>
    </Route>
    <Route path="/admin/*" element={<RequireSession role="super_admin"><Navigate to="/admin" replace/></RequireSession>}/>
    <Route path="/readonly-admin" element={<RequireSession role="supervisor"><RecordsLayout/></RequireSession>}>
      <Route index element={<SalesSummary/>}/>
    </Route>
    <Route path="/expense-manager" element={<RequireSession role="expense_manager"><AdminLayout/></RequireSession>}>
      <Route index element={<Navigate to="/expense-manager/overview" replace/>}/>
      <Route path="overview" element={<Access page="overview"><LiveExpenses/></Access>}/>
      <Route path="expenses" element={<Access page="expenses"><LiveExpenses/></Access>}/>
      <Route path="reports" element={<Access page="reports"><LiveExpenses/></Access>}/>
    </Route>
    <Route path="/app" element={<RequireSession><WorkspaceLayout/></RequireSession>}>
      <Route index element={<AccountHome/>}/><Route path="overview" element={<LegacyOverview/>}/>
      <Route path="users" element={<Access page="users"><TeamAccounts/></Access>}/>
      <Route path="users/create" element={<Access page="users" liveOnly><AccountForm key="staff" mode="staff"/></Access>}/>
      <Route path="users/change-role" element={<Access page="users" liveOnly><ChangeAccountRole/></Access>}/>
      <Route path="customer-accounts/:id" element={<Access page="customers"><CustomerAccountProfile/></Access>}/>
      <Route path="products/:id/preview" element={<Access page="products" liveOnly><StoreProduct preview/></Access>}/>
      {['products','customers','invoices'].map(resource => <Route key={resource} path={`${resource}/:id?`}
        element={<Access page={resource}><RecordRoute key={resource} resource={resource}/></Access>}/>)}
      <Route path="intelligence/live" element={<OperationalAccess page="intelligence"><RealTime/></OperationalAccess>}/>
      <Route path="intelligence" element={<OperationalAccess page="intelligence"><BusinessIntelligence/></OperationalAccess>}/>
      <Route path="inventory/movements" element={<MovementRoute/>}/>
      <Route path="inventory" element={<OperationalAccess page="inventory"><Inventory/></OperationalAccess>}/>
      <Route path="orders" element={<OperationalAccess page="orders"><StaffOrders/></OperationalAccess>}/>
      <Route path="logistics" element={<OperationalAccess page="logistics"><Navigate to="/logistics-manager" replace/></OperationalAccess>}/>
      <Route path="orders/:id" element={<OperationalAccess page="orders"><OrderDetails staff/></OperationalAccess>}/>
<Route path="reports" element={<Access page="reports"><Reports/></Access>}/><Route path="expenses" element={<Access page="expenses"><Expenses/></Access>}/>
    </Route>
    <Route path="/store" element={<StorefrontAccess/>}>
      <Route index element={<StoreHome/>}/><Route path="catalog" element={<Catalog/>}/><Route path="products/:id" element={<StoreProduct/>}/><Route path="cart" element={<Cart/>}/><Route path="checkout" element={<RequireSession store><Checkout/></RequireSession>}/><Route path="account" element={<RequireSession store><Account/></RequireSession>}/><Route path="orders" element={<RequireSession store><Orders/></RequireSession>}/><Route path="orders/:id" element={<RequireSession store><OrderDetails/></RequireSession>}/><Route path="invoices" element={<RequireSession store><Invoices/></RequireSession>}/>
      <Route path="wishlist" element={<RequireSession store liveOnly><Wishlist/></RequireSession>}/>
      <Route path="account/support" element={<RequireSession store liveOnly><CommunicationCenter/></RequireSession>}/>
      <Route path="account/notifications" element={<RequireSession store liveOnly><NotificationCenter/></RequireSession>}/>
      <Route path="order-history" element={<RequireSession store><OrderHistory/></RequireSession>}/><Route path="order-history/:id" element={<RequireSession store><ReceiptDetails/></RequireSession>}/>
    </Route>
    <Route path="/unauthorized" element={<main id="main-content" className="standalone"><Empty title="This space is not available to your account">The server remains the authority for permissions.<p><Link to={roles[user?.role]?.home || '/login'} className="button primary">Back to my workspace</Link></p></Empty></main>}/>
    <Route path="*" element={<main id="main-content" className="standalone"><Empty title="Page not found"><Link to="/">Return to your workspace</Link></Empty></main>}/>
  </Routes></Suspense></>;
}
