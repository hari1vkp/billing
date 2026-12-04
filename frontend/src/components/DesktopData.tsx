import { AutomaticBackup } from './AutomaticBackup';
import { useRef, useState } from 'react';
import { Download, Upload } from 'lucide-react';
import { api, clearTokens, downloadFile } from '../api/client';
import { isTauri } from '../tauri';
import { flushWorkspace } from '../workspace';
import { Button, Card, CardHeader, ConfirmDialog, useToast } from './UI';

export function DesktopData() {
  const toast = useToast();
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const restoreInput = useRef<HTMLInputElement>(null);
  if (!isTauri()) return null;
  async function backup() {
    setBusy(true);
    try {
      await flushWorkspace();
      await downloadFile('/desktop/backup', 'billflow-backup.sqlite3');
    }
    catch (cause) { if (String(cause) !== 'Cancelled') toast.error(String(cause)); }
    finally { setBusy(false); }
  }
  async function restore() {
    if (!file) return;
    setBusy(true);
    try {
      const result = await api.upload<{preferences: Record<string, string>}>('/desktop/restore', file);
      localStorage.clear();
      for (const [key, value] of Object.entries(result.preferences)) {
        if (!['bf_access_token', 'bf_refresh_token'].includes(key)) localStorage.setItem(key, value);
      }
      // Re-import restored held bills from localStorage instead of stale IndexedDB.
      await new Promise<void>((resolve, reject) => {
        const request = indexedDB.open('billflow_pos_locks', 1);
        request.onupgradeneeded = () => request.result.createObjectStore('heldBills');
        request.onerror = () => reject(request.error);
        request.onsuccess = () => {
          const db = request.result;
          const tx = db.transaction('heldBills', 'readwrite');
          tx.objectStore('heldBills').clear();
          tx.oncomplete = () => { db.close(); resolve(); };
          tx.onerror = () => { db.close(); reject(tx.error); };
        };
      });
      clearTokens();
      window.location.assign('/login');
    } catch (cause) { toast.error(String(cause)); }
    finally { setBusy(false); setFile(null); }
  }
  return <Card>
    <CardHeader title="Local backups" subtitle="Protect the invoices and business records stored on this computer." />
    <div className="settings-backups">
      <AutomaticBackup />
      <div className="settings-panel settings-manual-backup">
        <section aria-labelledby="manual-backup">
          <h4 id="manual-backup">Manual backup</h4>
          <p className="muted small">Save a copy to a location you choose. Backup files contain unencrypted business data.</p>
          <Button variant="secondary" icon={<Download size={16} />} onClick={() => void backup()} disabled={busy}>Save backup</Button>
        </section>
        <section aria-labelledby="restore-backup">
          <h4 id="restore-backup">Restore from backup</h4>
          <p className="muted small">Restoring replaces local records and signs you out. BillFlow creates a recovery copy first.</p>
          <Button variant="secondary" icon={<Upload size={16} />} onClick={() => restoreInput.current?.click()} disabled={busy}>Choose backup file</Button>
          <input ref={restoreInput} type="file" hidden accept=".sqlite3,.db" disabled={busy} onChange={event => {
            setFile(event.target.files?.[0] ?? null); event.target.value = '';
          }} />
        </section>
      </div>
    </div>
    <ConfirmDialog open={Boolean(file)} title="Restore local backup?"
      description="This replaces the records on this computer. Sign in using the owner account in the backup afterward. Recovery keys are invalidated; generate a new key after restoring."
      confirmLabel="Restore backup" loading={busy} onConfirm={() => void restore()} onClose={() => setFile(null)} />
  </Card>;
}
