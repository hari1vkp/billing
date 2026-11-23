import { useState, type FormEvent } from 'react';
import { Link, Navigate } from 'react-router-dom';
import {
  ArrowRight,
  BarChart3,
  CheckCircle2,
  Eye,
  EyeOff,
  LockKeyhole,
  Mail,
  ReceiptText,
  ShieldCheck,
  Sparkles,
  Wallet,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { landingFor } from '../onboarding/state';
import { GoogleButton } from '../onboarding/GoogleButton';
import { ThemeToggle } from '../components/ThemeToggle';
import { ApiError } from '../api/client';
import { Button, Field, Input } from '../components/UI';

export function Login() {
  const { login, user, loading: authLoading } = useAuth();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [googleBusy, setGoogleBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (submitting || googleBusy) return;
    setError('');
    setSubmitting(true);
    try {
      await login(email.trim(), password);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to sign in. Please try again.');
    } finally {
      setSubmitting(false);
    }
  }

  function fillDemo() {
    setEmail('demo@billingapp.com');
    setPassword('Demo@1234');
    setError('');
  }

  if (!authLoading && user) return <Navigate to={landingFor(user)} replace />;

  return (
    <div className="auth-page">
      <section className="auth-brand">
        <div className="auth-brand__glow" aria-hidden="true" />
        <div className="auth-brand__content">
          <div className="auth-logo">
            <span className="brand-mark brand-mark--light">
              <ReceiptText size={22} strokeWidth={2.4} />
            </span>
            <span className="brand-name brand-name--light">BillFlow</span>
          </div>

          <div className="auth-brand__copy">
            <span className="auth-eyebrow">
              <Sparkles size={14} /> All-in-one business billing
            </span>
            <h1>
              Invoice smarter.
              <br />
              Get paid faster.
            </h1>
            <p>
              Billing, customer relationships and real-time analytics — thoughtfully brought
              together in one clean workspace.
            </p>
          </div>

          <div className="auth-features">
            <div className="auth-feature">
              <span className="auth-feature__icon"><ReceiptText size={18} /></span>
              <div>
                <strong>GST-ready invoicing</strong>
                <span>Create professional invoices with tax and UPI QR in seconds.</span>
              </div>
            </div>
            <div className="auth-feature">
              <span className="auth-feature__icon"><Wallet size={18} /></span>
              <div>
                <strong>Payments without the chase</strong>
                <span>Share payment links, collect declarations and reconcile instantly.</span>
              </div>
            </div>
            <div className="auth-feature">
              <span className="auth-feature__icon"><BarChart3 size={18} /></span>
              <div>
                <strong>Clarity at a glance</strong>
                <span>Track sales, collections and outstanding balances as they happen.</span>
              </div>
            </div>
          </div>

          <div className="demo-card">
            <div className="demo-card__head">
              <ShieldCheck size={18} />
              <strong>Explore with the demo account</strong>
            </div>
            <div className="demo-card__body">
              <code>demo@billingapp.com</code>
              <span className="demo-card__dot">·</span>
              <code>Demo@1234</code>
            </div>
            <button type="button" onClick={fillDemo} className="demo-card__button">
              Use demo credentials <ArrowRight size={14} />
            </button>
          </div>
        </div>
        <div className="auth-brand__footer">
          © {new Date().getFullYear()} BillFlow. Built for growing businesses.
        </div>
      </section>

      <section className="auth-form-side">
        <div className="auth-form-wrap">
          <div className="auth-mobile-logo">
            <span className="brand-mark"><ReceiptText size={20} /></span>
            <span className="brand-name">BillFlow</span>
          </div>

          <div className="auth-form-header">
            <ThemeToggle />
            <h2>Welcome back</h2>
            <p>Sign in to continue to your workspace.</p>
          </div>

          {error && (
            <div className="alert alert--error" role="alert">
              <span>{error}</span>
            </div>
          )}

          <form className="auth-form" onSubmit={onSubmit}>
            <Field label="Email address" required>
              <div className="input-with-icon">
                <Mail size={16} />
                <Input
                  type="email"
                  required
                  autoComplete="email"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  placeholder="you@company.com"
                />
              </div>
            </Field>

            <Field label="Password" required>
              <div className="input-with-icon input-with-icon--password">
                <LockKeyhole size={16} />
                <Input
                  type={showPassword ? 'text' : 'password'}
                  required
                  autoComplete="current-password"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  placeholder="••••••••"
                />
                <button
                  type="button"
                  className="input-toggle"
                  onClick={() => setShowPassword((visible) => !visible)}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  aria-pressed={showPassword}
                  title={showPassword ? 'Hide password' : 'Show password'}
                >
                  {showPassword ? <EyeOff size={17} /> : <Eye size={17} />}
                </button>
              </div>
            </Field>

            <Button type="submit" size="lg" full loading={submitting} disabled={googleBusy} icon={<ArrowRight size={17} />}>
              Sign in to BillFlow
            </Button>
          </form>

          <GoogleButton disabled={submitting} onError={setError} onBusyChange={setGoogleBusy} />
          <p className="onb-signin">New to BillFlow? <Link to="/register">Create an account</Link></p>

          <div className="auth-footnote">
            <CheckCircle2 size={15} /> Secure, private and built for Indian businesses.
          </div>
        </div>
      </section>
    </div>
  );
}
