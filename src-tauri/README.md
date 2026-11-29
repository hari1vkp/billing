# Tauri desktop shell

The shell uses the existing React frontend and one managed Python API process.
Production services and SQLAlchemy models remain in `backend/`; the native
shell no longer initializes, seeds, imports into or backs up a separate Rust DB.
The isolated `shared/` library remains for the excluded egui prototype/tests.
The backend copies a recognized legacy local store on first launch when the new
store is absent, preserving IDs, account access and stored financial values.
The source is never rewritten; unsupported conversions stop before activation.

`services/backend.rs` starts the packaged onedir runtime under resources/backend,
reads a private ready handshake (random loopback port/token), and owns stdin.
Closing the app closes stdin; even an unexpected parent exit requests backend
shutdown. Startup failures display a dialog and write backend.log in app data.
Debug builds use backend/.venv or BILLFLOW_PYTHON; release builds use bundled Python.

Native commands: app_info, get_backend_connection, save_export_bytes, print_file,
open_customer_display. Backend connection credentials stay in frontend memory,
not browser storage. Exports use a native save dialog and atomic file replacement;
printing is restricted to PDFs exported during this run. Linux uses CUPS `lp`;
Windows uses the installed PDF handler's Print verb. Physical printer testing
is still required. The same-machine display opens another Tauri window and uses
BroadcastChannel; phone/tablet pairing remains a hosted workspace capability.

Backups/restores are owner-authenticated private API operations, with integrity,
schema/version checks, staged upload and recovery copy. Restoring rotates the
signing key, clears refresh tokens and reloads the UI after restoring preferences.

See ../linux-app/README.md and ../windows-app/README.md for build requirements.
Cargo outputs are in the workspace root `target/`, not `src-tauri/target/`.
