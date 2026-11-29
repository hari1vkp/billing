import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { getCurrentWindow } from '@tauri-apps/api/window';
import type { UnlistenFn } from '@tauri-apps/api/event';
import { Copy, Minus, Square, X } from 'lucide-react';
import { isTauri } from '../tauri';
import { useToast } from './UI';
import './DesktopWindow.css';

const HeaderContext = createContext<((header: HTMLElement | null) => void) | undefined>(undefined);
export const useDesktopHeader = () => useContext(HeaderContext);

export function DesktopWindow({ children }: { children: ReactNode }) {
  return isTauri() ? <NativeWindow>{children}</NativeWindow> : <>{children}</>;
}

const edges = ['North', 'South', 'East', 'West', 'NorthEast', 'NorthWest', 'SouthEast', 'SouthWest'] as const;

function NativeWindow({ children }: { children: ReactNode }) {
  const [native] = useState(getCurrentWindow);
  const [header, setHeader] = useState<HTMLElement | null>(null);
  const [maximized, setMaximized] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const { show } = useToast();
  const fail = () => show('Could not update the window. Please reopen BillFlow.', 'error');

  useEffect(() => {
    let active = true;
    let revision = 0;
    const listeners: UnlistenFn[] = [];
    const report = () => { if (active) show('Could not read the window state. Please reopen BillFlow.', 'error'); };
    async function refresh() {
      const current = ++revision;
      try {
        const [max, full] = await Promise.all([native.isMaximized(), native.isFullscreen()]);
        if (active && current === revision) { setMaximized(max); setFullscreen(full); }
      } catch { report(); }
    }
    void refresh();
    for (const subscription of [native.onResized(refresh), native.onFocusChanged(refresh)]) {
      void subscription.then(unlisten => { if (active) listeners.push(unlisten); else unlisten(); }).catch(report);
    }
    return () => { active = false; listeners.forEach(unlisten => unlisten()); };
  }, [native, show]);

  const controls = <div className="window-controls" data-tauri-drag-region="false" role="group" aria-label="Window controls">
    <button type="button" aria-label="Minimize window" title="Minimize" onClick={() => void native.minimize().catch(fail)}>
      <Minus size={15} aria-hidden="true" />
    </button>
    <button type="button" aria-label={maximized ? 'Restore window' : 'Maximize window'}
      title={maximized ? 'Restore' : 'Maximize'} aria-pressed={maximized}
      onClick={() => void native.toggleMaximize().catch(fail)}>
      {maximized ? <Copy size={14} aria-hidden="true" /> : <Square size={14} aria-hidden="true" />}
    </button>
    <button type="button" className="window-controls__close" aria-label="Close window" title="Close"
      onClick={() => void native.close().catch(fail)}><X size={17} aria-hidden="true" /></button>
  </div>;

  return <HeaderContext.Provider value={setHeader}>
    <div className={`desktop-shell${header ? '' : ' desktop-shell--standalone'}`}>
      {header ? createPortal(controls, header) : <header className="desktop-titlebar" data-tauri-drag-region="deep" aria-label="BillFlow window">{controls}</header>}
      <div className="desktop-content">{children}</div>
      {!maximized && !fullscreen && edges.map(edge => <div key={edge} aria-hidden="true"
        className={`window-resize window-resize--${edge.toLowerCase()}`} data-tauri-drag-region="false"
        onPointerDown={event => { if (event.button === 0) { event.preventDefault(); void native.startResizeDragging(edge).catch(fail); } }} />)}
    </div>
  </HeaderContext.Provider>;
}
