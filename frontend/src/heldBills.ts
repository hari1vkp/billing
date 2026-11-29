import type { Customer, PricingMode, Product } from './types';

export interface HeldItem {
  product: Product;
  quantity: number;
  discount_percent: number;
  unitPrice: number;
}

export interface HeldBill {
  id: string;
  label: string;
  note: string;
  createdAt: string;
  pricingMode: PricingMode;
  customer: Customer | null;
  items: HeldItem[];
  invoiceDiscountPct: number;
  grandTotal: number;
}

interface Shelf {
  bills: HeldBill[];
  nextWalkIn: number;
}

export const shelfKey = (businessId: string) => 'billflow_held_bills_' + businessId;

export function readShelf(key: string): Shelf {
  const raw = localStorage.getItem(key);
  if (raw === null) return { bills: [], nextWalkIn: 1 };
  const data = JSON.parse(raw);
  if (!data || !Number.isSafeInteger(data.nextWalkIn) || data.nextWalkIn < 1 ||
      !Array.isArray(data.bills) || !data.bills.every((b: HeldBill) =>
        b && typeof b.id === 'string' && typeof b.label === 'string' &&
        Number.isFinite(Date.parse(b.createdAt)) && Number.isFinite(b.grandTotal) &&
        Number.isFinite(b.invoiceDiscountPct) && ['retail', 'wholesale'].includes(b.pricingMode) &&
        Array.isArray(b.items) && b.items.length && b.items.every(i =>
          i?.product?.id && Number.isFinite(i.product.price) && i.quantity > 0 && Number.isFinite(i.discount_percent)))) {
    throw new Error('Held bills could not be read. Your saved data has been kept.');
  }
  return data;
}

// localStorage can briefly return a stale value in a second browser tab.
// Serialize edits against an IndexedDB copy and save the resulting shelf to
// localStorage before completing the transaction or clearing the active cart.
export function editShelf<T>(key: string, edit: (shelf: Shelf) => T): Promise<{ result: T; bills: HeldBill[] }> {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open('billflow_pos_locks', 1);
    open.onupgradeneeded = () => open.result.createObjectStore('heldBills');
    open.onerror = () => reject(open.error);
    open.onsuccess = () => {
      const db = open.result;
      const tx = db.transaction('heldBills', 'readwrite');
      const store = tx.objectStore('heldBills');
      const get = store.get(key);
      let result: T;
      let shelf: Shelf;
      let failure: unknown;
      let before: string | null = null;
      let written: string | undefined;
      get.onsuccess = () => {
        try {
          // Import the local shelf when this browser has no transaction record.
          shelf = get.result ?? readShelf(key);
          result = edit(shelf);
          if (shelf.bills.length > 10) throw new Error('All 10 slots are full. Resume or discard a held bill first.');
          const put = store.put(shelf, key);
          put.onsuccess = () => {
            try {
              before = localStorage.getItem(key);
              const encoded = JSON.stringify(shelf);
              localStorage.setItem(key, encoded);
              written = encoded;
            }
            catch (error) { failure = error; tx.abort(); }
          };
        } catch (error) {
          failure = error;
          tx.abort();
        }
      };
      tx.oncomplete = () => { db.close(); resolve({ result, bills: shelf.bills }); };
      tx.onabort = () => {
        db.close();
        try {
          if (written !== undefined && localStorage.getItem(key) === written) {
            if (before === null) localStorage.removeItem(key);
            else localStorage.setItem(key, before);
          }
        } finally { reject(failure ?? tx.error); }
      };
    };
  });
}
