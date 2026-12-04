# BillFlow 1.1: returns, local backups and offline recovery

## Using the new features

- Open an invoice in **Billing → Returns / credit notes**. Select quantities,
  give a reason, and choose whether received goods should return to sellable
  stock. Uncheck restock for damaged goods. The credit uses the original saved
  prices, discounts and tax allocations, even after product prices change.
- Issuing a credit first reduces any unpaid invoice balance. Only the resulting
  overpayment is available for refund or exchange. Cash refunds require an open
  register shift. UPI/bank refunds record a manually completed transfer; BillFlow
  does not move money through a bank. Save the numbered credit-note PDF from the
  same panel. The original invoice and positive payment records remain intact.
- For an exchange, choose replacement products and quantities. The server quotes
  the new invoice. Apply available credit and collect any difference by cash/UPI
  in the same transaction, or explicitly place it on an active named customer’s
  credit within their credit limit. Unpaid goods can also be exchanged this way. For cheaper replacements, apply only their value and
  retain/refund the remaining credit separately. Replacement stock is deducted
  once, and retrying a completed request cannot repeat the exchange or refund.
- **Settings → Local backups → Automatic backups** configures a local folder,
  interval and retention. Defaults are enabled, every 24 hours, seven snapshots.
  The worker runs while BillFlow is open and catches up after an overdue launch.
  It waits until an owner account exists. Use another drive where possible;
  same-disk snapshots do not protect against disk failure. Backups are not
  encrypted. Status includes the last success, filename and last error.
- **Settings → Offline account recovery** creates a random recovery key after
  confirming the current owner password. Save it away from this computer. Only
  its SHA-256 hash is stored. On the login page, **Forgot password? Use recovery
  key** resets the owner password without internet, consumes the key and revokes
  existing owner access/refresh sessions. Generate a fresh key after recovery.
  Without either the password or a previously generated key there is no bypass.
- Owners can reset staff passwords from the team list after confirming their
  own password. Previous staff sessions are revoked immediately. Password reset
  and sensitive financial operations are authorized in the backend.

## Data and transaction rules

The additive tables are `credit_notes`, `credit_note_items`,
`credit_settlements`, `account_security` and `desktop_settings`. Existing invoices
gain an exact-money `credited_amount` column with zero as the initial value.
Historical invoice amounts and item rows are not repriced or deleted. Financial
reversals use signed confirmed ledger entries, so net collections include cash
refunds while an exchange credit transfer adds no new money. Original payments
are retained. The older Payments refund action reverses a collection; goods
returns use the invoice credit-note workflow.

Return quantities cannot exceed the original sale after previous returns.
Cumulative rounding allocates the final remaining cents exactly. Business and
invoice locks, unique operation keys and payload fingerprints prevent duplicate
or conflicting retries. New financial/recovery mutations commit before returning
a successful acknowledgement. Confirmed payment, refund and exchange-credit entries cannot be marked as failed
or reversed through the legacy refund action. Completed or credited invoices cannot be silently
cancelled, reopened as drafts or edited to remove credit-note history.

Sales period totals deduct credit notes on their issue date. The sales CSV
includes signed credit-note rows. Customer statements show credit-note entries
separately from payments. Invoice totals stay historical; the detail and print
views show credits and the resulting net sale explicitly.

Automatic snapshots use SQLite's online backup API, integrity/foreign-key checks,
private temporary files, fsync and atomic publication. Retention touches only
the feature's managed filenames. Failures keep the previous successful backups,
record an error, and retry with a delay. No separate scheduler or application
runtime dependency was added. Unix native exports are created with mode 0600,
including recovery-key exports.

The desktop database marker is **version 2**. An older BillFlow binary refuses
to open it. Valid version-1 backups remain restorable: missing additive tables
and the credit column are created without changing old financial values.
Restoring rotates the signing key, revokes sessions and invalidates recovery
keys; regenerate a recovery key afterward. The owner password in the restored
backup is the password to use. Keep a pre-upgrade snapshot for rollback; do not
open a version-2 store with an older binary or manually reduce its marker.

## Verification and outstanding acceptance gates

Exact test results, package hash, native test results and installation status are
recorded separately in `release-1.1-evidence.json`. Automated tests cover partial
and full returns, non-restockable goods, original discount snapshots, rounding,
refund limits, exchange difference payments, operation retries, competing
returns, owner/staff permissions, cash movements, PDFs, restart, backup
retention/failures, old-backup migration, key rotation/reuse/lockout and access
token revocation. The actual native UI scenario exercises return/refund,
automatic backup, key generation, recovery and sign-in using isolated data.

Run the native acceptance scenario with a matching WebKitWebDriver and graphical
session environment:

```sh
python3 scripts/test_window_controls.py --critical \
  --application target/release/billflow-tauri \
  --native-driver /path/to/WebKitWebDriver \
  --output /tmp/billflow-critical-native.json
```

Windows installation/runtime and WebView2, physical A4/80mm printers, OS snapping,
physical power interruption and uninstall/reinstall remain hardware acceptance
gates. This Linux machine has no linked Windows environment, and its configured
printer reports unplugged/offline. A compiled Linux installer does not satisfy
those gates. Credit-note accounting formats have not been certified against
statutory filing requirements. No unsupported Windows or printing success is
claimed.
