# Derivco BCM Tool (local build)

A local-first web app covering all five pillars of the BCM programme, plus live crisis monitoring:

- **Site Risk Assessment** — threat register per site (category, likelihood, five-dimension impact
  scoring, RTO, recovery strategy), mirroring the structure of `BIA Cape Town.xlsx`.
- **Business Impact Analysis (BIA)** — critical process register per entity/business unit (RTO, RPO,
  MTPD, dependencies, systems, WFH capability), mirroring the structure of `Sample_2_BIA.xlsx`.
- **Business Continuity Plan (BCP)** — one plan per site (scope, ownership, revision history, key
  internal contacts, site functions, incident management agenda, key supplier/emergency contacts,
  abbreviations), mirroring the structure of `Derivco_BCP_Cape Town.docx`. A BCP's Recovery Solutions
  and Threat Analysis sections are *not* duplicated — they render straight from that site's Threat &
  Risk Register (site_threats), which now also carries a per-threat "Actions" field, so risk data and
  BCP data can't drift apart from being edited in two places.
- **Crisis Management Plan** — one group-wide plan (not site-scoped): purpose/scope, activation
  process, CMT roster and role authorities, the scenario-response playbook, severity (P1-P4) guideline,
  definitions, and branding/communications guidance, mirroring the structure of
  `Derivco Crisis Management Plan_v2.0.docx`.
- **Test & Exercise** — a log of BCP tests/drills (many per site over time): mandate, method/scenario,
  results (start/end time, RTO, test level achieved, success), attendance register, lessons learned, and
  follow-up actions, mirroring the structure of `Derivco_Test and Exercise Report_Durban.docx`.
- **Incidents** — a log of *real* events (as opposed to `site_threats`, the hypothetical risk register):
  title, category, scope (Site / Multi-Site / Crisis), severity (Low-Critical, reusing the same rating
  scale and badge colours as Site Risk Assessment), status (Open / Monitoring / Resolved / Closed),
  whether the Crisis Management Plan was activated, which site(s) are affected (many-to-many, so a
  Multi-Site incident lists more than one), a chronological timeline of updates, and lessons learned.
  There's no source document behind this one — it was designed from scratch, reusing the vocabulary
  already established elsewhere in the tool (severity scale, the Site/Multi-Site/Crisis distinction the
  Durban BCP's Pocket Guide and the Crisis Management Plan both already draw) rather than inventing a
  new one.

- **Crisis Monitor** — `crisis-news-tracker.html` (live news/weather/conflict-zone tracking), reachable
  from the "Crisis Monitor" nav tab at `/crisis-monitor`. This route serves the file directly from its
  canonical location on the Compliance team's SharePoint-synced library — by default,
  `%USERPROFILE%\Derivco (Pty) Limited\General Compliance - Compliance Working Documents\Risk and
  Assurance\Business Resilience\10. Tools\crisis-news-tracker.html`, computed from *your own* Windows
  profile (`DEFAULT_CRISIS_TRACKER_PATH` in `app.py`), not a hardcoded username — rather than a copy
  under `static/`, so the dashboard always reflects that copy. Set `CRISIS_TRACKER_LIVE_PATH` in `.env`
  to override this if your copy of that library synced under a different folder name or location. A
  Windows Task Scheduler job (`update_crisis_tracker.py`, next to that file) refreshes its weather data
  from a live API roughly every 4 hours; it does not touch the conflict-zone narrative text, which is
  maintained by hand. The page is served as-is (a "Back to BCM Tool Dashboard" link was added, and its
  logo points at the shared `static/derivco-logo.png`) rather than rewritten into a Jinja template,
  since it's a large self-contained HTML/JS page and rewriting it risked breaking its client-side
  map/feed logic for no benefit. If that SharePoint library isn't synced on the machine running this
  app (and no override is set), `/crisis-monitor` shows a friendly "unavailable" page instead of
  crashing.
- **Reporting** — a Monthly Report at `/reports`, defaulting to the current month with Prev/Next Month
  navigation and a Print/Save-as-PDF button. It's a point-in-time snapshot of current data (Site Risk
  Assessment summary, BCP status, BIA + Crisis Management Plan status, Test & Exercise activity and
  open follow-up actions) generated live on each request — it is **not** filtered to transactions that
  happened within the selected month, since dates are recorded inconsistently across the imported
  source documents (some as ISO dates, some as prose like "30th June 2026") and reliably parsing every
  format wasn't worth the fragility for what is meant to be a monthly status snapshot, not a strict
  activity log.

## Setup (first time only)

```powershell
cd bcm_tool
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Open `.env` and set `SECRET_KEY` to a random value (a `.env` with a working local value is already
included for convenience, but generate your own if you share this folder):

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

## Tests

```powershell
pip install -r requirements.txt -r requirements-dev.txt
pytest
```

Covers the matching/import logic in `import_existing.py` that has already caused one silent
data-corruption bug in production (see "Bug found and fixed while importing Richmond's BCP" above) —
`tests/test_threat_matching.py` locks in `_best_threat_match()`'s behaviour, including the exact
Power Outage/Water Outage confusion described there, and `tests/test_richmond_import.py` runs
`import_richmond_bcp()`'s positional-matching path end-to-end against a small fixture document.
`tests/test_site_risk_imports.py` extends the same pattern to the other bespoke per-site
importers: `import_pretoria_site_risk` (merged category+description cell), `import_iom_site_risk`
(the extra "Number of Staff" row that shifts every field below it, handled by a label-based lookup
instead of fixed cell references), and `import_richmond_site_risk` (likelihood/impact as text
labels instead of raw numbers, and the "examples of previous events" merge into
`assumptions_dependencies`). Every test uses an in-memory database (`tests/conftest.py`) and its own
fixture files — never `bcm_tool.db` or the real source documents. Run `pytest` before committing any
change to `import_existing.py`.

## Seed the database with the existing source documents

```powershell
python import_existing.py
```

### Source files and their current status

The importer looks for these files in the parent `AI_Tool` folder (see the constants at the top of
`import_existing.py`). Status checked 25 November 2026. Each importer checks that its file exists and
skips it with a message if not, so re-running the script is safe even when a file is absent. The live
`bcm_tool.db` is already populated, so none of this is needed for day-to-day use.

| Source file | Imported into | Status |
|---|---|---|
| `BIA Cape Town.xlsx` | Cape Town site risk assessment | Present |
| `BIA Pretoria.xlsx` | Pretoria site risk assessment | Present |
| `BIA_IOM.xlsx` | Isle of Man site risk assessment | Present |
| `BIA_Richmond.xlsx` | Richmond site risk assessment | Present |
| `Derivco_BCP_Cape Town.docx` | Cape Town BCP | Present |
| `Derivco_BCP_Durban.docx` | Durban BCP and site/threat register | Present |
| `Derivco_BCP_PTA.docx` | Pretoria BCP | Present |
| `Derivco_BCP_IOM.docx` | Isle of Man BCP | Present |
| `Derivco_BCP_Richmond.docx` | Richmond BCP | Present |
| `Derivco_Test and Exercise Report_Durban.docx` | Durban test & exercise record | Present |
| `Derivco_Test and Exercise Report Cape Town.docx` | Cape Town test & exercise record | Present |
| `Derivco_Test and Exercise Report Pretoria.docx` | Pretoria test & exercise record | Present |
| `Sample_2_BIA.xlsx` | Sample process-based BIA | **Not in the folder.** The BIA import is skipped. The BIA already in the database came from this file and is unaffected. |
| `Derivco Crisis Management Plan_v2.0.docx` | Group Crisis Management Plan | In the folder. First run imports everything; re-runs sync only the version history, CMT roster and any new scenarios/definitions (tool-edited text sections and roles are left alone). Tables are found by header, not position. |
| `Contacts (+Stakeholders) Directory.xlsx` | Nothing (referenced only) | Pretoria's BCP points to this external directory. It is not available to import. |

Test & exercise reports for Isle of Man (`Derivco_Test and Exercise Report_IOM.docx`) and Richmond
(`Derivco_Test and Exercise Results Richmond_November 2025.docx`) are in the folder but have no
importer; those records were entered through the UI. Do not re-run the importer expecting to recreate
them.

This reads the source documents listed in "Source files and their current status" below from the
parent `AI_Tool` folder and loads them into
`bcm_tool.db` (a local SQLite file, created automatically). Pretoria's site record is created bare (name
only) by the Test & Exercise import, then filled in by the Site Assessment import once its data is
available; Isle of Man's and Richmond's sites are each created directly by their own Site Assessment
import, since no other source document exists for them. None of `BIA Pretoria.xlsx`, `BIA_IOM.xlsx`, or
`BIA_Richmond.xlsx` are
structurally identical to `BIA Cape Town.xlsx` despite the shared naming convention, so each has its own
dedicated importer (`import_pretoria_site_risk`, `import_iom_site_risk`, `import_richmond_site_risk`)
rather than reusing `import_site_risk_assessment` as-is:

- Pretoria and IOM combine category and description in one cell instead of separate columns, and
  spread likelihood across five columns (Rare..Almost Certain, score entered under whichever applies)
  instead of one.
- IOM's Details sheet also inserts an extra "Number of Staff" row that Cape Town/Pretoria don't have,
  shifting every row below it down by two — so that importer looks up each field by its row label
  instead of a fixed cell reference, to stay correct even if a future site's layout shifts again.
- Richmond encodes likelihood and impact as text labels (e.g. "3 (Possible)", "5 (Critical)") rather
  than raw numbers, and — more significantly — its sheet computes its own Risk Score as
  Likelihood × **Average** Impact, not Likelihood × **Highest** Impact like every other site (and like
  the "Overall Risk Score Key" explicitly documented in `BIA Cape Town.xlsx`). The raw likelihood/impact
  figures are imported faithfully, but the app always computes Overall Risk Score the standard
  (highest-impact) way for consistency across sites, so **the rating shown in the app will not match
  the number written in Richmond's own spreadsheet**. The workbook also contains a "Previous" sheet with
  the same layout but clearly unrelated data (references to Malta — desalination plants, Valletta,
  harbour/ferry incidents — left over from a copy-pasted template), which is deliberately not imported.

**Data quality note that recurred a second time**: `Derivco_BCP_IOM.docx`'s own "Threat Analysis" table
is not IOM's data — its Impact figures (3.2, 2.6, 1.8, 1.4, 2.8, 3.6, 2.2, 3.2, 2.4, 2.4) are identical,
in the same order, to Richmond's "Average Impact" column, i.e. left over from the same copy-pasted
template pattern seen in `BIA_Richmond.xlsx`'s "Previous" sheet. `import_iom_bcp` never reads this table
at all — Recovery Solutions rows are matched onto the (correct) site_threats already imported from
`BIA_IOM.xlsx` by fuzzy text matching on the Incident Types column, not by position or by cross-checking
numbers, specifically because those numbers cannot be trusted. The IOM BCP also has a "Crisis Management
Team" table that duplicates the group-wide Crisis Management Plan roster rather than site-specific
contacts, so it's skipped too — Key Internal Contacts for IOM comes from its other two contact tables
("IOM Incident Management Team" and "Technology Team") instead. `Derivco_BCP_Richmond.docx` has the same
9-table shape (including the same redundant "Crisis Management Team" table, skipped the same way), but
its own "Threat Analysis" table checks out this time — it matches site_threats exactly, confirming it's
genuinely Richmond's data and not another copy-paste artifact.

**Bug found and fixed while importing Richmond's BCP**: `_best_threat_match` (used to match a BCP's
Recovery Solutions rows onto existing `site_threats`) originally matched on `description` alone. Several
of Richmond's threats are bare single-word categories with no natural split point (e.g. "Violent Crime"),
leaving `description` empty — matching against an empty string always scores 0 in `SequenceMatcher`,
which doesn't just produce a false "unmatched" result, it can let a *different*, wrong row silently win
the comparison instead (confirmed: "Power Outage"'s Actions were being written onto the "Water Outage"
threat, not caught by any warning, since both rows' own correct action text happened to be identical -
masking the mismatch). Fixed by matching on `category + description` combined, which is strictly better
information and doesn't regress sites where `description` was already populated. Even after that fix,
`Power Outage` and `Water Outage` remained too close in raw character-sequence similarity to reliably
tell apart by text alone, so `import_richmond_bcp` uses positional matching instead (justified because
Table 7 in that same document was independently verified to match `site_threats` in this exact row
order) — a reminder that "no warning printed" is not the same as "verified correct"; each BCP import was
checked by comparing actual imported values against the source document, not just by the absence of a
matching warning. This exact scenario is now locked in by `tests/test_threat_matching.py` and
`tests/test_richmond_import.py` (see Tests, above) — including a test confirming that
category+description matching still cannot reliably tell "Power Outage" and "Water Outage" apart on
its own, which is why the positional-matching path exists and must not be removed.

The three Test & Exercise reports, by contrast, share one importer (`import_test_exercise_report`),
confirmed identical in table structure across sites, rather than duplicating the parsing logic per
site. Safe to re-run — it
skips a source file if a record with the same name has already been imported, **except** the BIA import,
which tracks a `source_file` column instead of matching on the entity's display name — the display name
is meant to be user-editable (e.g. renamed via the UI), so matching on it broke re-import safety once
renamed, and did in fact create a duplicate BIA before this was caught and fixed. The Cape Town and
Pretoria BCP imports each match their "Recovery Solutions" rows onto the site's existing threat register
by similarity (the BIA/BCP pair for a site doesn't always word incidents identically), and print a
warning if any row can't be matched confidently — only the new "Actions" field is added; RTO/Recovery
Strategy/Assumptions are left as already imported from the BIA, since both documents already agree on
them for Pretoria (Cape Town's BCP doesn't carry those fields at all). Durban has no separate
risk-assessment spreadsheet, so its site and threat register are created directly from its BCP's
condensed Threat Analysis table (a single aggregate impact score per threat, rather than Cape Town's
five-category breakdown — noted on each imported threat). Pretoria's BCP has yet another distinct
layout again — no Site Functions or Key Supplier/Emergency Contacts tables (its supplier contacts are
just a pointer to an external directory file that isn't available to import), so those sections are
simply absent from what gets imported for it, rather than guessed at. The Test & Exercise report uses
several merged-cell Yes/No/High-Medium-Low checkbox tables — the import detects real cell merges (by
comparing adjacent cells' underlying XML elements, not Python object ids, which can be unreliable) rather
than guessing from the flattened text.

## Site display order

Sites are listed in a fixed order everywhere in the app — Durban, Cape Town, Pretoria, Isle of Man,
Richmond — rather than alphabetically. This is a `CASE name WHEN 'Durban' THEN 1 ... END` expression
inlined into every query that orders sites (dashboard, Sites list, BCP/Test & Exercise/Incident lists
and forms, Monthly Report). A site not in that list sorts last rather than erroring. There's no single
shared constant for this — it's repeated per-query — so if the order needs to change, or a new site
needs adding to it, search `app.py` for `CASE name` / `CASE s.name`.

## Run

```powershell
python app.py
```

Then open http://127.0.0.1:5000 in a browser. Stop the server with Ctrl+C.

## Backups

`bcm_tool.db` lives inside this OneDrive-synced folder, and OneDrive sync history is not a real
backup (a bad write, delete, or ransomware event syncs to every device just as fast as a good one).
`backup_db.py` copies `bcm_tool.db` to `%USERPROFILE%\BCM_Tool_Backups\` — a plain folder under the
user profile root, outside both this OneDrive-synced tree and `%LOCALAPPDATA%` — as a timestamped
file, using SQLite's online backup API so it's safe to run while the app is running. It keeps the
most recent 30 backups and prunes older ones, logging each run to `backup.log` in that same folder.

A Windows Scheduled Task named **BCM Tool DB Backup** runs it daily at 09:00 under the current user
account. Check its status any time with:

```powershell
Get-ScheduledTaskInfo -TaskName "BCM Tool DB Backup"
```

To run a backup on demand: `python backup_db.py`.

> **Why not `%LOCALAPPDATA%`?** This project runs on the Microsoft Store-packaged Python
> interpreter, which has its file system access to `%LOCALAPPDATA%` silently redirected by Windows
> to a per-package virtualized folder (`AppData\Local\Packages\<PackageFamilyName>\LocalCache\Local\...`).
> A script using that interpreter to write to `%LOCALAPPDATA%` would appear to succeed, but the file
> would land somewhere no other tool, user, or future Python install could find — defeating the point
> of an independent backup. A plain folder under the profile root avoids that redirection.

## What's in the database

`bcm_tool.db` is a single SQLite file — no server setup needed. Table layout is in `schema.sql`:

- `sites`, `site_threats`, `site_notes`, `site_roles` — Site Risk Assessment module
- `bias`, `bia_stakeholders`, `bia_versions`, `bia_processes`, `systems_master` — BIA module
- `bcps`, `bcp_versions`, `bcp_contacts`, `bcp_site_functions`, `bcp_incident_tasks`,
  `bcp_supplier_contacts`, `bcp_abbreviations`, `bcp_pocket_guide_steps` — BCP module (one `bcps` row
  per site). The Pocket Guide table is optional — only some sites' BCPs include a fast-reference
  decision-flow section.
- `crisis_plans`, `crisis_plan_versions`, `crisis_team_contacts`, `crisis_team_roles`,
  `crisis_scenario_actions`, `crisis_definitions`, `crisis_severity_levels` — Crisis Management Plan
  module (group-wide, not linked to a site)
- `test_exercises`, `test_exercise_attendees`, `test_exercise_actions` — Test & Exercise module (many
  `test_exercises` rows per site, since a plan is normally tested repeatedly over time)

### Disaster Recovery (DR) is not part of this tool

DR functionality was separated out of the BCMS Tool and is handled as its own tool; the design basis is
in `Derivco_BCM_Tool_Architecture_Reference_for_DR_Tool.docx` in the parent folder. This app has no DR
routes, templates or schema. The pre-separation database snapshots
(`bcm_tool.db.bak-before-dr-separation` and `bcm_tool.db.bak-before-revert-to-shared`) are kept for
reference only.

**Former `dr_*` tables:** exported to the DR tool's own database (`AI_Tool_DR/dr_tool/dr_tool.db`) and
dropped from `bcm_tool.db` on 26 Nov 2026 (`dr_systems` 130 rows, `dr_tests` 1, `dr_test_attendees` 5,
`dr_test_actions` 0; row-for-row verified). A pre-drop copy of the database is kept as
`bcm_tool.db.bak-before-dr-tables-dropped-20261126`.

Overall Risk Score = Likelihood × Impact Score (the highest of the five impact dimensions), and a
site's Overall Rating is the average Overall Risk Score across its threats, mapped through the same
Low/Medium/High/Critical bands used in `BIA Cape Town.xlsx`. Both are computed on the fly, not stored,
so they never go stale if you edit a threat.

## Notes on scope and security

- This is a **local, single-user** build intended to run on your own PC while the BIA and Site Risk
  Assessment modules are validated. It has no authentication.
- `.env` and `bcm_tool.db` are excluded from version control via `.gitignore` — never commit them.
- Before this tool is used by anyone beyond you, or hosted anywhere other than your own machine, engage
  the AI Engineering team on hosting and secrets management — see the build plan document for detail.
- `FLASK_DEBUG` defaults to `false` (both in `app.py`'s fallback and in `.env.example`) — Werkzeug's
  interactive debugger allows arbitrary code execution from a browser, not just a stack-trace leak, so
  only turn it on in `.env` while actively debugging locally, never anywhere else reachable.
- Unhandled exceptions are caught by a global `@app.errorhandler(Exception)` and logged with a full
  stack trace to `logs/app.log` (rotating, excluded from version control) instead of reaching the
  browser as a Werkzeug traceback or a bare default error page — check that file first when something
  goes wrong. Database connections are request-scoped via Flask's `g` and closed once per request by
  `@app.teardown_appcontext`, so a connection is never leaked even when a route raises.
- All 57 `<form method="post">` instances carry a CSRF token, checked by `Flask-WTF`'s `CSRFProtect`
  (`app.py`). A missing/invalid token is handled distinctly from a real error — logged at WARNING via
  a dedicated `@app.errorhandler(CSRFError)`, not the catch-all above — and shows a "please try again"
  message (HTTP 400) rather than failing silently or looking like an application bug.

## Next steps

1. Add BIAs for the remaining sites, and fill in missing threat Actions, through the UI.
2. Record RTO achieved vs target on each test exercise.
3. See `20261125_BCMS_Tool_Recommended_Improvements.docx` in the parent folder for the full list of
   recommended improvements, and take authentication, hosting and secrets management to the AI
   Engineering team before anyone else uses the tool.
#   B C M S - T o o l  
 