# P1 interface and separate presentation-mode checkpoint

2026-12-05, Windows AMD64, Python 3.11.18. Agent: Codex; exact serving model
variant not exposed. Owner explicitly authorized a separate simplified
presentation module, preserving the unfinished P1 work and original research.

## Implemented

- Preserved P1 interface: Overview / Monitoring / Reports / Research, calendar
  replay, offline georeferenced extent, image comparison, readable HTML report,
  original evidence ZIP, readiness and frozen benchmark/model views.
- Separate presentation entry point `src/landwatch/presentation_ui.py`: Overview /
  Monitoring / Inspections / Reports; offline pan/zoom/click map, native comparison
  slider, 346 real reference-guided candidates, location evidence, append-only
  SQLite review, self-contained printable HTML reports.
- `Launch-Presentation.cmd` starts this mode directly at localhost:8503, checks
  health and opens the default browser. `Launch Research.cmd` retains port 8502.
  No dependency or lock change. No training. No changes to scientific pipeline,
  detector registry, eligibility policy or installed Desktop/Landwatch/app.

The user-authorized architecture exception applies only to this demonstration.
Published labels are used as inputs, not held-out evaluation. Original P0–P5 and
M0–M8 scientific gates and thresholds are unchanged. P1 GIS readiness/import and
authoritative records remain unfinished; this does not complete the whole phase.

## Real inputs and measured output

Four SpaceNet 7 sources, 5,540,517 bytes total, matched the pre-existing SHA256s in
`docs/reviews/m5/cohort.json`. Two ~4 m Planet monthly mosaics and two EPSG:3857
footprint sets, June 2018 / June 2019, site L15-1203E-1203N_4815_3378_13.
No new date/site was invented. Nominal resolution is not a surveyed boundary
accuracy. Area is measured in EPSG:32636. License/attribution and method details
are in [the presentation guide](../PRESENTATION_TODAY.md).

Run `9b7c6b442a49acb76d6e`, 346 candidates, 17.86 km² extent.
Result SHA256 `d6c8e32fa61e2512b443f3c46504cfec724cc9518074a86ebe350245b240e367`.
Fresh rebuilding reproduced the canonical result exactly. Last measured combined
load/rebuild time was 4.968 seconds on this laptop; this is not model latency.
The visually selected teaching example LW-6BD67019 is 1,314.3 m², approximately
30.032698, 31.636301. All other candidates remain available. No accuracy claim.

## Actual verification

- Full core suite: 59 passed, 3 skipped. Skips: Windows directory-symlink
  permission and two optional Torch tests. Three warnings: upstream Pydantic and
  two Shapely transform deprecations. Ruff passed; 102 dependencies compatible.
- `scripts/verify_presentation.py`: real-data UI journey, isolated review save,
  fresh AppTest restart/read-back, map callback navigation, report generation,
  reproducible rebuilding and corrupted-source rejection passed. HTTP requests
  were blocked throughout this acceptance run. Test reviews stayed in an
  isolated temporary copy. No external JS, map tiles or imagery requests in the
  custom map component; assets are served from localhost or embedded data URLs.
- Actual in-app browser: study/date selection, Analyze Land Changes, map zoom,
  polygon activation, comparison slider, selected location, review/status write,
  report download event, and actual server restart with saved notes read back.
  Inspected desktop 1280×720 and narrow 390×844 rendering. Saved screenshots in
  ignored `runs/presentation/`. Desktop is the presentation target.
- Fixed issues found during validation: mutation of navigation widget state
  after creation; unclosed SQLite connections; cropped evidence extending beyond
  image edges; excess inspection-map height; missing health check on launcher
  reuse. Retested after corrections.
- The reported preview failure was not reproduced as a backend outage: port
  8503 health returned HTTP 200/ok, dependencies passed and log had no current
  application exception. Reconnecting the preview rendered the app. Then stopped
  only the identified presentation process and successfully cold-started using
  the exact new launcher. The original installed application was not stopped.
- `scripts/verify_operator_ui.py`: Amone replay, swipe, report, data readiness,
  model comparison, all Rio/Dubai overlays passed. Frozen TP/FP/FN remained
  21/390/13 and 71/787/56. Amone abstention remains explicit.
- Original installation: all 180 immutable package member digests matched;
  mutable installed SQLite excluded. Lock SHA256 remains
  `4aaeb2e996f1bf6f7698f5ab4cb7521211bcccca2466cbc7462422654dc1e689`.

At owner request, backed up the presentation review DB via SQLite backup API to
`backups/presentation-before-test-cleanup.sqlite3`, then removed exactly one
entry prefixed DEMONSTRATION TEST. Zero reviews remain; no genuine research or
source records were reset. The saved analysis and all 346 candidates remain.

## Recovery and remaining limitations

Verified nine-file data backup: `backups/presentation-20261205T012448Z.zip`, SHA256
`ff56c1117023cfee3c42b6b4d30a61b670c9a9ee990c4eb48a4117516fceea5d`.
Includes consistent SQLite backup and internal checksum manifest. Local data,
models, reports, screenshots and backups are excluded from Git. Source recovery
and new backup commands are in the guide; clean offline acceptance uses a copy.

One site and one monthly pair; experimental label-assisted image differencing;
possible false/missed changes; no tested rural generalization, live polling,
field inspection, public ownership, permissions or radar fusion. Review statuses
record local operator input, not official verification. Reports are HTML with
browser print-to-PDF, not a built-in PDF renderer. Optional ML tests not run.

Next research task after presentation: resume P1 GIS import/readiness and
authoritative record acquisition, then P2 independent reliability evaluation.
Do not use this demonstration's labels to claim detector performance.

## Image-only upgrade, 2026-12-05

This historical review describes the earlier footprint-assisted mode. The active
presentation now uses `image-only-texture-change-v2`: 368 RGB-derived change
regions, 108 overlapping the genuine original research monitoring extent.
Footprint files are not read by detection. Teacher weights were absent in the
recovered package; no Torch installation, retraining or new download was added.

Final UI is one guided Compare & review screen with clear side-by-side imagery,
inline review and report download, with optional Area map, Reports and Research.
The default Location 03 is visually selected for explanation, not validation.
See the updated [demonstration guide](../PRESENTATION_TODAY.md). Current run and
actual checks are recorded at the end of STATUS.md. Earlier scores, counts and
method descriptions in this review remain historical and do not describe the
new detector. This upgrade does not demonstrate validated construction accuracy.
