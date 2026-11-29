import { lazy, Suspense, type ReactNode } from 'react';
import { Navigate, Outlet, Route, Routes } from 'react-router-dom';
import { AdminLayout } from './components/Layout';
import { StaffLayout } from './components/StaffLayout';
import { Loader } from './components/UI';
import { useAuth } from './context/AuthContext';
import { Login } from './pages/Login';
import { PublicPayment } from './pages/PublicPayment';
import { CustomerDisplay } from './pages/CustomerDisplay';
const Dashboard = lazy(() => import('./pages/Dashboard').then(module => ({ default: module.Dashboard })));
const Billing = lazy(() => import('./pages/Billing').then(module => ({ default: module.Billing })));
const Inventory = lazy(() => import('./pages/Inventory').then(module => ({ default: module.Inventory })));
const Customers = lazy(() => import('./pages/Customers').then(module => ({ default: module.Customers })));
const Payments = lazy(() => import('./pages/Payments').then(module => ({ default: module.Payments })));
const Analytics = lazy(() => import('./pages/Analytics').then(module => ({ default: module.Analytics })));
const Staff = lazy(() => import('./pages/Staff').then(module => ({ default: module.Staff })));
const Activity = lazy(() => import('./pages/Activity').then(module => ({ default: module.Activity })));
const Settings = lazy(() => import('./pages/Settings').then(module => ({ default: module.Settings })));
import { POS } from './pages/POS';
import { StaffStock } from './pages/StaffStock';
const Suppliers = lazy(() => import('./pages/Suppliers').then(module => ({ default: module.Suppliers })));
import { Register } from './onboarding/Register';
import { Setup } from './onboarding/Setup';
import { Welcome } from './onboarding/Welcome';
import { ReferencePage, WorkspaceShortcut } from './onboarding/ReferencePages';
import { landingFor } from './onboarding/state';
import './onboarding/onboarding.css';

function FullPageLoader() {
  return (
    <div className="app-loading">
      <Loader label="Loading BillFlow…" full />
    </div>
  );
}

function ProtectedRoute({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();
  if (loading) return <FullPageLoader />;
  if (!user) return <Navigate to="/login" replace />;
  return <>{children}</>;
}

function OwnerRoute({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  if (user?.role !== 'owner') return <Navigate to="/pos" replace />;
  return <>{children}</>;
}

function RoleRedirect() {
  const { user, loading } = useAuth();
  if (loading) return <FullPageLoader />;
  if (!user) return <Navigate to="/login" replace />;
  return <Navigate to={landingFor(user)} replace />;
}

export default function App() {
  return (
    <Suspense fallback={<FullPageLoader />}><Routes>
      {/* Public */}
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />
      <Route path="/terms" element={<ReferencePage page="terms" />} />
      <Route path="/privacy" element={<ReferencePage page="privacy" />} />
      <Route path="/guide" element={<ReferencePage page="guide" />} />
      <Route path="/pay/:token" element={<PublicPayment />} />
      {/* Public customer screen: pair from the POS, never requires a login. */}
      <Route path="/customer-display" element={<CustomerDisplay />} />
      <Route path="/" element={<RoleRedirect />} />

      {/* Cashier experience */}
      <Route
        element={
          <ProtectedRoute>
            <StaffLayout />
          </ProtectedRoute>
        }
      >
        <Route path="/pos" element={<POS />} />
        <Route path="/pos/stock" element={<StaffStock />} />
      </Route>

      <Route element={<ProtectedRoute><OwnerRoute><Outlet /></OwnerRoute></ProtectedRoute>}>
        <Route path="/setup" element={<Setup />} />
        <Route path="/workspace/:slug" element={<WorkspaceShortcut />} />
      </Route>

      {/* Owner management experience */}
      <Route
        element={
          <ProtectedRoute>
            <OwnerRoute>
              <AdminLayout />
            </OwnerRoute>
          </ProtectedRoute>
        }
      >
        <Route path="/welcome" element={<Welcome />} />
        <Route path="/admin" element={<Dashboard />} />
        <Route path="/admin/billing" element={<Billing />} />
        <Route path="/admin/inventory" element={<Inventory />} />
        <Route path="/admin/customers" element={<Customers />} />
        <Route path="/admin/suppliers" element={<Suppliers />} />
        <Route path="/admin/payments" element={<Payments />} />
        <Route path="/admin/analytics" element={<Analytics />} />
        <Route path="/admin/staff" element={<Staff />} />
        <Route path="/admin/activity" element={<Activity />} />
        <Route path="/admin/settings" element={<Settings />} />
      </Route>

      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes></Suspense>
  );
}
