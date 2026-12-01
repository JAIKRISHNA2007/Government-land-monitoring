# Actual progress — new repository
M0 through M3 passed their research gates on Linux x64 on 2026-12-01. Native Windows execution remains pending. The Amone reference remains quarantined because its CRS is undeclared. The selected Sentinel-2 pair replayed from its verified archive. The trained Method A missed the provisional event precision threshold and remains experimental. M4 is first unfinished. Verified public classification remains pending.

| Module | State | Evidence |
|---|---|---|
| M0 Foundation | COMPLETE | [M0 evidence](reviews/M0.md), committed lock, 26 tests, Ruff and Linux doctor pass. Verified remote checkpoint `b28d145f4a6c360b064d845d0cb723bc39b3a8b3`. Native Windows pending. |
| M1 Data/GIS | COMPLETE | [M1 evidence](reviews/M1.md). Seed audit, research AOI, map, numeric optical pair, licensed OSCD Mumbai sample and private Drive restoration verified. Sentinel-1 raster access remains blocked by proxy HTTP 403. 36 tests and Ruff passed. |
| M2 Preprocess/reference | COMPLETE | [M2 evidence](reviews/M2.md). Aligned actual pair at 85.41% shared AOI coverage, 2.06 m maximum measured residual and 30-day cadence. Exact offline rebuild from the M1 Drive copy passed. 40 tests and Ruff passed. |
| M3 Stage1/A | COMPLETE | [M3 evidence](reviews/M3.md). Real 24,000-pixel fit, validation-selected experimental threshold, two held-out sites, candidate and full scan metrics, actual Amone abstention. Provisional precision gate missed. Restored all ten benchmark sites from Drive. 44 tests and Ruff passed. |
| M4 MVP | NOT_STARTED | |
| M5 B | NOT_STARTED | |
| M6 C | NOT_STARTED | |
| M7 Validation | NOT_STARTED | |
| M8 Delivery | NOT_STARTED | |
Update per module: status COMPLETE/PARTIAL/BLOCKED/NOT_STARTED, date, exact inputs/output hashes, tests and observed results, code commit, remote checkpoint or downloadable archive, open blockers, next action. Separate research-ready and verified-ready. Never mark complete if mandatory gate unmet. 

Bootstrap partial test evidence: [reviews/bootstrap.md](reviews/bootstrap.md). No claim of target runtime compatibility.
