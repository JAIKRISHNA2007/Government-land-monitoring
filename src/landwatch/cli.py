"""Local CLI for prototype diagnostics and processing."""

import argparse
import importlib
import platform
import struct
import sys
from datetime import date
from importlib.metadata import version
from pathlib import Path

from landwatch.config import load_settings
from landwatch.errors import LandwatchError
from landwatch.paths import DATA_DIRECTORIES

CORE = {
    "numpy": "numpy",
    "scipy": "scipy",
    "skimage": "scikit-image",
    "sklearn": "scikit-learn",
    "rasterio": "rasterio",
    "geopandas": "geopandas",
    "shapely": "shapely",
    "pyproj": "pyproj",
    "pyogrio": "pyogrio",
    "pyarrow": "pyarrow",
    "pydantic": "pydantic",
    "yaml": "pyyaml",
    "requests": "requests",
    "dotenv": "python-dotenv",
    "pystac_client": "pystac-client",
    "planetary_computer": "planetary-computer",
    "streamlit": "streamlit",
    "folium": "folium",
    "streamlit_folium": "streamlit-folium",
    "matplotlib": "matplotlib",
    "joblib": "joblib",
}
PLANNED_COMMANDS = (
    "run", "replay", "export", "backup", "restore", "status",
)


def doctor(config_path: Path) -> int:
    failures = []
    print(f"Python {platform.python_version()} | {platform.system()} {platform.machine()}")
    if sys.version_info[:2] != (3, 11) or struct.calcsize("P") != 8:
        failures.append("Python 3.11 x64 required")
    for name, distribution in CORE.items():
        try:
            module = importlib.import_module(name)
            print(f"{distribution}: {version(distribution)}")
            if name == "rasterio":
                print(f"Rasterio GDAL: {module.__gdal_version__}")
            if name == "pyproj":
                print(f"PyProj PROJ: {module.proj_version_str}")
        except (ImportError, OSError, RuntimeError, ValueError, AttributeError) as exc:
            failures.append(f"{distribution}: {type(exc).__name__}")
    try:
        settings = load_settings(config_path)
        print(f"Config valid: {settings.mode}/{settings.execution}")
        print(f"Data directories: {', '.join(DATA_DIRECTORIES)}")
        print("Verified eligibility is checked against authoritative records at run time.")
    except LandwatchError as exc:
        failures.append(str(exc))
    for failure in failures:
        print(f"ERROR: {failure}", file=sys.stderr)
    return int(bool(failures))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Landwatch research prototype")
    parser.add_argument("--config", type=Path, default=Path("configs/prototype.yaml"))
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("doctor", "data-audit", "acquire", "preprocess", "train", "evaluate", *PLANNED_COMMANDS):
        command = commands.add_parser(name)
        command.add_argument("--config", type=Path, default=argparse.SUPPRESS)
    audit = commands.choices["data-audit"]
    audit.add_argument("--reference", type=Path, default=Path("data/open_reference/Amone.parquet"))
    audit.add_argument("--source-ref")
    audit.add_argument("--source-date", default="unknown")
    audit.add_argument("--landmarks", type=Path)
    audit.add_argument("--map", type=Path)

    acquire = commands.choices["acquire"]
    acquire.add_argument("--start", type=date.fromisoformat)
    acquire.add_argument("--end", type=date.fromisoformat)
    acquire.add_argument("--limit", type=int, choices=range(1, 9), default=2)
    acquire.add_argument("--collection", choices=("sentinel-2-l2a", "sentinel-2-c1-l2a"),
                         default="sentinel-2-l2a")
    actions = acquire.add_mutually_exclusive_group()
    actions.add_argument("--discover-only", action="store_true")
    actions.add_argument("--radar-catalogue", action="store_true")
    actions.add_argument("--offline-manifest")
    prep = commands.choices["preprocess"]
    prep.add_argument("--before", help="Before observation manifest relative to the data root")
    prep.add_argument("--after", help="After observation manifest relative to the data root")
    prep.add_argument("--as-of", help="UTC replay cut-off as an ISO 8601 timestamp")
    commands.choices["train"].add_argument("--dataset-manifest", required=True)
    evaluation = commands.choices["evaluate"]
    evaluation.add_argument("--model-manifest", required=True)
    target = evaluation.add_mutually_exclusive_group(required=True)
    target.add_argument("--dataset-manifest")
    target.add_argument("--pair-manifest")

    args = parser.parse_args(argv)
    if args.command == "doctor":
        return doctor(args.config)
    try:
        if args.command in {"data-audit", "acquire", "preprocess"}:
            from landwatch import data_cli

            if args.command == "data-audit":
                args.source_ref = args.source_ref or (
                    data_cli.SEED_SOURCE if args.reference == audit.get_default("reference")
                    else args.reference.name
                )
                return data_cli.data_audit(args)
            if args.command == "acquire":
                return data_cli.acquire(args)
            return data_cli.preprocess(args)
        if args.command in {"train", "evaluate"}:
            return _benchmark(args)
    except LandwatchError as exc:
        print(f"{exc.status.upper()}: {exc}", file=sys.stderr)
        return 1
    parser.error(f"'{args.command}' is unavailable at this implementation stage.")


def _benchmark(args: argparse.Namespace) -> int:
    import json

    from landwatch import baseline
    from landwatch.paths import resolve_under

    settings = load_settings(args.config)
    root = resolve_under(Path.cwd(), settings.data_root)
    if args.command == "train":
        print(baseline.train(root, args.dataset_manifest).model_dump_json(indent=2))
    elif args.dataset_manifest:
        print(json.dumps(baseline.evaluate(root, args.dataset_manifest, args.model_manifest), indent=2))
    else:
        print(json.dumps(baseline.demo(root, args.pair_manifest, args.model_manifest), indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
