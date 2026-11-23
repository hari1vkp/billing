import { useId, useState } from 'react';
import { Input, Select } from './UI';
import { cleanGstin, gstErrors, type GstSettings } from '../gst';
import type { GstType } from '../types';
import './GstRegistration.css';

const registrationTypes: Record<GstType, string> = {
  regular: 'Registered Business — Regular',
  composition: 'Registered Business — Composition',
  sez: 'Special Economic Zone (SEZ)',
  overseas: 'Overseas / Deemed Export',
};

interface Props {
  value: GstSettings;
  onChange: (value: GstSettings) => void;
  showErrors?: boolean;
  disabled?: boolean;
}

export function GstRegistration({ value, onChange, showErrors, disabled }: Props) {
  const id = useId();
  const [gstinTouched, setGstinTouched] = useState(false);
  const errors = gstErrors(value);
  const gstinError = (showErrors || gstinTouched) && errors.gstin;
  const typeError = showErrors && errors.type;

  return (
    <div className="gst-registration">
      <div className="gst-registration__header">
        <div>
          <p className="gst-registration__label" id={`${id}-label`}>Is this business registered for GST?</p>
          <p className="gst-registration__hint" id={`${id}-hint`} aria-live="polite">
            {value.registered
              ? 'Enter your GSTIN to include GST breakdowns and HSN/SAC codes on invoices.'
              : 'GST is switched off — GSTIN, HSN/SAC, and tax columns will be hidden across your app. You can enable GST anytime in Organization Settings.'}
          </p>
        </div>
        <button type="button" role="switch" aria-checked={value.registered} aria-labelledby={`${id}-label`}
          aria-describedby={`${id}-hint`} aria-controls={value.registered ? `${id}-fields` : undefined}
          className="gst-registration__switch" disabled={disabled}
          onClick={() => {
            setGstinTouched(false);
            onChange({ ...value, registered: !value.registered });
          }}>
          <span aria-hidden="true" />
        </button>
      </div>
      {value.registered && (
        <div className="gst-registration__fields" id={`${id}-fields`}>
          <div className="field">
            <label className="field__label" htmlFor={`${id}-gstin`}>GSTIN (15 characters)</label>
            <Input id={`${id}-gstin`} name="gstin" maxLength={15} className="gst-registration__number"
              value={value.gstin} disabled={disabled} spellCheck={false} autoCapitalize="characters"
              aria-required="true" aria-invalid={Boolean(gstinError)}
              aria-describedby={gstinError ? `${id}-gstin-error` : undefined}
              onBlur={() => setGstinTouched(true)}
              onChange={(event) => onChange({ ...value, gstin: cleanGstin(event.target.value) })}
              onPaste={(event) => {
                event.preventDefault();
                const { selectionStart, selectionEnd } = event.currentTarget;
                const start = selectionStart ?? value.gstin.length;
                const end = selectionEnd ?? start;
                onChange({ ...value, gstin: cleanGstin(value.gstin.slice(0, start)
                  + event.clipboardData.getData('text') + value.gstin.slice(end)) });
              }} />
            {gstinError && <span className="field__error" id={`${id}-gstin-error`} role="alert">{gstinError}</span>}
          </div>
          <div className="field">
            <label className="field__label" htmlFor={`${id}-type`}>GST Registration Type</label>
            <Select id={`${id}-type`} name="gst_type" disabled={disabled} required value={value.type}
              placeholder="Select registration type" aria-invalid={Boolean(typeError)}
              aria-describedby={typeError ? `${id}-type-error` : undefined}
              onChange={(event) => onChange({ ...value, type: event.target.value as GstType })}>
              {Object.entries(registrationTypes).map(([type, label]) => <option key={type} value={type}>{label}</option>)}
            </Select>
            {typeError && <span className="field__error" id={`${id}-type-error`} role="alert">{typeError}</span>}
          </div>
        </div>
      )}
    </div>
  );
}
