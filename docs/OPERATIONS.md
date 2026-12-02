# Local operating and handoff plan
Data roots: data/open_reference/ read-only licensed seed; local_data/raw, aligned, vectors, labels, models, evidence, manifests, cache, db; runs/ logs and generated outputs. All local_data and runs ignored. Only commit source, test fixtures and sanitized summaries/small permitted manifests. No API keys, signed URLs, personal data, official restricted land records or weights in Git. .env only local. Use OS file permissions and restricted external backup. No auto-upload of data to AI agent, Colab or cloud without license and authority. Do not unpickle unknown data. Validate downloads/checksums/size, safe ZIP extraction. SQLite local single operator, no public port.
Handoff: git fetch origin; inspect branch, use git status, check docs/STATUS.md. After module commit, authorized git push -u origin dev/prototype, verify git ls-remote origin refs/heads/dev/prototype; if remote push unavailable create git bundle create <user-accessible-path>/prototype.bundle --all; git bundle verify; archive permitted manifests and offline inputs separately (include SHA256 and restore instructions). Test in separate clean directory: git clone prototype.bundle recovered; git switch dev/prototype; restore archive only under local_data, uv sync --locked, tests and replay. Keep local backups before changing agent. Do not use internal cloud path as handoff. If cloud cannot expose files, push code and provide reproducible data download recipe; disclose missing artifacts. No main merge or force push. One agent writes at a time. 
Final user run commands target: uv sync --locked; uv run landwatch doctor; uv run landwatch data-audit --config configs/prototype.yaml; uv run landwatch replay --config ... --as-of <UTC>; uv run streamlit run src/landwatch/ui.py --server.address 127.0.0.1 . Commands beyond doctor implemented in phases; don't advertise as working until tested. Scheduler uses once command, no mandatory external API at replay. Document exact PowerShell and bash setup, start, backup and restore in M8.

## Restore the verified research prototype

Use a fresh checkout of `dev/prototype`, `uv sync --locked`, and the private `Government-land-monitoring` Drive folder. Download only the archives needed for the intended run. Check the outer archive digest against its sidecar or review, extract into a temporary directory, then check any internal `SHA256SUMS` before merging files into a clean `local_data` directory. On Windows the equivalent archive digest command is `Get-FileHash -Algorithm SHA256 <archive>`. Native Windows execution remains pending.

| Recovery objective | Source and instructions |
|---|---|
| Restore the original Amone observations and Mumbai benchmark sample | [M1](reviews/M1.md) |
| Restore or rebuild the aligned Amone pair and validity mask | [M2](reviews/M2.md) |
| Restore all ten OSCD sites and train the original local baseline | [M3](reviews/M3.md) |
| Replay the study, restore the saved SQLite state, and open the localhost dashboard | [M4](reviews/M4.md) |
| Restore the matched SpaceNet cohort and reproduce A, B and no-distillation | [M5](reviews/M5.md) |
| Restore the ten-site expanded SpaceNet cohort and benchmark | [M5 expanded](reviews/M5-expanded.md) |
| Restore the eight-revisit validation data and reproduce the CPU HighResNet test | [M6](reviews/M6.md) |
| Restore the distinct before/after eight-revisit Sentinel-2 stacks | [M6 temporal recovery](reviews/M6.md#recovered-eight-revisit-before-and-after-inputs) |

The M4 state archive provides the recorded replay and evidence for recovery without a new inference. A new replay requires the verified aligned pair and a trusted locally trained Method A artifact. The M5 and M6 research experiments run separately from the existing dashboard. The [research handoff](reviews/M8.md) has the short demo, PowerShell verification checklist and measured resource budget.

## Acquire and replay the Amone Sentinel-1 pair

Bind the existing CDSE OAuth client to the running shell through the private `CDSE_CLIENT_ID` and `CDSE_CLIENT_SECRET` environment settings. The live action targets the official CDSE free quota. Check remaining quota on the official account dashboard. It submits at most two bounded 256 × 256 Process requests and reports processing units when available.

```sh
uv run --locked landwatch acquire --config configs/amone.yaml --radar-cdse \
  --start 2024-01-20 --end 2024-02-25
uv run --locked --offline landwatch preprocess --config configs/amone.yaml --radar \
  --before 'raw/<first-observation-id>/manifest.json' --after 'raw/<second-observation-id>/manifest.json'
uv run --locked --offline landwatch replay --config configs/amone.yaml --as-of 2024-02-25T06:00:00Z
```

Use the two relative manifest paths returned by acquisition. At a replay clock before the February radar observation arrived, the program uses the optical inputs. A qualified radar pair adds its manifest, dated VV thumbnails and signed VV/VH dB difference raster with a separate validity mask to the evidence ZIP.

For private recovery, archive both `raw/s1-obs-...` directories and the `aligned/radar-...` directory with their relative paths under `local_data`. Include the provider attribution, an external archive SHA-256 and a per-member checksum manifest. Verify Drive permission metadata, read the archive back and restore into an empty directory before merging with the optical data. The normal `landwatch backup` command preserves the run database and exported evidence. The radar input archive preserves the separate files required to reprocess a pair. [Live route status](reviews/M7.md#cdse-adapter-and-current-runtime-blocker)
