# Linux desktop build

BillFlow starts its bundled local API automatically. End users need no Python,
Node, PostgreSQL, terminal, or manually managed service.

Build prerequisites on Ubuntu/Zorin (build on the oldest supported distribution):

```sh
sudo apt-get install pkg-config libgtk-3-dev libwebkit2gtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev patchelf libdbus-1-dev tesseract-ocr poppler-utils
python3 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements-desktop-build.txt
npm ci
npm --prefix frontend ci
npm run tauri:build -- --bundles deb
```

The package is `target/release/bundle/deb/BillFlow_1.0.0_amd64.deb`.
Install it using your system's package installer. GTK/WebKit and cups-client
must be present; a fully disconnected clean machine needs those distribution
packages available locally too. A deb alone does not contain the OS webview.

`bash linux-app/build.sh` also requests AppImage packaging and stages artifacts
in `linux-app/packaging/dist/`. That target downloads Tauri's packaging tools
at build time. AppImage compatibility must be checked on each supported distro.

User records live in `$XDG_DATA_HOME/billflow` or `~/.local/share/billflow`,
with the active database named `desktop.sqlite3`. Install/update packages do
not contain or replace that directory. The former `billflow.sqlite3` native
prototype database is read only for a reconciled first-launch copy, and preserved.
If the new store already exists, the old one is never merged into it.

Use Settings → Local backups to save/restore the active data store and held
bills/preferences. A before-restore recovery snapshot is kept in the data
folder's `backups` directory. Backups are unencrypted financial data: store
them on a drive/account you control. Never copy only a live SQLite main file.

See [desktop verification](../docs/audit/IMPLEMENTATION.md) for measured results
and unverified release gates, including real printer and GUI installation tests.
