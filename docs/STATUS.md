# Actual progress — new repository

## Latest owner-prioritized delivery — 2026-12-05

P1 interface improvements preserved and tested. Separate presentation mode is
implemented at localhost:8503 via `Launch-Presentation.cmd`, with genuine SpaceNet
monthly imagery, 346 reference-guided RGB-change candidates, interactive map and
comparison, persistent inspection notes and offline HTML reports. No retraining,
dependency changes or scientific gate changes. Core tests: 59 passed / 3 skipped;
real-data presentation and original research UI checks passed. One explicit test
review was backed up and removed; the delivered review queue is clean.
[Delivery guide](PRESENTATION_TODAY.md) · [Evidence and limitations](reviews/P1-presentation.md).
P1 GIS readiness, P2–P5 and outstanding M6–M8 gates remain open.

M0 through M5 passed their research gates on Linux x64 on 2026-12-01. On 2026-12-02 the Linux prototype replayed the Amone Sentinel-2 pair with independently qualified Sentinel-1 evidence and abstained. The Amone cadastral reference remains quarantined because its CRS is undeclared. Method C detection, native Windows execution and authoritative local validation remain pending.

| Module | State | Evidence |
|---|---|---|
| M0 Foundation | COMPLETE | [M0 evidence](reviews/M0.md), committed lock, 26 tests, Ruff and Linux doctor pass. Verified remote checkpoint `b28d145f4a6c360b064d845d0cb723bc39b3a8b3`. Native Windows pending. |
| M1 Data/GIS | COMPLETE | [M1 evidence](reviews/M1.md). Seed audit, research AOI, map, numeric optical pair, licensed OSCD Mumbai sample and private Drive restoration verified. The [official CDSE radar route](reviews/M7.md#live-cdse-acquisition-and-offline-replay) passed later. 36 tests and Ruff passed for M1. |
| M2 Preprocess/reference | COMPLETE | [M2 evidence](reviews/M2.md). Aligned actual pair at 85.41% shared AOI coverage, 2.06 m maximum measured residual and 30-day cadence. Exact offline rebuild from the M1 Drive copy passed. 40 tests and Ruff passed. |
| M3 Stage1/A | COMPLETE | [M3 evidence](reviews/M3.md). Real 24,000-pixel fit, validation-selected experimental threshold, two held-out sites, candidate and full scan metrics, actual Amone abstention. Provisional precision gate missed. Restored all ten benchmark sites from Drive. 44 tests and Ruff passed. |
| M4 MVP | COMPLETE | [M4 evidence](reviews/M4.md). Offline CLI and Streamlit replay, real Amone abstention, idempotent first full scan, evidence export, verified-mode refusal and private Drive state restore. Fresh clone and headless workflow passed. 48 tests and Ruff passed. |
| M5 B | COMPLETE | [Original pilot](reviews/M5.md) and [expanded A/B comparison](reviews/M5-expanded.md). Expanded to six training, two validation and two new test sites. A and B passed the 50% validation precision gate and missed 50% on the new sites. |
| M6 C | PARTIAL | [M6 evidence](reviews/M6.md#recovered-eight-revisit-before-and-after-inputs). The private copy reproduced all temporal measurements except timing on two real eight-revisit stacks. The raw checkpoint failed the radiometry check. Method C detection and the common A/B/C comparison remain unevaluated. |
| M7 Validation | PARTIAL | [M7 radar evidence](reviews/M7.md#live-cdse-acquisition-and-offline-replay). OAuth and exact-source CDSE acquisition passed. The Amone radar pair had 94.85% shared usable coverage and a 2.55 m maximum residual. Offline replay attached it as independent evidence. Native Windows and authoritative local validation remain open. |
| M8 Delivery | PARTIAL | The [research handoff](reviews/M8.md#verified-linux-radar-handoff) covers the verified Linux CLI and dashboard, model inventory, budget, and read-back and restore checks for the owner-only backups. Full acceptance awaits the remaining validation gates. |
Update per module: status COMPLETE/PARTIAL/BLOCKED/NOT_STARTED, date, exact inputs/output hashes, tests and observed results, code commit, remote checkpoint or downloadable archive, open blockers, next action. Separate research-ready and verified-ready. Never mark complete if mandatory gate unmet. 

Bootstrap partial test evidence: [reviews/bootstrap.md](reviews/bootstrap.md). No claim of target runtime compatibility.

The [presentation release](PRESENTATION.md) uses the verified Amone replay, independently labelled OSCD test sites and frozen SpaceNet 7 comparisons. Experimental development is frozen for delivery. The pending research gates above remain open.

## Local presentation handoff and resumed development — 2026-12-02
The owner supplied a local Codex execution report: Windows x64 portable Python 3.11.18, 95 pinned offline dependencies, pip check/doctor, Amone replay, benchmark overlays, model comparison, evidence export and launcher restart passed. All 12 listed payload checksums reportedly matched. A separate read of the actual browser tab confirmed the Rio benchmark view and metrics. Full native dev test suite and hashes have not been independently rerun in this documentation update. Earlier Windows-pending statements describe the prior Linux checkpoint; the packaged Windows demo is now reported working. M6/M7/M8 remain PARTIAL due to remaining research/operational gates. No source code or models changed in this handoff.
The presentation package is frozen at fac570d; the owner authorizes continued development on dev/prototype in a separate local checkout. [P0–P5 continuation plan](NEXT_PHASE.md), [operator UI spec](OPERATOR_UI.md), [local development](LOCAL_DEVELOPMENT.md). Preserve existing results and do not mark planned functionality as implemented.

## P0 native Windows development baseline — 2026-12-02

P0 COMPLETE for baseline recovery; scientific acceptance remains unchanged.
The separate Desktop/LAND/Government-land-monitoring checkout reproduced the
locked Python 3.11.18 Windows AMD64 baseline at b161935. All 12 delivery archives
and 181 internal presentation members verified; 60 data/evidence members restored
without the database, no data downloads or retraining. The installed presentation
application remained untouched (180 immutable member hashes matched afterward).
Doctor, Ruff and explicit development-environment dependency check passed.
Core pytest: 51 passed, 3 skipped (two optional ML tests and Windows symlink
permission), one upstream warning. Fresh Amone full inference abstained with
47,774 usable optical pixels; independent radar evidence, repeat-run equality,
export and SQLite restore passed. Rio/Dubai event counts reproduced. Browser
rendering passed after one reload; extended AppTest benchmark rerun timed out
and is explicitly not counted as passed. [Full P0 evidence and recovery](reviews/P0.md).

Next task: P1 simplified monitoring dashboard and genuine GIS readiness workflow,
including stable automated UI regression coverage. M6–M8 remain PARTIAL: native
core execution is now observed, but optional ML Windows checks, Method C,
authoritative public parcels, approval records and field validation remain open.

## 2026-12-05 — image-only presentation upgrade (owner-prioritized)

Supersedes the reference-guided presentation method for the active demo only.
Two verified existing SpaceNet RGB mosaics now drive image-only registration,
normalization, texture/difference detection and connected regions, without any
building-footprint input. Real original pilot monitoring extent supplies a
separate UTM intersection check, explicitly not cadastral ownership. Result:
368 regions, 108 overlapping; these are unvalidated review candidates, not
confirmed buildings or encroachment. Run `639220eaf90bf8c5fe7d`; result SHA256
`8cc1fd33bffe4daadb0e669c045b4c06664a5dc414c0dd305385ede92ad22786`.
Teacher unavailable in recovered package and Torch absent; user-authorized
fast image-only fallback uses existing dependencies. No training or downloads.
Updated map layers, priorities, compact inspection evidence and offline reports.
Original research and installed presentation preserved. Guide: PRESENTATION_TODAY.md.
Offline isolated workflow, source-corruption rejection, footprint-free exact
rebuild and review restart persistence passed. Full validation recorded below.

Final presentation UI now opens directly on Compare & review: side-by-side
imagery, a single Find changes button, readable Location numbers, inline review
and download. Default Location 03 is a visually checked example, not an accuracy
claim. Map and Research are optional tabs. No additional source download or model
training. Full regression: 61 passed, 3 skipped (Windows symlink and unavailable
Torch), 3 deprecation warnings; focused detector/report checks: 5 passed.
Ruff passes. Offline AppTest journey, persistence, footprint-free rebuild and
corruption rejection pass; rebuild 3.744 s in the last measured verification.
Runtime: separate user-local Python 3.11.18 on Windows. Browser visuals, map
selection and slider extremes inspected; corrected wide-panel slider alignment,
header rendering and button wrapping. Demo review rows in current run: zero.
Local 10-file backup: backups/presentation-20261205T015015Z.zip,
SHA256 772b024e1029f8651811d453d114023175826fdd92fc6568d1d77e5e99659b54.
Original reference-guided result remains historical; current result is image-only.
Next development task after the presentation: independent candidate evaluation
and recovery of compatible teacher weights, before making learned-model accuracy
claims. Original scientific gates remain open.
Browser acceptance on the final guided screen: Find changes completed with
368 regions / 108 overlaps; the Download report action emitted a real browser
download. Actual rendered before/after images, boundary map and selected-location
routing were inspected. The app is left running at http://127.0.0.1:8503/.

## 2026-12-05 — monthly monitoring and Panchayat review

Owner requested a simpler two-part system, multiple images and monthly changes.
Implemented Monitoring → persistent local Panchayat inbox → visit plan/outcome
→ downloadable evidence report. No external delivery or live acquisition is
claimed. UI has only two top-level destinations; optional filters/limits collapse.

Added eight source-verified ~4 m monthly images across two existing cohort sites
(May–Aug 2019), six adjacent comparisons. One cached source reused; seven necessary
public image downloads, no labels or weights. Source manifest is committed at
`docs/data/presentation_monthly.json`; rasters remain ignored. Original annual
results, review DB, research and installed application preserved.

Monthly detector adds analysis-only sharpness matching and conservative shape
priority screening. Actual latest run: 2,945 image-change regions, 1,318 overlapping
review items, 386 meeting the high-priority heuristic. These are not distinct
buildings, validated construction detections or encroachment findings. Vegetation,
shadows and appearance changes remain confounders; no accuracy claim is made.

Offline acceptance passed: six real pairs, local handoff, decision persistence,
append-only history, rerun deduplication, report dates, map routing, rejection of
future completed visits and corrupt sources. Tests use an isolated temporary copy
with HTTP requests blocked. Fixed a test-only SQLite handle cleanup issue; rerun
exited successfully. Regression 61 passed / 3 skipped; new sharpness test plus
focused service checks 6 passed; Ruff passed. Actual app review events: zero.
Evidence: `runs/presentation/monthly-acceptance.json`.

Consistent backup includes both SQLite stores: 37 files in
`backups/presentation-20261205T041916Z.zip`, SHA256
`fdb8c30c4344d6f2b378246cc5ca4431da9afd1c4a91873707e0278201e9d4da`.
Next actual blockers for live deployment: configured real monitoring area,
authorized/current imagery and government records, recipient/integration for
external delivery, independent detection validation. No original gate is closed.
Final browser check: Run monthly monitoring reached 6/6 Completed; Open Panchayat
inbox showed the matching monthly evidence, visit-date controls and report.
The report download emitted a real browser download event. Optional filters are
collapsed and default to the Egypt high-priority review queue (25 items). Final
report download does not rerun the screen. No actual officer decisions were
created by browser testing. A leftover isolated test folder could not be deleted
because automatic approval review blocked cleanup; it was left untouched.

## 2026-12-05 — hosted Streamlit entry point and imagery recovery

Completed the Streamlit Community Cloud entry point (`streamlit_app.py`) and
`src/landwatch/hosting.py`, sharing `restore_sources` with `scripts/prepare_monthly.py`
and the pinned checksums in `docs/data/presentation_monthly.json`. Downloaded
imagery is cached via `@st.cache_resource` and on disk (with a temp fallback if
the app mount is read-only), and each visitor receives an isolated temporary
workspace so online demo notes never touch local databases. Fixed
`src/landwatch/presentation_ui.py` so failed or partial monitoring runs report
`st.error` or `st.warning` instead of a misleading `st.success` message.

Verified on Windows AMD64 (Python 3.11.18):
- `pytest -q`: 69 passed, 3 skipped (3 existing upstream warnings), including
  `tests/test_hosting.py` (7 offline tests covering download, caching,
  checksum/size/URL rejection, read-only fallback, workspace isolation,
  `prepare_monthly.py`, and UI failure messaging).
- `ruff check .`: All checks passed.
- Live SpaceNet S3 recovery into an isolated temp directory downloaded and
  checksum-verified all 8 GeoTIFFs; `scripts/prepare_monthly.py` verified all 8
  local cached files.
- `AppTest` end-to-end verification of `streamlit_app.py` completed 6/6 monthly
  comparisons (1,318 overlapping items, 386 high priority), isolated a second
  visitor session, saved a temporary session decision, generated a 78,582-byte
  HTML inspection report with 2 embedded PNGs, and left local SQLite databases
  unchanged (`workflow.sqlite3` SHA256 `3d7d69dd...`, `inspections.sqlite3`
  SHA256 `2c1aab1d...`).
- Local `streamlit run streamlit_app.py` health endpoint returned HTTP 200; live
  Chrome DevTools browser automation was not run because Chrome remote debugging
  was not active on this host.
- Preserved offline workflows: `scripts/verify_monthly.py` (6/6 pairs, HTTP
  blocked) and `landwatch replay --config configs/amone.yaml --as-of 2024-02-25T06:00:00Z`
  (`status: abstained`, `valid_pixels: 47774`) both passed.

Owner-authorized follow-up (2026-12-05): committed the eight verified public
CC BY-SA 4.0 SpaceNet monthly GeoTIFFs (Egypt and California, 27,478,604 bytes
total) under `local_data/presentation/monthly/source/` so Streamlit Cloud has
the imagery directly in the GitHub repository while keeping all SQLite stores,
research datasets, and model weights excluded from Git.
