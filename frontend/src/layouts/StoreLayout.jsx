import React, { useRef } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { ChevronDown, Heart, Search, ShoppingBag, UserRound } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { useResource } from '../hooks/useResource';
import { customerAccountLinks } from '../pages/StorePages';

export default function StoreLayout() {
  const { cart, logout, user } = useApp();
  const { pathname, search } = useLocation();
  const navigate = useNavigate();
  const menu = useRef(null);
  const wishlist = useResource('account/wishlist', { enabled: user?.role === 'customer' });
  const savedCount = wishlist.data?.length ?? 0;
  const quantity = cart.reduce((total, row) => total + row.quantity, 0);

  async function signOut() {
    try {
      await logout();
      navigate('/login', { replace: true });
    } catch {
      // AppContext announces sign-out errors.
    }
  }

  return <div className="store-shell">
    <div className="store-announcement">Thoughtful objects. Everyday possibilities. <span>DEVELOPMENT STOREFRONT</span></div>
    <header className="store-header">
      <Link className="brand" to="/store"><span className="brand-mark">r.</span>retail<span className="brand-light">studio</span></Link>
      <nav aria-label="Store navigation">
        <NavLink to="/store" end>Discover</NavLink>
        <NavLink to="/store/catalog">The collection</NavLink>
        {user?.role === 'customer' && <NavLink to="/store/account">My Account</NavLink>}
      </nav>
      <div className="store-tools">
        <Link to="/store/catalog?search=1" aria-label="Search the collection"><Search size={21}/></Link>
        <Link to={user?.role === 'customer' ? '/store/account?view=wishlist' : '/login/customer'}
          className="cart-link" aria-label={`Wishlist, ${savedCount} saved products`}>
          <Heart size={21}/><span>{savedCount}</span>
        </Link>
        {user?.role === 'customer' ? <div className="store-account-tools">
          <Link to="/store/account" aria-label="Open my account"><UserRound size={21}/></Link>
          <details key={pathname + search} ref={menu} className="store-account-menu" onKeyDown={event => {
            if (event.key === 'Escape') {
              menu.current.open = false;
              menu.current.querySelector('summary').focus();
            }
          }}>
            <summary aria-label="Account menu"><ChevronDown size={16}/></summary>
            <div>
              {customerAccountLinks.filter(([label]) => label !== 'Overview').map(([label, path, Icon]) =>
                <Link to={path} key={path} onClick={() => { menu.current.open = false; }}>
                  <Icon size={16} aria-hidden="true"/> {label}
                </Link>)}
              <button type="button" className="text-link" onClick={signOut}>Logout</button>
            </div>
          </details>
        </div> : !user && <details key={pathname + search} className="store-account-menu">
          <summary aria-label="Sign-in options"><UserRound size={21}/></summary>
          <div><Link to="/login/customer">Sign in</Link><Link to="/register">Create account</Link></div>
        </details>}
        <Link to="/store/cart" className="cart-link" aria-label={`Shopping bag, ${quantity} items`}>
          <ShoppingBag size={22}/><span>{quantity}</span>
        </Link>
      </div>
    </header>
    <main id="main-content"><Outlet/></main>
    <footer className="store-footer">
      <div>
        <Link className="brand" to="/store">retailstudio<span className="brand-dot">.</span></Link>
        <p>Good things, thoughtfully brought together.</p>
      </div>
      <div>
        <strong>Your account</strong>
        {user?.role === 'customer' && <Link to="/store/account">My Account</Link>}
        {user ? <button className="text-link" onClick={signOut}>Sign out</button> : <>
          <Link to="/login/customer">Sign in</Link><Link to="/register">Create account</Link>
        </>}
      </div>
      <div><strong>A transparent shopping experience</strong>
        <p>Pay by cash or card on delivery.<br/>AI images are illustrative, not verified photos.</p></div>
    </footer>
  </div>;
}
