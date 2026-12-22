# Startup profile wizard UI update — 2.12.15

This release restructures the startup profile editor into four navigable sections:

1. Startup Details 1 — identity, DPIIT recognition, business concept and innovation.
2. Startup Details 2 — industry, sector, entity type, IPR and Udyam details.
3. Company Registration — incorporation, registered address, PAN, GST and TAN.
4. Founder Details — founder/co-founder contact, identity, documents and equity.

The update follows the four-step information architecture documented in the official StartinUP user manual, while retaining NFED branding and its existing application/database behaviour. It does not represent or imply government affiliation.

## Apply

Copy the contents of this package over the existing OfficeFlow repository, preserving the directory structure. Then commit and push. No Supabase migration is required because the database schema and routes are unchanged.

```bash
git add .
git commit -m "Redesign startup profile as four-step workflow"
git push
```

## Notes

- Existing startup profile records, encrypted identifiers, private document metadata and stored files are retained.
- Existing Founder completion validation and shared Founder/Co-founder login policy remain server-enforced.
- Admin/Executive fields remain optional; Founder-required fields and documents remain mandatory.
- CSS is mirrored in `static/style.css` and `public/static/style.css`.
