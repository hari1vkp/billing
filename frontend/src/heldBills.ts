import type { Customer, PricingMode, Product } from './types';
import { changeWorkspace, flushWorkspace, refreshWorkspace, workspaceValue } from './workspace';

export interface HeldItem { product: Product; quantity: number; discount_percent: number; unitPrice: number; }
export interface HeldBill {
  id: string; label: string; note: string; createdAt: string; pricingMode: PricingMode;
  customer: Customer | null; items: HeldItem[]; invoiceDiscountPct: number; grandTotal: number;
}
export type CartDraft = Pick<HeldBill, 'note' | 'pricingMode' | 'customer' | 'items' | 'invoiceDiscountPct'>;
interface Shelf { bills: HeldBill[]; nextWalkIn: number; }
export const shelfKey = (businessId: string) => 'billflow_held_bills_' + businessId;

export async function readShelf(_key: string): Promise<Shelf> {
  const documents = await refreshWorkspace();
  return (documents['held-bills'].value as Shelf | null) ?? { bills: [], nextWalkIn: 1 };
}

export async function editShelf<T>(_key: string, edit: (shelf: Shelf) => T, cartAfter?: (result: T) => CartDraft | null): Promise<{ result: T; bills: HeldBill[] }> {
  await flushWorkspace(['active-cart']);
  const originalCart = JSON.stringify(workspaceValue('active-cart'));
  for (let attempt = 0; attempt < 3; attempt++) {
    const documents = await refreshWorkspace();
    if (cartAfter && JSON.stringify(documents['active-cart'].value) !== originalCart) throw new Error('Your active cart changed in another window. Reopen POS before changing held bills.');
    const shelf: Shelf = structuredClone(documents['held-bills'].value as Shelf | null ?? { bills: [], nextWalkIn: 1 });
    const count = shelf.bills.length;
    const result = edit(shelf);
    if (shelf.bills.length > 10 && shelf.bills.length > count) throw new Error('All 10 slots are full. Resume or discard a held bill first.');
    try {
      await changeWorkspace(cartAfter ? ['held-bills', 'active-cart'] : ['held-bills'], current => {
        if (current['held-bills'].revision !== documents['held-bills'].revision || (cartAfter && current['active-cart'].revision !== documents['active-cart'].revision)) throw new Error('Saved workspace changed. Try again.');
        return { 'held-bills': shelf, ...(cartAfter ? { 'active-cart': cartAfter(result) } : {}) };
      });
      return { result, bills: shelf.bills };
    } catch (error) {
      if (!(error instanceof Error) || !error.message.includes('another window') || attempt === 2) throw error;
    }
  }
  throw new Error('Held bills changed repeatedly. Please retry.');
}
