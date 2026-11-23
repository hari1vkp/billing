import type { ReactNode } from 'react';
import { ReceiptText } from 'lucide-react';
import { Input, Select } from '../components/UI';
import { regions, type Region } from './state';

export { Input, Select };

export function OnboardingBrand() {
  return (
    <div className="onb-brand">
      <span className="onb-brand__mark"><ReceiptText size={21} aria-hidden="true" /></span>
      <strong>BillFlow</strong>
    </div>
  );
}

export function OnboardingField({
  id, label, error, hint, children,
}: {
  id: string; label: string; error?: string; hint?: string; children: ReactNode;
}) {
  return (
    <div className="onb-field">
      <label id={`${id}-label`} htmlFor={id}>{label}</label>
      {children}
      {error ? <p id={`${id}-note`} className="onb-field-error">{error}</p>
        : hint && <p id={`${id}-note`} className="onb-hint">{hint}</p>}
    </div>
  );
}

export function RegionSelect({ id, value, onChange, autoFocus }: {
  id: string; value: Region; onChange: (region: Region) => void; autoFocus?: boolean;
}) {
  return (
    <Select id={id} value={value} autoFocus={autoFocus} onChange={(event) => onChange(event.target.value as Region)}>
      {Object.entries(regions).map(([code, [label]]) => <option key={code} value={code}>{label}</option>)}
    </Select>
  );
}
