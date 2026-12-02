import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Download, FileText, Printer, ReceiptText } from 'lucide-react';
import { downloadFile, fetchWithAuth } from '../api/client';
import { isTauri, printFile, saveExportBytes } from '../tauri';
import { Button, Loader, useToast } from './UI';
import './InvoicePrint.css';
import { savePreference, workspaceValue } from '../workspace';

const TEMPLATES = [
  { id: 'studio', name: 'Studio', detail: 'A4 · a refined brand accent' },
  { id: 'ledger', name: 'Ledger', detail: 'A4 · classic, structured and crisp' },
  { id: 'minimal', name: 'Essential', detail: 'A4 · clean and light on ink' },
  { id: 'thermal', name: 'Counter receipt', detail: '80 mm · compact, black and white' },
] as const;
type Template = typeof TEMPLATES[number]['id'];

export function InvoicePrint({ invoiceId, invoiceNumber, registered, initialTemplate = 'studio', children }: {
  invoiceId: string;
  invoiceNumber: string;
  registered: boolean;
  initialTemplate?: Template;
  children?: ReactNode;
}) {
  const toast = useToast();
  const [template, setTemplate] = useState<Template>(() => {
    const saved = workspaceValue<Record<string, string>>('preferences')?.['billflow.invoice-template'];
    return TEMPLATES.find(item => item.id === saved)?.id ?? initialTemplate;
  });
  const [showGst, setShowGst] = useState(true);
  const [html, setHtml] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [frameHeight, setFrameHeight] = useState(1);
  const [ready, setReady] = useState(false);
  const frame = useRef<HTMLIFrameElement>(null);
  const query = `template=${template}&show_gst=${showGst}`;

  function report(reason: unknown, fallback: string) {
    const message = reason instanceof Error ? reason.message : typeof reason === 'string' ? reason : fallback;
    if (message !== 'Cancelled') toast.error(message);
  }

  function fitPreview() {
    const sheet = frame.current?.contentDocument?.querySelector('.sheet');
    if (sheet) setFrameHeight(Math.ceil(sheet.getBoundingClientRect().height) + 2);
    return Boolean(sheet);
  }

  useEffect(() => {
    if (!html || !frame.current) return;
    let width = 0;
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width !== width) { width = entry.contentRect.width; fitPreview(); }
    });
    observer.observe(frame.current);
    return () => observer.disconnect();
  }, [html]);

  useEffect(() => {
    const controller = new AbortController();
    setHtml('');
    setReady(false);
    setError('');
    void fetchWithAuth(`/invoices/${invoiceId}/preview?${query}`, { signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error('Could not prepare this invoice. Please reopen it and try again.');
        const document = await response.text();
        if (!controller.signal.aborted) setHtml(document);
      })
      .catch(reason => { if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : 'Could not prepare this invoice.'); });
    return () => controller.abort();
  }, [invoiceId, query]);

  async function download() {
    setBusy(true);
    try {
      await downloadFile(`/invoices/${invoiceId}/pdf?${query}`, `${invoiceNumber}-${template}.pdf`);
      toast.success('Invoice PDF saved.');
    } catch (reason) { report(reason, 'Could not save the invoice.'); }
    finally { setBusy(false); }
  }

  async function print() {
    setBusy(true);
    try {
      if (isTauri()) {
        const response = await fetchWithAuth(`/invoices/${invoiceId}/pdf?${query}`);
        if (!response.ok) throw new Error('Could not prepare the invoice for printing.');
        const path = await saveExportBytes(`${invoiceNumber}-${template}.pdf`, Array.from(new Uint8Array(await response.arrayBuffer())));
        await printFile(path);
        toast.success('Invoice sent to the printer.');
      } else {
        if (!frame.current?.contentWindow) throw new Error('Wait for the invoice preview to finish loading.');
        frame.current.contentWindow.focus();
        frame.current.contentWindow.print();
      }
    } catch (reason) { report(reason, 'Could not print the invoice.'); }
    finally { setBusy(false); }
  }

  return <div className="invoice-print">
    <aside className="invoice-print__options">
      {children}
      <fieldset className="invoice-print__templates" disabled={busy}>
        <legend>Choose a print design</legend>
        {TEMPLATES.map(item => <label key={item.id} className={`invoice-print__choice ${template === item.id ? 'is-selected' : ''}`}>
          <input type="radio" name={`invoice-template-${invoiceId}`} value={item.id} checked={template === item.id}
            onChange={() => { setTemplate(item.id); void savePreference('billflow.invoice-template', item.id).catch(() => toast.error('Print preference could not be saved.')); }} />
          <span className={`invoice-print__thumbnail invoice-print__thumbnail--${item.id}`} aria-hidden="true">
            {item.id === 'thermal' ? <ReceiptText size={25} /> : <FileText size={25} />}
          </span>
          <span><b>{item.name}</b><small>{item.detail}</small></span>
        </label>)}
      </fieldset>
      {registered && <label className="invoice-print__tax"><input type="checkbox" checked={showGst} disabled={busy} onChange={event => setShowGst(event.target.checked)} /> Show GST details</label>}
      {registered && !showGst && <p className="muted small">Tax details are hidden. The saved invoice total stays the same.</p>}
      <Button full icon={<Printer size={16} />} disabled={!ready} loading={busy} onClick={() => void print()}>Print invoice</Button>
      <Button full variant="secondary" icon={<Download size={16} />} disabled={!ready || busy} onClick={() => void download()}>Save PDF</Button>
      <p className="invoice-print__hint">The selected design applies to printing and PDF export.{isTauri() ? ' Printing uses your default printer after saving a PDF copy.' : ''}</p>
    </aside>
    <section className="invoice-print__preview" aria-label="Invoice print preview" aria-busy={!html && !error}>
      {error ? <p role="alert">{error}</p> : !html ? <Loader label="Preparing invoice…" /> :
        <iframe ref={frame} title={`${invoiceNumber} print preview`} srcDoc={html} sandbox="allow-same-origin allow-modals"
          className={template === 'thermal' ? 'invoice-print__paper invoice-print__paper--thermal' : 'invoice-print__paper'}
          style={{ height: frameHeight }} onLoad={() => setReady(fitPreview())} />}
    </section>
  </div>;
}
