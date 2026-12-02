import { api, ApiError } from './api/client';
import type { AuthUser } from './types';

export type WorkspaceKey = 'onboarding' | 'preferences' | 'held-bills' | 'active-cart' | 'recovery';
export interface WorkspaceDocument { revision: number; value: unknown; }
type Documents = Record<WorkspaceKey, WorkspaceDocument>;
interface Session { user: AuthUser; documents: Documents; blocked: Set<WorkspaceKey>; failures: Map<WorkspaceKey, unknown>; queue: Promise<unknown>; }
let session: Session | null = null;
let generation = 0;
const preferenceKeys = ['billflow.color-theme', 'billflow.invoice-template'];

function json(value: string | null): unknown { return value === null ? null : JSON.parse(value); }

async function legacyShelf(key: string): Promise<unknown> {
  if (!globalThis.indexedDB) return json(localStorage.getItem(key));
  const saved = await new Promise<unknown>((resolve, reject) => {
    const request = indexedDB.open('billflow_pos_locks', 1);
    request.onupgradeneeded = () => request.result.createObjectStore('heldBills');
    request.onerror = () => reject(new Error('The older held-bill store could not be read.'));
    request.onsuccess = () => {
      const db = request.result;
      const tx = db.transaction('heldBills', 'readonly');
      const read = tx.objectStore('heldBills').get(key);
      let value: unknown;
      read.onsuccess = () => { value = read.result; };
      tx.oncomplete = () => { db.close(); resolve(value); };
      tx.onabort = () => { db.close(); reject(tx.error); };
    };
  });
  return saved === undefined ? json(localStorage.getItem(key)) : saved;
}

export async function initializeWorkspace(user: AuthUser): Promise<string[]> {
  const started = ++generation;
  const documents = await api.get<Documents>('/workspace-state');
  if (started !== generation) throw new Error('The signed-in account changed.');
  const current: Session = { user, documents, blocked: new Set(), failures: new Map(), queue: Promise.resolve() };
  session = current;
  const warnings: string[] = [];
  const onboardingKey = `billflow.onboarding.v1.${user.id}`;
  const heldKey = `billflow_held_bills_${user.business_id}`;
  for (const key of ['onboarding', 'preferences', 'held-bills'] as const) {
    try {
      if (session !== current) throw new Error('The signed-in account changed.');
      const legacy = key === 'onboarding' ? json(localStorage.getItem(onboardingKey))
        : key === 'held-bills' ? await legacyShelf(heldKey)
        : Object.fromEntries(preferenceKeys.flatMap(name => { const value = localStorage.getItem(name); return value === null ? [] : [[name, value]]; }));
      if (legacy !== null && legacy !== undefined && (key !== 'preferences' || Object.keys(legacy as object).length)) {
        const fingerprint = key + ':' + Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(JSON.stringify(legacy)))))
          .map(byte => byte.toString(16).padStart(2, '0')).join('');
        if (session !== current) throw new Error('The signed-in account changed.');
        const recovery = current.documents.recovery.value as Record<string, unknown> | null;
        if (!recovery?.[fingerprint]) {
          await changeWorkspace([key, 'recovery'], documents => {
            let value = documents[key].value ?? legacy;
            if (key === 'held-bills') {
              const saved = (documents[key].value ?? { bills: [], nextWalkIn: 1 }) as { bills: { id: string }[]; nextWalkIn: number; importedIds?: string[] };
              const old = legacy as typeof saved;
              const ids = new Set([...(saved.importedIds ?? []), ...saved.bills.map(bill => bill.id)]);
              value = { ...saved, bills: [...saved.bills, ...old.bills.filter(bill => !ids.has(bill.id))], nextWalkIn: Math.max(saved.nextWalkIn, old.nextWalkIn), importedIds: [...new Set([...(saved.importedIds ?? []), ...old.bills.map(bill => bill.id)])] };
            }
            return { [key]: value, recovery: { ...(documents.recovery.value as object ?? {}), [fingerprint]: legacy } };
          });
        }
      }
      if (session !== current) throw new Error('The signed-in account changed.');
      if (key === 'onboarding') localStorage.removeItem(onboardingKey);
      if (key === 'held-bills') {
        if (globalThis.indexedDB) await new Promise<void>((resolve, reject) => {
          const request = indexedDB.open('billflow_pos_locks', 1);
          request.onerror = () => reject(request.error);
          request.onsuccess = () => {
            const db = request.result;
            const tx = db.transaction('heldBills', 'readwrite');
            tx.objectStore('heldBills').delete(heldKey);
            tx.oncomplete = () => { db.close(); resolve(); };
            tx.onabort = () => { db.close(); reject(tx.error); };
          };
        });
        localStorage.removeItem(heldKey);
      }
    } catch (error) {
      if (session !== current) throw error;
      current.blocked.add(key);
      warnings.push(`Saved ${key} could not be migrated. The original data has been kept; saving this section is blocked to prevent overwriting it.`);
    }
  }
  if (session !== current) throw new Error('The signed-in account changed.');
  const preferences = current.documents.preferences.value as Record<string, string> | null;
  for (const name of preferenceKeys) {
    if (preferences?.[name]) {
      try { localStorage.setItem(name, preferences[name]); } catch { /* Rebuildable display cache only. */ }
    }
  }
  if (preferences?.['billflow.color-theme']) document.documentElement.dataset.theme = preferences['billflow.color-theme'];
  return warnings;
}

export function workspaceValue<T>(key: WorkspaceKey): T | null {
  return (session?.documents[key].value ?? null) as T | null;
}

export function workspaceRevision(key: WorkspaceKey): number { return session?.documents[key].revision ?? 0; }
export function clearWorkspace() { generation++; session = null; }
export async function flushWorkspace(keys?: WorkspaceKey[]): Promise<void> {
  const current = session;
  if (!current) return;
  await current.queue;
  for (const [key, failure] of current.failures) if (!keys || keys.includes(key)) throw failure;
  if ([...current.blocked].some(key => !keys || keys.includes(key))) throw new Error('Some original workspace data still needs recovery before a complete backup can be saved.');
}

export async function refreshWorkspace(): Promise<Documents> {
  const current = session;
  if (!current) throw new Error('Sign in before opening saved workspace data.');
  await current.queue;
  const documents = await api.get<Documents>('/workspace-state');
  if (session !== current) throw new Error('The signed-in account changed.');
  for (const key of Object.keys(documents) as WorkspaceKey[]) {
    if (documents[key].revision >= current.documents[key].revision) current.documents[key] = documents[key];
  }
  return structuredClone(current.documents);
}

export function writeWorkspace(key: WorkspaceKey, value: unknown): Promise<void> {
  return changeWorkspace([key], () => ({ [key]: value })).then(() => undefined);
}

export function changeWorkspace<T>(keys: WorkspaceKey[], edit: (documents: Documents) => { values: Partial<Record<WorkspaceKey, unknown>>; result: T }): Promise<T>;
export function changeWorkspace(keys: WorkspaceKey[], edit: (documents: Documents) => Partial<Record<WorkspaceKey, unknown>>): Promise<void>;
export function changeWorkspace<T>(keys: WorkspaceKey[], edit: (documents: Documents) => { values: Partial<Record<WorkspaceKey, unknown>>; result: T } | Partial<Record<WorkspaceKey, unknown>>): Promise<T | void> {
  const current = session;
  if (!current) return Promise.reject(new Error('Saved workspace data is not ready.'));
  const job = current.queue.then(async () => {
    if (session !== current) throw new Error('The signed-in account changed.');
    if (keys.some(key => current.blocked.has(key))) throw new Error('Original saved data needs recovery before this section can be changed.');
    const changed = edit(current.documents);
    const wrapped = 'values' in changed;
    const values = wrapped ? changed.values : changed;
    const changes = Object.entries(values).map(([key, value]) => ({ key, value, revision: current.documents[key as WorkspaceKey].revision }));
    try {
      const result = await api.post<Partial<Documents>>('/workspace-state', { changes });
      Object.assign(current.documents, result);
      for (const key of keys) current.failures.delete(key);
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) current.documents = await api.get<Documents>('/workspace-state');
      throw error;
    }
    if (wrapped) return changed.result;
  });
  current.queue = job.catch(error => { for (const key of keys) current.failures.set(key, error); });
  return job;
}

export function savePreference(name: string, value: string): Promise<void> {
  if (!preferenceKeys.includes(name)) return Promise.reject(new Error('Unknown display preference.'));
  if (!session) { localStorage.setItem(name, value); return Promise.resolve(); }
  return changeWorkspace(['preferences'], documents => ({ preferences: { ...(documents.preferences.value as object ?? {}), [name]: value } }))
    .then(() => { try { localStorage.setItem(name, value); } catch { /* Display cache is optional. */ } });
}
