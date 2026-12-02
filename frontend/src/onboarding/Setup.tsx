import { useEffect, useRef, useState, type FormEvent } from 'react';
import { ArrowLeft, ArrowRight, Check, ChevronDown } from 'lucide-react';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../api/client';
import { GstRegistration } from '../components/GstRegistration';
import { Button, Textarea } from '../components/UI';
import { useAuth } from '../context/AuthContext';
import { ThemeToggle } from '../components/ThemeToggle';
import { gstErrors, gstPayload, readGstSettings } from '../gst';
import type { Business } from '../types';
import { Input, OnboardingBrand, OnboardingField, RegionSelect, Select } from './Fields';
import { LogoUpload } from './LogoUpload';
import { defaultRegion, defaultsFor, portalSlug, readOnboarding, regions, saveOnboarding,
  type OnboardingState, type Region } from './state';

const industries = ['Retail', 'Wholesale', 'Professional services', 'Food & hospitality', 'Manufacturing', 'Other'];
const languages = Object.entries({
  en: 'English', ar: 'Arabic', bn: 'Bengali', fr: 'French', de: 'German', hi: 'Hindi',
  ms: 'Malay', ne: 'Nepali', si: 'Sinhala', es: 'Spanish', ta: 'Tamil',
});
const currencyNames = new Intl.DisplayNames(['en'], { type: 'currency' });
const timeZones = new Set([
  ...Object.values(regions).map(([, , timeZone]) => timeZone),
  'America/Los_Angeles', 'America/Chicago', 'America/Denver', 'Australia/Perth', 'Asia/Kolkata',
  Intl.DateTimeFormat().resolvedOptions().timeZone,
]);
const currencies = new Set(Object.values(regions).map(([, currency]) => String(currency)));

export function Setup() {
  const { user, business, setBusiness } = useAuth();
  const navigate = useNavigate();
  const id = user!.id;
  const defaultSlug = `workspace-${user!.business_id.slice(0, 8)}`;
  const titleRef = useRef<HTMLHeadingElement>(null);
  const [state, setState] = useState((): OnboardingState => {
    const saved = readOnboarding(id);
    if (saved?.finished && !saved.profileDraft && saved.details && business) return {
      ...saved, details: { ...saved.details, name: business.name, address: business.address ?? '', currency: business.currency, gst: readGstSettings(business) },
    };
    return saved ?? { region: defaultRegion(), step: 1, done: {} };
  });
  const previousStep = useRef(state.step);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [logo, setLogo] = useState<string | undefined>(() => state.details?.logoDraft ?? (state.finished || business?.logo_url ? undefined : state.details?.logo));
  const [error, setError] = useState('');
  const [validate, setValidate] = useState(false);
  const [validateGst, setValidateGst] = useState(false);
  const [addressOpen, setAddressOpen] = useState(() => Boolean(state.details?.address || business?.address));
  const name = business?.name ?? user!.business_name ?? '';
  const details: NonNullable<OnboardingState['details']> = state.details ?? {
    ...defaultsFor(state.region),
    name, slug: portalSlug(name) || defaultSlug, industry: '',
    address: business?.address ?? '', taxId: '',
    ...(state.finished && business ? { currency: business.currency } : {}),
  };
  const gst = details.gst ?? readGstSettings(business);
  const nameError = details.name.trim().length < 2 ? 'Enter your organization name.' : '';
  const slugError = !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(details.slug) ? 'Use letters a–z, numbers and single hyphens.' : '';

  useEffect(() => { void saveOnboarding(id, state).catch(failure => setError(failure instanceof Error ? failure.message : 'Setup could not be saved.')); }, [id, state]);

  useEffect(() => {
    if (previousStep.current === state.step) return;
    previousStep.current = state.step;
    titleRef.current?.focus();
  }, [state.step]);

  function update(patch: Partial<typeof details>) {
    setState((current) => ({ ...current, profileDraft: true, details: { ...(current.details ?? details), ...patch } }));
  }

  function changeRegion(region: Region) {
    setState({ ...state, region, profileDraft: true, details: { ...details, ...defaultsFor(region) } });
  }

  function goToStep(step: 1 | 2) {
    setError('');
    setState({ ...state, step, details });
  }

  async function finish(skipOptional: boolean) {
    if (saving || uploading) return;
    if (nameError || slugError) {
      setValidate(true);
      goToStep(1);
      return;
    }
    setValidateGst(true);
    const taxErrors = gstErrors(gst);
    if (taxErrors.gstin || taxErrors.type) return;
    setSaving(true);
    setError('');
    const { gst: _gstDraft, logo: _legacyLogo, logoDraft: _logoDraft, ...detailsWithoutGst } = details;
    const updatedDetails = {
      ...detailsWithoutGst,
      ...(skipOptional ? {
        taxId: '',
      } : {}),
    };
    try {
      const businessProfile = await api.patch<Business>('/business', {
        name: updatedDetails.name.trim(),
        ...(business?.legal_name === business?.name ? { legal_name: updatedDetails.name.trim() } : {}),
        address: updatedDetails.address.trim() || null,
        currency: updatedDetails.currency,
        ...(!skipOptional && logo !== undefined ? { logo_url: logo || null } : {}),
        ...gstPayload(gst),
      });
      const finished: OnboardingState = { ...state, step: 1, details: updatedDetails, finished: true, profileDraft: false };
      await saveOnboarding(id, finished);
      setBusiness(businessProfile);
      navigate('/welcome', { replace: true });
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not save your setup. Try again.');
    } finally {
      setSaving(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (state.step === 2) {
      void finish(false);
      return;
    }
    setValidate(true);
    if (nameError || slugError) {
      document.getElementById(nameError ? 'setup-name' : 'setup-slug')?.focus();
      return;
    }
    goToStep(2);
  }

  return (
    <main className="onb-setup">
      <div className="onb-masthead"><OnboardingBrand /><ThemeToggle /></div>
      <div className="onb-setup__shell">
        <ol className="onb-steps" aria-label="Setup progress">
          {(['Business Details', 'Preferences & Branding'] as const).map((label, index) => (
            <li key={label} aria-current={state.step === index + 1 ? 'step' : undefined}>
              <span>{state.step > index + 1 ? <Check size={15} aria-label="Completed" /> : index + 1}</span>
              {label}
            </li>
          ))}
        </ol>
        <section className="onb-setup__card" aria-labelledby="setup-title">
          <header className="onb-heading">
            <h1 id="setup-title" ref={titleRef} tabIndex={-1}>
              {state.step === 1 ? 'Set up your organization' : 'Preferences & branding'}
            </h1>
            <p>{state.step === 1 ? 'Enter the details you’ll use in your BillFlow workspace.'
              : 'Choose your billing currency and add your business identity.'}</p>
          </header>
          {error && <p className="onb-error" role="alert">{error}</p>}
          <form className="onb-form" onSubmit={submit} noValidate aria-busy={saving || uploading}>
            <fieldset className="onb-fieldset" disabled={saving}>
              {state.step === 1 ? (
                <>
                  <OnboardingField id="setup-name" label="Organization name" error={validate ? nameError : undefined}>
                    <Input id="setup-name" required maxLength={200} autoComplete="organization" value={details.name}
                      aria-invalid={validate && Boolean(nameError)} aria-describedby={validate && nameError ? 'setup-name-note' : undefined}
                      onChange={(event) => {
                        const newName = event.target.value;
                        const previousSlug = portalSlug(details.name) || defaultSlug;
                        update({
                          name: newName,
                          ...(details.slug === previousSlug ? { slug: portalSlug(newName) || defaultSlug } : {}),
                        });
                      }} />
                  </OnboardingField>
                  <div className="onb-field-row">
                    <OnboardingField id="setup-region" label="Country / Region">
                      <RegionSelect id="setup-region" value={state.region} onChange={changeRegion} />
                    </OnboardingField>
                    <OnboardingField id="setup-industry" label="Industry (optional)">
                      <Select id="setup-industry" value={details.industry} onChange={(event) => update({ industry: event.target.value })}>
                        <option value="">Select an industry</option>
                        {industries.map((industry) => <option key={industry}>{industry}</option>)}
                      </Select>
                    </OnboardingField>
                  </div>
                  <OnboardingField id="setup-slug" label="Portal URL" error={validate ? slugError : undefined}
                    hint="A shortcut to your signed-in workspace on this browser.">
                    <div className="onb-slug">
                      <span>/workspace/</span>
                      <Input id="setup-slug" required maxLength={48} value={details.slug} spellCheck={false}
                        aria-invalid={validate && Boolean(slugError)} aria-describedby="setup-slug-note"
                        onChange={(event) => update({ slug: event.target.value.toLowerCase() })} />
                    </div>
                  </OnboardingField>
                  <details className="onb-address" open={addressOpen}
                    onToggle={(event) => setAddressOpen(event.currentTarget.open)}>
                    <summary><span>Business address <small>(optional)</small></span><ChevronDown size={17} aria-hidden="true" /></summary>
                    <Textarea aria-label="Business address" autoComplete="street-address" rows={3}
                      maxLength={500} value={details.address} onChange={(event) => update({ address: event.target.value })} />
                  </details>
                </>
              ) : (
                <>
                  <div className="onb-field-row">
                    <OnboardingField id="setup-currency" label="Currency">
                      <Select id="setup-currency" value={details.currency} onChange={(event) => update({ currency: event.target.value })}>
                        {[...new Set([...currencies, details.currency])].sort().map((currency) => (
                          <option key={currency} value={currency}>{currency} · {currencyNames.of(currency)}</option>
                        ))}
                      </Select>
                    </OnboardingField>
                    <OnboardingField id="setup-timezone" label="Time zone">
                      <Select id="setup-timezone" value={details.timeZone} onChange={(event) => update({ timeZone: event.target.value })}>
                        {[...timeZones].sort().map((zone) => <option key={zone} value={zone}>{zone.replace(/_/g, ' ')}</option>)}
                      </Select>
                    </OnboardingField>
                  </div>
                  <div className="onb-field-row">
                    <OnboardingField id="setup-language" label="Preferred language">
                      <Select id="setup-language" value={details.language} onChange={(event) => update({ language: event.target.value })}>
                        {languages.map(([code, label]) => <option key={code} value={code}>{label}</option>)}
                      </Select>
                    </OnboardingField>
                    {state.region !== 'IN' && (
                      <OnboardingField id="setup-tax" label="Tax ID (optional)">
                        <Input id="setup-tax" maxLength={32} value={details.taxId}
                          onChange={(event) => update({ taxId: event.target.value })} />
                      </OnboardingField>
                    )}
                  </div>
                  <GstRegistration value={gst} onChange={(gst) => update({ gst })} showErrors={validateGst} disabled={saving} />
                  <LogoUpload logo={logo ?? business?.logo_url ?? ''} onChange={value => {
                    setLogo(value);
                    update({ logoDraft: value });
                  }} onBusy={setUploading} disabled={uploading || saving} />
                </>
              )}
            </fieldset>
            <div className="onb-setup__actions">
              {state.step === 2 ? (
                <Button type="button" variant="secondary" onClick={() => goToStep(1)} disabled={saving || uploading}
                  icon={<ArrowLeft size={16} />}>Back</Button>
              ) : state.finished ? <Link to="/welcome" className="onb-link">Back to Getting Started</Link> : <span />}
              <Button type="submit" className="onb-primary" size="lg" disabled={uploading} loading={saving} icon={<ArrowRight size={17} />}>
                {state.step === 1 ? 'Continue' : saving ? 'Saving…' : 'Save & Get Started'}
              </Button>
            </div>
            {state.step === 2 && (
              <button type="button" className="onb-link onb-skip" disabled={saving || uploading}
                onClick={() => void finish(true)}>Skip optional details</button>
            )}
          </form>
        </section>
      </div>
    </main>
  );
}
