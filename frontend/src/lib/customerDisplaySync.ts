import { useEffect, useRef, useState } from 'react';
import { api, ApiError } from '../api/client';

const channelName = 'billflow-customer-display';

export interface DisplayData {
  shop_name: string;
  logo_url?: string | null;
  currency?: string;
  items?: {name: string; quantity: number; total: number}[];
  item_count?: number;
  discount?: number;
  gst?: number;
  total?: number;
  upi_uri?: string;
  qr_matrix?: string[];
  upi_amount?: number;
  invoice_number?: string;
  amount_paid?: number;
  reset_at?: number;
}

export interface DisplaySnapshot {
  state: 'idle' | 'cart' | 'payment_qr' | 'paid';
  data: DisplayData;
}

export type DisplayPayment = Required<Pick<DisplayData,
  'upi_uri' | 'qr_matrix' | 'upi_amount' | 'total' | 'invoice_number'
>>;

interface Session {
  display_code: string;
  url: string;
  pairing_matrix?: string[];
  connected_clients: number;
}

const identifier = () => Array.from(crypto.getRandomValues(new Uint8Array(12)),
  byte => byte.toString(16).padStart(2, '0')).join('');

function terminalId() {
  const key = 'billflow-display-terminal';
  try {
    const id = sessionStorage.getItem(key) ?? identifier();
    sessionStorage.setItem(key, id);
    return id;
  } catch {
    return identifier();
  }
}

export function idleDisplay({shop_name, logo_url, currency}: DisplayData): DisplaySnapshot {
  return {state: 'idle', data: {shop_name, logo_url, currency}};
}

export function useCustomerDisplay(snapshot: DisplaySnapshot, registerKey: string) {
  const [terminal] = useState(terminalId);
  const storageKey = 'billflow-display-pairing-' + registerKey;
  const [session, setSession] = useState<Session | undefined>(() => {
    try { return JSON.parse(sessionStorage.getItem(storageKey) ?? 'null') ?? undefined; }
    catch { return undefined; }
  });
  const [localCount, setLocalCount] = useState(0);
  const [remoteCount, setRemoteCount] = useState(0);
  const channel = useRef<BroadcastChannel>();
  const latest = useRef(snapshot);
  latest.current = snapshot;

  useEffect(() => {
    if (typeof BroadcastChannel === 'undefined') return;
    const connection = new BroadcastChannel(channelName);
    channel.current = connection;
    const viewers = new Map<string, number>();
    connection.onmessage = ({data}) => {
      if (data?.terminal && data.terminal !== terminal) return;
      if (data?.type === 'hello') {
        if (typeof data.viewer !== 'string') return;
        viewers.set(data.viewer, Date.now());
        setLocalCount(viewers.size);
        connection.postMessage({type: 'snapshot', terminal, snapshot: latest.current, viewer: data.viewer});
      }
    };
    const timer = window.setInterval(() => {
      for (const [id, seen] of viewers) if (Date.now() - seen > 12000) viewers.delete(id);
      setLocalCount(viewers.size);
    }, 4000);
    return () => {
      connection.postMessage({type: 'snapshot', terminal, snapshot: idleDisplay(latest.current.data)});
      connection.close();
      channel.current = undefined;
      window.clearInterval(timer);
    };
  }, [terminal]);

  useEffect(() => {
    channel.current?.postMessage({type: 'snapshot', terminal, snapshot});
  }, [terminal, snapshot]);

  const drainRef = useRef<() => void>();
  useEffect(() => {
    if (!session) return;
    const code = session.display_code;
    let active = true;
    let pending = false;
    let inFlight = false;
    let sent: DisplaySnapshot | undefined;
    async function drain() {
      pending = true;
      if (inFlight) return;
      inFlight = true;
      while (active && pending) {
        pending = false;
        try {
          const current = latest.current;
          const reply = current === sent
            ? await api.get<{connected_clients: number}>('/pos/display/status', {code})
            : await api.post<{connected_clients: number}>('/pos/display/push', {display_code: code, ...current});
          sent = current;
          if (active) setRemoteCount(reply.connected_clients);
        } catch (error) {
          if (active) {
            setRemoteCount(0);
            if (error instanceof ApiError && error.status === 404) {
              setSession(undefined);
              try { sessionStorage.removeItem(storageKey); } catch { /* Storage is optional. */ }
            }
          }
        }
      }
      inFlight = false;
    }
    drainRef.current = () => { void drain(); };
    const timer = window.setInterval(drainRef.current, 4000);
    return () => { active = false; drainRef.current = undefined; window.clearInterval(timer); };
  }, [session, storageKey]);

  useEffect(() => { drainRef.current?.(); }, [snapshot, session]);

  async function pair() {
    const query = new URLSearchParams({terminal, origin: location.origin});
    const result = await api.post<Session>('/pos/display/session?' + query.toString());
    try { sessionStorage.setItem(storageKey, JSON.stringify(result)); } catch { /* Storage is optional. */ }
    setRemoteCount(result.connected_clients);
    setSession(result);
  }

  return {terminal, session, pair, connected: localCount + remoteCount};
}

export function subscribeDisplay(
  code: string | null, terminal: string | null, onSnapshot: (snapshot: DisplaySnapshot) => void,
  onConnected: (connected: boolean) => void,
) {
  if (!code) {
    if (typeof BroadcastChannel === 'undefined') return () => {};
    const channel = new BroadcastChannel(channelName);
    const viewer = identifier();
    let source = terminal;
    let lastSeen = 0;
    const hello = () => {
      if (lastSeen && Date.now() - lastSeen > 12000) {
        onConnected(false);
        source = terminal;
      }
      channel.postMessage({type: 'hello', terminal: source, viewer});
    };
    channel.onmessage = ({data}) => {
      if (data?.type !== 'snapshot' || (data.viewer && data.viewer !== viewer) || (source && source !== data.terminal)) return;
      source = data.terminal;
      lastSeen = Date.now();
      onSnapshot(data.snapshot);
      onConnected(true);
    };
    hello();
    const timer = window.setInterval(hello, 4000);
    return () => { window.clearInterval(timer); channel.close(); };
  }

  let active = true;
  let retry = 500;
  let timer: number;
  let socket: WebSocket;
  function connect() {
    const url = new URL('/ws/display/' + encodeURIComponent(code!), location.href);
    url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    socket = new WebSocket(url);
    socket.onmessage = ({data}) => {
      try {
        const message = JSON.parse(data);
        if (message.type === 'heartbeat') socket.send('pong');
        if (message.type === 'snapshot' || message.type === 'update') {
          retry = 500;
          onSnapshot(message);
          onConnected(true);
        }
      } catch { /* An invalid frame cannot update the display. */ }
    };
    socket.onclose = () => {
      if (!active) return;
      onConnected(false);
      timer = window.setTimeout(connect, retry);
      retry = Math.min(retry * 2, 10000);
    };
  }
  connect();
  return () => { active = false; window.clearTimeout(timer); socket.close(); };
}
