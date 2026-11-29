import type { InvoicePaymentStatus } from '../types';
import type { Tone } from './UI';

/** Minimal shape shared by invoices and invoice list items. */
export interface BalanceLike {
  status?: string;
  total_amount?: number;
  paid_amount?: number;
  balance_amount?: number;
  balance_due?: number;
  payment_status?: InvoicePaymentStatus;
}

/** Prefer the server-computed balance, falling back to the legacy field. */
export function dueAmount(invoice: BalanceLike): number {
  return invoice.balance_due ?? invoice.balance_amount ?? 0;
}

/** Map an invoice to the Paid / Partial / Unpaid payment status shown in the UI. */
export function paymentStatusOf(invoice: BalanceLike): InvoicePaymentStatus {
  if (invoice.payment_status) return invoice.payment_status;
  const due = dueAmount(invoice);
  const total = Number(invoice.total_amount) || 0;
  if (total > 0 && due <= 0.009) return 'paid';
  if (due > 0 && (Number(invoice.paid_amount) || 0) > 0) return 'partial';
  return 'unpaid';
}

export function paymentStatusLabel(status: InvoicePaymentStatus): string {
  if (status === 'paid') return 'Paid';
  if (status === 'partial') return 'Partial';
  return 'Unpaid';
}

export function paymentStatusTone(status: InvoicePaymentStatus): Tone {
  if (status === 'paid') return 'success';
  if (status === 'partial') return 'info';
  return 'warning';
}
