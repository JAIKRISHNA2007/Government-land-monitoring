# Landwatch research presentation

The demonstration has two distinct cases. Amone shows the satellite monitoring workflow on a genuine study area. The held-out OSCD benchmark shows detected changes and model errors against independently published labels.

## Windows x64 setup

1. Download all files from the private presentation folder into one directory. Verify their SHA-256 digests against the supplied `SHA256SUMS.txt`. PowerShell can compute them with `Get-FileHash -Algorithm SHA256 -LiteralPath <file>`.
2. Extract `Landwatch-Presentation.zip` to a short local path such as `C:\Landwatch`. Leave the numbered Windows dependency files together beside the ZIP or move them into the extracted folder. The installer assembles and verifies them.
3. Open `Install-Windows.cmd` once. It verifies the package, creates a local Python 3.11 environment from the supplied runtime, installs the locked wheels offline and runs Landwatch Doctor. Allow about 2 GB of free disk space for extraction and setup.
4. Open `Launch-Windows.cmd` and visit `http://127.0.0.1:8501` if the browser does not open. The replay uses packaged imagery and model files. Stop the server with Ctrl+C.

The Windows x64 package includes the portable runtime and 95 locked wheels. The application and extracted dataset were exercised on Linux. Native Windows execution remains pending.

### Linux launch

From the extracted app directory, run the following. The first setup uses the package registry. Replay remains local after setup.

```sh
uv sync --locked --no-dev
uv run --locked --offline --no-dev landwatch doctor --config configs/amone.yaml
uv run --locked --offline --no-dev streamlit run src/landwatch/ui.py --server.address 127.0.0.1
```

## Four-minute walkthrough

| Time | What to show | What to say |
|---|---|---|
| 0:00–1:15 | Select **Amone monitoring**, enter `2024-02-25T06:00:00Z` and choose **Run offline replay**. Show the dated Sentinel-2 and Sentinel-1 views under **Imagery**. | The optical pair covers 24 January and 23 February 2024. The independent radar pair covers 20 January and 25 February and contributes contextual evidence. The experimental detector abstained. Local physical change remains unverified. |
| 1:15–1:45 | Open **Research map** and **Run details**. Download the evidence ZIP. | The map records the study boundary and tile extent. The ZIP contains the dates, checksums, masks and radar differences. Ownership remains unverified. |
| 1:45–3:00 | Select **Held-out benchmark**. Start with **Rio de Janeiro**, switch between **Pixel agreement**, **Predictions** and **Ground truth**, then select **Dubai**. | At the frozen 0.90 threshold, Rio matched 21 of 34 labelled events with 390 false positive events. Dubai matched 71 of 127 with 787 false positive events. The overlay shows pixel agreement. Event matches use an intersection-over-union threshold of 0.10. |
| 3:00–4:00 | Select **Model comparison** and show held-out precision and recall for A, B and B without distillation. | On the separate two-site SpaceNet 7 cohort, the methods matched 1, 17 and 10 of 68 labelled events. Their held-out precision was 4.0%, 18.1% and 17.2%. The small test cohort and false positive counts limit generalization. |

The `screenshots` directory contains the same four sections and both OSCD sites as a fallback for a live demo. Open the images in filename order. The benchmark evidence download contains the rendered overlays, model scores, validity mask, independent labels and provenance. Its pixel counts and event counts measure different things.

## Package contents and terms

- The main ZIP contains the application source, lock, setup scripts, preloaded Amone replay records and evidence, the original optical and calibrated radar source windows, aligned data, the two genuine OSCD test sites and the verified Method A weight file and manifest. It includes a SHA-256 manifest for the extracted files.
- The Windows dependency parts provide the pinned x64 Python runtime and locked core wheels. Their publisher and lock hashes are preserved. The portable Python distribution and wheels retain their upstream licences.
- The dashboard presents the frozen SpaceNet 7 comparison from the M5 checkpoint. The comparison page runs from the recorded evaluation results. The application uses the bundled OSCD-trained Method A model for live inference.
- The companion `Landwatch-Comparison-Models.zip` contains the three SpaceNet 7 inference weight files shown in the comparison. Each file matches its original M5 digest. Its README describes the separate research environment and dataset terms.
- Copernicus imagery is attributed as modified Sentinel data. The Amone geographic boundary comes from DataMeet under ODbL 1.0. The OSCD imagery and labels are attributed to the dataset publishers. Use the OSCD materials for noncommercial research under their CC BY-NC-SA terms. SpaceNet 7 attribution and CC BY-SA 4.0 terms cover the comparison provenance. Keep the accompanying attribution notices with the data and models.

## Research freeze

The presentation fixes the existing inputs, model selection and thresholds. The Amone workflow has no independently labelled local outcomes, and the original cadastral reference remains quarantined. Verified public-land classification and field validation remain open. Method C failed radiometry on the actual before-and-after stacks, leaving the common A/B/C detection comparison unevaluated. Native Windows validation and the outstanding M6–M8 gates are recorded in [module status](STATUS.md). Existing data, recovery archives and experimental checkpoints remain available for future work. [M3 OSCD evidence](reviews/M3.md) · [M5 comparison](reviews/M5-expanded.md) · [M7 Amone evidence](reviews/M7.md#live-cdse-acquisition-and-offline-replay)
