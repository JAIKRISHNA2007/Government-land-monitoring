# Landwatch presentation — quick start

Double-click **Launch-Presentation.cmd** in the repository root. It starts the
separate presentation application and opens **http://127.0.0.1:8503/** in your
default browser. Keep the laptop awake. No internet, login or training is needed
with the prepared local data. The launcher can be clicked again: it reuses the
correct running application and checks its health before opening the browser.

If the Codex preview is blank after an interruption, open that exact address in
your normal browser or reload the preview. A blank preview is not necessarily an
application failure. Logs are in `runs/presentation/launcher-8503.stderr.log`.
The launcher refuses to replace an unrelated application occupying the port.
The original Desktop/Landwatch/app installation remains untouched on its own port.
`Launch Research.cmd` opens the preserved P1/research interface on port 8502.

## Three-minute demonstration

1. **0:00–0:30 — Overview.** Show the satellite map, 17.86 km² study extent,
   June 2019 latest observation and 346 candidates. Say: “This is a real historical
   construction study, used to demonstrate an officer's workflow. It is not live
   monitoring of a Panchayat or a map of government-owned land.”
2. **0:30–1:10 — Monitoring.** Click **Open monitoring**, retain **June 2018**
   and **June 2019**, and click **Analyze Land Changes**. Drag the comparison
   slider. Say: “We compare the same area at two dates and highlight locations
   for human review. This prototype uses published building footprints with
   image differencing; these are not validated AI detections.” Only these two
   monthly observations are packaged, so no other dates are offered.
3. **1:10–2:10 — Inspections.** Keep the default example **LW-6BD67019**
   (**1,314 m²**, 30.032698, 31.636301), then click **Inspect location**.
   Drag the slider between the earlier open area and later buildings. The
   selected outline is white; other candidates are yellow. Choose **Needs
   further evidence**. Enter “Presentation practice only — independent site
   verification and land records would be required.” Click **Save review**.
   Say: “An officer records the next step. A visible physical change does not
   establish ownership, permission or encroachment.” Do not claim a field visit.
4. **2:10–2:40 — Reports.** Click **Open report**, then **Download inspection
   report**. Open the HTML offline; its Print / Save as PDF button produces a
   printable copy with location, dates, imagery and the saved remarks.
5. **2:40–3:00 — Close.** Say: “The funding supports local land records, field
   verification and reliable detection. The intended system will use Sentinel
   optical/radar monitoring and official parcel checks. This historical demo
   demonstrates the interface and inspection workflow.”

Map outlines are clickable and keyboard accessible. Use + / − to zoom, drag to
pan, or use the location dropdown when a small outline is difficult to select.
The chosen teaching example was selected visually for clarity, not as proof of
accuracy. All 346 candidates remain accessible. Priority is based on area;
queue ordering uses area and image contrast, not probability of illegality.

## What is implemented and what is not

| Presentation today | Intended final system |
|---|---|
| One genuine SpaceNet historical site; two monthly mosaics | Configured Indian villages and qualified observation history |
| Published-footprint additions screened by RGB difference | Independently validated cascade / detector and optical-radar fusion |
| Offline cached results, interactive map and comparison | Incremental acquisition, quality checks and scheduled monitoring |
| Local append-only inspection notes and embedded HTML reports | Official review with authoritative records and field evidence |
| Research extent; ownership and permissions unknown | Verified public parcel eligibility before analysis |

The original research pipeline, model comparisons, Amone replay, radar evidence,
abstention and scientific acceptance criteria are preserved. This separate mode
does not pass P2/P3 or close M6–M8. No new models were trained. No accuracy was
measured for this label-assisted presentation method: the footprint labels are
inputs and cannot also serve as independent accuracy evidence.

## Data, method and recovery

Source: [SpaceNet 7 / Planet](https://spacenet.ai/sn7-challenge/), nominal ~4 m
monthly mosaics, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
The exact site is `L15-1203E-1203N_4815_3378_13`. Exact acquisition days are not
available; June 2018 / June 2019 must not be described as single-day imagery.
The original EPSG:3857 raster spacing is 4.77731426716 map units; area is measured
in local UTM EPSG:32636, not Web Mercator or degrees. No super-resolution is used.

Four original inputs (5,540,517 bytes) were recovered from the existing research
manifest's public URLs because the installed local package lacks this HR subset.
All matched their previously committed SHA256 digests. No additional imagery is
downloaded at runtime. Raw and derived imagery, manifests and review database are
under ignored `local_data/presentation/`; never commit them or model weights.

Algorithm `reference-guided-rgb-change-v2`: subtract earlier footprint union;
retain additions covering at least 80% of the later footprint and >=100 m² in
UTM; require valid alpha support at both dates; subtract global median RGB drift;
retain median absolute RGB change >=12/255; rank by sqrt(area) × RGB change.
These demonstration filters are not validated operating thresholds. Shadows,
label errors, misregistration and changed appearance remain possible confounders.
Candidates can be missed or false. No public boundaries or ownership are inferred.

```powershell
# Only needed to recover the four inputs; reuses verified files if present.
python -m uv run --locked --offline python scripts/prepare_presentation.py
# Offline acceptance on an isolated copy (does not leave test reviews in the app).
python -m uv run --locked --offline python scripts/verify_presentation.py
# Consistent local backup, including inspection state.
python -m uv run --locked --offline python scripts/package_presentation.py
```

The first command deliberately uses HTTPS if inputs are absent; uv's `--offline`
prevents package resolution, not the script's explicit recovery download. The
application and verification need no download. Backup ZIPs and checksum sidecars
are under `backups/`. Restore into an empty separate directory, verify each member
against `SHA256SUMS.json`, then use it as `local_data/presentation` in a separate
checkout. Never overwrite a running database. Keep the matching source checkout
and existing `.venv` or install the unchanged lock when setting up another PC.

Inspection writes are append-only and survive process restart. The one browser
test review was explicitly labelled, backed up, then removed at the owner's
request. The delivered inspection queue starts with no review decisions. Future
presentation practice notes should likewise be clearly labelled.

Screenshots: `runs/presentation/overview.png`, `inspection.png`, `reports.png`.
These are local delivery artifacts and are excluded from Git with imagery.
Actual validation and limitations: [presentation review](reviews/P1-presentation.md).
