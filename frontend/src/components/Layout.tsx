import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Link, NavLink, Outlet, useLocation, useMatch, useNavigate } from 'react-router-dom';
import {
  Activity,
  BarChart3,
  Bell,
  Building2,
  ChevronDown,
  CreditCard,
  ListChecks,
  LayoutDashboard,
  LogOut,
  Menu,
  Package,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  ReceiptText,
  Search,
  Settings,
  ShoppingCart,
  Truck,
  UserCog,
  Users,
  X,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { isGstRegistered } from '../gst';
import { readOnboarding } from '../onboarding/state';
import { ThemeToggle } from './ThemeToggle';
import { useDesktopHeader } from './DesktopWindow';
import { initials, titleCase } from './UI';

const welcomeItem = { to: '/welcome', label: 'Getting Started', icon: ListChecks, end: true };
const NAV_ITEMS = [
  { to: '/admin', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/admin/billing', label: 'Billing', icon: ReceiptText },
  { to: '/admin/inventory', label: 'Inventory', icon: Package },
  { to: '/admin/customers', label: 'Customers', icon: Users },
  { to: '/admin/suppliers', label: 'Suppliers', icon: Truck },
  { to: '/admin/payments', label: 'Payments', icon: CreditCard },
  { to: '/admin/analytics', label: 'Analytics', icon: BarChart3 },
  { to: '/admin/staff', label: 'Staff', icon: UserCog },
  { to: '/admin/activity', label: 'Activity', icon: Activity },
  { to: '/admin/settings', label: 'Settings', icon: Settings },
];

const TITLES: Record<string, { title: string; subtitle?: string }> = {
  '/admin': { title: 'Dashboard' },
  '/welcome': { title: 'Getting Started' },
  '/admin/billing': { title: 'Billing & Invoices', subtitle: 'Create, manage and track every invoice' },
  '/admin/inventory': { title: 'Inventory', subtitle: 'Products, stock levels and movements' },
  '/admin/customers': { title: 'Customers', subtitle: 'Your contacts, history and relationships' },
  '/admin/suppliers': { title: 'Suppliers', subtitle: 'Vendors, their products, reminders and visits' },
  '/admin/payments': { title: 'Payments', subtitle: 'Collections, confirmations and reconciliation' },
  '/admin/analytics': { title: 'Analytics', subtitle: 'Understand performance and spot trends' },
  '/admin/staff': { title: 'Staff', subtitle: 'Manage team access and roles' },
  '/admin/activity': { title: 'Activity log', subtitle: 'A record of everything that happened' },
  '/admin/settings': { title: 'Settings', subtitle: 'Business profile, UPI and team access' },
};

export function Layout() {
  const desktopHeader = useDesktopHeader();
  const { user, business, logout } = useAuth();
  const location = useLocation();
  const isOverview = Boolean(useMatch('/admin'));
  const isWelcome = Boolean(useMatch('/welcome'));
  const welcomeDismissed = user && readOnboarding(user.id)?.skipWelcome;
  const navigation = welcomeDismissed ? [...NAV_ITEMS, welcomeItem] : [welcomeItem, ...NAV_ITEMS];
  const navigate = useNavigate();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [search, setSearch] = useState('');
  const menuRef = useRef<HTMLDivElement>(null);
  const sidebarRef = useRef<HTMLElement>(null);
  const drawerTrigger = useRef<HTMLButtonElement>(null);
  const drawerClose = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    setMobileOpen(false);
    setMenuOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    function onDocClick(event: MouseEvent) {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        setMenuOpen(false);
      }
    }
    document.addEventListener('mousedown', onDocClick);
    return () => document.removeEventListener('mousedown', onDocClick);
  }, []);

  useEffect(() => {
    if (!mobileOpen) return;
    const mobile = window.matchMedia('(max-width: 1100px)');
    drawerClose.current?.focus();

    function closeAtDesktop(event: MediaQueryListEvent) {
      if (!event.matches) setMobileOpen(false);
    }

    function handleDrawerKeys(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        event.preventDefault();
        closeDrawer();
      }
      if (event.key !== 'Tab') return;
      const controls = sidebarRef.current?.querySelectorAll<HTMLElement>('a[href], button');
      const first = controls?.[0];
      const last = controls?.[controls.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last?.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first?.focus();
      }
    }

    mobile.addEventListener('change', closeAtDesktop);
    document.addEventListener('keydown', handleDrawerKeys);
    return () => {
      mobile.removeEventListener('change', closeAtDesktop);
      document.removeEventListener('keydown', handleDrawerKeys);
    };
  }, [mobileOpen]);

  const meta = TITLES[isOverview ? '/admin' : isWelcome ? '/welcome' : location.pathname] ?? {
    title: 'BillFlow',
    subtitle: 'Billing management console',
  };

  function onSearch(event: FormEvent) {
    event.preventDefault();
    const query = search.trim();
    navigate(query ? `/admin/billing?q=${encodeURIComponent(query)}` : '/admin/billing');
  }

  function closeDrawer() {
    setMobileOpen(false);
    drawerTrigger.current?.focus();
  }

  return (
    <div className={`app-shell${collapsed ? ' app-shell--rail' : ''}`}>
      {mobileOpen && (
        <div className="sidebar-backdrop" onClick={closeDrawer} aria-hidden="true" />
      )}
      <aside id="workspace-sidebar" ref={sidebarRef} className={`sidebar ${mobileOpen ? 'sidebar--open' : ''}`}
        role={mobileOpen ? 'dialog' : undefined} aria-modal={mobileOpen || undefined}
        aria-label={mobileOpen ? 'Workspace navigation' : undefined}>
        <div className="sidebar__brand">
          <div className="brand-mark">
            <ReceiptText size={20} strokeWidth={2.4} />
          </div>
          <div className="brand-text">
            <span className="brand-name">BillFlow</span>
          </div>
          <button
            type="button"
            className="icon-btn sidebar__close"
            ref={drawerClose}
            onClick={closeDrawer}
            aria-label="Close navigation"
          >
            <X size={20} />
          </button>
        </div>

        <div className="sidebar__section-label" aria-hidden="true">Workspace</div>
        <nav className="sidebar__nav" aria-label="Main navigation">
          {navigation.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                aria-label={item.label}
                title={collapsed ? item.label : undefined}
                onClick={() => { if (mobileOpen) closeDrawer(); }}
                className={({ isActive }) => `ds-nav-item nav-item ${isActive ? 'nav-item--active' : ''}`}
              >
                <Icon size={18} strokeWidth={2} />
                <span>{item.label}</span>
              </NavLink>
            );
          })}
        </nav>

        <div className="sidebar__footer">
          <div className="sidebar-business">
            <span className="sidebar-business__icon" title={business?.name ?? 'My Business'}>
              <Building2 size={18} />
            </span>
            <div className="sidebar-business__info">
              <strong>{business?.name ?? 'My Business'}</strong>
              <span>{business?.currency ?? 'INR'} · {titleCase(user?.role ?? 'owner')}
                {business && ` · ${isGstRegistered(business) ? 'GST registered' : 'Non-GST'}`}</span>
            </div>
          </div>
        </div>
      </aside>

      <div className="main-shell">
        <header className="topbar" ref={desktopHeader} data-tauri-drag-region="deep">
          <div className="topbar__left">
            <button
              type="button"
              className="icon-btn topbar__menu"
              ref={drawerTrigger}
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation"
              aria-controls="workspace-sidebar"
              aria-expanded={mobileOpen}
            >
              <Menu size={21} />
            </button>
            <button type="button" className="icon-btn topbar__collapse" onClick={() => setCollapsed((value) => !value)}
              aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} aria-controls="workspace-sidebar"
              aria-expanded={!collapsed}>
              {collapsed ? <PanelLeftOpen size={18} aria-hidden="true" /> : <PanelLeftClose size={18} aria-hidden="true" />}
            </button>
            <div className="topbar__titles">
              {isOverview ? <span className="topbar__heading">{meta.title}</span> : <h1>{meta.title}</h1>}
              {meta.subtitle && <p>{meta.subtitle}</p>}
            </div>
          </div>

          <div className="topbar__right">
            <form className="topbar-search" onSubmit={onSearch} role="search">
              <Search size={16} aria-hidden="true" />
              <input value={search} onChange={(event) => setSearch(event.target.value)}
                placeholder="Search invoices…" aria-label="Search invoices" />
            </form>
            <Link to="/admin/billing?new=onboarding" className="btn btn-brand btn--md topbar__create" aria-label="New invoice">
              <Plus size={16} aria-hidden="true" /> <span>New<span className="create-long"> invoice</span></span>
            </Link>
            <NavLink to="/pos" className="btn btn--secondary btn--md open-pos-btn topbar__pos" aria-label="Open POS" title="Open POS">
              <ShoppingCart size={16} aria-hidden="true" /> <span>Open POS</span>
            </NavLink>
            <NavLink to="/admin/activity" className="icon-btn topbar__activity" aria-label="Activity log" title="Activity log">
              <Bell size={18} aria-hidden="true" />
            </NavLink>
            <ThemeToggle />

            <div className="user-menu" ref={menuRef}>
              <button
                type="button"
                className="user-menu__trigger"
                onClick={() => setMenuOpen((open) => !open)}
                aria-expanded={menuOpen}
              >
                <span className="avatar avatar--sm">{initials(user?.full_name)}</span>
                <span className="user-menu__name">{user?.full_name?.split(' ')[0] ?? 'User'}</span>
                <ChevronDown size={15} className={menuOpen ? 'rotate' : ''} />
              </button>
              {menuOpen && (
                <div className="user-menu__dropdown">
                  <div className="user-menu__identity">
                    <span className="avatar">{initials(user?.full_name)}</span>
                    <div>
                      <strong>{user?.full_name ?? 'User'}</strong>
                      <span>{user?.email}</span>
                    </div>
                  </div>
                  <div className="user-menu__role">
                    <span className={`badge badge--${user?.role === 'owner' ? 'info' : 'neutral'}`}>
                      {titleCase(user?.role ?? 'staff')}
                    </span>
                    <span className="muted">{business?.name}</span>
                  </div>
                  <button type="button" className="user-menu__logout" onClick={() => void logout()}>
                    <LogOut size={16} /> Sign out
                  </button>
                </div>
              )}
            </div>
          </div>
        </header>

        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}

/** The admin shell; named alias for clarity in the route tree. */
export const AdminLayout = Layout;
