import { useEffect, useRef, useState } from 'react';
import { api } from '../api/client';
import { Button, Drawer, Field, Input, Loader, Select, money } from './UI';
import { StaffPayoutModal } from './StaffPayoutModal';
import './ShiftDrawer.css';

interface Shift {
  id: string;
  opened_at: string;
  closed_at: string | null;
  opening_cash: number;
  cash_sales: number;
  cash_in: number;
  cash_out: number;
  staff_expenses_cash: number;
  expected_cash: number;
  closing_cash: number | null;
  difference: number | null;
}

export function ShiftDrawer({ open, onClose, currency }: {open: boolean; onClose: () => void; currency: string}) {
  const [shift, setShift] = useState<Shift | null>();
  const [amount, setAmount] = useState('');
  const [reason, setReason] = useState('');
  const [mode, setMode] = useState('cash_out');
  const [payOpen, setPayOpen] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const report = useRef<HTMLDivElement>(null);

  async function load() {
    try { setShift(await api.get<Shift | null>('/shifts/current')); }
    catch (error) { setError(error instanceof Error ? error.message : 'Could not load the register.'); }
  }

  useEffect(() => {
    if (!open) return;
    setShift(undefined);
    setError('');
    setAmount('');
    setReason('');
    void load();
  }, [open]);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    const body = {amount: Number(amount)};
    try {
      const updated = !shift || shift.closed_at
        ? await api.post<Shift>('/shifts/open', body)
        : mode === 'close'
          ? await api.post<Shift>('/shifts/close', body)
          : await api.post<Shift>('/shifts/movement', {...body, type: mode, reason: reason.trim()});
      setShift(updated);
      setAmount('');
      setReason('');
      setMode('cash_out');
    } catch (error) { setError(error instanceof Error ? error.message : 'Could not save register entry.'); }
    finally { setBusy(false); }
  }

  function printReport() {
    if (!report.current) return;
    const frame = document.createElement('iframe');
    frame.setAttribute('aria-hidden', 'true');
    frame.style.cssText = 'position:fixed;width:1px;height:1px;border:0;left:-10000px';
    frame.srcdoc = '<!doctype html><title>Register Z-Report</title><style>body{font:15px system-ui;padding:24px}dl div{display:flex;justify-content:space-between;padding:8px;border-bottom:1px solid #ddd}dd{margin:0;font-weight:600}</style>' + report.current.innerHTML;
    frame.onload = () => { frame.contentWindow?.print(); window.setTimeout(() => frame.remove(), 1000); };
    document.body.appendChild(frame);
  }

  const active = shift && !shift.closed_at;
  const lines = shift ? [
    ['Opening cash', shift.opening_cash], ['Cash sales', shift.cash_sales],
    ['Other cash in', shift.cash_in], ['Other cash out', -shift.cash_out],
    ['Staff Salaries & Expenses (Cash)', -shift.staff_expenses_cash], ['Expected cash', shift.expected_cash],
    ...(shift.closing_cash !== null ? [['Counted cash', shift.closing_cash], ['Difference', shift.difference ?? 0]] : []),
  ] as [string, number][] : [];

  return <>
    <Drawer open={open && !payOpen} onClose={busy ? () => undefined : onClose} title="Cash register">
      {error && <p className="alert alert--error" role="alert">{error}</p>}
      {shift === undefined ? (error ? <Button variant="secondary" onClick={() => void load()}>Retry</Button> : <Loader label="Loading register…" />) : <>
        {shift && <>
          <div ref={report} className="shift-report">
            <h3>{active ? 'Current shift' : 'Register Z-Report'}</h3>
            <p>{new Date(shift.opened_at).toLocaleString()}{shift.closed_at && ' – ' + new Date(shift.closed_at).toLocaleString()}</p>
            <dl>{lines.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{money(value || 0, currency)}</dd></div>)}</dl>
          </div>
          {!active && <Button variant="secondary" onClick={printReport}>Print Z-Report</Button>}
        </>}
        <form onSubmit={submit} className="form-stack shift-entry">
          {active && <Field label="Register action"><Select value={mode} onChange={event => setMode(event.target.value)}>
            <option value="cash_out">Cash out</option><option value="cash_in">Cash in</option><option value="close">Close shift</option>
          </Select></Field>}
          {active && mode === 'cash_out' && <Button variant="secondary" size="sm" onClick={() => setPayOpen(true)}>Staff Salary / Advance</Button>}
          <Field label={!active ? 'Opening cash' : mode === 'close' ? 'Counted cash' : 'Amount'}>
            <Input required type="number" min={active && mode !== 'close' ? '0.01' : '0'} step="0.01" value={amount}
              onChange={event => setAmount(event.target.value)} />
          </Field>
          {active && mode !== 'close' && <Field label="Reason"><Input required maxLength={300} value={reason} onChange={event => setReason(event.target.value)} /></Field>}
          <Button type="submit" loading={busy}>{!active ? 'Open shift' : mode === 'close' ? 'Close shift' : 'Record movement'}</Button>
        </form>
      </>}
    </Drawer>
    <StaffPayoutModal open={open && payOpen} onClose={() => setPayOpen(false)} onSaved={() => { setPayOpen(false); void load(); }} cashOnly />
  </>;
}
