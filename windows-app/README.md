# Windows desktop build

Build on Windows with Rust/MSVC, Node/npm and Python 3.12. End users do not need
them: Tauri launches the packaged local Python API automatically.

```powershell
py -3.12 -m venv backend/.venv
backend/.venv/Scripts/python.exe -m pip install -r backend/requirements-desktop-build.txt
npm ci
npm --prefix frontend ci
$env:BILLFLOW_OCR_DIR = 'C:\build-tools\ocr'
$env:BILLFLOW_TESSDATA_DIR = 'C:\build-tools\ocr\tessdata'
$env:BILLFLOW_OCR_LICENSE_DIR = 'C:\build-tools\licenses'
npm run tauri:build -- --bundles nsis,msi
```

Supply compatible Windows `tesseract.exe`, `pdftotext.exe`, their runtime DLLs,
English language data and redistributable license texts in those directories.
Use the tools' official distribution/license terms; Linux executables cannot
be used in a Windows build. The build fails if executable/language resources
are missing. Include license texts at `<license-dir>/<package>/copyright` for
`tesseract-ocr`, `poppler-utils` and `tesseract-ocr-eng`.

Installers are in `target/release/bundle/{nsis,msi}`. The configuration embeds
the WebView2 offline installer; build-time downloads are expected, while a
finished install must work without internet. This runtime adds installer size.
`windows-app/build.ps1` stages outputs to `windows-app/packaging/dist`.

User data is stored in `%APPDATA%\BillFlow\desktop.sqlite3`, outside installation
files, with a per-install signing key. Updates retain it. The old prototype
`billflow.sqlite3` is preserved and copied on first launch only when the new store
is absent, after validating all IDs/counts/financial values. Use Settings → Local backups;
restoring requires signing in with the restored owner's credentials.

A Windows x64 NSIS installer was cross-built on Linux on 2026-12-04 and staged
at `windows-app/packaging/dist/BillFlow_1.1.0_x64-setup.exe`. The packaged backend
passed invoice/logo persistence, sales, backup/restore and OCR checks under Wine.
The installer includes offline WebView2 and is unsigned. Native Windows
installation, dialogs/printing, uninstall and update data retention still need
validation on Windows. See `docs/audit/windows-build-20261204.json` for evidence.
