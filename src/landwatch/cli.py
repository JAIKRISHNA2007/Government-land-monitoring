"""Bootstrap diagnostic command. Other commands are implemented by phases."""
import argparse
import importlib
import platform
import sys
from pathlib import Path

from landwatch.config import load_settings

CORE = ("numpy", "scipy", "skimage", "sklearn", "rasterio", "geopandas",
        "shapely", "pyproj", "pyogrio", "pyarrow", "pydantic", "yaml",
        "requests", "dotenv", "pystac_client", "planetary_computer",
        "streamlit", "folium", "streamlit_folium", "matplotlib", "joblib")


def main() -> int:
    parser = argparse.ArgumentParser(description="Landwatch research prototype")
    parser.add_argument("command", choices=["doctor"])
    parser.add_argument("--config", type=Path, default=Path("configs/prototype.yaml"))
    args = parser.parse_args()
    failures = []
    print(f"Python {platform.python_version()} | {platform.platform()}")
    if sys.version_info[:2] != (3, 11):
        failures.append("Python 3.11 required")
    for name in CORE:
        try:
            module = importlib.import_module(name)
            print(f"{name}: {getattr(module, '__version__', 'import OK')}")
        except Exception as exc:
            failures.append(f"{name}: {type(exc).__name__}")
    try:
        cfg = load_settings(args.config)
        print(f"Config valid: {cfg.mode}/{cfg.execution}")
    except Exception as exc:
        failures.append(f"Config invalid: {type(exc).__name__}")
    for failure in failures:
        print(f"ERROR: {failure}")
    print("Bootstrap only: detector/data acquisition not implemented.")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
