# Early Warning for Rural Land Encroachment

UBA Rural Internship 4.0 • LSDG 7 • Local research prototype • INR 15,000–25,000 proposed funding. No paid imagery, services, GPU purchase or drones.
This repository is the only source of truth. Do not modify LAND-ENCROACHMENT, URBAN-ECHO or any other repository.

## Start here
1. Read AGENTS.md, docs/REQUIREMENTS.md, docs/STACK.md, docs/ARCHITECTURE.md, docs/CONTRACTS.md, docs/DATA.md, docs/AI.md, docs/SOURCES.md, docs/TESTING.md, docs/EXECUTION.md, docs/OPERATIONS.md and docs/STATUS.md, in that order.
2. Clone locally (preferred for persistence) or connect this private repository in a cloud coding agent. Start a single working branch named dev/prototype. Do not create duplicate projects.
3. Install uv from https://docs.astral.sh/uv/getting-started/installation/ ; use Python 3.11. Install from the committed lock with `uv sync --locked`. Run `uv run landwatch doctor`, `uv run pytest -q`, and `uv run ruff check .`.
4. Execute M0 then M1 through M8 in order, per EXECUTION.md. Checkpoint and verify every completed module remotely; no main merge without owner approval. Do not request repeated approvals for ordinary implementation.
5. Starting prompt: "Read AGENTS.md and all docs. Execute the first unfinished module in docs/STATUS.md. Follow all gates and checkpoint rules. Continue sequentially as far as possible; stop only for actual blockers or owner decisions, and preserve progress."

## Deliverable
Local Streamlit map application + Python CLI with real historical satellite inputs and a reproducible physical-change research demo. Verified public-land operation is disabled until authoritative public classification and boundaries are validated. Research changes are not encroachment findings. Amone, Goa is an included reference candidate, not mandatory. No guaranteed accuracy or minimum detectable size.

## Status
The locked foundation has been verified on Linux x64 and Windows AMD64 with Python 3.11. The [P0 Windows baseline](docs/reviews/P0.md) records actual core tests, real replay, benchmark and recovery checks plus remaining UI/optional-test limitations. See [module status](docs/STATUS.md) for the scientific and operational gates.

M1 verified the Amone research boundary and Sentinel-2 pair and restored a licensed OSCD benchmark sample from the private backup. See the [M1 evidence and restoration instructions](docs/reviews/M1.md).

The offline research prototype can replay and inspect the qualified Amone pair with the experimental Method A model. Restore the data and follow the [local launch and backup instructions](docs/reviews/M4.md). The Amone replay abstained, and Method A missed its provisional event precision threshold.

## Presentation package

For today's separate customer demonstration, double-click **Launch-Presentation.cmd**
and open **http://127.0.0.1:8503/**. See the [three-minute guide](docs/PRESENTATION_TODAY.md)
and [actual verification](docs/reviews/P1-presentation.md). Uses genuine SpaceNet
monthly historical imagery at two sites, independent image-only change regions,
monitored-area overlap and a separate Panchayat review/visit workflow with reports. This is not validated live encroachment monitoring.

See the [presentation guide](docs/PRESENTATION.md) for Windows setup, the Amone replay, the independently labelled benchmark, and the research freeze.

## Continue development locally (after presentation)
The owner has authorized continuation on dev/prototype, preserving the presentation release at fac570d. Start with [local Windows handoff](docs/LOCAL_DEVELOPMENT.md), [prioritized gap-closure plan](docs/NEXT_PHASE.md) and [operator dashboard specification](docs/OPERATOR_UI.md). These define the next development order; all original requirements and validation gates remain. Native Windows presentation execution was reported successful by the owner's local Codex session; the development checkout still requires its own baseline verification. Keep the installed demo and archives separate from the working checkout.
