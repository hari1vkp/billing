import { useEffect, useState } from 'react';
import { Check, Download, Printer, Share2, X } from 'lucide-react';
import { api, downloadFile } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { collectsGst, invoiceLabel } from '../gst';
import type { Business, PosCheckoutResponse, Product } from '../types';
import { Button, Loader, formatDate, money, useToast } from './UI';

type TemplateId = 'thermal' | 'gst-a4' | 'minimal';

function paymentMethod(method: string) {
  if (method === 'upi') return 'UPI QR';
  if (method === 'cash') return 'Cash';
  return method.replace(/_/g, ' ');
}

const TEMPLATES: { id: TemplateId; label: string }[] = [
  { id: 'thermal', label: '80mm Thermal' },
  { id: 'gst-a4', label: 'Classic GST A4' },
  { id: 'minimal', label: 'Minimal A4' },
];

const esc = (value: unknown): string =>
  String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');

interface Props {
  result: PosCheckoutResponse;
  currency: string;
  onClose: () => void;
}

export function PostSaleInvoice({ result, currency, onClose }: Props) {
  const { business } = useAuth();
  const toast = useToast();
  const [skus, setSkus] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [template, setTemplate] = useState<TemplateId>('thermal');
  const [showGst, setShowGst] = useState(true);
  const [busy, setBusy] = useState(false);

  const doc = result.invoice;

  useEffect(() => {
    let active = true;
    const ids = new Set(doc.items.map((item) => item.product_id).filter((id): id is string => Boolean(id)));
    void Promise.all([...ids].map((id) => api.get<Product>(`/products/${id}`).catch(() => null)))
      .then((products) => {
        if (!active) return;
        setSkus(Object.fromEntries(products.flatMap((product) => product?.sku ? [[product.id, product.sku]] : [])));
        setLoading(false);
      });
    return () => { active = false; };
  }, [doc.items]);

  const registered = doc.gst_registered ?? Boolean(business?.gst_registered);
  const showGstDetails = showGst && registered;
  const gstOn = collectsGst(showGstDetails, doc.gst_type);
  const documentTitle = invoiceLabel(registered, doc.gst_type);
  const amount = Number(doc.paid_amount);
  const balance = Number(doc.balance_due ?? doc.balance_amount);
  const statusLabel = balance <= 0 ? 'Paid' : amount > 0 ? 'Partially Paid' : 'Unpaid / Credit';
  const statusClass = balance <= 0 ? 'badge-soft' : amount > 0 ? 'badge-volt' : 'badge-destructive';
  const payments = result.payments ?? (result.payment ? [result.payment] : []);
  const change = Number(result.receipt.change_given ?? 0);
  const dateLabel = formatDate(doc.issue_date);

  const rows = (doc.items ?? []).map((item) => {
    const tax = gstOn ? Number(item.tax_amount) : 0;
    return {
      name: item.description,
      sku: item.product_id ? (skus[item.product_id] ?? '') : '',
      hsn: item.hsn_code ?? '',
      qty: Number(item.quantity),
      rate: Number(item.unit_price),
      gstPct: Number(item.gst_rate),
      total: Number(item.line_total),
      tax,
    };
  });
  const subtotal = Number(doc.subtotal);
  const discount = Number(doc.discount_amount);
  const totalGst = Number(doc.tax_amount);
  const grandTotal = Number(doc.total_amount);

  function receiptHtml(): string {
    const shop = business as Business | null;
    const shopName = esc(shop?.name ?? 'BillFlow');
    const shopAddress = esc(
      [shop?.address, shop?.city, shop?.state, shop?.pincode].filter(Boolean).join(', '),
    );
    const shopPhone = esc(shop?.phone ?? '');
    const gstin = esc(shop?.gstin ?? '');
    const customer = esc(doc.customer_name ?? result.receipt.customer_name ?? 'Walk-in Customer');

    const statusBackground = balance <= 0 ? '#ecebed' : amount > 0 ? '#f5ff63' : '#e7000b';
    const statusColor = balance > 0 && amount === 0 ? '#fff' : '#19171c';
    const paymentBlock = `
      <div style="border-top:1px solid #d9d7dc;margin-top:12px;padding-top:8px;font-variant-numeric:tabular-nums;break-inside:avoid;">
        ${payments.map(payment => `
          <div style="display:flex;justify-content:space-between;gap:8px;padding:2px 0;">
            <span>${esc(paymentMethod(payment.method))}
              ${payment.reference ? `<small style="overflow-wrap:anywhere;">· ${esc(payment.reference)}</small>` : ''}
            </span>
            <strong>${money(Number(payment.amount), currency)}</strong>
          </div>`).join('')}
        ${change > 0 ? `<div>Change given ${money(change, currency)}</div>` : ''}
        <div style="display:flex;justify-content:space-between;gap:8px;padding:4px 0;"><span>Total paid</span><strong>${money(amount, currency)}</strong></div>
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:4px 0;">
          <span class="${statusClass}" style="display:inline-block;border-radius:50px;padding:3px 9px;font-weight:700;background:${statusBackground};color:${statusColor};">${statusLabel}</span>
          ${balance > 0 ? `<strong>Balance Due: ${money(balance, currency)}</strong>` : ''}
        </div>
        ${balance > 0 && doc.due_date ? `<div>Due ${esc(formatDate(doc.due_date))}</div>` : ''}
      </div>`;
    const discountRow = discount > 0
      ? `<div style="display:flex;justify-content:space-between;"><span>Discounts</span><span>− ${money(discount, currency)}</span></div>`
      : '';

    if (template === 'thermal') {
      return `
        <div style="width:80mm;max-width:330px;margin:0 auto;background:#fff;color:#19171c;font-family:'JetBrains Mono',ui-monospace,monospace;font-size:11px;padding:5mm;">
          <div style="padding-bottom:8px;border-bottom:1px dashed #ccc;text-align:center;">
            <div style="font-size:13px;font-weight:700;text-transform:uppercase;">${shopName}</div>
            <div style="color:#666;">${shopAddress}</div>
            ${shopPhone ? `<div style="color:#666;">Ph: ${shopPhone}</div>` : ''}
            ${showGstDetails && gstin ? `<div style="font-weight:600;margin-top:3px;">GSTIN: ${gstin}</div>` : ''}
          </div>
          <div style="padding:8px 0;border-bottom:1px dashed #ccc;">
            <div style="display:flex;justify-content:space-between;"><span>${documentTitle.toUpperCase()}</span><strong>${esc(doc.invoice_number)}</strong></div>
            <div style="display:flex;justify-content:space-between;"><span>Date</span><span>${esc(dateLabel)}</span></div>
            <div style="display:flex;justify-content:space-between;"><span>Customer</span><span>${customer}</span></div>
          </div>
          <div style="padding:8px 0;border-bottom:1px dashed #ccc;">
            ${rows.map((r) => `
              <div style="margin-bottom:8px;">
                <div style="display:flex;justify-content:space-between;font-weight:600;"><span>${esc(r.name)}</span><span>${money(r.qty * r.rate, currency)}</span></div>
                <div style="display:flex;justify-content:space-between;color:#777;font-size:10px;"><span>${r.qty} x ${r.rate.toFixed(2)}${gstOn ? ` (GST ${r.gstPct}%)` : ''}</span>${gstOn ? `<span>+${r.tax.toFixed(2)}</span>` : ''}</div>
              </div>`).join('')}
          </div>
          <div style="padding:8px 0;border-bottom:1px dashed #ccc;">
            <div style="display:flex;justify-content:space-between;"><span>Subtotal</span><span>${money(subtotal, currency)}</span></div>
            ${discountRow}
            ${gstOn ? `<div style="display:flex;justify-content:space-between;"><span>GST</span><span>${money(totalGst, currency)}</span></div>` : ''}
            <div style="display:flex;justify-content:space-between;font-size:14px;font-weight:700;border-top:1px solid #eee;padding-top:6px;margin-top:6px;"><span>TOTAL</span><span>${money(grandTotal, currency)}</span></div>
          </div>
          ${paymentBlock}
          <div style="padding-top:10px;text-align:center;">
            <div style="color:#777;">Thank you for shopping with us!</div>
          </div>
        </div>`;
    }

    if (template === 'gst-a4') {
      return `
        <div style="max-width:794px;margin:0 auto;background:#fff;color:#19171c;font-family:Inter,Arial,sans-serif;font-size:11px;padding:24px;">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;padding-bottom:14px;border-bottom:2px solid #19171c;">
            <div>
              <div style="font-size:19px;font-weight:800;">${shopName}</div>
              <div style="color:#666;margin-top:3px;">${shopAddress}</div>
              <div style="color:#666;">Phone: ${shopPhone}</div>
              ${showGstDetails && gstin ? `<div style="font-weight:600;margin-top:3px;">GSTIN: ${gstin}</div>` : ''}
            </div>
            <div style="text-align:right;">
              <div style="font-size:14px;font-weight:800;text-transform:uppercase;letter-spacing:1px;">${documentTitle}</div>
              <div style="font-weight:600;margin-top:4px;">${esc(doc.invoice_number)}</div>
              <div style="color:#888;">${esc(dateLabel)}</div>
            </div>
          </div>
          <div style="display:flex;justify-content:space-between;padding:12px 0;border-bottom:1px solid #eee;">
            <div><div style="font-size:10px;color:#888;font-weight:700;">BILL TO</div><div style="font-weight:700;">${customer}</div></div>
            <div style="text-align:right;"><div style="font-size:10px;color:#888;font-weight:700;">PAYMENT DETAILS</div><div style="font-weight:700;">${statusLabel}</div></div>
          </div>
          <table style="width:100%;border-collapse:collapse;margin-top:16px;font-size:11px;">
            <thead><tr style="background:#f6f6f6;border-top:1px solid #ddd;border-bottom:1px solid #ddd;color:#555;">
              <th style="text-align:left;padding:8px;">#</th><th style="text-align:left;padding:8px;">Item &amp; SKU</th>
              ${showGstDetails ? '<th style="text-align:left;padding:8px;">HSN</th>' : ''}
              <th style="text-align:right;padding:8px;">Qty</th><th style="text-align:right;padding:8px;">Rate</th>
              ${gstOn ? '<th style="text-align:right;padding:8px;">GST</th>' : ''}
              <th style="text-align:right;padding:8px;">Total</th>
            </tr></thead>
            <tbody>
              ${rows.map((r, i) => `<tr style="border-bottom:1px solid #eee;">
                <td style="padding:8px;">${i + 1}</td>
                <td style="padding:8px;"><div style="font-weight:600;">${esc(r.name)}</div><div style="color:#888;font-size:10px;">${esc(r.sku)}</div></td>
                ${showGstDetails ? `<td style="padding:8px;">${esc(r.hsn)}</td>` : ''}
                <td style="padding:8px;text-align:right;">${r.qty}</td>
                <td style="padding:8px;text-align:right;">${r.rate.toFixed(2)}</td>
                ${gstOn ? `<td style="padding:8px;text-align:right;">${r.gstPct}%</td>` : ''}
                <td style="padding:8px;text-align:right;font-weight:600;">${money(r.total, currency)}</td>
              </tr>`).join('')}
            </tbody>
          </table>
          <div style="display:flex;justify-content:flex-end;margin-top:16px;">
            <div style="width:240px;">
              <div style="display:flex;justify-content:space-between;color:#666;"><span>Subtotal</span><span>${money(subtotal, currency)}</span></div>
              ${discountRow}
            ${gstOn ? `<div style="display:flex;justify-content:space-between;"><span>GST</span><span>${money(totalGst, currency)}</span></div>` : ''}
              <div style="display:flex;justify-content:space-between;font-size:14px;font-weight:800;border-top:2px solid #19171c;padding-top:8px;margin-top:8px;"><span>Grand Total</span><span>${money(grandTotal, currency)}</span></div>
            </div>
          </div>
          ${paymentBlock}
          <div style="margin-top:24px;padding-top:10px;border-top:1px solid #eee;display:flex;justify-content:space-between;color:#888;font-size:10px;">
            <span>Computer-generated invoice via BillFlow.</span><span>For ${shopName}</span>
          </div>
        </div>`;
    }

    return `
      <div style="max-width:794px;margin:0 auto;background:#fff;color:#19171c;font-family:Inter,Arial,sans-serif;font-size:12px;padding:32px;">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;padding-bottom:20px;border-bottom:1px solid #e5e4e7;">
          <div><div style="font-size:26px;font-weight:800;letter-spacing:-1px;">${shopName}</div><div style="color:#6e6e73;margin-top:4px;">${shopAddress}</div>${gstOn && gstin ? `<div style="color:#56565c;margin-top:2px;">GSTIN ${gstin}</div>` : ''}</div>
          <div style="text-align:right;"><span style="display:inline-block;padding:4px 12px;border-radius:50px;background:#FF6A00;color:#fff;font-size:11px;font-weight:700;">${documentTitle.toUpperCase()}</span><div style="font-weight:600;margin-top:6px;">${esc(doc.invoice_number)}</div><div style="color:#6e6e73;">${esc(dateLabel)}</div></div>
        </div>
        <div style="padding:16px 0;">
          ${rows.map((r) => `<div style="display:flex;justify-content:space-between;padding:8px 0;border-bottom:1px solid #f2f1f3;"><div><div style="font-weight:600;font-size:14px;">${esc(r.name)}</div><div style="color:#6e6e73;font-size:11px;">Qty ${r.qty} × ${money(r.rate, currency)}${gstOn ? ` · HSN ${esc(r.hsn)} · GST ${r.gstPct}%` : ''}</div></div><div style="font-weight:600;font-size:14px;">${money(r.total, currency)}</div></div>`).join('')}
        </div>
        <div style="margin-top:12px;padding:16px;background:#f5f4f6;border-radius:16px;">
          <div style="display:flex;justify-content:space-between;color:#56565c;"><span>Subtotal</span><span>${money(subtotal, currency)}</span></div>
          ${discountRow}
          ${gstOn ? `<div style="display:flex;justify-content:space-between;color:#56565c;"><span>GST</span><span>${money(totalGst, currency)}</span></div>` : ''}
          <div style="display:flex;justify-content:space-between;align-items:baseline;font-size:20px;font-weight:800;border-top:1px solid #d9d7dc;padding-top:8px;margin-top:8px;"><span>Grand Total</span><span>${money(grandTotal, currency)}</span></div>
        </div>
        ${paymentBlock}
      </div>`;
  }

  async function printInvoice() {
    setBusy(true);
    try {
      const html = `<!doctype html><html><head><meta charset="utf-8"/><title>${esc(doc.invoice_number)}</title>
        <style>@page{size:auto;margin:8mm}body{margin:0;background:#fff;-webkit-print-color-adjust:exact;print-color-adjust:exact}</style>
        </head><body>${receiptHtml()}</body></html>`;
      const frame = document.createElement('iframe');
      frame.style.position = 'fixed';
      frame.style.right = '0';
      frame.style.bottom = '0';
      frame.style.width = '0';
      frame.style.height = '0';
      frame.style.border = '0';
      frame.srcdoc = html;
      frame.onload = () => {
        try {
          frame.contentWindow?.focus();
          frame.contentWindow?.print();
        } finally {
          window.setTimeout(() => frame.remove(), 1000);
          setBusy(false);
        }
      };
      document.body.appendChild(frame);
    } catch (error) {
      setBusy(false);
      toast.error(error instanceof Error ? error.message : 'Could not print the invoice.');
    }
  }

  async function downloadPdf() {
    setBusy(true);
    try {
      await downloadFile(`/invoices/${doc.id}/pdf`, `${doc.invoice_number}.pdf`);
      toast.success('Invoice PDF downloaded.');
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not download the PDF.');
    } finally {
      setBusy(false);
    }
  }

  async function shareInvoice() {
    const link = doc.public_token
      ? `${window.location.origin}/pay/${doc.public_token}`
      : `${window.location.origin}/admin/billing?q=${encodeURIComponent(doc.invoice_number)}`;
    try {
      await navigator.clipboard.writeText(link);
      toast.success('Payment link copied.');
    } catch {
      window.prompt('Copy this link', link);
    }
  }

  return (
    <div className="post-sale">
      <div className="post-sale__head">
        <div className="post-sale__head-title">
          <span className="post-sale__check"><Check size={18} strokeWidth={2.5} /></span>
          <div>
            <h2>Sale completed</h2>
            <p>BillFlow · {business?.name ?? 'Business'} · {doc.invoice_number}</p>
          </div>
        </div>
        <div className="post-sale__head-actions">
          {registered && (<>
            <button
              type="button"
              role="switch"
              aria-checked={showGst}
              aria-label="Toggle GST details on invoice"
              className={`post-sale__switch ${showGst ? 'is-on' : ''}`}
              onClick={() => setShowGst((value) => !value)}
            >
              <span />
            </button>
            <span className="post-sale__gst-label">GST details</span>
          </>)}
          <button type="button" className="post-sale__close" onClick={onClose} aria-label="Close">
            <X size={18} />
          </button>
        </div>
      </div>

      <div className="post-sale__body">
        <div className="post-sale__panel">
          <div className="post-sale__amount">
            <span>Amount received</span>
            <strong>{money(amount, currency)}</strong>
            <span className={statusClass}>{statusLabel}</span>
            {balance > 0 && <div className="post-sale__balance">
              <b>Balance Due</b><b>{money(balance, currency)}</b>
            </div>}
          </div>
          <div className="post-sale__meta">
            <div><span>Invoice</span><strong>{doc.invoice_number}</strong></div>
            <div><span>Customer</span><strong>{doc.customer_name ?? 'Walk-in Customer'}</strong></div>
            {payments.map((payment) => (
              <div key={payment.id}><span>{paymentMethod(payment.method)}</span><strong>{money(Number(payment.amount), currency)}</strong></div>
            ))}
            {change > 0 && <div><span>Change given</span><strong>{money(change, currency)}</strong></div>}
            {balance > 0 && doc.due_date && <div><span>Due date</span><strong>{formatDate(doc.due_date)}</strong></div>}
          </div>
          <div>
            <div className="post-sale__section-label">Choose print template</div>
            <div className="post-sale__templates" role="tablist" aria-label="Print template">
              {TEMPLATES.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  role="tab"
                  aria-selected={template === item.id}
                  className={template === item.id ? 'is-active' : ''}
                  onClick={() => setTemplate(item.id)}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>
          <div className="post-sale__actions">
            <Button full icon={<Printer size={16} />} loading={busy} onClick={() => void printInvoice()}>
              Print Invoice
            </Button>
            <div className="post-sale__action-grid">
              <Button variant="secondary" icon={<Download size={15} />} onClick={() => void downloadPdf()}>
                Download PDF
              </Button>
              <Button variant="secondary" icon={<Share2 size={15} />} onClick={() => void shareInvoice()}>
                WhatsApp / Link
              </Button>
            </div>
            <Button variant="primary" full onClick={onClose}>New Sale</Button>
          </div>
        </div>

        <div className="post-sale__preview">
          {loading ? (
            <Loader label="Preparing invoice…" />
          ) : (
            <div className="post-sale__sheet" dangerouslySetInnerHTML={{ __html: receiptHtml() }} />
          )}
        </div>
      </div>
    </div>
  );
}
