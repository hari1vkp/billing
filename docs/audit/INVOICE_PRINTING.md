# Branded invoice and receipt printing

The invoice chooser is shared by completed checkout and invoice history (`Print / PDF`). It offers four actual document layouts:

- **Studio A4:** left-aligned branded header, violet accent and a restrained item table.
- **Ledger A4:** centred letterhead, classic typography and a ruled item table.
- **Essential A4:** an item-list layout with quantity/rate details and minimal ink.
- **Counter receipt:** monochrome 80 mm paper, short shop header and content-sized page height.

The selected design and GST-detail preference apply to preview, saved PDF and desktop print data. The app remembers the last design. Browser preview/printing uses escaped HTML; desktop printing uses the selected ReportLab PDF and the existing native save/print commands. Both renderers use the same saved amounts, payment labels, tax snapshots and reference filtering. No invoice calculations, invoice numbering, stock logic or payment records were changed.

## Logo and document clarity

Upload a business logo in **Settings → Business profile → Business logo**, then save changes. PNG, JPEG and WebP files up to 2 MB and four million pixels are accepted. The server normalizes them to a bounded embedded PNG. All four layouts show the uploaded image, or a business-initials mark if no usable embedded logo exists. Invoice rendering never fetches remote URLs or reads arbitrary local image paths.

Logos are stored inside the existing `businesses.logo_url` database field, so backups include them automatically. SQLite needs no schema or data rewrite. For hosted PostgreSQL, startup migrations widen the existing VARCHAR to TEXT without dropping records. Historical remote URL values remain stored; documents use the initials fallback instead of fetching them.

Receipts print the saved line total after item discounts and tax. They show one prominent total; a redundant subtotal is omitted for sales with no discount/tax breakdown. Payment labels read `Cash received`, `UPI payment`, `Amount due`, `Cash tendered` and `Change returned` as applicable. Internal `POS-…` references are omitted; actual invoice numbers and genuine bank/UPI references remain. Cash payments never print a confusing internal reference. Paid invoices do not show an upcoming due date; cancelled invoices do not request payment.

The old three HTML receipt implementations and per-product frontend fetches were removed. A4 SKU information is retained using one tenant-scoped batch query. Existing invoice notes, footers, composition notices, historical GSTIN/HSN details, confirmed payment history, partial balances and unpaid UPI QR codes remain supported.

## Verification

- Source backend suite: **124 tests passed**, 38.062 seconds.
- Extracted final `.deb` backend: **9 desktop API tests passed**, 38.076 seconds, with external libc connections/DNS denied by the existing offline guard. Its self-check confirmed the network restriction; loopback remained available.
- New regressions cover all layouts, embedded logos/fallbacks, malformed/oversized/remote image rejection, saved financial snapshots, internal reference suppression, real payment references/change, paid/cancelled states, registration snapshots, long descriptions, multiple A4 pages, exact 80 mm width, bounded receipt height, authenticated previews, SKU retention, restart persistence and logo backup/restore.
- Native WebKit/Tauri checks against the extracted final package verified four selectable designs, visible embedded logos, the saved discounted amount, no internal POS IDs, readable white paper in light/dark app themes, and logo visibility in Settings. Print fetched the selected thermal PDF; export fetched the selected Ledger PDF. The test stopped those requests before OS dialogs/spooling, so it did not print or silently save files.
- TypeScript/Vite and the Linux release `.deb` build passed. No application dependencies were added.
- The four A4/thermal sample PDFs and an additional simple paid receipt were rasterized with Poppler and visually inspected. The simple two-item paid receipt is one 80 × 99.35 mm page (3,747 bytes), without a subtotal. This is an output size, not a printer performance benchmark.

Re-run backend verification with:

```sh
PYTHONPATH=backend backend/.venv/bin/python -m unittest discover -s backend/tests -v
```

Build with `npm run tauri:build -- --bundles deb`. The installer is `target/release/bundle/deb/BillFlow_1.0.0_amd64.deb`; its exact hash and size are recorded in `release-evidence.json`.

## Installation and limits

After the user confirmed there was no unfinished sale, the verified package was installed with `dpkg -i`. A private recovery backup was created and passed SQLite integrity checking. The existing database file hash was identical before and after package installation. The installed executable matched the tested package byte-for-byte. Native UI verification also passed against `/usr/bin/billflow-tauri` using isolated test data. The updated executable and its packaged backend were then observed running with the normal application-data directory. No duplicate instance was launched.

Physical printer output was not verified: the configured printer is disabled/offline. Native save-dialog completion, OS spool completion, Windows execution and the PostgreSQL widening were not exercised on this Linux host. Browser thermal printing still requires the printer's 80 mm paper setting; the desktop PDF itself has the exact paper width.
