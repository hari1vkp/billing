# BillFlow audit and desktop conversion proposal

Historical pre-implementation snapshot. See [implementation results](IMPLEMENTATION.md) for the approved conversion and current verification status.

Date: 2026-11-29. Status: **pre-implementation review / architectural approval required**.

This is the audit and proposal milestone, not a completed conversion. No application source, production database, dependency manifest, historical migration, or feature has been changed. The original worktree was clean. The repository contains 351 tracked files; `repository-inventory.json` indexes 268 tracked text source/config/documentation files with Python imports, symbols and API decorators, TypeScript imports and Rust symbols. Binary assets and lockfiles were inventoried as paths, not interpreted as source. Source review and automated checks do not prove every UI workflow works.

## Main decision

Keep React and Tauri 2. Package the existing Python application as a private, automatically managed local sidecar using SQLite. Keep Python as the single business-logic implementation for desktop and web. Do not connect the UI to the incomplete Rust business implementation or introduce Electron.

The current desktop shell is not a standalone offline application. It starts a local SQLite database but routes normal UI calls to FastAPI at `127.0.0.1:8000`, without launching that service. FastAPI defaults to PostgreSQL on port 5433. Backing up the native SQLite file does not back up the invoices shown by the UI.

## Current architecture

```mermaid
flowchart TD
  U[Owner or cashier] --> R[React / BrowserRouter / AuthProvider]
  R --> C[api/client.ts / JWT refresh / fetch]
  C --> F[FastAPI REST /api/v1]
  F --> A[Authentication and tenant authorization]
  A --> S[Python services and repositories]
  S --> P[(PostgreSQL: actual UI business data)]
  S --> PDF[ReportLab PDF / local QR generation / CSV]
  PDF --> R
  R --> W[Browser download / iframe printing]
  R --> T[Tauri native invoke helpers]
  T --> Q[(Separate SQLite / Rust shared library)]
  T --> N[Save dialog / backup / OS file opening]
  F --> D[Ephemeral display hub / WebSocket]
  D --> CD[Customer screen]
  R --> BC[BroadcastChannel same-origin customer screen]
  F -. optional .-> G[Google OAuth / Open Food Facts]
  R -. optional .-> E[Google script / AI sites / WhatsApp]
  M[Separate Product Discovery MCP server] -.-> CAT[External product catalogues]
```

### Entry points and module connections

| Area | Entry points and responsibilities |
|---|---|
| React | `main.tsx` initializes theme, BrowserRouter, ToastProvider, AuthProvider; `App.tsx` registers public, owner and staff routes. |
| Authentication | Login/register/setup/welcome → AuthContext → auth API → auth_service/security → businesses, users, refresh_tokens, google_identities. Owner guard exists in UI and selected backend routes. Startup profile fetch requires backend availability. |
| Sales | POS + CheckoutModal → quote/QR/checkout APIs → pos_service → invoice/payment/inventory/shift/audit services. Billing manages invoice listing, drafts, edits, status, PDF and QR. PostSaleInvoice renders thermal/A4 receipts. |
| Inventory | Inventory embeds Products, ImportProducts, AICatalogue and BarcodeStickerStudio. Product API/repository and inventory_service manage products and movements. Imports parse CSV/XLSX/OCR before committing; stickers use local ReportLab barcodes. These embedded components are active, despite not being top-level routes. |
| CRM/credit | Customers + KhataLedger + RecordPaymentModal → customer/payment APIs → customer_service/payment_service. Customer limits, FIFO settlement, interactions and outstanding balances must survive conversion. |
| Suppliers | Suppliers → supplier APIs/service → suppliers, linked products, reminder lists/items, visits, purchases/items → inventory movements. Preserve purchase conversion and its history. |
| Staff/cash | Staff, payroll components, ShiftDrawer → business users, staff_expenses and shifts APIs → users, staff_payouts, cash_shifts and cash_movements. |
| Reporting | Dashboard, Analytics, Payments and Activity → analytics/payment/activity APIs → service aggregates and repositories → business-scoped DB rows. CSV generation is local server work. |
| Preferences | Settings/onboarding → business API and local browser preferences. Native backend settings live separately in settings.json; native backup wrappers have no Settings UI caller. |
| Display | POS display hooks use BroadcastChannel locally, plus paired server display sessions/push/status and root WebSocket endpoint. Pairing/session state is ephemeral. Phone/LAN display requires reachable hosting; it is not cloud synchronization. |
| Native | `src-tauri/src/main.rs` → lib.rs → database bootstrap/config and ten registered commands. Native imports call shared Rust services; exports use save dialogs. No local API sidecar lifecycle exists. |
| Shared Rust | SQLite schema/repositories/auth/billing/payments/inventory/reports/seed/imports. Used by native commands and earlier egui prototype, not by the React sales API. Different schema and calculation behavior from Python. |
| Other | `desktop/` is an earlier egui implementation excluded from workspace members; `mcp-server/` is a separate external catalogue tool; `videos/` contains marketing projects. Neither is necessary to launch the primary UI. Do not delete these without approval. |
| Builds | Root npm scripts delegate Vite frontend build; Cargo workspace contains shared and src-tauri. Linux and Windows scripts stage native installers. Docker compose is a separate web development deployment with PostgreSQL. |

### Data model

Python registers 23 tables. Every business record must retain its tenant association; dependent item rows inherit scope through their parent.

```mermaid
erDiagram
  businesses ||--o{ users : employs
  users ||--o{ refresh_tokens : authenticates
  users ||--o{ google_identities : links
  businesses ||--o{ customers : owns
  businesses ||--o{ products : owns
  customers ||--o{ customer_interactions : records
  customers ||--o{ invoices : receives
  invoices ||--o{ invoice_items : contains
  products o|--o{ invoice_items : references
  invoices ||--o{ payments : settles
  products o|--o{ stock_movements : tracks
  businesses ||--o{ activity_logs : audits
  users ||--o{ cash_shifts : operates
  cash_shifts ||--o{ cash_movements : records
  users ||--o{ staff_payouts : receives
  businesses ||--o{ suppliers : owns
  suppliers ||--o{ supplier_products : links
  products o|--o{ supplier_products : references
  suppliers ||--o{ purchase_reminder_lists : schedules
  purchase_reminder_lists ||--o{ purchase_reminder_items : contains
  suppliers ||--o{ supplier_visits : records
  suppliers ||--o{ supplier_purchases : supplies
  supplier_purchases ||--o{ supplier_purchase_items : contains
```

`webhook_events` is a separate provider/event-id idempotency ledger. Purchases optionally reference a reminder list; reminder and purchase items reference products. Invoice/user/audit/payment models carry additional actor references, omitted from this overview for readability. See inventory and ORM models for exact fields and FK policies.

### Critical sale flow

1. POS sends product IDs/barcodes, quantities, pricing mode and discounts. Python resolves products within the current business and derives authoritative retail/wholesale prices.
2. `_build_items` calculates base, item discount, taxable value, GST and line total using Decimal intermediates, rounding each monetary stage to two places. `recalculate` applies invoice discount after tax. Historical GST registration/type/GSTIN values are snapshotted. This documents current behavior, not a tax-law certification.
3. Checkout locks the business, reuses an existing checkout UUID when present, checks expected total and validates payment legs, credit permission, named customer, due date and credit limit. Owner-only override is enforced in the service.
4. Invoice number allocation locks the business sequence; `(business_id, invoice_number)` is unique. Invoice, items, confirmed payment legs, stock movement, cash movement and activity are written in the request transaction. `get_db` commits on success and rolls back failures.
5. Stock deduction is guarded at invoice level, including zero-payment credit sales; later split payments should not repeat it. Manual or verified-webhook confirmation is distinct from customer-submitted payment declarations.
6. Response returns invoice, payments and receipt. History is paginated; PDF is generated by ReportLab; printing uses an iframe in the sale screen. Completed stock-adjusted sales cannot change customer/items/pricing; draft edits reuse original tax profile. Cancellation exists; there is no invoice DELETE endpoint. Do not silently add permanent financial-record deletion.

## Findings and risks

Severity describes delivery/data impact. Reproduced findings are distinguished from static observations and review risks.

| Priority | Evidence | Finding / action |
|---|---|---|
| Blocker | Static: frontend/api/client.ts; native lib.rs | Core requests require an independently running backend; no native login/invoice CRUD command coverage. Bundle and manage one local service. |
| Blocker | Static: native backup.rs, database/mod.rs; frontend sales API | Backup targets a separate store. Bind backups/restores to the authoritative store before offering them as business protection. |
| High | Reproduced: compiled current Rust round2 probe | `round2(0.35_f64 * 0.1_f64)` = 0.03; Python Decimal product = 0.04. Existing Rust calculation parity tests miss this fractional-quantity boundary. Do not use Rust calculations for production sales. |
| High | Static: shared schema/models vs Python models | Native schema lacks current credit/payment state, GST snapshots, payroll/shift/auth parity. Connecting it as a fallback would split data and lose behavior. |
| High | Static: core/config.py and docker-compose.yml | Known development JWT/webhook secrets are defaults. Deployment with these values permits token/signature forgery. Desktop must generate/persist private per-install secrets; hosted production must fail on default secrets. No live credential exploit was attempted. |
| High | Static: shared/db.rs restore | Restore overwrites live DB before verifying BillFlow schema, version, integrity, tenant data or creating a recovery backup; it does not migrate a restored older DB. Validate a staged copy first, quiesce operations and retain rollback. Passing happy-path round-trip test does not cover destructive failure. |
| High | Static: shared/db.rs | WAL uses synchronous=NORMAL: application crashes and power loss have different durability guarantees. Use FULL for committed financial writes and test crash recovery; never copy just a live main DB file. |
| High | Static: native lib.rs config/capabilities/commands | CSP is disabled. Custom print/backup/restore commands accept paths; plugin permission lists do not validate those paths. Add restrictive CSP, narrow dialog-selected operations and avoid broad shell opening permissions if unused. These are attack-surface observations, not a demonstrated remote exploit. |
| High | Static: SQLAlchemy with_for_update callers | PostgreSQL row locks do not provide equivalent behavior in SQLite. Local sales/payment/stock writes need explicit serialization/BEGIN IMMEDIATE, timeout and whole-transaction retry, plus single-instance/lifecycle control. Do not simply change DATABASE_URL. |
| High | Static: payment_service.adjust_stock_for_invoice | Sale stock clamps to zero but logs full negative quantity. Selling 3 with stock 1 yields before=1, change=-3, after=0. Ledger arithmetic becomes inconsistent. Decide and test oversell policy while preserving working credit/split sales. |
| High | Static: invoice_service.set_status | Cancelling a settled invoice changes document status without reversing its payments or stock. Analytics exclude cancelled invoices. Review policy and test before changing financial lifecycle behavior; do not silently delete or refund. |
| Medium | Static: inventory_service.adjust_stock | Manual stock read-modify-write lacks a product row lock; concurrent hosted adjustments can lose updates. Local writer serialization addresses desktop, but hosted mode still requires a fix/test. |
| Medium | Static: native database/mod.rs and shared/repo.rs | Every native initialization bootstraps a demo owner with known credentials and seeds demo data. Fresh real installs need existing registration/setup, with demo mode explicitly separate. |
| Medium | Static: native print.rs / PostSaleInvoice / client.downloadFile | Linux native printing opens a file viewer rather than submitting a job. Sale PDF download bypasses the existing native save helper. Add consistent native save/print plumbing and test cancellation, errors, thermal and A4 output. |
| Medium | Static: packaging scripts / Cargo workspace | Scripts stage `src-tauri/target/release/bundle`; default workspace target is root `target`. Root npm install does not install frontend dependencies on a fresh checkout. Linux launcher Exec=billflow does not match crate binary billflow-tauri unless renamed. Correct paths/dependency installation/launcher together. |
| Medium | Static: Windows bundle config | No explicit offline WebView2 runtime strategy. A clean Windows offline install can require a download. Include offline runtime payload and disclose its size trade-off. |
| Medium | Static: AuthContext / client.ts | Startup clears tokens after profile fetch fails; a remote outage therefore logs the user out. Local auth must contact the local store only. Fetch lacks timeout; native backend URL is cached separately by multiple clients. Centralize transport resolution, not business logic. |
| Medium | Static: Inventory / Products / PostSaleInvoice | Inventory preloads 200 products even with embedded paginated Products, limiting adjustment choices on larger catalogues and duplicating fetches. Receipt fetches one product per distinct line for SKUs. Paginate/search adjustment choices and avoid redundant receipt lookups without losing historical semantics. |
| Medium | Build measured | Charts chunk 555.07 kB; App eagerly imports route screens. Evaluate route lazy loading and reuse existing chart boundary after desktop correctness, measuring first-route load. Do not remove chart features. |
| Medium | Static: import_service | OCR requires external Tesseract and pdftotext, absent from requirements/installer resources. Preserve offline OCR by bundling audited per-platform tools and language data with licenses. PDF text extraction is not scanned-PDF OCR. |
| Review | Static: schemas / Decimal / SQLite Numeric | Money is stored as Numeric on PostgreSQL, but some paths/API fields use floats; SQLite Numeric is not exact fixed decimal. Use scaled integer persistence for SQLite through the shared ORM boundary, with explicit two-place amounts and three-place quantity handling and differential tests. Never bulk-recalculate historical bills. |
| Review | Static: migrations | Python startup migration includes data backfills and supplier-link deduplication DELETE despite its non-destructive docstring. Existing history must be retained; test upgrades on copies and require approval for any newly destructive migration. No production migration was run. |

No confirmed SQL injection was found in reviewed query paths: SQLAlchemy parameters and rusqlite bindings are prevalent. This is not a full penetration-test guarantee. Owner/staff authorization needs an endpoint-by-endpoint negative-test matrix, especially invoice lifecycle/payment actions which currently allow authenticated staff. ReportLab interpolates several user text fields as markup; consistent escaping and hostile-input regression tests are advisable. Do not infer that all render paths are exploitable.

### Internet dependency boundary

- Essential UI fonts are already bundled under frontend/public/fonts; icons are local Lucide/assets. No core CDN font/CSS dependency was found in scanned application CSS/index HTML.
- Password authentication, invoice math, ReportLab PDFs, QR encoding, CSV/XLSX parsing and analytics can run locally; their current backend dependency prevents standalone operation.
- Google OAuth loads the Google browser script and exchanges codes with Google. Preserve as opt-in online functionality; password/local owner registration must work without it. Existing Google-only users need an explicit local-account provisioning path, not a credential bypass.
- Barcode enrichment queries Open Food Facts; separate MCP discovery queries food/beauty/product catalogues. External AI websites and WhatsApp links inherently need connectivity. Catalogue prompt generation itself is local. All enrichment needs bounded errors/timeouts and must never block manual product creation or lookup of known local barcodes.
- UPI QR generation is local; real bank settlement and provider webhooks inherently depend on external connectivity. Manual confirmation must remain clearly manual; never claim offline verification of a bank transfer.
- Hosted public invoice links and cross-device customer screens need a reachable server/network. Keep hosted mode explicit. A private desktop loopback URL cannot become a public sharing link. Same-machine secondary display should use a native window/local channel.
- No synchronization engine or durable sync outbox was found. Do not invent cloud infrastructure or automatically switch between two databases on connection errors.

## Measured baseline

Machine: Linux x86_64, kernel 7.0.0-43-generic; Python 3.12.3; SQLite 3.45.1; Node 24.22.3; rustc 1.100.0. Runs were made in a shared development environment; some build/test work overlapped. No isolated hardware or cold OS-cache reset was used. These are diagnostic samples, not release performance claims.

| Metric | Original measurement | After |
|---|---|---|
| Frontend production build | Pass; 16.86 s wall, Vite portion 4.75 s | Not implemented |
| Frontend JS | Main 437.93 kB, charts 555.07 kB (gzip 114.07 / 157.03 kB) | Not implemented |
| Frontend CSS | 131.03 kB (gzip 23.05 kB) | Not implemented |
| Full dist tree disk usage | `du -sb`: 1,735,577 bytes, including directories/assets | Not implemented |
| Build peak RSS | 595,064 KiB; build process, **not app RAM** | Not implemented |
| Backend import sample | 4.42 s wall; 113,264 KiB peak RSS; no server startup/migrations/UI readiness | Not implemented |
| Create+commit one-line invoice | 1,000 sequential samples; median 24.31 ms, max 148.01 ms | Not implemented |
| Generate one-line PDF | 20 samples; median 6.45 ms, max 8.84 ms; 3,030-byte PDF | Not implemented |
| Overview at 1,000 invoices | 20 samples; median 0.82 ms, max 3.65 ms | Not implemented |
| List 20 of 1,000 invoices | 20 samples; median 2.67 ms, max 5.66 ms | Not implemented |
| Desktop cold/warm startup, idle/active RAM and CPU | Not measured: native build unavailable | Not implemented |
| Installer size / printing latency | Not measured: no validated installer/printer | Not implemented |

Service samples used a temporary file SQLite database, default rollback journal, foreign keys enabled, one customer/product and one-line invoices, no HTTP/browser, no QR/UPI, and a non-GST business. The timer includes service call, commit, and total assertion/access. They do **not** measure full checkout, multi-item GST, native startup, production PostgreSQL, concurrent traffic or 100k histories. See baseline.json for raw summary and baseline.py for repeatable assertions. SQLite `concat` search passed on this runtime; it must not be reported as a reproduced failure. Older bundled SQLite versions still need compatibility checks.

Reproduce: from backend, `PYTHONPATH=. .venv/bin/python ../docs/audit/baseline.py`. It creates and deletes only its own temporary database, runs migrations twice, asserts 1,000 invoice totals, PDF signature and list count. Each run will have different timings.

### Tests and build results

- Backend: `.venv/bin/python -m unittest discover -s tests` — **109 passed**, 12.747 s. Includes GST, wholesale, credit/split checkout, suppliers/reminders, display, imports/stickers, analytics and staff expenses. Several external calls are mocked; this is not an internet-disconnected end-to-end test.
- Frontend: `npm run build` — TypeScript and Vite pass; charts chunk warning remains. No frontend interaction test suite is configured.
- Shared Rust: `cargo test -p billflow-shared --locked` — **12 unit + 3 integration tests passed**; 25.28 s including initial compilation. Includes checkout/stock, seed idempotency and backup round-trip, not current React feature parity.
- Tauri: `cargo check -p billflow-tauri --locked` — **failed**, missing pkg-config and native system-library discovery (including libdbus-sys); no installer was produced. Windows execution/build unavailable on this Linux host.
- MCP tests: unavailable environment. mcp-server/.venv does not exist; backend environment lacks pytest. The suite uses pytest and the MCP SDK, not unittest. No MCP pass claimed and no dependencies installed for the optional separate service.

### Offline acceptance status today

| Scenario | Verified status |
|---|---|
| Core UI without backend / first offline desktop launch | Architecture fails standalone requirement; not accepted |
| Synthetic local persistence, calculations, PDF and listing | Service-level checks pass; not desktop acceptance |
| Local Rust backup round-trip | Passes existing integration test; wrong store for current UI |
| Normal online UI, remote unavailable, disconnect/reconnect mid-sale | Not exercised end-to-end |
| Restart/reboot, forced termination, power-loss durability | Not verified |
| Large histories | Only 1,000 synthetic invoices measured; not production-scale proof |
| Native PDF save/print, hardware printer, file selection | Not verified |
| Windows/Linux install/uninstall/update preserving data | Not verified |

## Proposed architecture (pending approval)

```mermaid
flowchart TD
  L[Installed BillFlow launcher] --> T[Tauri lifecycle / native window]
  T --> R[Bundled existing React UI]
  T --> S[Bundled local Python API sidecar]
  R --> C[Existing API contract / native-resolved local transport]
  C --> S
  S --> B[Existing Python business services]
  B --> Q[(Authoritative SQLite in OS app-data directory)]
  B --> PDF[ReportLab / QR / CSV / bundled OCR tools]
  PDF --> N[Tauri save dialog / validated native printing]
  Q --> BK[Consistent backup / validated staged restore]
  T --> D[Same-machine customer display window]
  S -. explicit optional requests .-> E[Google / barcode enrichment]
  H[Explicit hosted workspace] -.-> API[Existing hosted API / PostgreSQL]
```

### Trade-offs

Tauri preserves the existing frontend and uses the platform webview. A packaged Python sidecar adds interpreter/dependency size and a local process, but retains the tested service/API behavior. Reimplementing everything in Rust would require GST, credit, payroll, suppliers, auth, imports, reports and display parity work and ongoing duplicate logic. Electron adds a bundled Chromium runtime without solving database parity. A size claim for any option must wait for measured packages.

Tauri explicitly supports packaged API sidecars: https://v2.tauri.app/develop/sidecar/ . Package Python in one-folder mode initially to avoid per-launch extraction; build it on each target OS (PyInstaller is not a cross-compiler): https://pyinstaller.org/en/latest/operating-mode.html and https://pyinstaller.org/en/latest/ . Windows offline runtime strategy: https://v2.tauri.app/distribute/windows-installer/ . SQLite durability/backup references: https://www.sqlite.org/pragma.html and https://www.sqlite.org/backup.html . These support feasibility, not a completed packaging experiment.

### Concrete implementation scope for approval

1. **Local process lifecycle:** add a local-only entry point, bundled Python resources, Tauri child ownership, dynamic loopback port/readiness handshake and per-launch private transport credential. Bind only loopback, restrict origins/host headers, disable hosted public ingress in local mode, stop child on exit, detect failed startup and prevent two writers/migrations from separate app instances. No terminal, Node, Python or PostgreSQL installation for users. Keep native secrets out of frontend persistence and logs.
2. **Single persistence path:** reuse Python SQLAlchemy models/services. Add SQLite-specific exact scaled-integer amount/quantity storage through the ORM boundary, FK enforcement, WAL/FULL, busy timeout, transaction serialization and bounded whole-transaction retry. Validate sequence and checkout idempotency under concurrent calls/crash replay. Preserve hosted PostgreSQL operation and existing API shape. No automatic remote fallback or implicit database switch.
3. **Migration and data transfer:** local schema version ledger with tested upgrades, pre-upgrade backup and explicit rejection of newer schemas. Never point the Python ORM at the incompatible Rust DB. Inventory existing native data; provide explicit copy/import with IDs, tenant links, counts, totals and uniqueness reconciliation before cutover. Preserve original files. Hosted PostgreSQL export/import is an explicit offline snapshot transfer, not synchronization; do not modify a live hosted DB. Google-only account provisioning must be explicit and authenticated.
4. **Backup/restore:** SQLite backup API for the authoritative store plus manifest/version and any required attachments/preferences. Stage restore, verify size/schema/version/quick_check/foreign_key_check, migrate a copy, take recovery backup, quiesce writers and atomically activate. Handle disk-full, interrupted restore, cancellation, same-path selection and invalid/newer files. Invalidate sessions and refresh UI caches after restore. Preserve held bills/onboarding/theme and secrets with clear restore ownership rules; browser storage alone is not a complete business backup.
5. **Native interaction:** reuse native save helper for invoice and CSV exports; add safe restore/open dialogs and printing appropriate to PDF/thermal outputs. Validate generated-file paths rather than exposing arbitrary shell/file actions. Preserve the UI layout and receipt choices. Bundle local OCR executables/data and licenses. Keep optional networking off the startup-critical path.
6. **Packaging:** correct workspace artifact paths and clean-checkout dependency installs; align icon/launcher binary identity. Build Linux deb/AppImage with declared native prerequisites and Windows NSIS/MSI on Windows; configure offline WebView2 installation. Stable application identifier/data location, installer upgrade test, no user-data deletion on update/uninstall by default. Respect XDG_DATA_HOME on Linux and stable Windows app-data location; migrate prior paths explicitly.
7. **Cleanup after cutover verification:** remove Rust business/schema/auth/seed/import duplication once every active native caller uses the authoritative service. Keep native dialog/lifecycle code. Request explicit approval before deleting egui prototype, separate MCP/marketing projects or any potentially active endpoint. Consolidate the duplicated upload/refresh/base-URL clients only after their binary/error behavior is covered. Remove unused shell plugin/permissions only when caller checks confirm redundancy.
8. **Performance:** lazy route loading if first-route measurements justify it; remove duplicate inventory fetches and receipt N+1 lookups; inspect actual query plans before adding composite indexes. Existing single-column indexes and invoice uniqueness stay. Measure invoice list/date/status/customer/payment queries at 1k/10k/100k and test time/memory. Measure launch-to-interactive cold/warm, whole-process-tree RSS/CPU idle and checkout/PDF latency, installer and installed size. Use the same fixtures/environment before and after; correctness precedes speed.

### Verification gates before delivery

- Keep all current tests passing; add fractional money differential cases, finite/range validation, GST snapshots, draft edits/cancellation policy, checkout UUID retries, duplicate numbers, overpayment, split credit and stock invariants with real file SQLite transactions.
- Test fresh install with outbound internet denied; local registration/login, CRUD, invoice history, analytics, settings, import/stickers, PDFs, native saves and printing. Repeat after restart and remote failure. Inherently online functions must fail promptly without disrupting local operations.
- Kill child/app during transaction and while creating PDFs/backups; verify DB integrity and all-or-nothing sale/payment/stock/audit data, duplicate-free retry and held-bill recovery. Reboot testing and real power-loss behavior require target machines.
- Restore old/current/invalid/foreign/newer backups, fail disk writes, interrupt restore, verify rollback and session reset. Upgrade from the previous installer and confirm data survives; uninstall must not silently remove it.
- Run Windows and Linux packages on clean supported machines with no developer runtimes, no network and actual A4/thermal printers. Record package sizes/process-tree memory/startup timing. Do not substitute successful compilation for install or printing verification.

## Changes and next approval

Only audit artifacts were added: this report, repository-inventory.json, baseline.py, baseline.json and architecture.html. **Application source lines added/removed: 0/0. Files/modules/dependencies removed: none. Database migrations applied to user data: none. Optimizations implemented: none.** Generated frontend and Rust build outputs are test artifacts, not release installers.

Approval requested: adopt **Tauri + automatically managed packaged FastAPI sidecar + authoritative local SQLite**, retain the existing React UI and Python business services, and retire duplicate Rust business paths only after parity and existing-data reconciliation. No cloud sync, destructive data migration or potentially active feature deletion is included in that approval. Additional approval is required if any of those become necessary.

The full requested objective remains open until implementation, native packaging and the acceptance gates above are complete.
