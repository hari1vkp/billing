# Shared business logo

Getting Started previously saved a logo only in per-user onboarding storage. Settings and invoices used `business.logo_url`, so the same business could show different images.

Both forms now use the existing `LogoUpload` component and save to `business.logo_url`. Getting Started reads this saved field directly. Setup keeps an unsaved logo as a form draft, and finishing setup saves it through the same business API used by Settings. Skipping optional details preserves the saved business logo. Both upload controls use the same PNG/JPEG/WebP, 2 MB and four-million-pixel limits.

On owner profile loading/sign-in, an existing finished onboarding logo is imported if the business has no saved logo. A logo already saved in Settings takes precedence. After success the stale local logo is removed; failed saves retain it for retry. Unfinished drafts are not published. Account/business identity and the current session are checked before importing. Removing a saved logo therefore cannot resurrect an already-imported local copy on the next reload.

Verification:

- `node scripts/test_onboarding_logo.cjs` passed: legacy import, existing Settings priority, removal, retry, unfinished draft and per-user storage isolation.
- TypeScript/Vite and the Linux release `.deb` build passed.
- Six existing invoice/branding backend tests passed. Backend code and database schema are unchanged.
- Native Tauri/WebKit checks used isolated data and verified legacy import into Settings, removal through Setup propagating to Settings, upload through Settings appearing in Getting Started and Setup, and removal surviving reload.

The updated installer is built. Installation status is recorded in `release-evidence.json`. Windows was not retested for this frontend change.

December 4 installation: the running `/usr/bin/billflow-tauri` was still the old
build. Installed the verified package with `dpkg -i` and confirmed both installed
executables match the extracted package. Backed up both app databases with the
SQLite backup API; integrity checks and complete SQL dumps confirmed installation
preserved their data. The current app session was left open to preserve any
unfinished sale; closing and reopening BillFlow is required to load the update.
