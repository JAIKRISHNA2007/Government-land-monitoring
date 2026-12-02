# Actual progress — new repository
M0 through M5 passed their research gates on Linux x64 on 2026-12-01. The Amone reference remains quarantined because its CRS is undeclared. The local prototype replayed the verified Sentinel-2 pair and abstained. The OSCD Method A and matched SpaceNet A/B experiments remain experimental. M6 and M7 have open validation items. Native Windows execution and verified public classification remain pending.

| Module | State | Evidence |
|---|---|---|
| M0 Foundation | COMPLETE | [M0 evidence](reviews/M0.md), committed lock, 26 tests, Ruff and Linux doctor pass. Verified remote checkpoint `b28d145f4a6c360b064d845d0cb723bc39b3a8b3`. Native Windows pending. |
| M1 Data/GIS | COMPLETE | [M1 evidence](reviews/M1.md). Seed audit, research AOI, map, numeric optical pair, licensed OSCD Mumbai sample and private Drive restoration verified. The official alternate radar route and its configuration blocker are in [M7](reviews/M7.md#cdse-adapter-and-current-runtime-blocker). 36 tests and Ruff passed. |
| M2 Preprocess/reference | COMPLETE | [M2 evidence](reviews/M2.md). Aligned actual pair at 85.41% shared AOI coverage, 2.06 m maximum measured residual and 30-day cadence. Exact offline rebuild from the M1 Drive copy passed. 40 tests and Ruff passed. |
| M3 Stage1/A | COMPLETE | [M3 evidence](reviews/M3.md). Real 24,000-pixel fit, validation-selected experimental threshold, two held-out sites, candidate and full scan metrics, actual Amone abstention. Provisional precision gate missed. Restored all ten benchmark sites from Drive. 44 tests and Ruff passed. |
| M4 MVP | COMPLETE | [M4 evidence](reviews/M4.md). Offline CLI and Streamlit replay, real Amone abstention, idempotent first full scan, evidence export, verified-mode refusal and private Drive state restore. Fresh clone and headless workflow passed. 48 tests and Ruff passed. |
| M5 B | COMPLETE | [Original pilot](reviews/M5.md) and [expanded A/B comparison](reviews/M5-expanded.md). Expanded to six training, two validation and two new test sites. A and B passed the 50% validation precision gate and missed 50% on the new sites. |
| M6 C | PARTIAL | [M6 evidence](reviews/M6.md). Two actual eight-revisit Sentinel-2 stacks were acquired on one training site and restored from private Drive. The checkpoint failed the raw radiometry check. Method C detection remains unevaluated. |
| M7 Validation | PARTIAL | [M7 evidence](reviews/M7.md). The official catalogue confirmed the Amone repeat pair and the bounded radar adapter, alignment and replay integration passed synthetic tests. The running Cloud configuration lacks both OAuth bindings. Real radar, native Windows, C detection and authoritative validation remain open. |
| M8 Delivery | PARTIAL | The [research handoff](reviews/M8.md) covers the verified Linux demo, restoration, model inventory and measured budget. Full acceptance awaits the remaining M7 gate. |
Update per module: status COMPLETE/PARTIAL/BLOCKED/NOT_STARTED, date, exact inputs/output hashes, tests and observed results, code commit, remote checkpoint or downloadable archive, open blockers, next action. Separate research-ready and verified-ready. Never mark complete if mandatory gate unmet. 

Bootstrap partial test evidence: [reviews/bootstrap.md](reviews/bootstrap.md). No claim of target runtime compatibility.
