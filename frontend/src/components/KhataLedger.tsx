import { useCallback, useEffect, useState } from 'react';
import { ArrowDownToLine, Plus, ReceiptText, Wallet } from 'lucide-react';
import { api } from '../api/client';
import type { CustomerLedger, CustomerLedgerEntry, InvoiceListItem } from '../types';
import {
  Badge,
  Button,
  EmptyState,
  Loader,
  formatDate,
  money,
  titleCase,
} from './UI';
import { paymentStatusLabel, paymentStatusOf, paymentStatusTone, dueAmount } from './credit';
import { RecordPaymentModal } from './RecordPaymentModal';
import './Credit.css';

function LedgerRow({ entry, currency }: { entry: CustomerLedgerEntry; currency: string }) {
  const isInvoice = entry.kind === 'invoice';
  return (
    <tr>
      <td className="num">{formatDate(entry.date)}</td>
      <td className="khata-table__particulars">
        <span className={`khata-table__kind khata-table__kind--${isInvoice ? 'invoice' : 'payment'}`}>
          {isInvoice ? 'Invoice' : entry.kind === 'credit_note' ? 'Credit note' : 'Payment'}
        </span>
        <strong>{entry.description}</strong>
        {entry.invoice_number && <small className="cell-sub mono">{entry.invoice_number}</small>}
        {!isInvoice && (
          <small className="cell-sub">
            {entry.method ? titleCase(entry.method) : 'Payment'}
            {entry.reference ? ` · ${entry.reference}` : ''}
          </small>
        )}
      </td>
      <td className="text-right num">{isInvoice ? money(entry.amount, currency) : '—'}</td>
      <td className="text-right num text-success">{!isInvoice ? money(entry.amount, currency) : '—'}</td>
      <td className="text-right num khata-table__balance">{money(entry.running_balance, currency)}</td>
    </tr>
  );
}

export interface KhataLedgerProps {
  customerId: string;
  currency: string;
  /** Refetch when this value changes (e.g. the customer was edited). */
  refreshKey?: number;
  onChanged?: () => void;
}

/** The customer's Khata: open invoices, chronological ledger and collections. */
export function KhataLedger({ customerId, currency, refreshKey = 0, onChanged }: KhataLedgerProps) {
  const [ledger, setLedger] = useState<CustomerLedger | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [payOpen, setPayOpen] = useState(false);
  const [payInvoice, setPayInvoice] = useState<InvoiceListItem | null>(null);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    setError('');
    try {
      setLedger(await api.get<CustomerLedger>(`/customers/${customerId}/ledger`));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load the ledger.');
    } finally {
      setLoading(false);
    }
  }, [customerId]);

  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  function openPayment(invoice: InvoiceListItem | null) {
    setPayInvoice(invoice);
    setPayOpen(true);
  }

  function onRecorded() {
    void load(true);
    onChanged?.();
  }

  if (loading && !ledger) {
    return <div className="detail-section"><Loader label="Loading khata ledger…" /></div>;
  }

  const entries = ledger?.entries ?? [];
  const openInvoices = ledger?.open_invoices ?? [];

  return (
    <div className="detail-section khata">
      <div className="khata__toolbar">
        <div className="khata__toolbar-copy">
          <h4>Khata ledger</h4>
          <p>Every invoice and payment, with a running balance.</p>
        </div>
        <Button size="sm" className="btn-brand" disabled={!openInvoices.length} icon={<Plus size={15} />} onClick={() => openPayment(null)}>
          Record payment
        </Button>
      </div>

      {error && <div className="alert alert--error">{error}</div>}

      <div className="khata__summary">
        <div className="khata__summary-item">
          <span>Total billed</span>
          <strong className="num">{money(ledger?.total_billed ?? 0, currency)}</strong>
        </div>
        <div className="khata__summary-item">
          <span>Total paid</span>
          <strong className="num text-success">{money(ledger?.total_paid ?? 0, currency)}</strong>
        </div>
        <div className="khata__summary-item">
          <span>Outstanding balance</span>
          <strong className="num text-warning">{money(ledger?.outstanding_balance ?? 0, currency)}</strong>
        </div>
      </div>

      <div className="khata__section-head">
        <h5>Open invoices ({openInvoices.length})</h5>
      </div>
      {openInvoices.length ? (
        <div className="khata-invoices">
          {openInvoices.map((invoice) => {
            const status = paymentStatusOf(invoice);
            const due = dueAmount(invoice);
            return (
              <div className="khata-invoice" key={invoice.id}>
                <div className="khata-invoice__main">
                  <div className="khata-invoice__title">
                    <ReceiptText size={14} />
                    <strong className="mono">{invoice.invoice_number}</strong>
                    <Badge tone={paymentStatusTone(status)} dot>{paymentStatusLabel(status)}</Badge>
                  </div>
                  <div className="khata-invoice__meta">
                    {formatDate(invoice.issue_date)} · Total {money(invoice.total_amount, currency)}
                  </div>
                </div>
                <div className="khata-invoice__amount">
                  <strong className="num">{money(due, currency)}</strong>
                  <small>due</small>
                  <div>
                    <Button
                      size="sm"
                      variant="secondary"
                      icon={<ArrowDownToLine size={13} />}
                      onClick={() => openPayment(invoice)}
                    >
                      Pay
                    </Button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="khata__empty"><Wallet size={16} /> All invoices are settled.</div>
      )}

      <div className="khata__section-head">
        <h5>Account history ({entries.length})</h5>
      </div>
      {entries.length ? (
        <div className="khata-table-wrap">
          <table className="data-table data-table--compact khata-table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Particulars</th>
                <th className="text-right">Debit</th>
                <th className="text-right">Credit</th>
                <th className="text-right">Balance</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => <LedgerRow key={entry.id} entry={entry} currency={currency} />)}
            </tbody>
          </table>
        </div>
      ) : (
        <EmptyState title="No ledger entries yet" description="Invoices and payments will appear here." />
      )}

      <RecordPaymentModal
        open={payOpen}
        onClose={() => { setPayOpen(false); setPayInvoice(null); }}
        customerId={customerId}
        currency={currency}
        openInvoices={openInvoices}
        fixedInvoiceId={payInvoice?.id}
        initialAmount={payInvoice ? dueAmount(payInvoice) : undefined}
        maxAmount={ledger?.outstanding_balance}
        onRecorded={onRecorded}
      />
    </div>
  );
}
