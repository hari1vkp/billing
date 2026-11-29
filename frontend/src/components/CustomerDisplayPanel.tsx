import { useState } from 'react';
import { isTauri, openCustomerDisplay } from '../tauri';
import { Monitor, Smartphone } from 'lucide-react';
import type { useCustomerDisplay } from '../lib/customerDisplaySync';
import { DisplayQr } from './DisplayQr';
import { Button, Input, Modal } from './UI';
import './CustomerDisplayPanel.css';

export function CustomerDisplayPanel({ terminal, connected, pair, session }: ReturnType<typeof useCustomerDisplay>) {
  const [open, setOpen] = useState(false);
  const [phone, setPhone] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const url = session && new URL(session.url, window.location.origin).href;
  const isLoopback = isTauri() || ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);

  async function pairPhone() {
    setPhone(true);
    if (isTauri()) { setError('Phone pairing uses a hosted workspace. Open a second screen for this offline desktop.'); return; }
    if (session) return;
    setLoading(true);
    setError('');
    try {
      await pair();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Pairing is unavailable. Try again.');
    } finally {
      setLoading(false);
    }
  }

  return <>
    <Button size="sm" variant="secondary" icon={<Monitor size={15} />}
      className="display-pairing__trigger" aria-haspopup="dialog" aria-label="Customer Display"
      onClick={() => setOpen(true)}>
      <span className="display-pairing__trigger-text">Customer Display</span>
      {connected > 0 && <span className="badge-brand display-pairing__dot" title="Display connected" />}
    </Button>
    <Modal open={open} title="Customer Display" onClose={() => setOpen(false)} size="sm">
      <div className="display-pairing">
        <p role="status">{connected ? `${connected} display${connected === 1 ? '' : 's'} connected` : 'No screen connected'}</p>
        <Button icon={<Monitor size={16} />} onClick={() => {
          if (isTauri()) { void openCustomerDisplay(terminal).catch(cause => setError(String(cause))); return; }
          const screen = new URLSearchParams({screen: terminal});
          window.open('/customer-display?' + screen.toString(), '_blank', 'noopener');
        }}>Open on 2nd Screen</Button>
        <Button variant="secondary" icon={<Smartphone size={16} />} loading={loading}
          onClick={() => void pairPhone()}>Pair Phone / Tablet</Button>
        {phone && isLoopback && <p>To scan from another device, open POS using this computer’s Wi‑Fi address.</p>}
        {phone && session && <>
          {session.pairing_matrix && <div className="display-pairing__qr">
            <DisplayQr rows={session.pairing_matrix} label="Phone or tablet pairing QR code" />
          </div>}
          <Input aria-label="Display link" value={url} readOnly onFocus={event => event.currentTarget.select()} />
          <p>Pairing code <strong>{session.display_code}</strong></p>
        </>}
        {error && <p className="display-pairing__error" role="alert">{error}</p>}
      </div>
    </Modal>
  </>;
}
