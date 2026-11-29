# BillFlow — 30-second film, review

## What was built

- Storyline 1, **“One bill, start to finish”**: real POS → split Cash + UPI checkout → completed invoice → Analytics.
- 1920 × 1080, 30 fps, 30.0 s, 900 frames. Delivery file: `renders/billflow-30s.mp4`.
- Every screen is a capture of the running BillFlow app at 2× pixel density, not a mockup: `assets/screens/c02-pos-cart.png`, `c03-checkout-split.png`, `c04-invoice.png`, `c06-analytics.png`, and the isolated cart panel `cart-panel.png`. Values (₹1,981.28 bill, ₹1,000.00 cash, ₹981.28 UPI, ₹134.28 GST, ₹88,128.91 invoiced, ₹64,557.25 collected) are the app’s own persisted data from the seeded demo.
- The app’s own Inter and Inter Tight woff2 files are bundled in `assets/fonts/`; the end card uses the project’s `assets/icon.png`.
- Music is the local instrumental score from the user’s existing `Desktop/full/videos/shiftai-motion-picture/audio/music.wav` (100 BPM, 27.6 s). No HeyGen/music provider was signed in, so this reuse was the only non-silent path that did not synthesize a new track. SFX are the bundled media-use clicks, pops, whooshes, riser and sub impact, credited in `assets/audio/SFX-CREDITS.md`.

## Creative calls

- **Screenshots were not attached to the request.** The “see new screenshots” message arrived with `attachments: []`, and no new image files were in the repo. I launched the current app against a fresh seeded Postgres database and captured the live screens at 1920 × 1080 (2×), including the new payroll KPI in Analytics and the cart’s Customer Display control.
- **Dashboard → Analytics.** The Dashboard’s “Today’s profit” KPI renders **“Unavailable”** for this demo data. It is real, but it undermines the payoff, so the insight beat uses the real Analytics screen instead. The story still ends on the business result.
- **Cart isolation.** The cart is captured as its own element so the punch-ins show only the cart, with no neighbouring product card bleeding into frame. The full POS is used for the establishing shot and the hook.
- **End card.** Real app icon on a white tile, wordmark in Inter Tight, violet rule, tagline. No invented URL or button because the project has no public marketing URL.
- **Sound clock.** Cuts sit on the 100 BPM grid: 0, 3.0, 9.6, 16.8, 20.4, 26.4, 30.0 s. The score’s resolve lands at 26.4 with the mark.

## Measured

- `hyperframes check`: 0 lint errors, 0 lint warnings, 0 runtime errors, 0 layout errors/warnings.
- `hyperframes audio` on the render: 30.000 s, **−16.2 LUFS integrated**, **−1.1 dBTP true peak**, 0 clipped samples, 1.5 s intentional silent tail under the end-card hold.
- `hyperframes timeline`: root duration 30 s; scene slots 0–3, 3–9.6, 9.6–16.8, 16.8–20.4, 20.4–26.4, 26.4–30.
- Phone-width review sheet checked at 360 px: “One bill.”, “Cash + UPI.”, “Paid.”, “Every sale, accounted for.”, the tagline and the real totals remain readable.

## Not checked

- **Sound was measured, not heard.** No one listened to the final mix; the score is reused from another local project and may not be the ideal register for BillFlow.
- No voiceover, per the request and the source material.
- The app was running with Vite hot reload while screenshots were taken; two captures are minutes apart. The isolated cart panel includes the “Customer Display” control that the earlier full-screen capture did not show. It is off-screen in the cart punch-ins, so no frame shows the mismatch.

## Weakest shot / next change

The cart beat at 3.2× shows all three rows at once rather than one product per punch-in; the 0.6 s pans between rows read as a scan, not three separate product beats. With more time I would capture each cart row as its own element and cut them one per beat, or reduce the zoom so the whole cart is composed once and held. The hook’s window also leaves a sliver of the previous product card at the left edge; a 40 px white edge fade would finish that crop.

## Warnings kept on purpose

None. `check` is clean.

## Editing

Open the project in the HyperFrames desktop app or run `npx hyperframes preview`. The tagline and closing line are variables (`tagline`, `cta`). Scene timings live in `index.html`; each scene is a separate file in `compositions/`.
