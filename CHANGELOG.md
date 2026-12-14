# Changelog

All notable changes to the BCMS Tool. Newest first. Dates are commit dates.

## 2026-12-14
- Crisis Management Plan importer now reads `Derivco Crisis Management Plan_v2.0.docx` (new table layout: no roles table, 3-column CMT roster) and finds tables by header.
- Re-running it syncs version history (now V1.3 and V2.0 of 15/05/2026), the CMT roster and new scenarios/definitions without overwriting tool-edited text or responsibilities. Added tests.

## 2026-12-09
- Imported the Richmond Test & Exercise report of 3 Nov 2026 (`Derivco_Test and Exercise Report Richmond.docx`) as a new exercise; added it to the importer.
- The Test & Exercise importer now converts prose dates ("3rd November 2026") to ISO, so re-running it no longer duplicates records already stored with ISO dates. Added tests.

## 2026-11-26
- Removed the four `dr_*` tables from `bcm_tool.db`; they were exported to the DR tool's own database.
- Replaced the site-ordering `CASE` SQL repeated in 15 queries with one `site_order()` helper in `app.py`.
- Deleted the leftover debug file `step1_dump.txt`.
- Added this changelog.

## 2026-11-25
- Unknown URLs and 405/400 errors now return the correct HTTP status and a friendly page instead of a logged 500.
- Added BCP contact editing and clickable links in rich text; updated detail templates.
- Refreshed the README: source-file status table and DR separation note.

## 2026-09-18
- BCP sub-sections reverted to read-only; clickable link support; IOM BIA filename synced.

## 2026-09-16
- Managing an Incident reverted to read-only display in the BCP detail.
- Renamed BCM Tool to BCMS Tool; BCP sub-sections made editable; governance references added.

## 2026-09-07
- Extended regression tests to the other per-site importers.
- Added an independent database backup routine outside OneDrive sync.
- Initial commit: tool brought under version control.
