# Monitoring dashboard specification — planned, not implemented

Update 2026-12-05: the owner-requested P1 interface now has Overview, Monitoring,
Reports and Research, simple calendar replay and explicit missing-data states.
The separate urgent presentation interface adds Inspections and uses genuine
SpaceNet imagery. [Implemented scope and testing](reviews/P1-presentation.md).
The specification below retains the long-term requirements; GIS import and
verified public-land operation are not claimed complete.

Goal: a nontechnical Panchayat user can understand data availability, changes requiring review and evidence in under a minute. Keep current Streamlit, Python, SQLite and local/offline design; no framework rewrite. Research remains the default and verified mode remains disabled until all eligibility gates pass.

## Navigation
1. Monitoring (default): village/research area selector (only configured real AOIs), mode and clearly dated imagery status, latest usable pair, last run, sensor status, valid coverage, model validation warning; primary button Run historical analysis with friendly date control that maps to explicit UTC cutoff. Label archived replay vs actual live acquisition. Do not offer a fake live refresh or fake multiple villages.
2. Review observations: map with boundary/imagery extent and real candidate polygons, list with location/area/date/score type/review status, filter/select and view before/after imagery, validity, radar contextual evidence, model and evidence ZIP. Empty state distinguishes no threshold exceedance/abstention, no usable imagery, failure, no records and actual verified no-change evidence. Research mode never shows confirmed/suspected encroachment claims.
3. Data readiness: source/date/CRS/license/coverage, optical and radar dates and role, parcel verification and approval/field data status, reason for disabled verified mode, instructions for supplying missing inputs. Distinguish village outline, unverified cadastral reference and verified public parcels; never display quarantined geometry as eligible.
4. Research and benchmarks: preserve Amone details, OSCD Rio/Dubai overlays, ground truth and false positives/misses, frozen SpaceNet 7 A/B/control results, Method C failed radiometry, provenance and evidence downloads. Make explicit the two different datasets/tasks; control is not C. Explain precision/recall in plain words.
5. Settings/advanced: replay date/time, scan kind, resource/cadence status and diagnostics. Do not imply settings are applied unless wired; do not expose secrets.

## Map and review details
Use existing local geometry and map capabilities, fit bounds to real AOI, provide clear legend and offline fallback. Optional online basemap only when requested/available with attribution. Display no invented assets or locations; only real observations or explicitly separated synthetic test fixture mode (not default). Use neutral colors for unknown and meaningful review states, text labels in addition to color. Show source resolution, uncertainty and dates; optical and radar side by side, not false fusion. When available, distinguish candidate polygons and verified parcel intersections. Approval unknown and official review pending are legitimate states; field outcomes require evidence and a recorded official reference. No identity allegations or enforcement.

## Acceptance
- New user can run the packaged Amone replay, find imagery, map, results and evidence without knowing ISO syntax; exact historical cutoff available for reproducibility.
- Real Amone abstention shows unverified outcome, not a green 'safe' result. Radar labeled independent evidence until fusion validated. Show real 85.41% optical and 94.85% radar coverage for qualified example only from actual metadata.
- No verified public parcel -> mode disabled with precise explanation; no UI bypass; no fake alerts or hardcoded metrics.
- Real benchmark pages and model comparison remain available and exports retain provenance and checksums.
- Headless/browser smoke, tests for no-data/abstain/missing radar/blocked eligibility, actual Windows launch and original presentation regression. Screenshots and actual test evidence in sanitized review. Keep original presentation package intact.
