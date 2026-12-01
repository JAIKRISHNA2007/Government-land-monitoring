# M5 expanded SpaceNet 7 comparison

Date 2026-12-01, Asia/Kolkata. Codex Cloud Linux x86_64, Codex GPT-6, exact variant unavailable. The original three-site results, code paths and recovery artifacts remain available from [M5](M5.md).

## Frozen acquisition and labels

Sites were assigned by geography and official object availability before candidate labels were read. The versioned plan excluded all three pilot sites and imposed a 50 km buffer around each accepted center and the excluded sites. The closest distance within the accepted cohort was 589.05 km. Each site has two official SpaceNet mosaics for June 2018 and June 2019, independent footprints bracketing each endpoint from May through July, and a Sentinel-2 C1 L2A observation from each corresponding June. Both classes were required in every retained site. Train sites required at least 30 positive pixels. Replacements came from the fixed candidate order and passed the same rules.

The ten pairs have 97.26–100% shared optical coverage, 0.71–2.50 m maximum held-out **Sentinel-to-Sentinel** registration residual per pair and 0.704–0.948 high/low source green-band correlation. Each endpoint uses one actual date and a common 256 × 256 grid at 10 m spacing. Label support requires 95% known area and new occupancy of at least 20% of a pixel for a positive label. Ambiguous partially occupied pixels are excluded from supervision and scoring. RF features, the student's input mask and component filtering use Sentinel-derived validity alone.

| Role | Sites | Valid pixels | Positive pixels | 8-connected positive events |
|---|---:|---:|---:|---:|
| Training | 6 | 381,783 | 4,426 | 614 |
| Validation | 2 | 118,628 | 943 | 174 |
| New held-out test | 2 | 127,474 | 283 | 68 |

A test candidate was excluded at 79.95% aligned coverage under the fixed 80% minimum. Official SpaceNet objects were fetched in bounded single-file reads with declared byte length, MD5 where a single-part ETag was available, and a local SHA-256 for every object. Sentinel data were acquired by crop and native band scale and offset were retained. No imagery purchase or paid compute was used. [Site and provenance evidence](m5-expanded/cohort.json) · [SpaceNet 7 CC BY-SA 4.0](https://spacenet.ai/sn7-challenge/#catalog) · [Copernicus Sentinel legal notice](https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice)

## Training, false alerts and selection

Method A compared site-stratified random draws with a larger unchanged sample enriched for high temporal contrast. Both forests retained 200 trees and balanced subsampling. Method B used an ImageNet ResNet18 U-Net teacher trained on the six labelled training sites. The teacher was selected on occupancy loss on the two validation sites. Both student loss variants used the same architecture, initialization and patches. BCE plus Dice and alpha-weighted focal plus Dice were tried with and without the 0.5 occupancy distillation term. The five-epoch CPU experiment took 202 seconds. The official encoder file had SHA-256 `f37072fd47e89c5e827621c5baffa7500819f7896bbacec160b1a16c560e07ec`. [Encoder source](https://docs.pytorch.org/vision/stable/models/generated/torchvision.models.resnet18.html)

Threshold, minimum connected component sizes of 1, 2, 4 and 8 pixels, and score hysteresis of 0 or 0.05 were compared on validation alone. The experiment ranked by the established 50% event precision gate, then event F2. Operating points, model hashes and the Stage 1 cutoff were written and hashed before the two new test arrays were opened. Validation selection SHA-256 `74308b3b9fcb7e991c6df4db5655c6b4255cc629ab8cf96b355716fce5ac66d5`.

The highest-ranked threshold-only A reached 24.1% event precision and 55.2% recall. Its selected four-pixel minimum and hysteresis reached 50.0% and 21.8%, respectively. The higher-contrast negative sample gave 26.3% precision in its threshold-only setting and 50.0% precision with 15.5% recall at its selected operating point. A's selected validation false alerts included 37 of 38 predictions with zero overlap and one with positive overlap below the matching rule. No validation truth event was fragmented across multiple selected A predictions. Three predictions spanned multiple labelled events. These diagnostics identify background false alarms as the main failure at the selected A operating point. Training prevalence was 1.16%, validation 0.79% and test 0.22%. The lower base rate and distinct sites limit interpretation of the validation-to-test difference.

| Method | Validation precision | Validation recall | New test correct / predicted / labelled | New test precision | New test recall |
|---|---:|---:|---:|---:|---:|
| A, selected RF | 50.0% | 21.8% | 1 / 25 / 68 | 4.0% | 1.5% |
| B, focal plus Dice and distillation | 52.3% | 44.8% | 17 / 94 / 68 | 18.1% | 25.0% |
| B, matched focal control without distillation | 50.9% | 48.9% | 10 / 58 / 68 | 17.2% | 14.7% |

Matching uses the established IoU ≥ 0.1 rule. The evidence retains per-site event metrics, IoU sensitivity, pixel scores, abstention, selected loss and full CPU measurements. Focal plus Dice increased validation F2 from 0.439 to 0.462 with distillation, and from 0.426 to 0.492 without it. The control had higher validation F2 than B. This two-site held-out result cannot establish a general benefit from distillation. All three precision results dropped below 50% on the new sites. The deployed research replay continues using its existing OSCD-derived baseline. [Comparison and model hashes](m5-expanded/comparison.json)

## Reproduce and restore

Download the ZIP parts, `manifest.json`, `acquisition-ledger.json` and `SHA256SUMS` from the private Drive subfolder `M5 SpaceNet 7 expanded benchmark v1`. Run `sha256sum -c SHA256SUMS` from the download directory. Extract each ZIP separately and run the same command inside its extraction directory. Merge its `raw` and `labels` subdirectories under `local_data`. Put the two cohort JSON files in `local_data/labels/spacenet7-expanded-v1`. The frozen cohort manifest SHA-256 is `aac712542579b161e3bda21c5d0a9d98c3399f59be659569d6caebca2308e549`. [Archive inventory](m5-expanded/archives.json)

The Drive folder was owner-only. All 19 uploaded files were read back and matched their SHA-256 digests. A clean extraction verified all 200 data members and checked each of the ten prepared arrays and ten aligned-pair manifests with the existing quality reader. Verified benchmark checkpoint `402b0e13445d631f3a1309762d2e968acab41d1b`.

With the restored dataset, run the local comparison in a fresh artifact directory. Published ImageNet weights are fetched on first use if the verified file is absent from the PyTorch cache. The model files and full validation sweep stay outside Git.

```sh
uv sync --locked --extra ml
TORCH_HOME="$PWD/local_data/cache/torch" uv run --locked --extra ml python scripts/train_spacenet7_expanded.py \
  --root local_data/labels/spacenet7-expanded-v1 \
  --plan configs/benchmarks/spacenet7-expanded-v1.json \
  --output local_data/models/spacenet7-expanded-v1-reproduced --epochs 5
```

For online acquisition, recover the three pilot source mosaics first since they define the geographic exclusion buffers. Then use the official SpaceNet S3 and Earth Search endpoints through the bounded script. Use the pinned manifest and archives for the exact observations, since the public catalogue may change.

```sh
uv run --locked python scripts/acquire_spacenet7.py \
  --plan configs/benchmarks/spacenet7-expanded-v1.json --data local_data \
  --output local_data/labels/spacenet7-expanded-v1
```
