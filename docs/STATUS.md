# Actual progress — new repository
M0 passed the Linux x64 foundation gate on 2026-12-01. Native Windows execution remains pending. M1 is first unfinished. The Amone reference remains quarantined because its CRS is undeclared. Two real Sentinel-2 windows were acquired on the independent DataMeet research grid. Benchmark sample access remains pending. Training and verified public classification remain pending.

| Module | State | Evidence |
|---|---|---|
| M0 Foundation | COMPLETE | [M0 evidence](reviews/M0.md), committed lock, 26 tests, Ruff and Linux doctor pass. Verified remote checkpoint `b28d145f4a6c360b064d845d0cb723bc39b3a8b3`. Native Windows pending. |
| M1 Data/GIS | PARTIAL | [M1 evidence](reviews/M1.md). Seed audit, research AOI, map and numeric Sentinel-2 pair verified. Radar catalogue returned three repeat candidates. Benchmark sample access remains pending. 36 tests and Ruff passed. Recovery ref `dev/prototype`. |
| M2 Preprocess/reference | NOT_STARTED | Awaits the M1 gate. The optical pair has 79.63% shared preliminary valid coverage before M2 dilation and registration. |
| M3 Stage1/A | NOT_STARTED | |
| M4 MVP | NOT_STARTED | |
| M5 B | NOT_STARTED | |
| M6 C | NOT_STARTED | |
| M7 Validation | NOT_STARTED | |
| M8 Delivery | NOT_STARTED | |
Update per module: status COMPLETE/PARTIAL/BLOCKED/NOT_STARTED, date, exact inputs/output hashes, tests and observed results, code commit, remote checkpoint or downloadable archive, open blockers, next action. Separate research-ready and verified-ready. Never mark complete if mandatory gate unmet. 

Bootstrap partial test evidence: [reviews/bootstrap.md](reviews/bootstrap.md). No claim of target runtime compatibility.
