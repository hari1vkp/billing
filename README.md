# BillFlow — billing, CRM & business analytics

BillFlow is a billing-first point-of-sale and business management app for small
and medium businesses. The primary application is a **React + TypeScript web
app** backed by **FastAPI + PostgreSQL**. The **Tauri 2 desktop app** packages the same frontend and automatically manages
a bundled local FastAPI process with authoritative SQLite storage. Core desktop
operations need no internet, PostgreSQL server or developer runtimes. The hosted
web deployment continues to use PostgreSQL.

![BillFlow POS — barcode-first billing screen](docs/screenshots/pos.png)

## Architecture

| Path | Role |
| --- | --- |
| `frontend/` | React + TypeScript + Vite UI — the visual source of truth |
| `backend/` | FastAPI application: REST APIs, business logic, SQLAlchemy models, PostgreSQL |
| `src-tauri/` | Optional Tauri 2 native shell (Rust commands, config, capabilities, icons) |
| `shared/` | Isolated Rust library retained for the excluded egui prototype and its tests |
| `desktop/` | Earlier egui prototype, retained for reference but not built |
| `linux-app/`, `windows-app/` | Tauri build scripts and packaging for Linux/Windows |
| `mcp-server/` | Separate Product Discovery MCP server for external AI assistants |
| `assets/` | Source and generated app icons (also used as the web favicon) |

## Features

- **Billing-first POS** — search or scan products, cart with quantity/discount
  controls, retail/wholesale pricing switch, GST totals and a two-tab checkout
  (UPI QR / cash).
- **USB barcode scanners** — keyboard-wedge scanner support: continuous
  scanning, Enter suffix handling, and focus management even when another field
  has focus.
- **Barcode Sticker Studio** — product selection with per-product quantities,
  40×25 mm default package-ready labels, A4 sticker sheets and individual-size
  printing, with genuine Code 128 / EAN 13 barcodes.
- **Inventory & product onboarding** — products, SKUs, barcodes, stock,
  low-stock alerts, CSV/Excel import, photo/PDF OCR, and an AI-assisted
  catalogue prompt generator.
- **Suppliers** — user-defined categories, supplier-product links, purchase
  reminders, visit history, active/deactivated states and safe purchase
  conversion through the existing inventory flow.
- **Customers & analytics** — profiles and purchase history, sales trends,
  collections, growth, payment-method breakdown and CSV reports.
- **Returns and credit notes** — owner-authorized item returns, partial refunds,
  exchanges with additional payments, optional restocking and branded credit-note
  PDFs. Original invoice amounts remain unchanged; reversals are separate records.
- **Automatic local backups** — configurable folder, interval and retention,
  verified snapshots, last-success/error status and overdue catch-up at launch.
- **Offline account recovery** — a saved, single-use owner recovery key; only its
  hash is stored. Owners can also reset staff passwords and revoke old sessions.
- **Payments & audit** — cash/UPI confirmation, UPI QR with amount and
  transaction reference, roles (owner/staff) and an activity log.

## Quick start (web app)

Requires Python 3.12+, Node/npm and PostgreSQL.

```bash
# Database (if you do not already have one)
docker run -d --name billing-db \
  -e POSTGRES_USER=billing -e POSTGRES_PASSWORD=billing_dev_pass \
  -e POSTGRES_DB=billing -p 5433:5432 postgres:16-alpine

# Backend
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python seed.py                      # demo data, optional
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

# Frontend (another terminal)
cd frontend
npm install
npm run dev                         # http://localhost:5173
```

Demo login: `demo@billingapp.com` / `Demo@1234` (staff:
`staff@billingapp.com` / `Staff@1234`). API docs: <http://localhost:8000/docs>.

For hosted production, set `DEBUG=false` and configure private `SECRET_KEY` and
`PAYMENT_WEBHOOK_SECRET` values. Startup rejects empty or shipped development
secrets in this mode. The Docker Compose defaults are for local development.

Payment webhook success events must include a positive `amount` in currency
units (for example, `100.50`, with at most two decimal places), plus a payment
reference or invoice number. All supplied identifiers and the amount must match
exactly one pending/submitted payment. Ambiguous or mismatched events are logged
as unprocessed and leave payments unchanged; they require manual investigation.

## Optional desktop build (Tauri 2)

From the repository root:

```bash
npm ci
npm --prefix frontend ci
# Install backend/requirements-desktop-build.txt into backend/.venv first.
npm run tauri:dev       # development window
npm run tauri:build     # installers in target/release/bundle/
```

See the [Linux build](linux-app/README.md), [Windows build](windows-app/README.md)
and their packaging notes. Tauri uses WebKit2GTK on Linux and WebView2 on
Windows. Python and offline OCR resources are bundled; Node and Chromium are not.
See [implementation results and release limitations](docs/audit/IMPLEMENTATION.md)
and [the 1.1 operating guide and acceptance gates](docs/audit/RELEASE_1_1.md).

## Product Discovery MCP server

[`mcp-server/`](mcp-server/README.md) is a separate, read-only MCP server that
helps external AI assistants find real products and verified manufacturer
barcodes. It never manages BillFlow inventory or business data.

## Data model

- **PostgreSQL** is the centralized store for the web app. All business data is
  tenant-scoped by `business_id`.
- **Desktop SQLite** is the authoritative local store at `<app-data>/desktop.sqlite3`.
  It uses the same Python services as the web app, with exact scaled-integer
  financial storage, serialized transactions, WAL and FULL durability.
- The signing key lives in the private app-data directory. A per-launch private
  transport credential is passed through native IPC and held only in UI memory.
- Settings → Local backups exports the active database and UI preferences. Restore
  validates the staged file and keeps a recovery copy before replacement.
- A recognized old native `billflow.sqlite3` is copied on first desktop launch
  only when the new store is absent, with ID/count/financial reconciliation and
  existing-login compatibility. The original remains unchanged. There is no
  automatic merge into an existing desktop store or hosted-data synchronization.

## Tests

```bash
cd backend && .venv/bin/python -m unittest discover -s tests
cd frontend && npm run build
```
