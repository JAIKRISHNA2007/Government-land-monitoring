# Landwatch — presentation quick start

Double-click **Launch-Presentation.cmd** in the repository root. It starts the
separate application and opens **http://127.0.0.1:8503/**. The launcher checks
health and reuses its existing process. Keep the laptop awake. The prepared
application needs no internet, login, downloads or training. If a preview is
stale, reload it or open that exact address in your normal browser.

## Three-minute demonstration

1. The app opens directly on **Compare & review**. The starting example is
   **Location 03** (`LW-2735AE3A`, 3,970 m²). The left image is June 2018;
   the right is June 2019. Point to the earlier open ground and later buildings.
   Say: “The yellow region was detected from the image pair, without building
   footprint labels. It is a possible construction change for review.”
2. Click **Find changes** to execute the comparison again. It finds **368
   change regions**, of which **108 touch the monitoring boundary**. These
   counts are candidates, not confirmed buildings or an accuracy score.
3. In the right panel, show the changed area, **100% inside** the boundary,
   and priority. Choose **Needs further evidence** under **Next step**.
   Optionally enter “Presentation practice only — verify on site and check
   official land records” and **Save review**. Do not claim an actual site visit.
4. Click **Download report** in the same panel. The HTML opens offline with
   embedded images, location, overlap and notes; use Print / Save as PDF.
5. Open **Area map**. Green is the real 6.55 km² research monitoring extent;
   amber changes overlap it and gray changes are outside. Click a region to
   return to its evidence. This is not a public-land ownership map.
6. Open **Research** to explain the distinction: today uses experimental
   image-based computer vision on ~4 m historical Planet imagery. The final
   system targets Sentinel-1/2, validated learned detection, official land
   records and field verification. Teacher weights were unavailable locally.

Use **Choose a location** to examine other candidates. **Swipe comparison**
reveals the same location interactively. **Where is this change?** opens the
map and coordinates without leaving the review screen. All main actions are
on this one screen; the Reports tab is optional.

All candidates remain selectable, including linear surface changes and changes
outside the monitored area. Priority uses overlap, shape and area; it is not
confidence or probability of illegality. The default is a visually checked example,
not an accuracy claim. False positives and missed buildings remain
possible. No public-land classification or validated accuracy is available.

## Method and preservation

`image-only-texture-change-v2` uses the existing two 1024×1024 Planet RGB+alpha
monthly mosaics (~4 m nominal), phase-correlation registration, shared 10th/90th
percentile brightness normalization, RGB difference >=18/255, local texture
gain >=2.5 and texture >=5. Morphological closing and components of 9–2,500
pixels remove isolated noise; regions <150 m² in UTM are omitted. Elongated
regions (rotated rectangle aspect >6) are labelled linear surface changes and
ranked after compact candidates. Parameters are unvalidated demo heuristics,
not benchmark-selected operating thresholds. Roof appearance, shadows, roads,
vegetation and misregistration can produce false changes.

The boundary is the original pilot `low_grid` extent from the committed cohort
manifest, EPSG:32636 (256×256 at 10 m), not an invented parcel. Area intersection
is calculated in the same UTM CRS. RGB data are EPSG:3857, with 4.7773 map-unit
pixel spacing; before imagery is aligned by approximately 0.1 pixels in each axis.

Teacher weights were not present in the recovered comparison package (only
students and RF); the development runtime has no Torch. Reusing Sentinel student
weights on Planet RGB would be scientifically unsupported. The existing NumPy,
SciPy, scikit-image and GIS stack provides the working image-only fallback with
no new dependency, training or download. This choice was authorized by the user.

Source: SpaceNet 7 / Planet, site `L15-1203E-1203N_4815_3378_13`, CC BY-SA 4.0.
Exact acquisition days are unavailable: dates describe monthly mosaics.
Source TIFFs retain their committed SHA256 checks. Original footprint-based
result, research records, old backup and installed Desktop/Landwatch/app are
preserved. New result: `local_data/presentation/result-image-only.json`; reviews
remain append-only and keyed by run. No test review was added to this new run.
Original research launch: **Launch Research.cmd** (port 8502). No scientific
acceptance gate has been relaxed or declared passed by this demonstration.

## Verify and recover

```powershell
python -m uv run --locked --offline python scripts/prepare_presentation.py
python -m uv run --locked --offline python scripts/verify_presentation.py
python -m uv run --locked --offline python scripts/package_presentation.py
```

Preparation reuses the verified two TIFFs; only if absent does it explicitly
recover them by HTTPS. The application itself never downloads. Test verification
blocks HTTP requests and removes footprint files from an isolated copy before
rebuilding. SQLite restart checks use that copy; genuine review data are untouched.
Backup ZIPs and checksum sidecars are under `backups/`. Restore to an empty
separate directory and verify members against `SHA256SUMS.json`; never overwrite
a running database. Logs: `runs/presentation/launcher-8503.stderr.log`.
Screenshots and test evidence: `runs/presentation/` (ignored by Git).
