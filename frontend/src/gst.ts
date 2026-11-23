import type { Business, GstType } from './types';

export interface GstSettings {
  registered: boolean;
  gstin: string;
  type: GstType | '';
}

const gstinFormat = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;

export function cleanGstin(text: string) {
  return text.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 15);
}

export function isGstRegistered(business?: Business | null) {
  return business?.gst_registered ?? Boolean(business?.gstin);
}

export function collectsGst(registered: boolean, type?: GstType | null | '') {
  return registered && type !== 'composition';
}

export function invoiceLabel(registered: boolean, type?: GstType | null) {
  if (!registered) return 'Invoice';
  return type === 'composition' ? 'Bill of Supply' : 'Tax Invoice';
}

export function readGstSettings(business?: Business | null): GstSettings {
  return {
    registered: isGstRegistered(business),
    gstin: cleanGstin(business?.gstin ?? ''),
    type: business?.gst_type ?? (business?.gstin ? 'regular' : ''),
  };
}

export function gstPayload({ registered, gstin, type }: GstSettings) {
  return { gst_registered: registered, gstin: registered ? gstin : null, gst_type: registered ? type || null : null };
}

export function gstErrors({ registered, gstin, type }: GstSettings) {
  return {
    gstin: registered && !gstinFormat.test(gstin) ? 'Enter a valid 15-character GSTIN.' : '',
    type: registered && !type ? 'Select a GST registration type.' : '',
  };
}
