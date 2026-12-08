import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
} from 'react';
import { createPortal } from 'react-dom';
import { useOutletContext } from 'react-router-dom';
import {
  Barcode,
  CheckCircle2,
  Minus,
  Package,
  Plus,
  ScanBarcode,
  Search,
  ShoppingBasket,
  Trash2,
  UserRound,
  X,
} from 'lucide-react';
import { api, ApiError } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { collectsGst, isGstRegistered } from '../gst';
import { editShelf, readShelf, shelfKey, type HeldBill, type CartDraft } from '../heldBills';
import { changeWorkspace, refreshWorkspace, workspaceRevision, workspaceValue } from '../workspace';
import { useCustomerDisplay, type DisplayPayment, type DisplaySnapshot } from '../lib/customerDisplaySync';
import { HeldBillsPanel } from '../components/HeldBillsPanel';
import { CheckoutModal } from '../components/CheckoutModal';
import { CustomerDisplayPanel } from '../components/CustomerDisplayPanel';
import { ShiftDrawer } from '../components/ShiftDrawer';
import {
  Badge,
  Button,
  Card,
  EmptyState,
  Input,
  Loader,
  money,
  useToast,
} from '../components/UI';
import type {
  Customer,
  Paginated,
  PosCheckoutResponse,
  PricingMode,
  Product,
} from '../types';

interface CartLine {
  product: Product;
  quantity: number;
  discount_percent: number;
}

const round2 = (value: number): number => Math.round(value * 100) / 100;

/** Display-only helper: the backend re-derives the charged price at checkout. */
export function effectiveUnitPrice(product: Product, mode: PricingMode): number {
  if (mode === 'wholesale') {
    const discount = product.wholesale_discount_percent || 0;
    return round2(product.price * (1 - discount / 100));
  }
  return product.price;
}

const pricingModeLabel = (mode: PricingMode): string =>
  mode === 'wholesale' ? 'Wholesale' : 'Retail';

/** Reset a React-controlled field that a scanner typed into by mistake. */
function resetEditableValue(target: HTMLElement | null, value = '') {
  if (!target) return;
  if (target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement) {
    const prototype =
      target instanceof HTMLTextAreaElement
        ? HTMLTextAreaElement.prototype
        : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(prototype, 'value')?.set;
    setter?.call(target, value);
    target.dispatchEvent(new Event('input', { bubbles: true }));
  }
}

function QuantityInput({ quantity, onChange }: { quantity: number; onChange: (quantity: number) => void }) {
  const [draft, setDraft] = useState(String(quantity));
  useEffect(() => setDraft(String(quantity)), [quantity]);

  return (
    <input
      type="number"
      min="1"
      step="1"
      value={draft}
      aria-label="Quantity"
      onChange={(event) => {
        setDraft(event.currentTarget.value);
        const next = event.currentTarget.valueAsNumber;
        if (Number.isSafeInteger(next) && next > 0) onChange(next);
      }}
      onBlur={() => setDraft(String(quantity))}
    />
  );
}

export function POS() {
  const { business, user } = useAuth();
  const businessId = business?.id ?? user?.business_id;
  const [ready, setReady] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    setReady(false); setError('');
    if (businessId) void refreshWorkspace().then(() => { if (active) setReady(true); })
      .catch(failure => { if (active) setError(failure instanceof Error ? failure.message : 'Saved register data could not be loaded.'); });
    return () => { active = false; };
  }, [businessId, user?.id]);
  if (error) return <div role="alert"><p>{error} Your saved data has been kept.</p><Button onClick={() => window.location.reload()}>Retry</Button></div>;
  return businessId && ready ? <Register key={businessId + user?.id} businessId={businessId} /> : <Loader label="Loading saved register…" />;
}

function Register({ businessId }: { businessId: string }) {
  const { business, user } = useAuth();
  const displayControl = useOutletContext<HTMLDivElement | null>();
  const chargeGst = collectsGst(isGstRegistered(business), business?.gst_type);
  const currency = business?.currency ?? 'INR';
  const toast = useToast();
  const [displayPayment, setDisplayPayment] = useState<DisplayPayment | null>(null);
  const [displayReceipt, setDisplayReceipt] = useState<{
    amount_paid: number; invoice_number: string; reset_at: number;
  } | null>(null);

  const [recovered] = useState(() => workspaceValue<CartDraft>('active-cart'));
  const cartRevision = useRef(workspaceRevision('active-cart'));
  const saveSequence = useRef(0);
  const [draftStatus, setDraftStatus] = useState('Saving draft…');
  const [cart, setCart] = useState<CartLine[]>(recovered?.items ?? []);
  const [pricingMode, setPricingMode] = useState<PricingMode>(recovered?.pricingMode ?? 'retail');
  const [barcodeValue, setBarcodeValue] = useState('');
  const [scanning, setScanning] = useState(false);
  const [searchInput, setSearchInput] = useState('');
  const [query, setQuery] = useState('');
  const [products, setProducts] = useState<Product[]>([]);
  const [productsLoading, setProductsLoading] = useState(false);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [customerQuery, setCustomerQuery] = useState('');
  const [customerOpen, setCustomerOpen] = useState(false);
  const [customer, setCustomer] = useState<Customer | null>(recovered?.customer ?? null);
  const customerId = customer?.id ?? null;
  const customerName = customer?.name ?? 'Walk-in Customer';
  const [invoiceDiscount, setInvoiceDiscount] = useState(String(recovered?.invoiceDiscountPct ?? 0));
  const [checkoutOpen, setCheckoutOpen] = useState(false);
  const [shiftOpen, setShiftOpen] = useState(false);

  const key = shelfKey(businessId);
  const [bills, setBills] = useState<HeldBill[]>([]);
  const [panelOpen, setPanelOpen] = useState(false);
  const [note, setNote] = useState(recovered?.note ?? '');
  const [busy, setBusy] = useState(false);
  const working = useRef(false);
  const mounted = useRef(false);
  const billVersion = useRef(0);
  const [stockChecks, setStockChecks] = useState<Record<string, number | string>>({});
  const [priceChanges, setPriceChanges] = useState<Record<string, string>>({});
  const noteDetails = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    mounted.current = true;
    const refresh = async () => {
      try { const shelf = await readShelf(key); if (mounted.current) setBills(shelf.bills); }
      catch { if (mounted.current) toast.error('Held bills could not be loaded from the database.'); }
    };
    void refresh();
    window.addEventListener('focus', refresh);
    return () => { mounted.current = false; window.removeEventListener('focus', refresh); };
  }, [key, panelOpen]);

  function cartDraft(): CartDraft | null {
    return cart.length ? { items: cart.map(line => ({ ...line, unitPrice: effectiveUnitPrice(line.product, pricingMode) })), customer, pricingMode, invoiceDiscountPct: Number(invoiceDiscount) || 0, note } : null;
  }

  async function saveCart(value: CartDraft | null) {
    await changeWorkspace(['active-cart'], documents => {
      if (documents['active-cart'].revision !== cartRevision.current) throw new Error('Your cart changed in another window. Reopen POS before continuing.');
      return { 'active-cart': value };
    });
    cartRevision.current = workspaceRevision('active-cart');
  }

  useEffect(() => {
    if (working.current || checkoutOpen) return;
    const sequence = ++saveSequence.current;
    setDraftStatus('Saving draft…');
    void saveCart(cartDraft()).then(() => {
      if (mounted.current && sequence === saveSequence.current) setDraftStatus('Draft saved');
    }).catch(error => {
      if (mounted.current) {
        if (sequence === saveSequence.current) setDraftStatus('Draft not saved');
        toast.error(error instanceof Error ? error.message : 'The cart could not be saved.');
      }
    });
  }, [cart, customer, pricingMode, invoiceDiscount, note, checkoutOpen]);

  const barcodeRef = useRef<HTMLInputElement>(null);
  const customerRef = useRef<HTMLDivElement>(null);
  // Keyboard-wedge scanners send characters much faster than a human types.
  const scannerBufferRef = useRef('');
  const scannerLastKeyRef = useRef(0);
  const scanQueueRef = useRef<string[]>([]);
  const scanningRef = useRef(false);
  const submitBarcodeRef = useRef<(code: string) => void>(() => undefined);

  /* ---------------------------- focus behaviour --------------------------- */

  useEffect(() => {
    barcodeRef.current?.focus();
  }, []);

  function resetBill() {
    billVersion.current++;
    setStockChecks({});
    setPriceChanges({});
    setNote('');
    if (noteDetails.current) noteDetails.current.open = false;
    setCustomerOpen(false);
    setCart([]);
    setPricingMode('retail');
    setInvoiceDiscount('0');
    setCustomer(null);
    setCustomerQuery('');
    setBarcodeValue('');
    scanQueueRef.current = [];
    scannerBufferRef.current = '';
    barcodeRef.current?.focus();
  }

  // The "New Bill" button in the staff top bar resets an in-progress bill.
  useEffect(() => {
    window.addEventListener('billflow:new-bill', resetBill);
    return () => window.removeEventListener('billflow:new-bill', resetBill);
  }, []);

  useEffect(() => {
    function onGlobalKey(event: KeyboardEvent) {
      if (document.querySelector('[role="dialog"]') || working.current) return;
      if (event.key === 'F2') {
        event.preventDefault();
        window.requestAnimationFrame(() => barcodeRef.current?.focus());
        scannerBufferRef.current = '';
        return;
      }
      if (event.ctrlKey || event.metaKey || event.altKey || event.repeat) return;

      const target = event.target as HTMLElement | null;
      const isBarcode = target === barcodeRef.current;
      if (isBarcode || target?.closest('.pos-hold-note, input[type=number]')) {
        // Dedicated text fields keep ordinary typing. The barcode input handles its Enter suffix.
        scannerBufferRef.current = '';
        return;
      }

      const searchField = target instanceof HTMLInputElement && target.closest('.pos-search, .pos-customer__control');
      const now = performance.now();
      const fast = now - scannerLastKeyRef.current < 40;
      scannerLastKeyRef.current = now;

      if (event.key === 'Enter') {
        const buffered = scannerBufferRef.current.trim();
        scannerBufferRef.current = '';
        if (buffered.length >= 5 && fast) {
          // This was a scanner burst, not ordinary typing: consume the Enter so
          // it cannot submit a form or click a focused button.
          event.preventDefault();
          event.stopPropagation();
          const prefix = searchField && target.value.endsWith(buffered)
            ? target.value.slice(0, -buffered.length) : '';
          resetEditableValue(target, prefix);
          submitBarcodeRef.current(buffered);
          window.requestAnimationFrame(() => barcodeRef.current?.focus());
        }
        return;
      }

      if (event.key.length !== 1) return;
      if (fast) {
        scannerBufferRef.current += event.key;
        if (!searchField && scannerBufferRef.current.length >= 5) {
          // Once recognised as a scanner, swallow its characters and remove
          // any prefix that already landed in another field.
          event.preventDefault();
          resetEditableValue(target);
        }
      } else {
        scannerBufferRef.current = event.key;
      }
    }
    // Capture first: scanner data must be consumed before React/native handlers.
    window.addEventListener('keydown', onGlobalKey, true);
    return () => window.removeEventListener('keydown', onGlobalKey, true);
  }, []);

  useEffect(() => {
    function onDocClick(event: MouseEvent) {
      if (customerRef.current && !customerRef.current.contains(event.target as Node)) {
        setCustomerOpen(false);
      }
    }
    document.addEventListener('mousedown', onDocClick);
    return () => document.removeEventListener('mousedown', onDocClick);
  }, []);

  /* ------------------------------- loading -------------------------------- */

  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(searchInput.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  useEffect(() => {
    let active = true;
    setProductsLoading(true);
    (async () => {
      try {
        const result = await api.get<Paginated<Product>>('/products', {
          query: query || undefined,
          active_only: true,
          page: 1,
          page_size: query ? 40 : 20,
        });
        if (active) setProducts(result.items.filter((product) => product.is_active !== false));
      } catch {
        if (active) setProducts([]);
      } finally {
        if (active) setProductsLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [query]);

  useEffect(() => {
    (async () => {
      try {
        const result = await api.get<Paginated<Customer>>('/customers', { page_size: 200 });
        setCustomers(result.items.filter((customer) => customer.is_active !== false));
      } catch {
        // Customer picker simply stays empty; walk-in billing still works.
      }
    })();
  }, []);

  /* --------------------------------- cart --------------------------------- */

  const addToCart = useCallback((product: Product) => {
    setCart((previous) => {
      const existing = previous.find((line) => line.product.id === product.id);
      if (existing) {
        return previous.map((line) =>
          line.product.id === product.id ? { ...line, quantity: line.quantity + 1 } : line,
        );
      }
      return [...previous, { product, quantity: 1, discount_percent: 0 }];
    });
  }, []);

  // Process scans one at a time. A scanner can send the next barcode while the
  // previous lookup is still in flight; queuing prevents lost or interleaved
  // additions without ever reading stale React state.
  const processScanQueue = useCallback(async function processScanQueue() {
    if (scanningRef.current) return;
    const code = scanQueueRef.current.shift();
    if (!code) return;

    const version = billVersion.current;
    scanningRef.current = true;
    setScanning(true);
    try {
      const product = await api.get<Product>(
        `/products/barcode/${encodeURIComponent(code)}`,
      );
      if (version !== billVersion.current) return;
      addToCart(product);
      toast.success(`${product.name} added to bill`);
    } catch (error) {
      if (version !== billVersion.current) return;
      const notFound = error instanceof ApiError && error.status === 404;
      toast.error(
        notFound
          ? `No product found for barcode “${code}”`
          : error instanceof Error
            ? error.message
            : 'Barcode lookup failed',
      );
      // Keep a failed code available for correction, but never overwrite a
      // newer scan that may already be typing into the input.
      setBarcodeValue((current) => (current.trim() ? current : code));
    } finally {
      scanningRef.current = false;
      setScanning(false);
      if (scanQueueRef.current.length) {
        void processScanQueue();
      } else {
        window.requestAnimationFrame(() => barcodeRef.current?.focus());
      }
    }
  }, [addToCart, toast]);

  const submitBarcode = useCallback(
    (raw: string) => {
      const code = raw.trim();
      if (!code) return;
      scanQueueRef.current.push(code);
      // Clear synchronously with the Enter event so the next scan starts fresh.
      setBarcodeValue('');
      void processScanQueue();
    },
    [processScanQueue],
  );
  submitBarcodeRef.current = submitBarcode;

  function onBarcodeKeyDown(event: ReactKeyboardEvent<HTMLInputElement>) {
    if (event.key !== 'Enter' || event.repeat) return;
    event.preventDefault();
    event.stopPropagation();
    submitBarcode(event.currentTarget.value);
  }

  function changeQuantity(productId: string, next: number) {
    setCart((previous) =>
      previous
        .map((line) =>
          line.product.id === productId
            ? { ...line, quantity: Math.max(0, Math.floor(next) || 0) }
            : line,
        )
        .filter((line) => line.quantity > 0),
    );
  }

  function changeDiscount(productId: string, percent: number) {
    setCart((previous) =>
      previous.map((line) =>
        line.product.id === productId
          ? {
              ...line,
              discount_percent: Math.min(100, Math.max(0, percent || 0)),
            }
          : line,
      ),
    );
  }

  function selectCustomer(customer: Customer | null) {
    setCustomer(customer);
    setCustomerQuery(customer?.name ?? '');
    setCustomerOpen(false);
  }

  const filteredCustomers = useMemo(() => {
    const term = customerQuery.trim().toLowerCase();
    if (!term) return customers.slice(0, 30);
    return customers
      .filter((customer) =>
        [customer.name, customer.phone, customer.email]
          .some((value) => (value ?? '').toLowerCase().includes(term)),
      )
      .slice(0, 30);
  }, [customers, customerQuery]);

  const totals = useMemo(() => {
    let subtotal = 0;
    let itemDiscount = 0;
    let tax = 0;
    cart.forEach((line) => {
      const base = effectiveUnitPrice(line.product, pricingMode) * line.quantity;
      const discount = base * (line.discount_percent / 100);
      const taxable = base - discount;
      subtotal += base;
      itemDiscount += discount;
      if (chargeGst) tax += taxable * ((line.product.gst_rate || 0) / 100);
    });
    const afterTax = subtotal - itemDiscount + tax;
    const discount = afterTax * (Math.min(100, Math.max(0, Number(invoiceDiscount) || 0)) / 100);
    return {
      subtotal,
      itemDiscount,
      tax,
      invoiceDiscount: discount,
      total: afterTax - discount,
      units: cart.reduce((sum, line) => sum + line.quantity, 0),
    };
  }, [cart, invoiceDiscount, pricingMode, chargeGst]);

  const displaySnapshot = useMemo<DisplaySnapshot>(() => {
    const shop = {
      shop_name: business?.name || 'BillFlow',
      logo_url: business?.logo_url,
      currency,
    };
    if (displayReceipt) return { state: 'paid', data: { ...shop, ...displayReceipt } };
    if (checkoutOpen && displayPayment) return { state: 'payment_qr', data: { ...shop, ...displayPayment } };
    if (!cart.length) return { state: 'idle', data: shop };

    return {
      state: 'cart',
      data: {
        ...shop,
        items: cart.map(line => ({
          name: line.product.name,
          quantity: line.quantity,
          total: round2(effectiveUnitPrice(line.product, pricingMode) * line.quantity *
            (1 - line.discount_percent / 100)),
        })),
        item_count: totals.units,
        discount: round2(totals.itemDiscount + totals.invoiceDiscount),
        gst: round2(totals.tax),
        total: round2(totals.total),
      },
    };
  }, [business?.name, business?.logo_url, currency, displayReceipt, checkoutOpen, displayPayment, cart, totals, pricingMode]);
  const customerDisplay = useCustomerDisplay(displaySnapshot, businessId + ':' + user?.id);

  useEffect(() => {
    if (!displayReceipt) return;
    const timer = window.setTimeout(() => setDisplayReceipt(null), Math.max(0, displayReceipt.reset_at - Date.now()));
    return () => window.clearTimeout(timer);
  }, [displayReceipt]);

  function closeHeld() {
    if (working.current) return;
    setPanelOpen(false);
    window.requestAnimationFrame(() => barcodeRef.current?.focus());
  }

  async function checkStock(bill: Pick<HeldBill, 'items' | 'pricingMode'>, version: number) {
    await Promise.all(bill.items.map(async ({ product, unitPrice }) => {
      let stock: number | string;
      try {
        const current = await api.get<Product>('/products/' + encodeURIComponent(product.id));
        const currentPrice = effectiveUnitPrice(current, bill.pricingMode);
        if (version === billVersion.current && (currentPrice !== unitPrice ||
            (chargeGst && current.gst_rate !== product.gst_rate))) {
          const tax = chargeGst ? ' + ' + current.gst_rate + '% GST' : '';
          setPriceChanges(previous => ({ ...previous, [product.id]:
            'Catalogue pricing changed. Checkout uses ' + money(currentPrice, currency) + tax + ' per unit.' }));
        }
        if (!current.is_active) stock = 'This product is archived.';
        else if (current.track_inventory && !current.is_service) stock = current.stock;
        else return;
      } catch {
        stock = 'Current stock could not be verified.';
      }
      if (version === billVersion.current) setStockChecks(previous => ({ ...previous, [product.id]: stock }));
    }));
  }

  useEffect(() => { if (recovered?.items.length) void checkStock(recovered, billVersion.current); }, [recovered]);

  async function changeHeld(action: 'hold' | 'resume' | 'discard', id?: string, choice?: 'park' | 'discard') {
    if (working.current || checkoutOpen || scanningRef.current) return;
    if (action === 'hold' && !cart.length) return;
    if (action === 'resume' && cart.length && !choice) return;
    working.current = true;
    setBusy(true);
    try {
      if (action !== 'discard') await saveCart(cartDraft());
      const { bills: updated, result } = await editShelf(key, shelf => {
        if (!mounted.current) throw new Error('Register closed before the held bill could be changed.');
        let resumed: HeldBill | undefined;
        if (id) {
          const index = shelf.bills.findIndex(entry => entry.id === id);
          if (index < 0) throw new Error('Another register tab already removed this bill.');
          [resumed] = shelf.bills.splice(index, 1);
        }
        let label = '';
        if (action === 'hold' || choice === 'park') {
          label = customer?.name ?? ('Walk-in #' + shelf.nextWalkIn++);
          shelf.bills.unshift({
            id: crypto.randomUUID?.() ?? ('HOLD-' + Date.now() + '-' + Math.random().toString(36).slice(2)),
            createdAt: new Date().toISOString(), label, note: note.trim(), customer, pricingMode,
            items: cart.map(line => ({ ...line, unitPrice: effectiveUnitPrice(line.product, pricingMode) })),
            invoiceDiscountPct: Number(invoiceDiscount) || 0, grandTotal: totals.total,
          });
        }
        return { resumed, label };
      }, action === 'discard' ? undefined : result => action === 'resume' ? result.resumed ?? null : null);
      cartRevision.current = workspaceRevision('active-cart');
      setBills(updated);
      if (action === 'discard') return;
      resetBill();
      if (action === 'resume' && result.resumed) {
        const bill = result.resumed;
        setCart(bill.items);
        setPricingMode(bill.pricingMode);
        selectCustomer(bill.customer);
        setInvoiceDiscount(String(bill.invoiceDiscountPct));
        setNote(bill.note ?? '');
        void checkStock(bill, billVersion.current);
        setPanelOpen(false);
      }
      if (result.label) toast.success('Bill parked as ' + result.label);
      window.requestAnimationFrame(() => barcodeRef.current?.focus());
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not save held bills.');
    } finally {
      working.current = false;
      setBusy(false);
    }
  }

  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if (event.repeat || event.ctrlKey || event.altKey || event.metaKey || event.shiftKey ||
          checkoutOpen || working.current || scanningRef.current ||
          (!panelOpen && document.querySelector('[role="dialog"]'))) return;
      if (event.key === 'F6') {
        event.preventDefault();
        scannerBufferRef.current = '';
        if (panelOpen) closeHeld();
        else setPanelOpen(true);
      } else if (event.key === 'F4' && !panelOpen) {
        event.preventDefault();
        void changeHeld('hold');
      }
    }
    window.addEventListener('keydown', shortcut);
    return () => window.removeEventListener('keydown', shortcut);
  });

  // Opening checkout does not touch the database. The invoice, payment and
  // stock movements are created only when the cashier presses Complete Sale.
  async function openCheckout() {
    if (!cart.length) return;
    try { await saveCart(cartDraft()); setCheckoutOpen(true); }
    catch (error) { toast.error(error instanceof Error ? error.message : 'The cart could not be saved.'); }
  }

  async function onSaleComplete(result: PosCheckoutResponse) {
    try { await refreshWorkspace(); cartRevision.current = workspaceRevision('active-cart'); }
    catch { toast.error('Sale saved, but the register needs reopening before the next sale.'); }
    const paid = Number(result.invoice.paid_amount);
    if (paid > 0) setDisplayReceipt({
      amount_paid: paid,
      invoice_number: result.invoice.invoice_number,
      reset_at: Date.now() + 5000,
    });
    resetBill();
    toast.success('Sale completed');
    window.setTimeout(() => barcodeRef.current?.focus(), 0);
  }

  /* --------------------------------- render -------------------------------- */

  return (
    <div className="pos-page">
      {displayControl && createPortal(<CustomerDisplayPanel {...customerDisplay} />, displayControl)}
      <div className="pos-grid" ref={node => node?.toggleAttribute('inert', panelOpen || busy || checkoutOpen || shiftOpen)}>
        <section className="pos-left" aria-label="Product selection">
          <Card className="barcode-card" padded={false}>
            <div className="barcode-box">
              <div className="barcode-box__icon">
                <ScanBarcode size={26} strokeWidth={2} />
              </div>
              <div className="barcode-box__main">
                <label className="barcode-box__label" htmlFor="pos-barcode">
                  Scan barcode or type and press Enter
                </label>
                <div className="barcode-input-wrap">
                  <Barcode size={19} />
                  <input
                    id="pos-barcode"
                    ref={barcodeRef}
                    className="barcode-input"
                    value={barcodeValue}
                    onChange={(event) => setBarcodeValue(event.target.value)}
                    onKeyDown={onBarcodeKeyDown}
                    placeholder="Scan or enter product barcode…"
                    autoComplete="off"
                    autoCorrect="off"
                    spellCheck={false}
                    aria-label="Product barcode"
                  />
                  {scanning && <Loader label="" />}
                  {barcodeValue && !scanning && (
                    <button
                      type="button"
                      className="icon-btn"
                      aria-label="Clear barcode"
                      onClick={() => {
                        setBarcodeValue('');
                        barcodeRef.current?.focus();
                      }}
                    >
                      <X size={16} />
                    </button>
                  )}
                  <kbd>F2</kbd>
                </div>
              </div>
            </div>
          </Card>

          <Card className="pos-catalog" padded={false}>
            <div className="pos-catalog__head">
              <div>
                <h2>{query ? `Results for “${query}”` : 'Popular products'}</h2>
                <p>Click a product to add it to the current bill</p>
              </div>
              <div className="pos-search">
                <Search size={17} />
                <Input
                  value={searchInput}
                  onChange={(event) => setSearchInput(event.target.value)}
                  placeholder="Search products or barcode…"
                  aria-label="Search products"
                />
                {searchInput && (
                  <button
                    type="button"
                    className="icon-btn"
                    aria-label="Clear search"
                    onClick={() => setSearchInput('')}
                  >
                    <X size={15} />
                  </button>
                )}
              </div>
            </div>

            <div className="pos-catalog__body">
              {productsLoading && products.length === 0 ? (
                <Loader label="Loading products…" full />
              ) : products.length ? (
                <div className="product-grid">
                  {products.map((product) => {
                    const low = product.is_low_stock || product.stock <= (product.low_stock_threshold ?? 0);
                    return (
                      <button
                        type="button"
                        key={product.id}
                        className="product-tile"
                        onClick={() => {
                          addToCart(product);
                          toast.success(`${product.name} added to bill`);
                          barcodeRef.current?.focus();
                        }}
                      >
                        <span className="product-tile__icon"><Package size={19} /></span>
                        <span className="product-tile__name">{product.name}</span>
                        <span className="product-tile__meta">
                          {product.barcode || product.sku || 'No SKU'}
                        </span>
                        <span className="product-tile__bottom">
                          <strong>{money(effectiveUnitPrice(product, pricingMode), currency)}</strong>
                          {chargeGst && <small>{product.gst_rate}% GST</small>}
                        </span>
                        {pricingMode === 'wholesale' && (
                          <span className="wholesale-price">
                            Wholesale · {product.wholesale_discount_percent || 0}% off
                            <s>{money(product.price, currency)}</s>
                          </span>
                        )}
                        <span className="product-tile__stock">
                          {product.is_service ? 'Service' : `Stock: ${product.stock}`}
                          {low && !product.is_service && <Badge tone="warning" dot>Low</Badge>}
                        </span>
                      </button>
                    );
                  })}
                </div>
              ) : (
                <EmptyState
                  title={query ? 'No products found' : 'No products yet'}
                  description={
                    query
                      ? 'Try a different name or barcode.'
                      : 'Add products from the admin inventory to start billing.'
                  }
                  icon={<Package size={24} />}
                />
              )}
            </div>
          </Card>
        </section>

        <aside className="pos-cart" aria-label="Current bill">
          <div className="pos-cart__head">
            <div className="pos-cart__utility">
              <Button variant="secondary" size="sm" onClick={() => setShiftOpen(true)}>Cash register</Button>
            </div>
            <div>
              <h2>Current bill</h2>
              <p>{totals.units} item{totals.units === 1 ? '' : 's'} in cart · <span role="status">{draftStatus}</span></p>
            </div>
            <Button variant="secondary" size="sm" aria-haspopup="dialog" aria-keyshortcuts="F6"
              disabled={scanning || busy || checkoutOpen} onClick={() => { scannerBufferRef.current = ''; setPanelOpen(true); }}>
              Held Bills {bills.length > 0 && <span className="badge-brand">{bills.length}</span>}
            </Button>
            {cart.length > 0 && (
              <Button
                variant="ghost"
                size="sm"
                icon={<Trash2 size={14} />}
                onClick={() => { billVersion.current++; setStockChecks({}); setPriceChanges({}); setCart([]); setNote(''); }}
              >
                Clear
              </Button>
            )}
          </div>

          <div className="pricing-mode-row">
            <span className="pricing-mode-row__label">Pricing mode</span>
            <div className="pricing-mode-switch" role="tablist" aria-label="Pricing mode">
              <button
                type="button"
                role="tab"
                aria-selected={pricingMode === 'retail'}
                className={`pricing-mode-switch__btn ${pricingMode === 'retail' ? 'is-active' : ''}`}
                onClick={() => setPricingMode('retail')}
              >
                Retail
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={pricingMode === 'wholesale'}
                className={`pricing-mode-switch__btn ${pricingMode === 'wholesale' ? 'is-active' : ''}`}
                onClick={() => setPricingMode('wholesale')}
              >
                Wholesale
              </button>
            </div>
          </div>

          <div className="pos-customer" ref={customerRef}>
            <span className="pos-customer__label"><UserRound size={15} /> Customer</span>
            <div className="pos-customer__control">
              <Input
                value={customerQuery}
                placeholder="Search customer…"
                aria-label="Search customer"
                onFocus={() => setCustomerOpen(true)}
                onChange={(event) => {
                  setCustomerQuery(event.target.value);
                  setCustomerOpen(true);
                }}
              />
              <span className="pos-customer__selected">{customerName}</span>
            </div>
            {customerOpen && (
              <div className="pos-customer__menu" role="listbox">
                <button type="button" role="option" aria-selected={!customerId}
                  onClick={() => selectCustomer(null)}>
                  <UserRound size={15} /> Walk-in Customer
                  {!customerId && <CheckCircle2 size={15} className="pos-customer__check" />}
                </button>
                {filteredCustomers.map((customer) => (
                  <button
                    type="button"
                    role="option"
                    aria-selected={customerId === customer.id}
                    key={customer.id}
                    onClick={() => selectCustomer(customer)}
                  >
                    <span className="avatar avatar--sm">
                      {(customer.name || '?').charAt(0).toUpperCase()}
                    </span>
                    <span className="pos-customer__option">
                      <strong>{customer.name}</strong>
                      <small>{customer.phone || 'No phone'}</small>
                    </span>
                    {customerId === customer.id && (
                      <CheckCircle2 size={15} className="pos-customer__check" />
                    )}
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="pos-cart__lines">
            {cart.length === 0 ? (
              <EmptyState
                title="Your cart is empty"
                description="Scan a barcode or tap a product to begin."
                icon={<ShoppingBasket size={30} />}
              />
            ) : (
              cart.map((line) => {
                const available = stockChecks[line.product.id];
                const warning = typeof available === 'string' ? available :
                  available < line.quantity ? 'Only ' + available + ' in stock for ' + line.quantity + ' requested.' : '';
                const unitPrice = effectiveUnitPrice(line.product, pricingMode);
                const base = unitPrice * line.quantity;
                const discount = base * (line.discount_percent / 100);
                const lineTotal = (base - discount) * (1 + (chargeGst ? (line.product.gst_rate || 0) / 100 : 0));
                return (
                  <div className="cart-row" key={line.product.id}>
                    <div className="cart-row__top">
                      <div className="cart-row__name">
                        <strong>{line.product.name}</strong>
                        {priceChanges[line.product.id] && <span className="pos-stock-warning" role="status">{priceChanges[line.product.id]}</span>}
                        {warning && <span className="pos-stock-warning" role="status">{warning}</span>}
                        <small>
                          {money(unitPrice, currency)}{chargeGst && ` · ${line.product.gst_rate}% GST`}
                        </small>
                        {pricingMode === 'wholesale' && (
                          <small className="wholesale-price">
                            Wholesale price · {line.product.wholesale_discount_percent || 0}% off
                            <s>{money(line.product.price, currency)}</s>
                          </small>
                        )}
                      </div>
                      <button
                        type="button"
                        className="icon-btn icon-btn--danger"
                        aria-label={`Remove ${line.product.name}`}
                        onClick={() =>
                          setCart((previous) =>
                            previous.filter((entry) => entry.product.id !== line.product.id),
                          )
                        }
                      >
                        <Trash2 size={15} />
                      </button>
                    </div>
                    <div className="cart-row__controls">
                      <div className="qty-stepper">
                        <button
                          type="button"
                          aria-label="Decrease quantity"
                          onClick={() => changeQuantity(line.product.id, line.quantity - 1)}
                        >
                          <Minus size={14} />
                        </button>
                        <QuantityInput
                          quantity={line.quantity}
                          onChange={(quantity) => changeQuantity(line.product.id, quantity)}
                        />
                        <button
                          type="button"
                          aria-label="Increase quantity"
                          onClick={() => changeQuantity(line.product.id, line.quantity + 1)}
                        >
                          <Plus size={14} />
                        </button>
                      </div>
                      <label className="cart-row__discount">
                        Disc %
                        <input
                          type="number"
                          min="0"
                          max="100"
                          value={line.discount_percent}
                          aria-label="Discount percent"
                          onChange={(event) =>
                            changeDiscount(line.product.id, Number(event.target.value))
                          }
                        />
                      </label>
                      <strong className="cart-row__total">{money(lineTotal, currency)}</strong>
                    </div>
                  </div>
                );
              })
            )}
          </div>

          <div className="pos-totals">
            <div className="pos-totals__row"><span>Subtotal</span><strong>{money(totals.subtotal, currency)}</strong></div>
            <div className="pos-totals__row"><span>Item discounts</span><strong>− {money(totals.itemDiscount, currency)}</strong></div>
            {chargeGst && <div className="pos-totals__row"><span>GST</span><strong>{money(totals.tax, currency)}</strong></div>}
            <div className="pos-totals__row pos-totals__row--input">
              <label htmlFor="pos-invoice-discount">Invoice discount (%)</label>
              <input
                id="pos-invoice-discount"
                type="number"
                min="0"
                max="100"
                step="0.01"
                value={invoiceDiscount}
                onChange={(event) => setInvoiceDiscount(event.target.value)}
              />
              <strong>− {money(totals.invoiceDiscount, currency)}</strong>
            </div>
            <div className="pos-totals__row pos-totals__row--grand">
              <span>Grand total</span>
              <strong>{money(totals.total, currency)}</strong>
            </div>
            <div className="pos-totals__row pricing-mode-note">
              <span>Checkout pricing mode</span>
              <strong>{pricingModeLabel(pricingMode)}</strong>
            </div>
          </div>

          <div className="pos-cart__footer">
            {cart.length > 0 && <details className="pos-hold-note" ref={noteDetails}>
              <summary>{note || 'Add a hold note'}</summary>
              <Input aria-label="Hold note" value={note} maxLength={80} onChange={e => setNote(e.target.value)} />
            </details>}
            <div className="pos-hold-actions">
            <Button variant="secondary" disabled={!cart.length || scanning || busy} aria-keyshortcuts="F4"
              onClick={() => void changeHeld('hold')}>Hold Bill (F4)</Button>
            <Button
              size="lg"
              icon={<CheckCircle2 size={19} />}
              disabled={cart.length === 0}
              onClick={openCheckout}
            >
              Proceed to Payment · {money(totals.total, currency)}
            </Button>
            </div>
            <p className="pos-cart__hint">
              {pricingModeLabel(pricingMode)} pricing ·{' '}
              {cart.length === 0
                ? 'Add at least one item to continue to payment.'
                : 'UPI QR or cash — one step to complete the sale.'}
            </p>
          </div>
        </aside>
      </div>

      <HeldBillsPanel open={panelOpen} bills={bills} currency={currency} hasCart={!!cart.length} busy={busy}
        onClose={closeHeld} onResume={(id, choice) => void changeHeld('resume', id, choice)}
        onDiscard={id => void changeHeld('discard', id)} />
      <ShiftDrawer open={shiftOpen} currency={currency} onClose={() => {
        setShiftOpen(false); window.requestAnimationFrame(() => barcodeRef.current?.focus());
      }} />
      <CheckoutModal
        open={checkoutOpen}
        cart={cart}
        customerId={customerId}
        discountPercent={Number(invoiceDiscount) || 0}
        businessName={business?.name ?? 'BillFlow'}
        currency={currency}
        pricingMode={pricingMode}
        estimatedTotal={totals.total}
        cartRevision={cartRevision.current}
        onDisplayPayment={setDisplayPayment}
        onCancel={() => {
          setCheckoutOpen(false);
          window.requestAnimationFrame(() => barcodeRef.current?.focus());
        }}
        onCustomerAdded={(created) => setCustomers((previous) => [...previous, created])}
        onSaleComplete={onSaleComplete}
      />
    </div>
  );
}
