# Brand delivery verification

**Recommendation** · ASHA Bahi, 21/25. It led ASHA Didi (18), Bolo (17), Hisaab (17), and Dehleez (16). Mediklik’s exact-name Indian healthcare product and GeoMedico’s ASHA Didi App tipped the decision. Google Play India and Apple India surfaced no exact ASHA Bahi match in the initial check. The current release artwork uses ASHA Didi, the submitted name. [Scores and clash checks](NAME.md)

**Screenshots** · The [brand sheet](brand-sheet.png) is 1440 × 1949. The [live home screenshot](app-with-logo.png) is 412 × 915 and was captured in Orca at `http://localhost:3000` from the local production build with seeded demo data. The header loaded `/icons/favicon.svg` at 38 × 38 CSS pixels, and the link’s accessible name was ASHA Didi. The [GitHub social preview](social-preview.png) is 1280 × 640 and the [README banner](readme-banner.png) is 1600 × 400.

**Icons** · All six app icon assets returned HTTP 200 from the local build and match the exports in `brand/icons/` byte for byte. The opaque 512 px maskable asset’s artwork reaches 183.5 px from center, inside the 204.8 px safe radius. The ICO contains 16, 32, and 48 px frames. The SVG icon was inspected at 16, 32, and 48 px in the brand sheet. The offline HTML sheet fit the viewport without horizontal overflow at 320, 412, 600, 1024, and 1440 px.

## Files created

- `brand/NAME.md`, `brand/BRAND.md`, `brand/VERIFICATION.md`
- `brand/logo-mark.svg`, `brand/logo-mark-white.svg`, `brand/logo-mark-mono.svg`, `brand/logo-wordmark.svg`
- `brand/explorations/directions.svg`, `brand/render_assets.py`
- `brand/brand-sheet.html`, `brand/brand-sheet.png`, `brand/social-preview.png`, `brand/readme-banner.png`, `brand/app-with-logo.png`
- `brand/icons/icon-192.png`, `brand/icons/icon-512.png`, `brand/icons/icon-512-maskable.png`
- `brand/icons/apple-touch-icon.png`, `brand/icons/favicon.ico`, `brand/icons/favicon.svg`
- `web/public/icons/icon-192.png`, `web/public/icons/icon-512.png`, `web/public/icons/icon-512-maskable.png`
- `web/public/icons/apple-touch-icon.png`, `web/public/icons/favicon.ico`, `web/public/icons/favicon.svg`

The app changes are in `README.md`, `web/index.html`, `web/public/manifest.webmanifest`, and the image source in `web/src/screens.tsx`. The two placeholder SVGs in `web/public/icons/` were removed.

## Build and TypeScript

Both commands ran from `web/`.

```text
vite v6.4.6 building for production...
transforming...
✓ 33 modules transformed.
rendering chunks...
computing gzip size...
dist/index.html                   1.15 kB │ gzip:  0.56 kB
dist/assets/index-CdVjE4NI.css   13.29 kB │ gzip:  3.86 kB
dist/assets/index-JMg_CW5v.js   185.44 kB │ gzip: 60.69 kB
✓ built in 556ms
npm run build exit 0
npx tsc --noEmit -p . exit 0
```

The standalone TypeScript command emitted no diagnostics. The launcher assets and safe zone were checked in Chromium and by pixel measurements. Installation on physical Android and iOS devices remains unverified.
