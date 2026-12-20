# OfficeFlow 2.12.12 — Responsive sidebar patch

This release addresses inconsistent sidebar sizing between devices and stale browser CSS caches.

## Changes
- Versioned the shared CSS, favicon, and logo URLs in the base and login templates as `2.12.12` so other devices request the current assets instead of reusing cached `2.12.8` files.
- Made the navigation drawer width fluid on narrow screens.
- Added safe-area-aware padding for phones with display cutouts and home indicators.
- Kept navigation links independently scrollable when the screen is short or shown in landscape.
- Added dynamic viewport-height handling and synchronized `static/style.css` with `public/static/style.css`.

## Deploy
Copy the contents of this release over the existing repository (do not copy `.env`, local databases, uploads, or backups), commit the changes to the Vercel-connected branch, and push. After deployment, reload the site on each device. If a device still shows old styling, hard-refresh once to clear its old cached page.
