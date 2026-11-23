import { Link, Navigate, useParams } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { OnboardingBrand } from './Fields';
import { readOnboarding } from './state';

export function WorkspaceShortcut() {
  const { user } = useAuth();
  const { slug } = useParams();
  const details = readOnboarding(user!.id)?.details;
  if (details && details.slug === slug) return <Navigate to="/admin" replace />;
  return (
    <main className="onb-reference">
      <OnboardingBrand />
      <div className="onb-setup__card">
        <h1>Workspace shortcut unavailable</h1>
        <p>This shortcut belongs to the workspace that created it on this browser.</p>
        <Link className="onb-link" to="/admin">Open your Dashboard</Link>
      </div>
    </main>
  );
}

export function ReferencePage({ page }: { page: 'terms' | 'privacy' | 'guide' }) {
  const { user } = useAuth();
  const title = { terms: 'Terms of Use', privacy: 'Privacy Notice', guide: 'BillFlow setup guide' }[page];
  return (
    <main className="onb-reference">
      <OnboardingBrand />
      <article className="onb-setup__card">
        <h1>{title}</h1>
        {page === 'terms' && (
          <>
            <p>Use BillFlow to manage your organization’s billing, customers and inventory. Keep your account credentials secure and give workspace access only to people you authorize.</p>
            <p>You are responsible for the records you enter, the invoices and payment links you share, and verifying payments before confirming them in BillFlow.</p>
            <p>Ask the administrator of this BillFlow installation about its support, availability and any additional terms that apply to your organization.</p>
          </>
        )}
        {page === 'privacy' && (
          <>
            <p>BillFlow uses your name, email and organization details to create and administer your account. If you use Google sign-in, BillFlow uses your verified email and Google account identifier to sign you in.</p>
            <p>Business information and billing records are stored by this installation. A customer payment link exposes its invoice details to anyone with the link. Share links with the intended recipient.</p>
            <p>This browser stores session tokens, setup preferences and checklist progress. Contact the administrator of this BillFlow installation for retention, access or deletion requests.</p>
          </>
        )}
        {page === 'guide' && (
          <ol className="onb-guide">
            <li><strong>Set up your organization.</strong> Confirm your name, country and billing currency. Add your address or business logo.</li>
            <li><strong>Configure taxes or payments.</strong> Open Settings to enter a tax ID, update tax defaults or add a UPI address.</li>
            <li><strong>Add a customer or item.</strong> Use Customers to save contact details, or Inventory to add what you sell.</li>
            <li><strong>Send your first invoice.</strong> Open Billing, choose New invoice and add the customer and items. Save the invoice, then open it and share its payment link by email or message.</li>
          </ol>
        )}
        <Link className="onb-link" to={page === 'guide' ? '/welcome' : user ? '/admin' : '/register'}>
          {page === 'guide' ? 'Back to Getting Started' : user ? 'Back to Dashboard' : 'Back to registration'}
        </Link>
      </article>
    </main>
  );
}
