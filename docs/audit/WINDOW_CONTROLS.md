# Integrated desktop window controls

Native decorations are disabled for the main window and customer display. The existing owner and POS headers host the same three native window buttons. Login/setup and other standalone pages receive a compact, unbranded 32px drag strip because they have no application header. Browser rendering is unchanged.

`DesktopWindow` registers the active header through a React ref and portals one controls group into it. Tauri handles header dragging and double-click maximization through `data-tauri-drag-region="deep"`; interactive children block dragging. Eight narrow edge/corner targets call `startResizeDragging`, delegating resizing and snapping to the OS. These targets disappear while maximized or fullscreen. Resize/focus events refresh the actual native maximize state. No application dependencies, backend behavior, or data migrations were added.

The window-controls capability grants the main and `display-*` windows state/event access plus close, minimize, toggle-maximize, native drag, and native resize. It grants no new file/process access.

## Verification on this Linux host

- TypeScript/Vite and the release `.deb` build passed.
- `cargo test --workspace --quiet`: 12 unit and 3 integration tests passed.
- Native Tauri/WebKit WebDriver ran the release executable under both GTK X11 (Xwayland) and native Wayland. It verified disabled decorations, login fallback controls, owner/POS integration, one controls group, minimum-width layout, maximize/restore state and icon changes, header double-click, light/dark colors, resize-target visibility, and native application exit from the close button.
- X11 also confirmed the native minimized state. On Wayland the minimize button was activated, but the compositor did not report a minimized state; physical confirmation remains required.
- The `.deb` was installed using `dpkg -i`, then the same native checks passed against `/usr/bin/billflow-tauri` on X11. Tests used temporary XDG data/config/cache directories and a disposable fixture account. The installed application was reopened normally afterward.
- Backend code is unchanged. Existing offline/backend regression evidence remains in `release-evidence.json`; those suites were not rerun for this window-only change.

## Reproduce

Install development-only `tauri-driver` and a WebKitWebDriver matching the host WebKitGTK version. Neither is included as an application dependency. With a desktop session environment set:

```sh
GDK_BACKEND=x11 python3 scripts/test_window_controls.py \
  --application /usr/bin/billflow-tauri \
  --native-driver /path/to/WebKitWebDriver \
  --output /tmp/billflow-window-x11.json
```

Repeat with `GDK_BACKEND=wayland` and a valid `WAYLAND_DISPLAY`. Build/install with `npm run tauri:build -- --bundles deb` and `sudo dpkg -i target/release/bundle/deb/BillFlow_1.0.0_amd64.deb`.

## Remaining platform checks

Physical pointer dragging, edge resizing, and OS snapping still need manual checks. An XTest experiment delivered the header mousedown but did not move the window under this compositor; automation is not proof that the physical gesture works. WebDriver double-click does verify the real native maximize transition. Secondary customer-display controls share the tested fallback but were not separately exercised. Windows build/runtime is unavailable on this host, so Windows window behavior remains unverified.
