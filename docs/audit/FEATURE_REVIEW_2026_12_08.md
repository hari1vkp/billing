# BillFlow feature and bug review — 8 December 2026

Reviewed `main` at `d9928ae7b4c854dedfc36b3980b0e971bcf3222a` against the
README, current React/FastAPI implementation, data models, existing audit reports
and automated checks. This is a repository review, not a claim that every UI,
printer or production deployment has been exercised. No business requirements
were supplied, so the items below are candidate improvements to prioritize.

## Already implemented

POS/barcode scanning, retail/wholesale pricing, GST registration and tax totals,
split payments, customer credit limits and collections, held bills and durable
carts, stock movements, imports/OCR, barcode labels, customers, supplier reminders
and purchase conversion, staff payouts/register shifts, sales analytics/CSV,
owner-authorized returns/exchanges/credit notes, invoice PDFs, automatic local
backups, offline recovery and the managed offline desktop backend are present.
The older `REPORT.md` is a historical snapshot; many of its findings have since
been addressed. These existing features should not be rebuilt as missing work.

## Missing or incomplete features

| # | Candidate | Current evidence and gap | Suggested priority |
|---|---|---|---|
| 1 | Purchase costs, inventory valuation and profit | `frontend/src/pages/ImportProducts.tsx` and `backend/app/services/import_service.py` accept/parse `cost_price`, but `models/product.py` and `schemas/product.py` have no persistent cost field, and import commit does not save it. Invoice items have no cost snapshot. `analytics_service.build_overview` deliberately returns unknown profit when costs are unavailable. Persist cost, define valuation, snapshot cost at sale/return, and add margin reports. Historical profit cannot be reconstructed reliably from current selling prices. | High |
| 2 | Supplier bills and payables | `models/supplier.py` records supplier contacts, reminder lists, purchases and purchase items. It has no supplier bill/payment ledger, due dates or payable balances. Add vendor settlements, purchase returns/debit notes and outstanding reports. Purchase conversion itself already exists. | High |
| 3 | General expenses and profit-and-loss reports | `api/staff_expenses.py` covers salary/advance/allowance/bonus/reimbursement payouts. `models/cash_shift.py` supports cash movements, but there is no categorized operating-expense ledger for rent, utilities and other business costs, or combined P&L report. | High, after cost tracking |
| 4 | Detailed GST reporting and integrations | `core/gst.py`, `models/invoice.py` and `invoice_service.py` support GSTIN, registration type and saved tax totals. No place-of-supply tax component model (CGST/SGST/IGST), GSTR export, e-invoice IRN or e-way-bill integration was found. Scope this with the business's actual tax requirements before implementation. | High if required by the business |
| 5 | Payment-provider setup and reconciliation | UPI QR/manual confirmation and a generic HMAC webhook exist. `models/business.py` has UPI identity fields, while `api/webhooks.py` uses a global webhook secret. No per-business provider account, provider transaction identifier, bank reconciliation or provider-specific adapter was found. Add a chosen provider integration rather than assuming QR display verifies money received. | High for hosted payments |
| 6 | Recurring invoices, estimates and automatic reminders | `models/invoice.py` supports draft/unpaid/partial/paid/cancelled invoices and due dates. No quotation/estimate lifecycle, recurring billing schedule or delivery/retry worker for overdue email/SMS/WhatsApp reminders was found. Current manual sharing and supplier reminder lists do not provide these automations. | Medium |
| 7 | Advanced inventory | `models/product.py` holds one stock balance per product. There are no batch/lot, expiry, serial number, variant or warehouse/location stock entities, nor inter-location transfers. Choose the subset the business needs. | Medium; industry dependent |
| 8 | Desktop/cloud transfer and synchronization | Desktop SQLite and hosted PostgreSQL exist independently. README and `IMPLEMENTATION.md` explicitly state there is no hosted-data synchronization or general hosted-workspace transfer. An explicit verified snapshot transfer is a smaller first step than conflict-resolving live sync. | Medium; depends on device needs |
| 9 | Fine-grained staff permissions | `models/user.py` and `core/deps.py` implement owner/staff roles. No permission matrix exists for separate inventory, price-change, discount, collection, export or reporting rights. Add explicit backend permissions alongside UI controls. | Medium |
| 10 | Encrypted and off-site backups | `services/backup_service.py` creates verified local SQLite snapshots with retention. `RELEASE_1_1.md` explicitly documents that backups are unencrypted. No encryption/key recovery or managed off-site destination is implemented. Automatic local backups already exist. | Medium |

Suggested first implementation: **#1 cost/profit**, then **#2 supplier payables**,
then **#3 operating expenses**. GST or cloud access requirements may change this
order. New feature implementation awaits the user's selection.

## Bugs fixed in this change

- **Webhook settlement:** a signed event for 1 could confirm a pending payment
  of 100 when matched by reference. Success now requires a valid exact amount.
  All supplied identifiers must agree. Duplicate references, split legs and
  shared invoice numbers across businesses are either uniquely matched or
  recorded as ambiguous without changing any payment. Invalid signatures are
  checked even on event replay.
- **Malformed webhook bodies:** arrays/non-object `data` previously reached
  dictionary access and caused server errors; the endpoint now returns 400.
- **Public payment links:** missing/cancelled links raised a different service's
  `NotFoundError` than the route caught, returning 500. They now return 404.
- **Invoice QR metadata:** a paid invoice with balance zero advertised the
  original total even though its URI encoded zero. Metadata now uses the balance.
- **Analytics consistency:** low-stock counts now use the same active, tracked,
  non-service inventory filter as the overview/search. Draft invoices no longer
  contribute to top products, and draft/cancelled invoices no longer make
  customers active. Inactive customers are excluded from the active count.
- **Archived-product sales:** barcode lookup and server quote/invoice building
  accepted archived products. They now reject them for new sales. Product reads
  and historical invoices remain available. Sales pickers request active
  products before pagination, preventing archived rows from hiding sellable
  products on the first page. Management lists still include archived products.
- **Hosted production secrets:** `DEBUG=false` previously accepted the shipped
  development JWT/webhook secrets. Settings now reject those and blank values.
  Local development remains available with `DEBUG=true`; desktop startup already
  generates its own private secrets. README and `.env.example` document this.

No historical financial data or schema migration was changed.

## Verification

Final checks on 8 December 2026:

- `PYTHONPATH=backend backend/.venv/bin/python -m unittest discover -s backend/tests -v`:
  **159 tests passed** in 85.884 seconds, including **16 new regression tests**
  in `backend/tests/test_review_regressions.py` and existing real isolated
  desktop API process, return, backup and recovery scenarios.
- `npm --prefix frontend run build`: TypeScript check and Vite production build passed.
- From the repository root, `node scripts/test_workspace.cjs`,
  `node scripts/test_onboarding_logo.cjs` and `node scripts/test_api_session.cjs`:
  all passed.
- `git diff --check`: passed.

The new regression suite was first run against the original implementation to
reproduce webhook settlement/matching, public-link, QR, analytics and production
configuration failures. The final suite also covers malformed payloads and
archived-product sales/pagination. Tests use disposable data; no production
database or bank service was modified. API and desktop process checks require
local sockets and were run outside the command sandbox's network restriction.

Not covered by this review: a running PostgreSQL deployment, native installer
builds/Windows runtime, physical printers, physical power loss, or a live bank
provider. Existing hardware/installation acceptance gates in `RELEASE_1_1.md`
remain separate from missing software features.
