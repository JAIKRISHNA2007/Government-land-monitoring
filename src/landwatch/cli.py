"""Local CLI for prototype diagnostics and processing."""

import argparse
import importlib
import platform
import struct
import sys
from importlib.metadata import PackageNotFoundError, version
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
    "data-audit", "acquire", "preprocess", "train", "evaluate",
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
        except (ImportError, OSError, RuntimeError, ValueError, AttributeError, PackageNotFoundError) as exc:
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
    parser.add_argument("command", choices=("doctor", *PLANNED_COMMANDS))
    parser.add_argument("--config", type=Path, default=Path("configs/prototype.yaml"))
    args = parser.parse_args(argv)
    if args.command == "doctor":
        return doctor(args.config)
    parser.error(f"'{args.command}' is unavailable at this implementation stage.")


if __name__ == "__main__":
    raise SystemExit(main())
