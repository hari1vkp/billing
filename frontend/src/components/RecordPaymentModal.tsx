import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Banknote, Smartphone } from 'lucide-react';
import { api } from '../api/client';
import type { InvoiceListItem, PaymentMethod } from '../types';
import { Button, Field, Input, Modal, Select, money, useToast } from './UI';
import './Credit.css';

/** Body of `POST /customers/{id}/payments`. */
interface CustomerPaymentPayload {
  method: PaymentMethod;
  amount: number;
  reference?: string;
  /** Omit for FIFO allocation across the customer's oldest open invoices. */
  invoice_id?: string;
}

export interface RecordPaymentModalProps {
  open: boolean;
  onClose: () => void;
  customerId: string;
  currency: string;
  /** Invoices available for invoice-specific allocation. */
  openInvoices?: InvoiceListItem[];
  /** Lock the payment to one invoice (used by the Billing "Collect due" action). */
  fixedInvoiceId?: string;
  /** Pre-filled amount, e.g. the balance due on a single invoice. */
  initialAmount?: number;
  /** Total outstanding, used to validate FIFO collections. */
  maxAmount?: number;
  onRecorded: () => void;
  title?: string;
  subtitle?: string;
}

export function RecordPaymentModal({
  open,
  onClose,
  customerId,
  currency,
  openInvoices = [],
  fixedInvoiceId,
  initialAmount,
  maxAmount,
  onRecorded,
  title = 'Record a payment',
  subtitle,
}: RecordPaymentModalProps) {
  const toast = useToast();
  const [amount, setAmount] = useState('');
  const [method, setMethod] = useState<'cash' | 'upi'>('upi');
  const [reference, setReference] = useState('');
  const [allocation, setAllocation] = useState<'fifo' | 'invoice'>('fifo');
  const [invoiceId, setInvoiceId] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  // Keep the latest invoices without making the reset effect depend on an
  // array identity that parents recreate on every render.
  const invoicesRef = useRef(openInvoices);
  invoicesRef.current = openInvoices;

  const locked = Boolean(fixedInvoiceId);
  const fixedInvoice = locked ? openInvoices.find((invoice) => invoice.id === fixedInvoiceId) : undefined;
  const selectedInvoice = openInvoices.find((invoice) => invoice.id === invoiceId);
  const appliedInvoice = locked ? fixedInvoice : allocation === 'invoice' ? selectedInvoice : undefined;
  const appliedInvoiceId = locked ? fixedInvoiceId : allocation === 'invoice' ? invoiceId : undefined;
  const dueForSelection = appliedInvoice ? (appliedInvoice.balance_due ?? appliedInvoice.balance_amount ?? 0) : null;

  useEffect(() => {
    if (!open) return;
    setError('');
    setAmount(initialAmount && initialAmount > 0 ? String(initialAmount) : '');
    setMethod('upi');
    setReference('');
    setAllocation(fixedInvoiceId ? 'invoice' : 'fifo');
    setInvoiceId(fixedInvoiceId ?? invoicesRef.current[0]?.id ?? '');
  }, [open, initialAmount, fixedInvoiceId]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    setError('');
    const value = Number(amount);
    if (!Number.isFinite(value) || value <= 0) {
      setError('Enter an amount greater than zero.');
      return;
    }
    if (!locked && allocation === 'invoice' && !invoiceId) {
      setError('Select an invoice to apply this payment to.');
      return;
    }
    if (dueForSelection !== null && value > dueForSelection) {
      setError(`Amount exceeds the ${money(dueForSelection, currency)} due on this invoice.`);
      return;
    }
    if (!appliedInvoiceId && maxAmount != null && value > maxAmount) {
      setError(`Amount cannot exceed the outstanding balance of ${money(maxAmount, currency)}.`);
      return;
    }

    const payload: CustomerPaymentPayload = {
      method,
      amount: value,
      ...(reference.trim() ? { reference: reference.trim() } : {}),
      ...(appliedInvoiceId ? { invoice_id: appliedInvoiceId } : {}),
    };

    setSaving(true);
    try {
      await api.post(`/customers/${customerId}/payments`, payload);
      toast.success('Payment recorded');
      onRecorded();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not record the payment.');
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal
      open={open}
      onClose={saving ? () => undefined : onClose}
      title={title}
      subtitle={subtitle ?? (locked && fixedInvoice
        ? `${fixedInvoice.invoice_number} · due ${money(dueForSelection ?? 0, currency)}`
        : 'Record a collection against this customer’s outstanding invoices.')}
      size="sm"
      footer={
        <>
          <Button variant="secondary" disabled={saving} onClick={onClose}>Cancel</Button>
          <Button type="submit" form="record-customer-payment-form" loading={saving} icon={<Banknote size={15} />}>
            Record payment
          </Button>
        </>
      }
    >
      {error && <div className="alert alert--error">{error}</div>}
      <form id="record-customer-payment-form" onSubmit={submit} className="form-stack">
        <Field label="Amount" required>
          <Input
            type="number"
            min="0.01"
            step="0.01"
            required
            autoFocus
            value={amount}
            placeholder="0.00"
            className="num"
            onChange={(event) => setAmount(event.target.value)}
          />
        </Field>

        <div className="field">
          <span className="field__label">Payment method</span>
          <div className="record-payment__methods" role="group" aria-label="Payment method">
            <button
              type="button"
              className={`record-payment__method ${method === 'cash' ? 'is-active' : ''}`}
              aria-pressed={method === 'cash'}
              onClick={() => setMethod('cash')}
            >
              <Banknote size={16} /> Cash
            </button>
            <button
              type="button"
              className={`record-payment__method ${method === 'upi' ? 'is-active' : ''}`}
              aria-pressed={method === 'upi'}
              onClick={() => setMethod('upi')}
            >
              <Smartphone size={16} /> UPI
            </button>
          </div>
        </div>

        <Field label="Reference / UTR" hint="Optional — add a receipt number or transaction reference.">
          <Input
            value={reference}
            placeholder="e.g. 423178659201"
            onChange={(event) => setReference(event.target.value)}
          />
        </Field>

        {!locked && (
          <div className="field">
            <span className="field__label">Apply payment</span>
            <div className="segmented" role="group" aria-label="Payment allocation">
              <button
                type="button"
                className={`segmented__btn ${allocation === 'fifo' ? 'is-active' : ''}`}
                aria-pressed={allocation === 'fifo'}
                onClick={() => setAllocation('fifo')}
              >
                FIFO · oldest first
              </button>
              <button
                type="button"
                className={`segmented__btn ${allocation === 'invoice' ? 'is-active' : ''}`}
                aria-pressed={allocation === 'invoice'}
                onClick={() => setAllocation('invoice')}
                disabled={!openInvoices.length}
              >
                Specific invoice
              </button>
            </div>
          </div>
        )}

        {!locked && allocation === 'invoice' && (
          <Field label="Invoice" required>
            <Select value={invoiceId} onChange={(event) => setInvoiceId(event.target.value)} required>
              <option value="">Select an invoice…</option>
              {openInvoices.map((invoice) => (
                <option key={invoice.id} value={invoice.id}>
                  {invoice.invoice_number} · due {money(invoice.balance_due ?? invoice.balance_amount ?? 0, currency)}
                </option>
              ))}
            </Select>
          </Field>
        )}

        {locked && fixedInvoice && (
          <div className="record-payment__invoice">
            <span><strong className="mono">{fixedInvoice.invoice_number}</strong></span>
            <span className="muted num">Due {money(dueForSelection ?? 0, currency)}</span>
          </div>
        )}

        <div className="record-payment__note">
          {appliedInvoiceId
            ? 'This payment will be applied only to the selected invoice.'
            : 'With FIFO, the payment is applied to the customer’s oldest unpaid invoice first.'}
        </div>
      </form>
    </Modal>
  );
}
