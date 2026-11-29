import { invoke } from '@tauri-apps/api/core';

/** Shape returned by the `app_info` Tauri command. */
export interface AppInfo {
  version: string;
  data_dir: string;
  db_path: string;
  platform: string;
}

export function isTauri(): boolean {
  return '__TAURI_INTERNALS__' in window;
}

export function appInfo(): Promise<AppInfo> { return invoke<AppInfo>('app_info'); }

let connection: Promise<{ url: string; token: string }> | undefined;
export async function backendFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  let base = '/api/v1';
  if (isTauri()) {
    connection ??= invoke('get_backend_connection');
    const local = await connection;
    base = local.url;
    headers.set('X-BillFlow-Desktop', local.token);
  }
  return fetch(base + path, { ...init, headers, signal: init.signal ?? AbortSignal.timeout(30000) });
}

export function saveExportBytes(name: string, bytes: number[]): Promise<string> {
  return invoke<string>('save_export_bytes', { name, bytes });
}

export function printFile(path: string): Promise<void> { return invoke('print_file', { path }); }
export function openCustomerDisplay(terminal: string): Promise<void> {
  return invoke('open_customer_display', { terminal });
}

/**
 * Save an exported file. In Tauri this writes the bytes through the native
 * save dialog; in a browser it falls back to the existing object-URL download.
 */
export async function downloadNative(
  name: string,
  bytes: Blob | Uint8Array | number[],
): Promise<void> {
  if (isTauri()) {
    let raw: number[];
    if (Array.isArray(bytes)) {
      raw = bytes;
    } else if (bytes instanceof Uint8Array) {
      raw = Array.from(bytes);
    } else {
      raw = Array.from(new Uint8Array(await bytes.arrayBuffer()));
    }
    await saveExportBytes(name, raw);
    return;
  }

  const blob = bytes instanceof Blob
    ? bytes
    : new Blob([
        new Uint8Array(bytes instanceof Uint8Array ? Array.from(bytes) : bytes),
      ]);
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = name;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
