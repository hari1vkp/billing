import { useState } from 'react';
import { api, clearTokens, downloadFile } from '../api/client';
import { isTauri } from '../tauri';
import { Button, Card, CardHeader, ConfirmDialog, useToast } from './UI';

export function DesktopData() {
  const toast = useToast();
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  if (!isTauri()) return null;
  async function backup() {
    setBusy(true);
    try {
      const values = Object.fromEntries(Object.keys(localStorage).filter(key => !['bf_access_token', 'bf_refresh_token'].includes(key)).map(key => [key, localStorage.getItem(key)!]));
      await api.post('/desktop/preferences', { values });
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
    <CardHeader title="Local backups" subtitle="Your invoices and business records stay on this computer." />
    <p>Save a backup to another drive regularly. Restoring replaces local records and signs you out. A recovery copy is kept before restoration.</p>
    <Button onClick={() => void backup()} disabled={busy}>Save backup</Button>
    <label className="field">Restore from backup
      <input type="file" accept=".sqlite3,.db" disabled={busy} onChange={event => {
        setFile(event.target.files?.[0] ?? null); event.target.value = '';
      }} />
    </label>
    <ConfirmDialog open={Boolean(file)} title="Restore local backup?"
      description="This replaces the records on this computer. Sign in using the owner account in the backup afterward."
      confirmLabel="Restore backup" loading={busy} onConfirm={() => void restore()} onClose={() => setFile(null)} />
  </Card>;
}
