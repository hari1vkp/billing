import { useEffect, useState, type FormEvent } from 'react';
import { ArrowRight, Check, Eye, EyeOff, Globe2, ShieldCheck } from 'lucide-react';
import { Link, Navigate } from 'react-router-dom';
import { Button, Loader } from '../components/UI';
import { useAuth } from '../context/AuthContext';
import { ThemeToggle } from '../components/ThemeToggle';
import { GoogleButton } from './GoogleButton';
import { Input, OnboardingBrand, OnboardingField, RegionSelect } from './Fields';
import { defaultRegion, landingFor, regions, type Region } from './state';

const draftKey = 'billflow.registration.v1';
type Draft = { company: string; name: string; email: string; region: Region };
type FieldName = 'company' | 'name' | 'email' | 'password' | 'terms';

function initialDraft(): Draft {
  const fallback = { company: '', name: '', email: '', region: defaultRegion() };
  try {
    return { ...fallback, ...JSON.parse(sessionStorage.getItem(draftKey) ?? '{}') };
  } catch {
    return fallback;
  }
}

export function Register() {
  const { user, loading, register } = useAuth();
  const [draft, setDraft] = useState(initialDraft);
  const [password, setPassword] = useState('');
  const [terms, setTerms] = useState(false);
  const [visible, setVisible] = useState(false);
  const [changeRegion, setChangeRegion] = useState(false);
  const [touched, setTouched] = useState<Partial<Record<FieldName, boolean>>>({});
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [googleBusy, setGoogleBusy] = useState(false);

  useEffect(() => {
    try {
      if (user) sessionStorage.removeItem(draftKey);
      else sessionStorage.setItem(draftKey, JSON.stringify(draft));
    } catch {
      // The form remains usable when browser storage is disabled.
    }
  }, [draft, user]);

  const company = draft.company.trim();
  const ownerName = draft.name.trim();
  const email = draft.email.trim();
  const errors: Record<FieldName, string> = {
    company: company.length < 2 ? 'Enter your organization name.' : '',
    name: ownerName.length < 2 ? 'Enter your name.' : '',
    email: !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) ? 'Enter a valid work email address.' : '',
    password: password.length < 8 ? 'Use at least 8 characters.'
      : new TextEncoder().encode(password).length > 72 ? 'Choose a shorter password.' : '',
    terms: terms ? '' : 'Accept the Terms and Privacy Notice to continue.',
  };

  const strength = password.length < 8 ? 1 :
    password.length >= 12 && /[0-9]/.test(password) && /[^\w\s]/.test(password) ? 3 : 2;
  const strengthLabel = ['Weak', 'Fair', 'Strong'][strength - 1];

  function touch(field: FieldName) {
    setTouched((current) => ({ ...current, [field]: true }));
  }

  function validate(fields: FieldName[]) {
    setTouched((current) => ({ ...current, ...Object.fromEntries(fields.map((field) => [field, true])) }));
    const invalid = fields.find((field) => errors[field]);
    if (invalid) document.getElementById(`register-${invalid}`)?.focus();
    return !invalid;
  }

  function attributes(field: FieldName) {
    return {
      id: `register-${field}`,
      onBlur: () => touch(field),
      'aria-invalid': Boolean(touched[field] && errors[field]),
      'aria-describedby': touched[field] && errors[field] ? `register-${field}-note` : undefined,
    };
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || googleBusy) return;
    setError('');
    if (!validate(['company', 'name', 'email', 'password', 'terms'])) return;
    setBusy(true);
    try {
      await register({ business_name: company, owner_name: ownerName, email, password }, draft.region);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not create your account.');
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <div className="app-loading"><Loader label="Loading BillFlow…" /></div>;
  if (user) return <Navigate to={landingFor(user)} replace />;

  return (
    <main className="onb-register">
      <aside className="onb-register__intro" aria-label="About BillFlow">
        <div className="onb-masthead"><OnboardingBrand /><ThemeToggle /></div>
        <div className="onb-register__story">
          <p className="onb-register__statement">Your business.<br />Ready to bill.</p>
          <ul>
            <li><Check size={17} aria-hidden="true" /> Create professional invoices</li>
            <li><Check size={17} aria-hidden="true" /> Share payment links with customers</li>
            <li><Check size={17} aria-hidden="true" /> Manage customers and stock together</li>
          </ul>
        </div>
        <p className="onb-trust"><ShieldCheck size={18} aria-hidden="true" /> Each business has a private workspace</p>
      </aside>

      <section className="onb-register__main" aria-labelledby="register-title">
        <div className="onb-register__card">
          <header className="onb-heading">
            <h1 id="register-title">Create your account</h1>
            <p>Set up a workspace for your business.</p>
          </header>
          {error && <p className="onb-error" role="alert">{error}</p>}
          <form className="onb-form" onSubmit={submit} noValidate aria-busy={busy || googleBusy}>
            <OnboardingField id="register-company" label="Company / Organization name" error={touched.company ? errors.company : undefined}>
              <Input {...attributes('company')} required autoComplete="organization" maxLength={200} value={draft.company}
                onChange={(event) => setDraft({ ...draft, company: event.target.value })} />
            </OnboardingField>
            <OnboardingField id="register-name" label="Your name" error={touched.name ? errors.name : undefined}>
              <Input {...attributes('name')} required autoComplete="name" maxLength={150} value={draft.name}
                onChange={(event) => setDraft({ ...draft, name: event.target.value })} />
            </OnboardingField>
            <OnboardingField id="register-email" label="Work email" error={touched.email ? errors.email : undefined}>
              <Input {...attributes('email')} required type="email" autoComplete="email" maxLength={254}
                value={draft.email} onChange={(event) => setDraft({ ...draft, email: event.target.value })} />
            </OnboardingField>
            <OnboardingField id="register-password" label="Password" error={touched.password ? errors.password : undefined}>
              <div className="onb-password">
                <Input {...attributes('password')} required type={visible ? 'text' : 'password'} autoComplete="new-password"
                  aria-describedby={`${attributes('password')['aria-describedby'] ?? ''} register-strength`.trim()}
                  value={password} onChange={(event) => setPassword(event.target.value)} />
                <button type="button" className="icon-btn" aria-label={visible ? 'Hide password' : 'Show password'}
                  aria-pressed={visible} onClick={() => setVisible(!visible)}>
                  {visible ? <EyeOff size={17} aria-hidden="true" /> : <Eye size={17} aria-hidden="true" />}
                </button>
              </div>
              <div className="onb-strength" data-strength={password ? strength : 0} id="register-strength">
                {password && <span className="onb-strength__meter" aria-hidden="true"><i /><i /><i /></span>}
                <span aria-live="polite">{password ? `Password strength: ${strengthLabel}` : 'Use at least 8 characters.'}</span>
              </div>
            </OnboardingField>
            {changeRegion ? (
              <OnboardingField id="register-region" label="Country / Region">
                <RegionSelect id="register-region" value={draft.region} autoFocus onChange={(region) => setDraft({ ...draft, region })} />
              </OnboardingField>
            ) : (
              <div className="onb-region">
                <Globe2 size={17} aria-hidden="true" />
                <span>Country / Region <strong>{regions[draft.region][0]}</strong></span>
                <button type="button" className="onb-link" onClick={() => setChangeRegion(true)}>Change</button>
              </div>
            )}
            <div>
              <div className="onb-consent">
                <input {...attributes('terms')} type="checkbox" checked={terms} required
                  onChange={(event) => setTerms(event.target.checked)} />
                <label htmlFor="register-terms">
                  I agree to the <Link to="/terms" target="_blank" rel="noopener noreferrer">Terms of Use</Link>
                  {' '}and <Link to="/privacy" target="_blank" rel="noopener noreferrer">Privacy Notice</Link>.
                </label>
              </div>
              {touched.terms && errors.terms && <p id="register-terms-note" className="onb-field-error">{errors.terms}</p>}
            </div>
            <Button type="submit" className="onb-primary" size="lg" full loading={busy} disabled={googleBusy} icon={<ArrowRight size={17} />}>
              {busy ? 'Creating account…' : 'Create account'}
            </Button>
          </form>
          <div className="onb-divider"><span>or</span></div>
          <GoogleButton disabled={busy} onError={setError} onBusyChange={setGoogleBusy} registration={() => {
            if (!validate(['company', 'name', 'terms'])) return null;
            return { details: { business_name: company, owner_name: ownerName, terms_accepted: terms }, region: draft.region };
          }} />
          <p className="onb-signin">Already have an account? <Link to="/login">Sign in</Link></p>
        </div>
      </section>
    </main>
  );
}
