import { useEffect, useRef, useState } from "react";
import { api, downloadFile } from "../api/client";
import { Button, Field, Input, Modal, Select, money, useToast } from "./UI";
import type { Invoice, Product, Paginated } from "../types";
interface Note {
  id: string;
  number: string;
  total: number;
  tax: number;
  available: number;
  settled: number;
  reason: string;
  items: { invoice_item_id: string; quantity: number }[];
}
export function InvoiceReturns({
  invoice,
  currency,
  onChanged,
}: {
  invoice: Invoice;
  currency: string;
  onChanged: () => void | Promise<void>;
}) {
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [notes, setNotes] = useState<Note[]>([]);
  const [quantities, setQuantities] = useState<Record<string, string>>({});
  const [restock, setRestock] = useState<Record<string, boolean>>({});
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState("");
  const [amount, setAmount] = useState("");
  const [method, setMethod] = useState("cash");
  const [leaveCredit, setLeaveCredit] = useState(false);
  const [quote, setQuote] = useState<number | null>(null);
  const [differenceMethod, setDifferenceMethod] = useState("cash");
  const [productQuery, setProductQuery] = useState("");
  const [products, setProducts] = useState<Product[]>([]);
  const [replacement, setReplacement] = useState<
    { product_id: string; quantity: string }[]
  >([{ product_id: "", quantity: "1" }]);
  const key = useRef(crypto.randomUUID());
  const settlementKey = useRef(crypto.randomUUID());
  async function load() {
    setNotes(await api.get<Note[]>(`/invoices/${invoice.id}/credit-notes`));
  }
  useEffect(() => {
    if (open) void load().catch((e) => setError(String(e)));
  }, [open, invoice.id]);
  useEffect(() => {
    let active = true;
    if (method === "exchange")
      void api
        .get<Paginated<Product>>("/products", {
          page_size: 200,
          active_only: true,
          query: productQuery,
        })
        .then((r) => {
          if (active) setProducts(r.items);
        })
        .catch((e) => setError(String(e)));
    return () => {
      active = false;
    };
  }, [method, productQuery]);
  useEffect(() => {
    let active = true;
    setQuote(null);
    if (
      method !== "exchange" ||
      replacement.some((i) => !i.product_id || Number(i.quantity) <= 0)
    )
      return;
    const timer = setTimeout(() => {
      void api
        .post<{ total_amount: number }>("/pos/quote", {
          items: replacement.map((i) => ({
            product_id: i.product_id,
            quantity: Number(i.quantity),
          })),
        })
        .then((r) => {
          if (active) setQuote(Number(r.total_amount));
        })
        .catch((e) => {
          if (active) setError(String(e));
        });
    }, 200);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [method, replacement]);
  async function create() {
    setBusy(true);
    setError("");
    try {
      await api.post(`/invoices/${invoice.id}/returns`, {
        request_key: key.current,
        reason,
        items: invoice.items
          .filter((i) => Number(quantities[i.id]) > 0)
          .map((i) => ({
            invoice_item_id: i.id,
            quantity: Number(quantities[i.id]),
            restock: restock[i.id] !== false,
          })),
      });
      key.current = crypto.randomUUID();
      setQuantities({});
      setReason("");
      await load();
      await onChanged();
      toast.success(
        "Credit note issued. Choose a refund or exchange below if money is available.",
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  async function settle() {
    setBusy(true);
    setError("");
    try {
      const result = await api.post<{ replacement_invoice_id: string | null }>(
        `/credit-notes/${selected}/settle`,
        {
          request_key: settlementKey.current,
          amount: Number(amount),
          method,
          ...(method === "exchange"
            ? {
                replacement_expected_total: quote,
                allow_credit: leaveCredit,
                replacement_payments:
                  !leaveCredit && quote !== null && quote > Number(amount)
                    ? [
                        {
                          method: differenceMethod,
                          amount:
                            Math.round((quote - Number(amount)) * 100) / 100,
                        },
                      ]
                    : [],
                replacement: {
                  items: replacement.map((i) => ({
                    product_id: i.product_id,
                    quantity: Number(i.quantity),
                  })),
                },
              }
            : {}),
        },
      );
      settlementKey.current = crypto.randomUUID();
      await load();
      await onChanged();
      setAmount("");
      setSelected("");
      setReplacement([{ product_id: "", quantity: "1" }]);
      setLeaveCredit(false);
      // The settled note's quote is stale, so leaving the dialog open invites a failed second click.
      setOpen(false);
      toast.success(
        result.replacement_invoice_id
          ? "Exchange invoice saved."
          : "Refund recorded. Record the actual cash handover or bank transfer separately.",
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <Button variant="secondary" size="sm" onClick={() => setOpen(true)}>
        Returns / credit notes
      </Button>
      <Modal
        open={open}
        title={`Returns · ${invoice.invoice_number}`}
        onClose={() => {
          if (!busy) setOpen(false);
        }}
      >
        {error && (
          <p role="alert" className="alert alert--error">
            {error}
          </p>
        )}
        <p>
          Credit uses the original sale amounts. Returning unpaid goods reduces
          the balance before any money becomes refundable. Only choose restock
          for goods actually received and fit to sell.
        </p>
        {invoice.status !== "draft" && invoice.status !== "cancelled" && (
          <fieldset disabled={busy}>
            {invoice.items.map((item) => {
              const returned = notes
                .flatMap((n) => n.items)
                .filter((i) => i.invoice_item_id === item.id)
                .reduce((v, i) => v + Number(i.quantity), 0);
              return (
                <div key={item.id} className="form-grid">
                  <Field
                    label={`${item.description} · sold ${item.quantity}, returned ${returned}`}
                  >
                    <Input
                      type="number"
                      min="0"
                      step="0.001"
                      max={Number(item.quantity) - returned}
                      value={quantities[item.id] ?? ""}
                      onChange={(e) =>
                        setQuantities({
                          ...quantities,
                          [item.id]: e.target.value,
                        })
                      }
                    />
                  </Field>
                  <label>
                    <input
                      type="checkbox"
                      checked={restock[item.id] !== false}
                      onChange={(e) =>
                        setRestock({ ...restock, [item.id]: e.target.checked })
                      }
                    />{" "}
                    Restock received goods
                  </label>
                </div>
              );
            })}
            <Field label="Return reason">
              <Input
                value={reason}
                maxLength={1000}
                onChange={(e) => setReason(e.target.value)}
              />
            </Field>
            <Button
              disabled={
                !reason.trim() ||
                !Object.values(quantities).some((v) => Number(v) > 0)
              }
              onClick={() => void create()}
            >
              Issue credit note
            </Button>
          </fieldset>
        )}
        <h3>Credit notes</h3>
        {notes.map((n) => (
          <div key={n.id}>
            <strong>{n.number}</strong>
            <p>
              {n.reason} · credit {money(Number(n.total), currency)} · available{" "}
              {money(Number(n.available), currency)}
            </p>
            <Button
              variant="secondary"
              onClick={() =>
                void downloadFile(
                  `/credit-notes/${n.id}/pdf`,
                  n.number + ".pdf",
                ).catch((e) => setError(String(e)))
              }
            >
              Save credit note PDF
            </Button>
            {Number(n.available) > 0 && (
              <Button
                onClick={() => {
                  setLeaveCredit(false);
                  setMethod("cash");
                  setSelected(n.id);
                  setAmount(String(n.available));
                  settlementKey.current = crypto.randomUUID();
                }}
              >
                Refund / exchange
              </Button>
            )}
            {Number(n.available) === 0 && (
              <Button
                variant="secondary"
                onClick={() => {
                  setSelected(n.id);
                  setAmount("0");
                  setMethod("exchange");
                  setLeaveCredit(true);
                  settlementKey.current = crypto.randomUUID();
                }}
              >
                Exchange on customer credit
              </Button>
            )}
          </div>
        ))}
        {selected && (
          <fieldset disabled={busy}>
            <h3>Settle available credit</h3>
            <Field label="Amount">
              <Input
                type="number"
                min="0.01"
                step="0.01"
                value={amount}
                onChange={(e) => setAmount(e.target.value)}
              />
            </Field>
            <Field label="Method">
              <Select
                value={method}
                onChange={(e) => setMethod(e.target.value)}
              >
                <option value="cash">Cash refund (open shift required)</option>
                <option value="upi">UPI refund — recorded manually</option>
                <option value="bank_transfer">
                  Bank transfer — recorded manually
                </option>
                <option value="exchange">Replacement goods</option>
              </Select>
            </Field>
            {method === "exchange" && (
              <>
                <Field label="Search replacement products">
                  <Input
                    value={productQuery}
                    onChange={(e) => setProductQuery(e.target.value)}
                  />
                </Field>
                <p>
                  Replacement total:{" "}
                  {quote === null
                    ? "Choose replacement items"
                    : money(quote, currency)}{" "}
                  · Additional payment:{" "}
                  {quote === null
                    ? "—"
                    : money(Math.max(0, quote - Number(amount)), currency)}
                </p>
                <Field label="Collect additional payment by">
                  <Select
                    value={differenceMethod}
                    onChange={(e) => setDifferenceMethod(e.target.value)}
                  >
                    <option value="cash">Cash — confirmed manually</option>
                    <option value="upi">UPI — confirmed manually</option>
                  </Select>
                </Field>
                <label>
                  <input
                    type="checkbox"
                    checked={leaveCredit}
                    onChange={(e) => setLeaveCredit(e.target.checked)}
                  />{" "}
                  Leave the unpaid difference on this customer’s credit (named
                  customer and credit limit required)
                </label>
                {replacement.map((line, index) => (
                  <div key={index} className="form-grid">
                    <Select
                      value={line.product_id}
                      onChange={(e) =>
                        setReplacement(
                          replacement.map((x, i) =>
                            i === index
                              ? { ...x, product_id: e.target.value }
                              : x,
                          ),
                        )
                      }
                    >
                      <option value="">Choose replacement</option>
                      {products.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name}
                        </option>
                      ))}
                    </Select>
                    <Input
                      aria-label="Replacement quantity"
                      type="number"
                      min="0.001"
                      step="0.001"
                      value={line.quantity}
                      onChange={(e) =>
                        setReplacement(
                          replacement.map((x, i) =>
                            i === index
                              ? { ...x, quantity: e.target.value }
                              : x,
                          ),
                        )
                      }
                    />
                  </div>
                ))}
                <Button
                  variant="secondary"
                  onClick={() =>
                    setReplacement([
                      ...replacement,
                      { product_id: "", quantity: "1" },
                    ])
                  }
                >
                  Add replacement item
                </Button>
                <p>
                  Credit cannot exceed the replacement invoice total. Collect
                  the quoted difference to complete the exchange. Unused credit
                  can be refunded separately.
                </p>
              </>
            )}
            <Button
              disabled={
                (method !== "exchange"
                  ? Number(amount) <= 0
                  : Number(amount) < 0) ||
                (method === "exchange" &&
                  (quote === null || Number(amount) > quote))
              }
              onClick={() => void settle()}
            >
              Record {method === "exchange" ? "exchange" : "refund"}
            </Button>
          </fieldset>
        )}
      </Modal>
    </>
  );
}
