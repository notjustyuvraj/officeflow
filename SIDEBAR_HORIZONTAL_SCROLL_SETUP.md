# NFED OfficeFlow 2.12.28 — Sidebar horizontal scrolling

## What changed

The workspace sidebar navigation now supports both horizontal and vertical scrolling. Long navigation labels remain on one line instead of wrapping or being clipped. Scroll horizontally inside the navigation list to reveal the complete label; the sidebar itself keeps its existing width and position.

## Deployment

1. Replace the existing project files with the contents of this ZIP.
2. Commit and push the changes to the connected GitHub repository.
3. Deploy through Vercel.
4. Hard-refresh the browser (Ctrl+Shift+R) if the old stylesheet remains cached.

## Database

No SQL migration, database change, environment-variable change, or data migration is required for this release.

## Verification

A regression test checks that the sidebar keeps vertical scrolling and has horizontal scrolling enabled, and that long links use a non-wrapping intrinsic width.
