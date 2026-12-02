# Local Codex handoff — Windows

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
