# Landwatch — presentation guide

Double-click **Launch-Presentation.cmd**, or open **http://127.0.0.1:8503/**.
The prepared application runs offline. Keep the laptop awake.

## Two parts, one workflow

1. **Monitoring:** leave both study areas selected and click **Run monthly
   monitoring**. The program actually compares six consecutive-month pairs,
   checks boundary intersections and places candidates in the local inbox.
   Open Monthly processing results to see each job's actual result and time.
2. **Panchayat review:** click **Open Panchayat inbox**. It initially filters
   to high-priority items in the Egypt construction study. The default June–July
   example is `LW-F8736923` (1,346 m²). Review the before/after images, or choose
   Swipe / Location map. Filter review queue exposes both sites and all statuses.
3. Choose **Site visit planned**, select a visit date and enter a short note.
   Click **Save decision**. After a real visit, an operator can record the date,
   actual findings and outcome. Practice notes must say they are demonstration
   entries. Nothing in the application proves a visit happened.
4. **Download inspection report** includes both monthly images, coordinates,
   overlap, decision, visit date and notes. It opens offline and offers
   Print / Save as PDF. Review history keeps each saved decision.

Say: “The monitoring side prepares a queue. An officer reviews evidence, checks
land records and plans a field visit. A satellite change alone does not establish
ownership, permission or encroachment.” No messages are sent to an external office.

## What data is actually available?

Eight real Planet / SpaceNet images cover **May, June, July and August 2019** at
**two sites** (Egypt and California). These form six one-month comparisons.
Nominal resolution is ~4 m. They are historical research sites, not Indian
Panchayat boundaries or a live camera feed. The original annual example and its
records are preserved separately, but the current interface focuses on months.

Seven additional files (24,969,496 bytes) were retrieved from the official
SpaceNet public S3 listing; the existing June 2019 Egypt image was reused.
Listing sizes and ETags were checked, then SHA256 values pinned in
`docs/data/presentation_monthly.json`. No labels, new model weights or training
were used. All source images and review databases remain outside Git.

The independent image detector registers RGB images, matches effective sharpness
for analysis, normalizes brightness and finds changes with new texture. Compact
shape screening assigns review priority. Native evidence imagery is preserved;
no generated detail or super-resolution is used. Crops, shadows and appearance
changes can still be mistaken for construction. **Accuracy is not validated.**
Counts are change regions across comparison periods, not unique buildings.

The green boundary is each site's original research monitoring extent. Actual
live Sentinel acquisition needs a configured target area and data setup;
higher-resolution current imagery needs a suitable authorized source. Delivery
to a government office needs an authorized recipient/integration. These are not
connected in this local prototype. The final Sentinel-1/2 research system,
scientific gates and original installed application remain preserved.

## Recovery and verification

```powershell
# Reuses valid files; downloads pinned images only if missing.
python -m uv run --locked --offline python scripts/prepare_monthly.py
# Isolated real-data workflow test; no real officer records are written.
python -m uv run --locked --offline python scripts/verify_monthly.py
# Consistent backup of imagery, results and both SQLite stores.
python -m uv run --locked --offline python scripts/package_presentation.py
```

`--offline` controls uv, not the recovery script's explicit HTTPS download.
The local application (`src/landwatch/presentation_ui.py`) never downloads.
For Streamlit Community Cloud, set the main file path to `streamlit_app.py`,
which verifies and caches the eight pinned SpaceNet images once
via `landwatch.hosting.restore_sources` (shared with `scripts/prepare_monthly.py`)
and isolates each visitor session's records from local databases.
At owner request, those eight public CC BY-SA 4.0 monthly GeoTIFFs are also
tracked under `local_data/presentation/monthly/source/` so cloud deployments
work without waiting for external downloads; all review databases, research
datasets, and weights remain outside Git.
Backups are under `backups/`, with
SHA256 sidecars and per-member checksums. Restore into an empty directory with
the matching checkout; never overwrite a running database. Logs and screenshots
are under `runs/presentation/`. Launch Research.cmd opens preserved research.
