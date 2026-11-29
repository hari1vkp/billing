import { Share2 } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import type { PosCheckoutResponse } from '../types';
import { InvoicePrint } from './InvoicePrint';
import { Button, formatDate, money, useToast } from './UI';

export function PostSaleInvoice({ result, currency, onClose }: {
  result: PosCheckoutResponse;
  currency: string;
  onClose: () => void;
}) {
  const { business } = useAuth();
  const toast = useToast();
  const doc = result.invoice;
  const balance = Number(doc.balance_due ?? doc.balance_amount);
  const amount = Number(doc.paid_amount);
  const statusLabel = balance <= 0 ? 'Paid in full' : amount > 0 ? 'Part payment' : 'Payment due';

  async function shareInvoice() {
    const link = doc.public_token
      ? `${window.location.origin}/pay/${doc.public_token}`
      : `${window.location.origin}/admin/billing?q=${encodeURIComponent(doc.invoice_number)}`;
    try {
      await navigator.clipboard.writeText(link);
      toast.success('Payment link copied.');
    } catch { window.prompt('Copy this link', link); }
  }

  return <div className="post-sale">
    <InvoicePrint invoiceId={doc.id} invoiceNumber={doc.invoice_number}
      registered={doc.gst_registered ?? Boolean(business?.gst_registered)} initialTemplate="thermal">
      <div className="post-sale__summary">
        <span>Amount received</span><strong>{money(amount, currency)}</strong>
        <span>{statusLabel}</span>
        <p><b>Invoice {doc.invoice_number}</b><br/>{doc.customer_name ?? 'Walk-in Customer'}</p>
        {balance > 0 && <div className="post-sale__balance"><b>Amount due</b><b>{money(balance, currency)}</b></div>}
        {balance > 0 && doc.due_date && <p>Pay by {formatDate(doc.due_date)}</p>}
      </div>
    </InvoicePrint>
    <div className="post-sale__footer">
      <Button variant="secondary" icon={<Share2 size={15} />} onClick={() => void shareInvoice()}>Copy payment link</Button>
      <Button onClick={onClose}>New sale</Button>
    </div>
  </div>;
}
