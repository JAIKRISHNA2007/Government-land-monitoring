# Local Codex handoff — Windows

Latest presentation entry point: **Launch-Presentation.cmd**, localhost:8503.
This uses the development `.venv` and separate presentation module/data root;
the installed fallback is unchanged. [Current runbook](PRESENTATION_TODAY.md).

Use a separate Git checkout for development, not the installed presentation app or original archives. The current working demo and its portable Python remain an independent rollback path. Only one agent writes this repo. Use local Codex with workspace-scoped approval-based permissions. If no clean checkout exists, run in PowerShell (Git authentication may prompt):
```powershell
Set-Location "$HOME\Documents"
git clone --single-branch --branch dev/prototype https://github.com/JAIKRISHNA2007/Government-land-monitoring.git
Set-Location Government-land-monitoring
git remote -v
git branch --show-current
git status --short
git log -1 --oneline
```
If Documents is redirected or the destination exists, choose a dedicated writable folder; inspect existing checkout before fetching, never delete or reset user changes. For an existing correct clean clone, fetch and fast-forward dev/prototype; no duplicate clone needed. Open the clone folder in local Codex, not the cloud environment or unrelated repository.

Inspect the existing Landwatch presentation installation under Desktop/Landwatch/app (or actual owner-approved location), read-only. Verify original package and internal data manifest; copy only permitted, verified local_data into the clone's ignored local_data, preserving relative paths. Use a clean extraction or backup API for mutable SQLite state; do not copy a live database unsafely. Do not overwrite existing work, copy portable runtime/.venv blindly, or alter the working demo. Restore additional OSCD/SpaceNet/WorldStrat research archives from private backup only as required per OPERATIONS and reviews; do not repeat expensive training simply to hand off. The presentation models ZIP is a separate research artifact, not the runtime A registry. Verify each checksum. Local downloads and models must stay outside Git. No official restricted records in cloud/AI uploads without authority.

Install Git/uv only if needed and approved; use Python 3.11 x64 and committed lock. The portable demo wheels cover presentation runtime, not necessarily development/test or ML extras. From clone:
```powershell
uv sync --locked
uv run --locked landwatch doctor --config configs/amone.yaml
uv run --locked pytest -q
uv run --locked ruff check .
uv run --locked --offline landwatch replay --config configs/amone.yaml --as-of '2024-02-25T06:00:00Z'
uv run --locked --offline streamlit run src/landwatch/ui.py --server.address 127.0.0.1 --server.port 8502 --browser.gatherUsageStats false
```
Use localhost:8502 for development so the existing 8501 demo can remain untouched. If a different free port is needed, record it. Optional ML tests via locked extra only when required. Keep offline replay independent of CDSE. Cloud environment secrets do not automatically transfer to local Windows; bind locally only when live acquisition is needed, using private environment settings and never printing values/tokens. No paid resources, no administrative system changes without owner approval.

Read AGENTS, NEXT_PHASE, OPERATOR_UI and original documents before coding; start P0 then P1. Keep sanitized evidence and update STATUS at every gate; checkpoint/push per AGENTS. Avoid switching to the old LAND-ENCROACHMENT or URBAN-ECHO repositories. If quotas or time interrupt, save a local checkpoint and verify any authorized remote push; provide precise next action.

## Verified development checkout on this Windows machine

P0 was reproduced in `C:\Users\jaikr\Desktop\LAND\Government-land-monitoring`.
Use `python -m uv` if the user-local uv executable is not on PATH. The separate
development `.venv` already exists; do not use the presentation environment.
The uv Python installer reported a minor-version junction issue; the verified
interpreter is
`C:\Users\jaikr\AppData\Roaming\uv\python\cpython-3.11.18-windows-x86_64-none\python.exe`.
For a fresh sync on this machine, pass that path explicitly with `--python`.
Check dependencies with `python -m uv pip check --python .venv/Scripts/python.exe`
so the default Python 3.14 installation is not checked by mistake.

```powershell
python -m uv run --locked --offline landwatch doctor --config configs/amone.yaml
python -m uv run --locked --offline landwatch replay --config configs/amone.yaml --as-of '2024-02-25T06:00:00Z'
python -m uv run --locked --offline streamlit run src/landwatch/ui.py --server.address 127.0.0.1 --server.port 8502 --server.headless true --browser.gatherUsageStats false
```

The original local presentation ZIP can recover the data without downloading or
training. Verify its outer digest and every internal member against
`PACKAGE-SHA256SUMS.txt` before copying only `local_data/` into an empty development
data root. Exclude `local_data/db/` for a new inference baseline, or use the
application backup/restore command for saved state. Preserve the attribution
notice. [Actual hashes, tests, UI limitations and backup location](reviews/P0.md).
