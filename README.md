# Early Warning for Rural Land Encroachment

UBA Rural Internship 4.0 • LSDG 7 • Local research prototype • INR 15,000–25,000 proposed funding. No paid imagery, services, GPU purchase or drones.
This repository is the only source of truth. Do not modify LAND-ENCROACHMENT, URBAN-ECHO or any other repository.

## Start here
1. Read AGENTS.md, docs/REQUIREMENTS.md, docs/STACK.md, docs/ARCHITECTURE.md, docs/CONTRACTS.md, docs/DATA.md, docs/AI.md, docs/SOURCES.md, docs/TESTING.md, docs/EXECUTION.md, docs/OPERATIONS.md and docs/STATUS.md, in that order.
2. Clone locally (preferred for persistence) or connect this private repository in a cloud coding agent. Start a single working branch named dev/prototype. Do not create duplicate projects.
3. Install uv from https://docs.astral.sh/uv/getting-started/installation/ ; use Python 3.11. M0 generates and commits uv.lock and verifies Windows x64 and Linux x64. Run uv sync --locked only after the lock exists; uv run landwatch doctor, uv run pytest -q, uv run ruff check . .
4. Execute M0 then M1 through M8 in order, per EXECUTION.md. Checkpoint and verify every completed module remotely; no main merge without owner approval. Do not request repeated approvals for ordinary implementation.
5. Starting prompt: "Read AGENTS.md and all docs. Execute the first unfinished module in docs/STATUS.md. Follow all gates and checkpoint rules. Continue sequentially as far as possible; stop only for actual blockers or owner decisions, and preserve progress."

## Deliverable
Local Streamlit map application + Python CLI with real historical satellite inputs and a reproducible physical-change research demo. Verified public-land operation is disabled until authoritative public classification and boundaries are validated. Research changes are not encroachment findings. Amone, Goa is an included reference candidate, not mandatory. No guaranteed accuracy or minimum detectable size.

## Status
This is the specification and bootstrap commit, not an implemented detector. Read docs/STATUS.md for real progress. The seed parcel file is real source data, but not yet spatially validated. Model checkpoints, observations, locks and benchmark results have not been acquired or tested. Nine configuration tests passed in a Python 3.13.5 environment; the target Python 3.11 installation still needs verification.
