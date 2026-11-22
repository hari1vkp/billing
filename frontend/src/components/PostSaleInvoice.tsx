import { useEffect, useState } from 'react';
import { Check, Download, Printer, Share2, X } from 'lucide-react';
import { api, downloadFile } from '../api/client';
import { useAuth } from '../context/AuthContext';
import type { Business, Invoice, PosCheckoutResponse, Product } from '../types';
import { Button, Loader, money, useToast } from './UI';

type TemplateId = 'thermal' | 'gst-a4' | 'minimal';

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
  const [invoice, setInvoice] = useState<Invoice | null>(null);
  const [skus, setSkus] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [template, setTemplate] = useState<TemplateId>('thermal');
  const [showGst, setShowGst] = useState<boolean>(business?.gst_registered !== false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const detail = await api.get<Invoice>(`/invoices/${result.invoice.id}`);
        if (!active) return;
        setInvoice(detail);
        const ids = Array.from(
          new Set(detail.items.map((item) => item.product_id).filter(Boolean) as string[]),
        );
        if (ids.length) {
          const products = await Promise.all(
            ids.map((id) => api.get<Product>(`/products/${id}`).catch(() => null)),
          );
          if (active) {
            const map: Record<string, string> = {};
            products.forEach((product) => {
              if (product?.sku) map[product.id] = product.sku;
            });
            setSkus(map);
          }
        }
      } catch (error) {
        if (active) toast.error(error instanceof Error ? error.message : 'Could not load the invoice.');
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => { active = false; };
  }, [result.invoice.id, toast]);

  const gstOn = showGst && business?.gst_registered !== false;
  const doc = invoice ?? result.invoice;
  const amount = result.receipt.amount;
  const methodLabel = result.receipt.method === 'upi' ? 'UPI QR' : 'Cash';
  const dateLabel = (() => {
    try {
      return new Date(doc.issue_date).toLocaleString('en-IN', {
        day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit',
      });
    } catch {
      return doc.issue_date;
    }
  })();

  const rows = (doc.items ?? []).map((item) => {
    const base = Number(item.line_total);
    const tax = gstOn ? Number(item.tax_amount) : 0;
    return {
      name: item.description,
      sku: item.product_id ? (skus[item.product_id] ?? '') : '',
      hsn: item.hsn_code ?? '',
      qty: Number(item.quantity),
      rate: Number(item.unit_price),
      gstPct: Number(item.gst_rate),
      total: gstOn ? base : Math.max(base - Number(item.tax_amount), 0),
      tax,
    };
  });
  const subtotal = rows.reduce((sum, row) => sum + row.qty * row.rate, 0);
  const totalGst = rows.reduce((sum, row) => sum + row.tax, 0);
  const grandTotal = gstOn ? amount : subtotal + totalGst;

  function receiptHtml(): string {
    const shop = business as Business | null;
    const shopName = esc(shop?.name ?? 'BillFlow');
    const shopAddress = esc(
      [shop?.address, shop?.city, shop?.state, shop?.pincode].filter(Boolean).join(', '),
    );
    const shopPhone = esc(shop?.phone ?? '');
    const gstin = esc(shop?.gstin ?? '');
    const customer = esc(doc.customer_name ?? result.receipt.customer_name ?? 'Walk-in Customer');

    if (template === 'thermal') {
      return `
        <div style="width:80mm;max-width:330px;margin:0 auto;background:#fff;color:#19171c;font-family:'JetBrains Mono',ui-monospace,monospace;font-size:11px;padding:5mm;">
          <div style="padding-bottom:8px;border-bottom:1px dashed #ccc;text-align:center;">
            <div style="font-size:13px;font-weight:700;text-transform:uppercase;">${shopName}</div>
            <div style="color:#666;">${shopAddress}</div>
            ${shopPhone ? `<div style="color:#666;">Ph: ${shopPhone}</div>` : ''}
            ${gstOn && gstin ? `<div style="font-weight:600;margin-top:3px;">GSTIN: ${gstin}</div>` : ''}
          </div>
          <div style="padding:8px 0;border-bottom:1px dashed #ccc;">
            <div style="display:flex;justify-content:space-between;"><span>${gstOn ? 'TAX INVOICE' : 'RETAIL BILL'}</span><strong>${esc(doc.invoice_number)}</strong></div>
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
            ${gstOn ? `<div style="display:flex;justify-content:space-between;color:#666;"><span>CGST</span><span>${money(totalGst / 2, currency)}</span></div><div style="display:flex;justify-content:space-between;color:#666;"><span>SGST</span><span>${money(totalGst / 2, currency)}</span></div>` : ''}
            <div style="display:flex;justify-content:space-between;font-size:14px;font-weight:700;border-top:1px solid #eee;padding-top:6px;margin-top:6px;"><span>TOTAL</span><span>${money(grandTotal, currency)}</span></div>
          </div>
          <div style="padding-top:10px;text-align:center;">
            <div style="font-weight:600;">PAID VIA ${esc(methodLabel.toUpperCase())}</div>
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
              ${gstOn && gstin ? `<div style="font-weight:600;margin-top:3px;">GSTIN: ${gstin}</div>` : ''}
            </div>
            <div style="text-align:right;">
              <div style="font-size:14px;font-weight:800;text-transform:uppercase;letter-spacing:1px;">${gstOn ? 'Tax Invoice' : 'Bill of Supply'}</div>
              <div style="font-weight:600;margin-top:4px;">${esc(doc.invoice_number)}</div>
              <div style="color:#888;">${esc(dateLabel)}</div>
            </div>
          </div>
          <div style="display:flex;justify-content:space-between;padding:12px 0;border-bottom:1px solid #eee;">
            <div><div style="font-size:10px;color:#888;font-weight:700;">BILL TO</div><div style="font-weight:700;">${customer}</div></div>
            <div style="text-align:right;"><div style="font-size:10px;color:#888;font-weight:700;">PAYMENT DETAILS</div><div style="font-weight:700;">Status: Paid (${esc(methodLabel)})</div></div>
          </div>
          <table style="width:100%;border-collapse:collapse;margin-top:16px;font-size:11px;">
            <thead><tr style="background:#f6f6f6;border-top:1px solid #ddd;border-bottom:1px solid #ddd;color:#555;">
              <th style="text-align:left;padding:8px;">#</th><th style="text-align:left;padding:8px;">Item &amp; SKU</th>
              ${gstOn ? '<th style="text-align:left;padding:8px;">HSN</th>' : ''}
              <th style="text-align:right;padding:8px;">Qty</th><th style="text-align:right;padding:8px;">Rate</th>
              ${gstOn ? '<th style="text-align:right;padding:8px;">GST</th>' : ''}
              <th style="text-align:right;padding:8px;">Total</th>
            </tr></thead>
            <tbody>
              ${rows.map((r, i) => `<tr style="border-bottom:1px solid #eee;">
                <td style="padding:8px;">${i + 1}</td>
                <td style="padding:8px;"><div style="font-weight:600;">${esc(r.name)}</div><div style="color:#888;font-size:10px;">${esc(r.sku)}</div></td>
                ${gstOn ? `<td style="padding:8px;">${esc(r.hsn)}</td>` : ''}
                <td style="padding:8px;text-align:right;">${r.qty}</td>
                <td style="padding:8px;text-align:right;">${r.rate.toFixed(2)}</td>
                ${gstOn ? `<td style="padding:8px;text-align:right;">${r.gstPct}%</td>` : ''}
                <td style="padding:8px;text-align:right;font-weight:600;">${money(r.total, currency)}</td>
              </tr>`).join('')}
            </tbody>
          </table>
          <div style="display:flex;justify-content:flex-end;margin-top:16px;">
            <div style="width:240px;">
              <div style="display:flex;justify-content:space-between;color:#666;"><span>Taxable Subtotal</span><span>${money(subtotal, currency)}</span></div>
              ${gstOn ? `<div style="display:flex;justify-content:space-between;color:#666;"><span>CGST</span><span>${money(totalGst / 2, currency)}</span></div><div style="display:flex;justify-content:space-between;color:#666;"><span>SGST</span><span>${money(totalGst / 2, currency)}</span></div>` : ''}
              <div style="display:flex;justify-content:space-between;font-size:14px;font-weight:800;border-top:2px solid #19171c;padding-top:8px;margin-top:8px;"><span>Grand Total</span><span>${money(grandTotal, currency)}</span></div>
            </div>
          </div>
          <div style="margin-top:24px;padding-top:10px;border-top:1px solid #eee;display:flex;justify-content:space-between;color:#888;font-size:10px;">
            <span>Computer-generated invoice via BillFlow.</span><span>For ${shopName}</span>
          </div>
        </div>`;
    }

    return `
      <div style="max-width:794px;margin:0 auto;background:#fff;color:#19171c;font-family:Inter,Arial,sans-serif;font-size:12px;padding:32px;">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;padding-bottom:20px;border-bottom:1px solid #e5e4e7;">
          <div><div style="font-size:26px;font-weight:800;letter-spacing:-1px;">${shopName}</div><div style="color:#6e6e73;margin-top:4px;">${shopAddress}</div>${gstOn && gstin ? `<div style="color:#56565c;margin-top:2px;">GSTIN ${gstin}</div>` : ''}</div>
          <div style="text-align:right;"><span style="display:inline-block;padding:4px 12px;border-radius:50px;background:#FF6A00;color:#fff;font-size:11px;font-weight:700;">${gstOn ? 'TAX INVOICE' : 'INVOICE'}</span><div style="font-weight:600;margin-top:6px;">${esc(doc.invoice_number)}</div><div style="color:#6e6e73;">${esc(dateLabel)}</div></div>
        </div>
        <div style="padding:16px 0;">
          ${rows.map((r) => `<div style="display:flex;justify-content:space-between;padding:8px 0;border-bottom:1px solid #f2f1f3;"><div><div style="font-weight:600;font-size:14px;">${esc(r.name)}</div><div style="color:#6e6e73;font-size:11px;">Qty ${r.qty} × ${money(r.rate, currency)}${gstOn ? ` · HSN ${esc(r.hsn)} · GST ${r.gstPct}%` : ''}</div></div><div style="font-weight:600;font-size:14px;">${money(r.total, currency)}</div></div>`).join('')}
        </div>
        <div style="margin-top:12px;padding:16px;background:#f5f4f6;border-radius:16px;">
          <div style="display:flex;justify-content:space-between;color:#56565c;"><span>Subtotal</span><span>${money(subtotal, currency)}</span></div>
          ${gstOn ? `<div style="display:flex;justify-content:space-between;color:#56565c;"><span>Total GST (CGST + SGST)</span><span>${money(totalGst, currency)}</span></div>` : ''}
          <div style="display:flex;justify-content:space-between;align-items:baseline;font-size:20px;font-weight:800;border-top:1px solid #d9d7dc;padding-top:8px;margin-top:8px;"><span>Total Paid</span><span>${money(grandTotal, currency)}</span></div>
        </div>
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
          {business?.gst_registered !== false && (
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
          )}
          <span className="post-sale__gst-label">GST details</span>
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
            <span className="post-sale__paid">Paid via {methodLabel}</span>
          </div>
          <div className="post-sale__meta">
            <div><span>Invoice</span><strong>{doc.invoice_number}</strong></div>
            <div><span>Customer</span><strong>{doc.customer_name ?? 'Walk-in Customer'}</strong></div>
            <div><span>Method</span><strong>{methodLabel}</strong></div>
            <div><span>Status</span><strong>Paid</strong></div>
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
