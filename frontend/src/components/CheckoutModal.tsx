import { useEffect, useId, useRef, useState } from 'react';
import { Banknote, CreditCard, Plus, QrCode } from 'lucide-react';
import { api } from '../api/client';
import { useAuth } from '../context/AuthContext';
import type {
  Customer, Paginated, PosCheckoutPayload, PosCheckoutResponse,
  PosQRResponse, PosQuoteRequest, PosQuoteResponse, PricingMode, Product,
} from '../types';
import type { DisplayPayment } from '../lib/customerDisplaySync';
import { Button, Field, Input, Loader, Modal, Select, money, todayInput } from './UI';
import { PostSaleInvoice } from './PostSaleInvoice';
import './CheckoutModal.css';

interface Props {
  open: boolean;
  cart: { product: Product; quantity: number; discount_percent: number }[];
  customerId: string | null;
  discountPercent: number;
  businessName: string;
  currency: string;
  pricingMode: PricingMode;
  estimatedTotal: number;
  cartRevision: number;
  onDisplayPayment?: (payment: DisplayPayment | null) => void;
  onCancel: () => void;
  onCustomerAdded?: (customer: Customer) => void;
  onSaleComplete: (result: PosCheckoutResponse) => void | Promise<void>;
}

const tabs = [
  { id: 'cash', label: 'Cash', icon: Banknote },
  { id: 'upi', label: 'UPI QR', icon: QrCode },
  { id: 'split', label: 'Split / Credit', icon: CreditCard },
] as const;
type Tab = typeof tabs[number]['id'];
const splitLegs = [
  { method: 'cash', label: 'Cash amount', fillLabel: 'Fill remaining into cash' },
  { method: 'upi', label: 'UPI amount', fillLabel: 'Fill remaining into UPI' },
] as const;
type SplitLeg = typeof splitLegs[number]['method'];
type SplitAmounts = Record<SplitLeg, string> & { lastEdited: SplitLeg };
const emptySplit: SplitAmounts = { cash: '', upi: '', lastEdited: 'cash' };

function toCents(value: string) {
  if (!value.trim()) return 0;
  if (!/^(?:\d+(?:\.\d{0,2})?|\.\d{1,2})$/.test(value)) return NaN;
  const cents = Math.round(Number(value) * 100);
  return Number.isSafeInteger(cents) ? cents : NaN;
}

function amountInput(paise: number) {
  return Number.isFinite(paise) ? (paise / 100).toFixed(2) : '';
}

function clampAmount(value: string, total: number) {
  return toCents(value) > total ? amountInput(total) : value;
}

function nextWeek() {
  const date = new Date();
  date.setDate(date.getDate() + 7);
  return [date.getFullYear(), date.getMonth() + 1, date.getDate()].map(value => String(value).padStart(2, '0')).join('-');
}

export function CheckoutModal({
  open, cart, customerId, discountPercent, businessName, currency,
  pricingMode, estimatedTotal, cartRevision, onDisplayPayment, onCancel, onCustomerAdded, onSaleComplete,
}: Props) {
  const { user } = useAuth();
  const [tab, setTab] = useState<Tab>('upi');
  const [prepared, setPrepared] = useState<{ invoiceNumber: string; quote: PosQuoteResponse }>();
  const [prepareError, setPrepareError] = useState('');
  const [retry, setRetry] = useState(0);
  const [qr, setQr] = useState<PosQRResponse>();
  const [qrError, setQrError] = useState('');
  const [splitAmounts, setSplitAmounts] = useState(emptySplit);
  const [khataEnabled, setKhataEnabled] = useState(false);
  const [cashTendered, setCashTendered] = useState('');
  const [upiRef, setUpiRef] = useState('');
  const [dueDate, setDueDate] = useState(nextWeek);
  const [overrideLimit, setOverrideLimit] = useState(false);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [selectedCustomerId, setSelectedCustomerId] = useState('');
  const [customerQuery, setCustomerQuery] = useState('');
  const [showQuickAdd, setShowQuickAdd] = useState(false);
  const [newName, setNewName] = useState('');
  const [newPhone, setNewPhone] = useState('');
  const [addingCustomer, setAddingCustomer] = useState(false);
  const [customerError, setCustomerError] = useState('');
  const [completing, setCompleting] = useState(false);
  const [submitError, setSubmitError] = useState('');
  const [result, setResult] = useState<PosCheckoutResponse>();
  const busy = useRef(false);
  const openVersion = useRef(0);
  const checkoutKey = useRef('');
  const bodyRef = useRef<HTMLDivElement>(null);
  const splitId = useId();

  const total = Math.round(Number(prepared?.quote.total_amount ?? estimatedTotal) * 100);
  const isSplit = tab === 'split';
  const showKhata = isSplit && khataEnabled;
  const splitValues = {
    cash: clampAmount(splitAmounts.cash, total),
    upi: clampAmount(splitAmounts.upi, total),
  };
  if (isSplit && !khataEnabled) {
    const edited = splitAmounts.lastEdited;
    const other = edited === 'cash' ? 'upi' : 'cash';
    splitValues[other] = amountInput(Math.max(0, total - toCents(splitValues[edited])));
  }
  const cash = tab === 'cash' ? total : isSplit ? toCents(splitValues.cash) : 0;
  const upi = tab === 'upi' ? total : isSplit ? toCents(splitValues.upi) : 0;
  const paid = cash + upi;
  const due = Math.max(0, total - paid);
  const tendered = cash > 0 && cashTendered ? toCents(cashTendered) : cash;
  const credit = showKhata && due > 0;
  const selectedCustomer = customers.find(entry => entry.id === selectedCustomerId);
  const namedCustomer = selectedCustomer && selectedCustomer.name.trim().toLowerCase() !== 'walk-in customer';
  const exceedsLimit = credit && namedCustomer && selectedCustomer.credit_limit != null &&
    Math.round(Number(selectedCustomer.outstanding_balance ?? 0) * 100) + due > Math.round(Number(selectedCustomer.credit_limit) * 100);
  const validAmounts = Number.isFinite(paid) && paid <= total && Number.isFinite(tendered) && tendered >= cash;
  const currentQr = qr && Math.round(Number(qr.amount) * 100) === upi ? qr : undefined;
  const format = (cents: number) => Number.isFinite(cents) ? money(cents / 100, currency) : '—';

  function cartRequest(): PosQuoteRequest {
    return {
      customer_id: customerId,
      items: cart.map(({ product, quantity, discount_percent }) => ({
        product_id: product.id, quantity, discount_percent,
      })),
      pricing_mode: pricingMode,
      discount_percent: discountPercent,
      transaction_ref: 'POS-' + checkoutKey.current.toUpperCase(),
    };
  }

  useEffect(() => {
    if (!open) return;
    openVersion.current++;
    checkoutKey.current = Array.from(crypto.getRandomValues(new Uint8Array(16)),
      byte => byte.toString(16).padStart(2, '0')).join('');
    setTab('upi');
    setResult(undefined);
    setPrepared(undefined);
    setQr(undefined);
    setQrError('');
    setSplitAmounts(emptySplit);
    setKhataEnabled(false);
    setCashTendered('');
    setUpiRef('');
    setDueDate(nextWeek());
    setOverrideLimit(false);
    setSelectedCustomerId(customerId ?? '');
    setCustomerQuery('');
    setCustomers([]);
    setShowQuickAdd(false);
    setNewName('');
    setNewPhone('');
    setCustomerError('');
    setSubmitError('');
    const focusFrame = window.requestAnimationFrame(() =>
      bodyRef.current?.closest('[role=dialog]')?.querySelector<HTMLElement>('[aria-label=Close]')?.focus(),
    );
    return () => { openVersion.current++; window.cancelAnimationFrame(focusFrame); };
  }, [open, customerId]);

  useEffect(() => {
    if (!open || result) return;
    let active = true;
    setPrepared(undefined);
    setPrepareError('');
    const body = cartRequest();
    void Promise.all([
      api.get<{ invoice_number: string }>('/pos/next-number'),
      api.post<PosQuoteResponse>('/pos/quote', body),
    ]).then(([preview, quote]) => {
      if (active) setPrepared({ invoiceNumber: preview.invoice_number, quote });
    }).catch(error => { if (active) setPrepareError(error.message || 'Checkout totals are unavailable.'); });
    return () => { active = false; };
  }, [open, cart, customerId, discountPercent, pricingMode, result, retry]);

  useEffect(() => {
    if (!open || !showKhata || !prepared || result) return;
    let active = true;
    const timer = window.setTimeout(async () => {
      try {
        const [list, current] = await Promise.all([
          api.get<Paginated<Customer>>('/customers', { query: customerQuery.trim() || undefined, page_size: 100 }),
          selectedCustomerId ? api.get<Customer>('/customers/' + selectedCustomerId).catch(() => null) : null,
        ]);
        if (!active) return;
        setCustomers(list.items.filter(entry => entry.is_active && entry.name.trim().toLowerCase() !== 'walk-in customer')
          .concat(current?.is_active && !list.items.some(entry => entry.id === current.id) ? [current] : []));
      } catch (error) {
        if (active) setCustomerError(error instanceof Error ? error.message : 'Could not load customers.');
      }
    }, customerQuery ? 220 : 0);
    return () => { active = false; window.clearTimeout(timer); };
  }, [open, showKhata, prepared, result, customerQuery, selectedCustomerId]);

  useEffect(() => {
    setQr(undefined);
    setQrError('');
    if (!open || result || !prepared || upi <= 0 || !validAmounts) return;
    let active = true;
    const body = cartRequest();
    const timer = window.setTimeout(async () => {
      try {
        const response = await api.post<PosQRResponse>('/pos/qr', { ...body, upi_amount: upi / 100 });
        if (!active) return;
        if (Math.round(Number(response.amount) * 100) !== upi) {
          setQrError('The QR amount changed. Reopen checkout to refresh the bill.');
        } else setQr(response);
      } catch (error) {
        if (active) setQrError(error instanceof Error ? error.message : 'UPI QR is unavailable.');
      }
    }, tab === 'split' ? 250 : 0);
    return () => { active = false; window.clearTimeout(timer); };
  }, [open, result, prepared, upi, validAmounts, tab, cart, customerId, discountPercent, pricingMode]);

  useEffect(() => {
    if (open && !result && prepared && validAmounts && upi > 0 && currentQr?.qr_matrix?.length) {
      onDisplayPayment?.({
        upi_uri: currentQr.upi_uri,
        qr_matrix: currentQr.qr_matrix,
        upi_amount: upi / 100,
        total: total / 100,
        invoice_number: prepared.invoiceNumber,
      });
    } else {
      onDisplayPayment?.(null);
    }
  }, [open, result, prepared, validAmounts, upi, currentQr, onDisplayPayment, total]);

  function switchTab(next: Tab) {
    setTab(next);
    setSubmitError('');
    setCashTendered('');
    setUpiRef('');
    setOverrideLimit(false);
  }

  function editSplit(method: SplitLeg, value: string) {
    setSplitAmounts(previous => ({ ...previous, [method]: clampAmount(value, total), lastEdited: method }));
    setSubmitError('');
  }

  function toggleKhata() {
    if (!khataEnabled) {
      // Keep the cashier's entry and release the auto-filled remainder.
      const edited = splitAmounts.lastEdited;
      setSplitAmounts({ ...emptySplit, [edited]: splitValues[edited], lastEdited: edited });
    }
    setKhataEnabled(!khataEnabled);
    setOverrideLimit(false);
    setSubmitError('');
  }

  async function quickAddCustomer() {
    if (!newName.trim() || !newPhone.trim()) {
      setCustomerError('Enter the customer’s name and phone.');
      return;
    }
    const version = openVersion.current;
    setAddingCustomer(true);
    setCustomerError('');
    try {
      const created = await api.post<Customer>('/customers', { name: newName.trim(), phone: newPhone.trim() });
      onCustomerAdded?.(created);
      if (version !== openVersion.current) return;
      setCustomers(previous => [...previous, created]);
      setSelectedCustomerId(created.id);
      setShowQuickAdd(false);
      setNewName('');
      setNewPhone('');
      setCustomerQuery('');
    } catch (error) {
      if (version === openVersion.current) setCustomerError(error instanceof Error ? error.message : 'Could not add customer.');
    } finally {
      setAddingCustomer(false);
    }
  }

  const canComplete = prepared && validAmounts &&
    (!credit || (namedCustomer && (!dueDate || dueDate >= todayInput()))) &&
    (!exceedsLimit || (user?.role === 'owner' && overrideLimit)) &&
    (upi === 0 || currentQr || (qrError && upiRef.trim())) && !completing;

  async function completeSale() {
    if (!canComplete || !prepared || busy.current) return;
    busy.current = true;
    setCompleting(true);
    setSubmitError('');
    const payments: NonNullable<PosCheckoutPayload['payments']> = [];
    if (cash > 0) payments.push({ method: 'cash', amount: cash / 100 });
    if (upi > 0) payments.push({ method: 'upi', amount: upi / 100, reference: upiRef.trim() || undefined });
    try {
      const response = await api.post<PosCheckoutResponse>('/pos/checkout', {
        ...cartRequest(),
        customer_id: (credit ? selectedCustomerId : selectedCustomerId || customerId) || null,
        payments, checkout_key: checkoutKey.current, cart_revision: cartRevision, expected_total: total / 100,
        allow_credit: credit,
        ...(credit && dueDate ? { due_date: dueDate } : {}),
        override_credit_limit: credit && user?.role === 'owner' && overrideLimit,
        ...(cash > 0 ? { cash_tendered: tendered / 100 } : {}),
      } satisfies PosCheckoutPayload);
      setResult(response);
      await onSaleComplete(response);
    } catch (error) {
      setSubmitError(error instanceof Error ? error.message : 'Could not complete the sale.');
    } finally {
      busy.current = false;
      setCompleting(false);
    }
  }

  return (
    <Modal open={open} onClose={completing ? () => undefined : onCancel}
      title={result ? 'Sale completed' : 'Checkout'} subtitle={result ? undefined : businessName}
      size={result ? 'xl' : 'md'}>
      {result ? <PostSaleInvoice result={result} currency={currency} onClose={onCancel} /> : (
        <div className="co-root" ref={bodyRef}>
          <div className="co-head">
            <div><span className="co-head__label">Invoice</span><strong className="co-head__invoice">{prepared?.invoiceNumber ?? '—'}</strong></div>
            <div className="co-head__total"><span className="co-head__label">Total payable</span><strong>{format(total)}</strong></div>
          </div>
          <div className="co-tabs" role="tablist" aria-label="Payment method">
            {tabs.map(({ id, label, icon: Icon }) => (
              <button key={id} type="button" role="tab" aria-selected={tab === id}
                className={`co-tab ${tab === id ? 'is-active' : ''}`} disabled={completing}
                onClick={() => switchTab(id)}><Icon size={16} aria-hidden="true" />{label}</button>
            ))}
          </div>
          {!prepared && (prepareError
            ? <div className="co-prepare-error"><p role="alert">{prepareError}</p><Button variant="secondary" onClick={() => setRetry(n => n + 1)}>Retry</Button></div>
            : <Loader label="Preparing checkout…" />)}
          {prepared && <>
            {isSplit && <>
              <div className="co-split-fields">
                {splitLegs.map(({ method, label, fillLabel }) => {
                  const inputId = `${splitId}-${method}`;
                  return <div className="field" key={method}>
                    <div className="co-amount-heading">
                      <label className="field__label" htmlFor={inputId}>{label}</label>
                      {due > 0 && <button type="button" className="co-fill-remaining" aria-label={fillLabel}
                        disabled={completing} onClick={() => {
                          editSplit(method, amountInput(toCents(splitValues[method]) + due));
                          document.getElementById(inputId)?.focus();
                        }}>
                        Fill remaining
                      </button>}
                    </div>
                    <Input id={inputId} inputMode="decimal" value={splitValues[method]} placeholder="0.00"
                      disabled={completing} onChange={event => editSplit(method, event.target.value)}
                      onFocus={event => { if (!khataEnabled && splitAmounts.lastEdited !== method) event.currentTarget.select(); }} />
                  </div>;
                })}
              </div>
              <button type="button" role="switch" aria-checked={khataEnabled} className="co-khata-switch"
                disabled={completing} onClick={toggleKhata}>
                <span className="co-khata-switch__track" aria-hidden="true" /> Leave balance on credit (Khata)
              </button>
            </>}
            {cash > 0 && <div className="co-tender">
              <Field label="Cash tendered" hint="Optional"><Input inputMode="decimal" value={cashTendered} placeholder={amountInput(cash)} onChange={e => setCashTendered(e.target.value)} /></Field>
              <span>Change <strong>{format(Math.max(0, tendered - cash))}</strong></span>
            </div>}
            {upi > 0 && validAmounts && <div className="co-qr">
              {currentQr ? <>
                <img src={currentQr.qr_data_url} alt="UPI payment QR code" />
                <p>Scan to pay <b>{format(upi)}</b> to {currentQr.upi_id}</p>
              </> : qrError ? <p className="co-warning" role="status">{qrError} Enter the UPI reference if you collected the payment separately.</p>
                : <Loader label="Preparing UPI QR…" />}
              <Field label="UPI reference" hint={qrError ? 'Required for a payment collected separately' : 'Optional'}>
                <Input value={upiRef} maxLength={100} onChange={e => setUpiRef(e.target.value)} />
              </Field>
            </div>}
            {isSplit && <dl className="co-summary" aria-label="Payment summary">
              <div><dt>Paid now</dt><dd>{format(paid)}</dd></div>
              <div><dt>Remaining balance (Khata)</dt><dd className={due > 0 ? 'co-due' : ''}>{format(due)}</dd></div>
            </dl>}
            {showKhata && <section className="co-credit" aria-label="Khata details">
              <div className="co-credit__head">
                <h3>Customer for credit</h3>
                <Button size="sm" variant="secondary" icon={<Plus size={14} />} onClick={() => setShowQuickAdd(value => !value)}>
                  {showQuickAdd ? 'Cancel quick add' : 'Quick add'}
                </Button>
              </div>
              {credit && !namedCustomer && <p className="co-muted">Select or add a named customer to leave a balance on this bill.</p>}
              {showQuickAdd ? <div className="co-quick-add">
                <Field label="New customer name"><Input value={newName} maxLength={200} onChange={e => setNewName(e.target.value)} /></Field>
                <Field label="New customer phone"><Input type="tel" maxLength={30} value={newPhone} onChange={e => setNewPhone(e.target.value)} /></Field>
                <Button size="sm" loading={addingCustomer} onClick={() => void quickAddCustomer()}>Add</Button>
              </div> : <div className="co-split-fields">
                <Field label="Search customers"><Input value={customerQuery} onChange={e => setCustomerQuery(e.target.value)} placeholder="Name or phone" /></Field>
                <Field label="Customer"><Select value={selectedCustomerId} onChange={e => { setSelectedCustomerId(e.target.value); setOverrideLimit(false); }}>
                  <option value="">Select customer</option>
                  {customers.map(entry => <option key={entry.id} value={entry.id}>{entry.name}{entry.phone ? ` · ${entry.phone}` : ''}</option>)}
                </Select></Field>
              </div>}
              {customerError && <p className="co-error" role="alert">{customerError}</p>}
              <Field label="Due date"><Input type="date" min={todayInput()} value={dueDate} onChange={e => setDueDate(e.target.value)} /></Field>
              {exceedsLimit &&
                <div className="co-warning">
                  <p>This sale exceeds the customer’s {money(Number(selectedCustomer.credit_limit), currency)} credit limit.</p>
                  {user?.role === 'owner' && <label className="co-check">
                    <input type="checkbox" checked={overrideLimit} onChange={e => setOverrideLimit(e.target.checked)} /> Override credit limit for this sale
                  </label>}
                </div>}
            </section>}
            {!validAmounts && <p className="co-error" role="alert">
              {!Number.isFinite(paid) || !Number.isFinite(tendered) ? 'Enter valid amounts with up to two decimal places.'
                : paid > total ? 'Payments cannot exceed the bill total.' : 'Cash tendered must cover the cash payment.'}
            </p>}
            {submitError && <p className="co-error" role="alert">{submitError}</p>}
          </>}
          <div className="co-actions">
            <Button variant="secondary" disabled={completing} onClick={onCancel}>Cancel</Button>
            <Button disabled={!canComplete} loading={completing} onClick={() => void completeSale()}>
              {credit ? `Complete Sale — ${format(due)} on Credit` : 'Complete Sale — Paid'}
            </Button>
          </div>
        </div>
      )}
    </Modal>
  );
}
