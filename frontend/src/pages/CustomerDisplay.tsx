import { useEffect, useState } from 'react';
import { Check, Maximize, Minimize, Store } from 'lucide-react';
import { money } from '../components/UI';
import { DisplayQr } from '../components/DisplayQr';
import { idleDisplay, subscribeDisplay, type DisplaySnapshot } from '../lib/customerDisplaySync';
import './CustomerDisplay.css';

export function CustomerDisplay() {
  const [snapshot, setSnapshot] = useState<DisplaySnapshot>({state: 'idle', data: {shop_name: 'BillFlow'}});
  const [connected, setConnected] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const [now, setNow] = useState(Date.now);
  const params = new URLSearchParams(window.location.search);
  const code = params.get('code');
  const terminal = params.get('screen');
  useEffect(() => subscribeDisplay(code, terminal, setSnapshot, setConnected), [code, terminal]);

  useEffect(() => {
    if (snapshot.state !== 'paid') return;
    setNow(Date.now());
    const interval = window.setInterval(() => setNow(Date.now()), 200);
    return () => window.clearInterval(interval);
  }, [snapshot.state, snapshot.data.reset_at]);

  useEffect(() => {
    let active = true;
    let lock: WakeLockSentinel | undefined;
    async function requestLock() {
      if (document.visibilityState !== 'visible' || !navigator.wakeLock || (lock && !lock.released)) return;
      try {
        const next = await navigator.wakeLock.request('screen');
        if (active) lock = next;
        else await next.release();
      } catch { /* The browser can decline wake lock when on battery or HTTP. */ }
    }
    function syncFullscreen() { setFullscreen(Boolean(document.fullscreenElement)); }
    document.addEventListener('visibilitychange', requestLock);
    document.addEventListener('fullscreenchange', syncFullscreen);
    void requestLock();
    return () => {
      active = false;
      void lock?.release().catch(() => {});
      document.removeEventListener('visibilitychange', requestLock);
      document.removeEventListener('fullscreenchange', syncFullscreen);
    };
  }, []);

  const seconds = Math.max(0, Math.ceil(((snapshot.data.reset_at ?? now) - Math.max(now, Date.now())) / 1000));
  const {state, data} = (!connected || (snapshot.state === 'paid' && seconds === 0)) ? idleDisplay(snapshot.data) : snapshot;
  const format = (value?: number) => money(value ?? 0, data.currency ?? 'INR');
  async function toggleFullscreen() {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await document.documentElement.requestFullscreen();
    } catch { /* Browsers may reserve fullscreen for the system. */ }
  }

  return <main className={`customer-display customer-display--${state}`}>
    <div className="customer-display__brand">
      {data.logo_url ? <img key={data.logo_url} src={data.logo_url} alt="" onError={event => { event.currentTarget.hidden = true; }} />
        : <span className="customer-display__mark"><Store size={32} aria-hidden="true" /></span>}
      <h1>{data.shop_name}</h1>
    </div>
    {state === 'idle' && <p className="customer-display__welcome">
      {connected ? 'Welcome — ready for your bill' : 'Waiting for the register'}
    </p>}
    {state === 'cart' && <div className="customer-display__cart">
      <section className="ds-card customer-display__items" aria-label="Bill items">
        <h2>Your bill</h2>
        <ul>{data.items?.map((item, index) => <li key={index}>
          <span><b>{item.name}</b><small>Qty {item.quantity}</small></span>
          <strong>{format(item.total)}</strong>
        </li>)}</ul>
      </section>
      <section className="ds-card customer-display__total">
        <p>{data.item_count ?? data.items?.length ?? 0} items</p>
        <h2>Grand total</h2>
        <strong>{format(data.total)}</strong>
        {!!data.discount && <p>Discount {format(data.discount)}</p>}
        {!!data.gst && <p>GST {format(data.gst)}</p>}
      </section>
    </div>}
    {state === 'payment_qr' && data.qr_matrix?.length && <section className="ds-card customer-display__payment">
      <h2>UPI payable</h2>
      <strong>{format(data.upi_amount)}</strong>
      {data.upi_amount !== data.total && <p>of {format(data.total)} total</p>}
      <div className="customer-display__qr"><DisplayQr rows={data.qr_matrix} label="UPI payment QR code" /></div>
      <p>GPay · PhonePe · Paytm · BHIM</p>
      {data.invoice_number && <small>Invoice {data.invoice_number}</small>}
    </section>}
    {state === 'paid' && <section className="ds-card customer-display__paid" aria-live="polite">
      <span className="customer-display__mark"><Check size={36} aria-hidden="true" /></span>
      <h2>Payment Received</h2><strong>{format(data.amount_paid)}</strong>
      <p>Invoice {data.invoice_number}</p>
      <p>Thank you!</p>
      <small>Welcome screen in {seconds}s</small>
    </section>}
    {document.fullscreenEnabled && <button type="button" className="btn btn-secondary customer-display__fullscreen"
      aria-label={fullscreen ? 'Exit fullscreen' : 'Fullscreen'} onClick={() => void toggleFullscreen()}>
      {fullscreen ? <Minimize size={16} /> : <Maximize size={16} />}
    </button>}
  </main>;
}
