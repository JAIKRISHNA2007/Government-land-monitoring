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

The M4 state archive provides the recorded replay and evidence for recovery without a new inference. A new replay requires the verified aligned pair and a trusted locally trained Method A artifact. The M5 and M6 research experiments run separately from the existing dashboard. The [research handoff](reviews/M8.md) has the short demo, PowerShell verification checklist and measured resource budget.
