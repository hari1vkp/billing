import { useEffect, useRef, useState } from 'react';
import { Trash2 } from 'lucide-react';
import type { HeldBill } from '../heldBills';
import { Button, Modal, money } from './UI';
import './HeldBillsPanel.css';

interface Props {
  open: boolean;
  bills: HeldBill[];
  currency: string;
  hasCart: boolean;
  busy: boolean;
  onClose: () => void;
  onResume: (id: string, choice?: 'park' | 'discard') => void;
  onDiscard: (id: string) => void;
}

function age(created: string, now: number) {
  const minutes = Math.max(0, Math.floor((now - Date.parse(created)) / 60000));
  if (!minutes) return 'Just now';
  if (minutes < 60) return minutes + 'm ago';
  if (minutes < 1440) return Math.floor(minutes / 60) + 'h ago';
  return Math.floor(minutes / 1440) + 'd ago';
}

export function HeldBillsPanel({ open, bills, currency, hasCart, busy, onClose, onResume, onDiscard }: Props) {
  const [pending, setPending] = useState('');
  const [now, setNow] = useState(Date.now);
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    setPending('');
    setNow(Date.now());
    const dialog = list.current?.closest<HTMLElement>('[role=dialog]');
    (list.current?.querySelector('button') ?? dialog?.querySelector('button'))?.focus();
    const timer = window.setInterval(() => setNow(Date.now()), 30000);
    let lastCharacter = 0;
    let burstLength = 0;
    function trap(event: KeyboardEvent) {
      // A scanner's Enter suffix must never activate Resume or Discard.
      const now = performance.now();
      if (event.key.length === 1) {
        burstLength = now - lastCharacter < 40 ? burstLength + 1 : 1;
        lastCharacter = now;
      } else {
        if (event.key === 'Enter' && burstLength >= 5 && now - lastCharacter < 80) {
          event.preventDefault();
          event.stopPropagation();
        }
        burstLength = 0;
      }
      if (event.key !== 'Tab' || !dialog) return;
      const buttons = [...dialog.querySelectorAll('button:not(:disabled)')];
      const first = buttons[0] as HTMLElement;
      const last = buttons[buttons.length - 1] as HTMLElement;
      if (!dialog.contains(document.activeElement) ||
          (event.shiftKey ? document.activeElement === first : document.activeElement === last)) {
        event.preventDefault();
        (event.shiftKey ? last : first)?.focus();
      }
    }
    document.addEventListener('keydown', trap, true);
    return () => { clearInterval(timer); document.removeEventListener('keydown', trap, true); };
  }, [open]);
  return <Modal open={open} title="Held bills" onClose={onClose}>
    <div className="held-bills" ref={list}>
      {!bills.length && <p>No held bills yet. Use F4 to park the current bill.</p>}
      {bills.map(bill => {
        const units = bill.items.reduce((count, item) => count + item.quantity, 0);
        return <article key={bill.id} className="held-bill">
          <div className="held-bill__row"><strong>{bill.label}</strong><b>{money(bill.grandTotal, currency)}</b></div>
          {bill.note && <p>{bill.note}</p>}
          <div className="held-bill__meta"><span className="badge-soft">{bill.pricingMode === 'wholesale' ? 'Wholesale' : 'Retail'}</span>
            <span>{units} {units === 1 ? 'item' : 'items'}</span><time dateTime={bill.createdAt}>{age(bill.createdAt, now)}</time></div>
          {pending === bill.id && hasCart ? <div className="held-bill__choices">
            <p>Your current bill has items.</p>
            <Button autoFocus disabled={busy} onClick={() => onResume(bill.id, 'park')}>Park current cart &amp; resume</Button>
            <Button variant="secondary" disabled={busy} onClick={() => onResume(bill.id, 'discard')}>Discard current &amp; resume</Button>
          </div> : <div className="held-bill__row">
            <Button size="sm" disabled={busy} onClick={() => hasCart ? setPending(bill.id) : onResume(bill.id)}>Resume</Button>
            <button className="icon-btn held-discard" disabled={busy} aria-label={'Discard ' + bill.label}
              onClick={() => onDiscard(bill.id)}><Trash2 size={16}/></button>
          </div>}
        </article>;
      })}
    </div>
  </Modal>;
}
