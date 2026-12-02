# Offline desktop implementation and verification

This follows the approved architecture in REPORT.md. The desktop implementation
and a Linux deb package now exist. This is **not** a claim that every release
acceptance gate has passed: Windows, physical printers, graphical installation,
OS reboot/power-loss and update/uninstall tests still require target machines.

## Delivered architecture

```mermaid
flowchart LR
  T[Installed Tauri launcher] --> R[Bundled React UI]
  T --> P[Owned packaged Python API process]
  R -->|Private loopback port + per-launch credential| P
  P --> S[Existing Python services / SQLAlchemy]
  S --> D[(Authoritative desktop.sqlite3)]
  R -->|Revision-checked workspace saves| W[Drafts / held bills / setup / preferences]
  W --> D
  S --> E[Local PDF / CSV / QR / OCR]
  E --> N[Native save / CUPS or Windows PDF Print verb]
  D --> B[Owner backup / validated restore / recovery copy]
  T --> C[Native second-screen window / BroadcastChannel]
```

The existing frontend/API contract and Python business services are retained.
No Electron, cloud synchronization or second production billing implementation
was introduced. Local startup does not seed demo accounts or sample records.
The hosted web deployment still uses its PostgreSQL configuration and existing
Google/public payment/webhook/display features. Desktop uses a private API and
does not expose hosted payment links or phone pairing as if loopback were public.

## Implementation details

- `backend/desktop_entry.py` takes an app-data directory, locks it against second
  instances, creates a private signing key and verifies the DB format before
  migration. It binds an OS-selected loopback port and emits a ready handshake
  only after API startup. Closing its parent-owned stdin requests shutdown;
  unexpected native-parent exit also closes the pipe.
- `src-tauri/src/services/backend.rs` owns the packaged child and its lifetime.
  There is no user-managed server, terminal, Node runtime or Python installation
  requirement. Startup failures show a native error dialog and leave a backend
  log in app data. No remote-backend fallback can silently switch data stores.
- New installs use `desktop.sqlite3`, separate from the old Rust prototype's
  `billflow.sqlite3`. On first launch only, a recognized older native database
  is copied into a staged new store. IDs, row counts and every shared monetary/
  quantity field are reconciled without rounding or repricing before publishing.
  The source stays unchanged. Unsupported schemas/values fail safely. No merge
  into an existing desktop store is attempted. During cutover, use one application
  version for new sales; the retained old file is a snapshot, not a synchronized
  second store.
  Windows uses `%APPDATA%/BillFlow`; Linux honors XDG_DATA_HOME, otherwise
  `~/.local/share/billflow`. Unix data directories/DB/key have private permissions.
- All local API transactions use the sole connection pool slot and BEGIN
  IMMEDIATE before reading state. WAL, FULL synchronization, FK enforcement and
  a busy timeout are enabled. This deliberately serializes reads as well as
  writes; large reporting requests can delay another local operation. SQLite
  locking is not assumed to implement PostgreSQL row locks.
- Desktop `ExactNumeric` stores money/percentages as scaled integers (two decimal
  places) and quantities as scaled integers (three places). ORM reads/aggregates
  return ordinary Decimal values; hosted PostgreSQL keeps Numeric storage.
  Fractional quantities outside three decimal places are rejected. Historical
  bills are not recalculated. No old float-format SQLite file is treated as this
  new integer format.
- A BillFlow application marker and schema version identify compatible backups.
  Restore validates all required ORM columns, exact financial storage, integrity,
  FK links, supported version, active owner and absence of custom views/triggers
  or virtual tables. A recovery snapshot is taken while requests are quiesced;
  SQLite's backup API replaces the live contents, with recovery on failure.
  Signing key rotation and refresh-token deletion invalidate old sessions.
- Settings → Local backups flushes pending workspace saves before copying the
  active database, including drafts, held bills and preferences. Older preference
  snapshots are still supported during restore; current writes use SQLite
  directly. Restore upload limit is 512 MiB; each workspace document is limited
  to 8 MB. Larger deployments need a streamed/native backup path before exceeding
  these limits. Backups are not encrypted.
- Native exports use a save dialog, temporary file, fsync and rename. Exporting
  over the application-data directory is blocked. Native printing only accepts
  PDFs exported during the current run. Linux uses CUPS `lp`; Windows uses the
  PDF association's Print verb. Existing thermal/A4 receipt iframe printing is
  retained and still needs WebKit/WebView2/printer verification.
- A same-machine customer display opens a Tauri window using the existing
  BroadcastChannel protocol. Phone/tablet pairing remains available in hosted
  mode; desktop does not expose its private credential over a LAN.
- Offline OCR executables and English language data are bundled, with their
  available redistributor copyright texts. Linux resources build from installed
  tools; Windows requires its own compatible executable/DLL resources and
  licenses. No executable or language data is downloaded at application launch.

## Bugs fixed and cleanup

- Legacy PBKDF2 password verification uses the standard library with fixed rounds
  and constant-time comparison. A successful login upgrades compatible passwords
  to bcrypt; passwords beyond bcrypt's byte limit retain the original full-length
  verifier. A read-only preview of this machine's older data preserved all seven
  invoices, twelve items and six payments; no desktop database was activated by
  that preview. See legacy-reconciliation.json.
- Desktop auth refresh now handles SQLite's naive UTC timestamps. Replaying a
  revoked refresh token persists session revocation rather than rolling it back
  when the API returns an error.
- Sale inventory now allows negative stock and records the full movement, as
  explicitly selected by the user. Example: 1 in stock minus a sale of 3 becomes
  -2, with movement -3. Negative-stock products can still be edited and partially
  replenished. Staff adjustment restrictions and manual-removal guards remain.
- PDF text fields are escaped before ReportLab markup parsing, preventing names,
  descriptions or notes from becoming image/file/network directives. A hostile
  inline-image product name is included in the network-denied PDF regression.
- Manual stock adjustments acquire a row lock for hosted PostgreSQL as well as
  using local transaction serialization. Date filters use SQL date extraction
  rather than SQLite's incompatible CAST-to-DATE behavior.
- Migration introspection is performed before the write transaction, avoiding
  a second pool checkout that deadlocked with the one-connection local engine.
- Invoice history gets `(business_id, issue_date, created_at)` index after an
  EXPLAIN experiment showed a temporary sorting tree on the 100k-record fixture.
  Existing indexes and historical migrations are retained.
- Removed shell commands/modules for the separate Rust DB: backup, import,
  local DB status, database bootstrap and backend-URL settings. Rust native code
  no longer depends on billflow-shared or tauri-plugin-shell. The isolated shared
  crate/egui prototype remains preserved outside the production desktop path.
- Removed unused frontend dialog/shell plugin dependencies. File import, sticker
  PDF and ordinary requests now share transport/auth refresh/error handling;
  duplicate base URL/refresh/upload clients were deleted.
- Added lazy management routes and explicit chart chunk boundaries. Corrected
  installer output paths, clean-checkout frontend dependency installation and
  Linux launcher executable name. Stable app identifier/data locations protect
  against install files overwriting records.

Application/test/build source diff: **1147 lines added, 672 removed across 58 files**.
This excludes lockfiles, generated schemas, documentation and benchmark artifacts;
see change-summary.json. The change adds the managed backend, SQLite safety,
legacy conversion, native packaging and regression coverage while deleting the
separate native persistence/backup/import paths and duplicate transport clients.

Initial desktop-conversion verification: **117 backend tests, 15 shared Rust tests, and 8 extracted
package backend tests with external networking denied passed**. The Linux deb
build, frontend TypeScript/Vite build, changed native Rust formatting, shell
syntax and diff checks pass. Windows/GUI/hardware release gates remain open.

## Measurement evidence

Original measurements are preserved in baseline.json. Desktop service samples
are in desktop-baseline.json; index experiments in large-history-index.json;
packaged-process samples in runtime-metrics.json. These are shared-host samples,
some concurrent with builds/tests, not controlled laboratory benchmarks.

| Metric | Original | Implemented measurement |
|---|---|---|
| Main frontend JS | 437.93 kB; charts 555.07 kB also statically loaded | Entry 345.21 kB + static helper 7.35 kB; charts 339.74 kB deferred |
| Initial static JS bytes | About 993 kB from original main + charts | 352,715 bytes, based on entry's transitive static JS imports |
| Charts warning | Chunk exceeds 500 kB | No chunk-size warning in final build |
| Create+commit one-line invoice | Median 24.31 ms, 1,000 samples | 8.99 ms, 1,000 samples; WAL/FULL, exact integer desktop storage |
| One-line PDF | Median 6.45 ms, 20 samples | 6.58 ms, 20 samples |
| Overview at 1k | Median 0.82 ms | 1.05 ms |
| List 20 of 1k | Median 2.67 ms | 2.66 ms |
| List 20 of 100k | No original audit sample | Same experiment: 62.34 ms before index, 26.61 ms after; 10 samples each |
| Overview at 100k | Not measured originally | 29.71 ms; 10 samples |
| Desktop startup / whole app RAM/CPU | Not measured | Not measured: no graphical session available |
| Packaged API ready handshake | No standalone packaged API | First observed fresh-data launch 1.90 s; two restarts 1.72 / 1.66 s |
| Packaged API idle RSS | No comparable original runtime sample | 128,016–128,976 KiB; **sidecar only**, excludes Tauri/WebKit |
| Packaged API idle CPU | Not measured originally | 0 ticks observed in each of three one-second samples; not a zero-CPU guarantee |
| Linux deb | No validated package | Approximately 65 MiB; final exact bytes/hash recorded in release-evidence.json |
| Installed size | Not measured originally | Package Installed-Size and resource sizes recorded in release-evidence.json; excludes OS webview dependencies |

No causal speedup is claimed from unlike SQLite journal configurations or
uncontrolled host load. The baseline's backend import-only peak RAM is not
compared with a running sidecar as if it were an equivalent measurement.
The 100k history fixture contains invoice and item rows but does not represent
100k full payment/stock/audit histories. New service and process measurements
do not replace native launch-to-interactive, printer or UI responsiveness tests.

## Verification and release gates

The final test counts, package hash and extracted-runtime results are recorded
in release-evidence.json. Existing backend tests remain in place; new real-process
tests cover private transport, local registration/refresh and replay rejection,
GST/discount/credit/top-up flows, fractional rounding, negative stock and movement
arithmetic, concurrent numbering, duplicate checkout UUIDs, local PDF generation,
analytics/date filtering, backups/preferences, corrupted/newer backup rejection,
restore/session invalidation, restart, second-instance rejection and forced API
termination followed by duplicate-free recovery.

Linux offline tests use the test-only offline_guard.c shared library to deny
external DNS and libc IPv4/IPv6 connects while permitting loopback. Its own
external-IP/DNS denial is asserted before running the packaged API tests. This
tests unavailable external connectivity for the exercised code paths, not an
OS-wide firewall or physically unplugged graphical desktop.

Build/install guides: linux-app/README.md and windows-app/README.md. Linux deb
contents and declared dependencies are inspected and its bundled API is extracted
and executed directly. This is not package-manager installation/uninstallation.

Still required before broad distribution:

1. Windows NSIS/MSI build and clean-machine offline install; verify packaged
   Windows OCR DLLs/licenses and WebView2 offline installer.
2. Linux GUI first launch and restart on clean supported distributions, native
   dialogs, thermal/A4 printing, second-screen display and sustained process-tree
   RAM/CPU/startup measurements. The deb requires locally available OS WebKit/GTK
   and CUPS packages on a completely disconnected clean machine.
3. OS reboot/power interruption and mid-transaction termination/disk-full tests;
   native installer update/uninstall data retention. Forced termination of a
   process after a committed sale is covered; arbitrary power loss is not.
4. AppImage packaging/compatibility: initial build was stopped while downloading
   external packaging tools to rebuild the final deb. No AppImage is delivered.
5. Explicit export/import of an existing hosted PostgreSQL workspace when needed.
   Hosted data remains untouched; no cloud sync or automatic hosted-data transfer
   occurred. The recognized local native format has a tested first-launch copy;
   the original local file is retained.
6. Original audit policy reviews still apply: cancellation of already settled
   invoices has no automatic refund/restock operation; hosted deployment must
   replace development signing/webhook secrets. Avoid introducing destructive
   cancellation/refund semantics without a separately approved workflow.

No source/installer claim here implies these outstanding gates have passed.


## Durable workspace follow-up (December 2026)

The business profile (including its embedded logo), invoices, customers, products,
payments, stock ledger and account/password records were already database-backed.
The remaining business workspace data now uses the same API/SQLite transaction
path: held bills, active POS carts, onboarding fields/progress, theme and invoice
layout preferences. No application dependency was added.

`workspace_state` is an additive ORM table, created through the existing startup
migration path. `(business_id, scope, key)` is unique. Held bills are shared within
a business; other documents belong to the signed-in user. API access derives both
identities from authentication. Writes require the current revision; stale writes
return 409 instead of overwriting another window. SQLite retains WAL/FULL and the
existing serialized transaction policy. Financial calculations still use the
existing authoritative Python services; saved product snapshots cannot set the
charged price at checkout.

On sign-in, only explicit legacy onboarding, held-bill and preference keys are
imported. The existing IndexedDB held shelf takes precedence over a stale
localStorage copy. A SHA-256 provenance key and original JSON recovery copy are
saved in the database alongside the imported value, before old keys are removed.
Imported bill identifiers prevent a later changed legacy shelf from resurrecting
already resumed/discarded bills. Invalid imports remain in their original store,
show a warning and block that section from being overwritten. Recovery copies are
included in backups; no new recovery-management UI was introduced.

The POS saves its active cart to SQLite and shows its save status. Holding and
resuming atomically update the shelf and active draft. A successful checkout
clears the draft within the invoice transaction; checkout checks the saved cart
revision so another window cannot sell an older cart and erase a newer draft.
Retrying an earlier successful checkout cannot clear a newer cart. A failed held-bill operation can be retried
without restarting. Another window's cart changes are rejected until POS is
reopened. Pending writes and unresolved import/save failures block a misleadingly
successful complete backup.

Older validated backups lacking only `workspace_state` remain restorable: the
new table is created on the existing SQLite connection after restore. Malformed
saved workspace JSON is rejected before replacing the live database. No invoice
records or historical migrations were removed.

The shared transport now cancels requests from an earlier sign-in session instead
of retrying them using a later account's credentials. A delayed workspace load or
migration likewise cannot attach old data to the newly signed-in account. Stale
GET responses cannot move the in-memory revision cache backwards.

Browser storage intentionally remains for client access/refresh session tokens,
an unauthenticated registration draft (no password), transient customer-display
pairing/session identifiers and a rebuildable theme/layout cache. Clearing those
requires signing in again but does not delete database business data. Passwords
are verified by the local backend against database hashes. Raw bearer tokens are
not added to workspace documents or backup preference snapshots.

Verification commands:

```sh
PYTHONPATH=backend backend/.venv/bin/python -m unittest discover -s backend/tests -v
node scripts/test_workspace.cjs
node scripts/test_onboarding_logo.cjs
node scripts/test_api_session.cjs
npm run tauri:build -- --bundles deb
# Set the current graphical-session environment before the native test:
python3 scripts/test_window_controls.py --workspace \
  --application target/release/billflow-tauri \
  --native-driver /path/to/matching/WebKitWebDriver \
  --output /tmp/billflow-workspace.json
```

The native scenario uses an isolated app-data directory and a temporary fixture
account. It imports a real IndexedDB shelf, resumes and holds through the React
UI, clears localStorage/sessionStorage and the old IndexedDB database, signs in
through the login form, and verifies recovery from SQLite. Source tests cover
revision conflicts, rollback/atomic batches, account switching, failed-save retry,
backup validation, checkout idempotency and restart. Exact results and the tested
package hash are recorded in release-evidence.json.

A cart is durable once the UI reports “Draft saved”; an in-flight keystroke at
power loss is not guaranteed. Windows runtime, physical reboot/power loss and
physical printing were not tested for this follow-up. PostgreSQL uses the same
API/model path but was not exercised on a running server.


Logo-sync native recheck (December 2): the workspace scenario now seeds the old
Getting Started-only logo and verifies its normalized database value is rendered
identically in Settings and Getting Started. It removes the logo in Settings,
saves and reloads Getting Started, then uploads a PNG through the real native
file input, saves, and verifies Getting Started again. The offline native run
passed, along with six invoice/branding tests and the logo migration regression
script. The reported screenshots match the older installed build; its executable
differs from the tested replacement. No additional application implementation
was necessary for this recheck.
