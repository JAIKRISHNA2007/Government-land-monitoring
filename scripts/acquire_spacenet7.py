"""Acquire bounded, licensed SpaceNet sites and same-month Sentinel windows."""

import argparse
import json
from calendar import monthrange
from datetime import UTC, date, datetime
from hashlib import md5, sha256
from itertools import combinations, product
from pathlib import Path

import numpy as np
import rasterio
import requests
from prepare_spacenet7 import site_arrays
from pyproj import Geod
from scipy.ndimage import binary_dilation
from shapely.geometry import box

from landwatch import acquisition
from landwatch.config import Settings
from landwatch.errors import InsufficientData
from landwatch.gis import WGS84, grid_polygon, project, study_grid
from landwatch.hashing import sha256_file
from landwatch.preprocess import pair, prepare, quality_report

BUCKET = "https://spacenet-dataset.s3.amazonaws.com/spacenet/SN7_buildings/train/"
COLLECTION = "sentinel-2-c1-l2a"
OBJECT_LIMIT = 12 * 1024**2
GEOD = Geod(ellps="WGS84")


def write_json(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def snapshots(session, site, plan, directory, labels):
    directory.mkdir(parents=True, exist_ok=True)
    files = directory / "source.json"
    record = json.loads(files.read_text()) if files.exists() else {
        "site": site, "split": plan["sites"][site], "license": plan["license"], "files": [],
    }
    months = plan["endpoint_months"]
    inputs = ([(d, "images_masked", ".tif") for d in months] if not labels else
              [(d, "labels_match", "_Buildings.geojson") for side in plan["bracketing_months"] for d in side])
    checks = {file["file"]: file for file in record["files"]}
    for month, category, suffix in inputs:
        name = f"global_monthly_{month}_mosaic_{site}{suffix}"
        path = directory / name
        if name in checks:
            if not path.is_file() or sha256_file(path) != checks[name]["sha256"]:
                raise ValueError(f"Mismatched cached SpaceNet input {name}")
            continue
        url = f"{BUCKET}{site}/{category}/{name}"
        with session.get(url, stream=True, timeout=(12, 30), allow_redirects=False) as response:
            response.raise_for_status()
            size = int(response.headers["Content-Length"])
            etag = response.headers.get("ETag", "").strip('"')
            if response.status_code != 200 or not 0 < size <= OBJECT_LIMIT:
                raise ValueError(f"SpaceNet object exceeds the planned bounds ({size} bytes)")
            data = response.raw.read(size + 1)
        if len(data) != size or (len(etag) == 32 and md5(data).hexdigest() != etag):
            raise ValueError("SpaceNet object failed the publisher's available integrity check")
        path.write_bytes(data)
        record["files"].append({
            "file": name, "bytes": size, "sha256": sha256(data).hexdigest(), "etag": etag, "url": url,
            "retrieved_at": datetime.now(UTC).isoformat(),
        })
        write_json(files, record)


def grid_for(directory):
    before, after = sorted(directory.glob("*.tif"))
    with rasterio.open(before) as left, rasterio.open(after) as right:
        if (left.crs, left.transform, left.shape) != (right.crs, right.transform, right.shape):
            raise ValueError("SpaceNet endpoint image grids differ")
        extent = project(box(*left.bounds), left.crs.to_string(), WGS84)
    grid = study_grid(extent, 256, 10)
    aoi = project(grid_polygon(grid), grid.crs, WGS84)
    if not extent.covers(aoi):
        raise ValueError("SpaceNet imagery does not cover the common tile")
    return grid, aoi


def separated(center, other, km):
    return GEOD.inv(*center, *other)[2] >= km * 1000


def scene_candidates(grid, month, cap, minimum):
    year, number = map(int, month.split("_"))
    start, end = date(year, number, 1), date(year, number, monthrange(year, number)[1])
    scenes, _ = acquisition.discover(grid, start, end, COLLECTION)
    candidates = []
    for scene in scenes[:cap]:
        pixels, valid, _ = acquisition._read_band(scene.assets["SCL"], grid, categorical=True)
        clear = ~binary_dilation(~(valid & np.isin(pixels, acquisition.VALID_SCL)), iterations=1)
        coverage = float(clear.mean())
        if coverage >= minimum:
            candidates.append((scene, clear, coverage))
        if coverage >= 0.995:
            break
    return sorted(candidates, key=lambda item: item[2], reverse=True)


def optical(site, plan, grid, aoi, root):
    existing = list((root / "aligned").glob("*/manifest.json"))
    if existing:
        manifest, = existing
        return quality_report(root, manifest.relative_to(root).as_posix())
    settings = Settings(study_area_id=site)
    cap = plan["support_policy"]["max_scl_checks_per_endpoint"]
    windows = [scene_candidates(grid, m, cap, settings.min_valid_fraction) for m in plan["endpoint_months"]]
    choices = []
    for before, after in product(*windows):
        shared = (before[1] & after[1]).mean()
        if shared >= settings.min_valid_fraction:
            choices.append((shared, before[0], after[0]))
    print(f"{site}: SCL dates {list(map(len, windows))}, candidate pairs {len(choices)}", flush=True)
    for _, before, after in sorted(choices, key=lambda option: option[0], reverse=True)[:3]:
        prepared = []
        for scene in (before, after):
            observation = acquisition.acquire(scene, grid, root, aoi, 128 * 1024**2)
            prepared.append(prepare(root, f"raw/{observation.obs_id}/manifest.json", grid, 1))
        try:
            return pair(*prepared, aoi, site, settings, root)
        except InsufficientData as error:
            print(f"{site}: {error}", flush=True)
    raise InsufficientData("No pair passed the unchanged optical quality checks")


def run(plan_path, root, prepared_root):
    plan = json.loads(plan_path.read_text())
    snapshots_root = root / "raw/spacenet7-expanded-v1"
    optical_root = root / "raw/spacenet7-expanded-v1-sentinel"
    prepared_root.mkdir(parents=True, exist_ok=True)
    ledger = prepared_root / "acquisition-ledger.json"
    outcomes = json.loads(ledger.read_text()) if ledger.exists() else {}
    records = []
    with requests.Session() as session:
        pilot_space = root / "raw/spacenet7-pilot"
        protect = []
        for site in plan["excluded_pilot_sites"]:
            _, aoi = grid_for(pilot_space / site)
            protect.append((aoi.centroid.x, aoi.centroid.y))
        for site, role in plan["sites"].items():
            if sum(item["split"] == role for item in records) >= plan["candidate_limits"][role]:
                continue
            entry = outcomes.get(site)
            if entry and "record" not in entry:
                continue
            try:
                snapshots(session, site, plan, snapshots_root / site, labels=False)
                grid, aoi = grid_for(snapshots_root / site)
                center = (aoi.centroid.x, aoi.centroid.y)
                if not all(separated(center, other, plan["minimum_site_separation_km"]) for other in protect):
                    raise ValueError("The candidate is within the geographic exclusion buffer")
                if entry:
                    record = entry["record"]
                    if sha256_file(prepared_root / record["file"]) != record["sha256"]:
                        raise ValueError(f"Prepared site checksum mismatch {site}")
                else:
                    optical(site, plan, grid, aoi, optical_root / site)
                    snapshots(session, site, plan, snapshots_root / site, labels=True)
                    arrays, record = site_arrays(site, plan, snapshots_root / site, optical_root / site)
                    minimum = plan["support_policy"][
                        "min_positive_train_pixels" if role == "train" else "min_positive_evaluation_pixels"]
                    if record["valid_negative_positive"][1] < minimum:
                        raise InsufficientData("Positive support below the predeclared threshold")
                    path = prepared_root / f"{site}.npz"
                    np.savez_compressed(path, **arrays)
                    record = record | {"file": path.name, "sha256": sha256_file(path), "center_lonlat": center}
                records.append(record)
                protect.append(center)
                outcomes[site] = {"record": record}
                print(f"{site}: qualified {role}", flush=True)
            except (InsufficientData, ValueError) as error:
                if entry:
                    raise
                outcomes[site] = {"split": role, "exclusion": str(error)}
                print(f"{site}: {role} excluded ({error})", flush=True)
            write_json(ledger, outcomes)
    if not all(separated(a["center_lonlat"], b["center_lonlat"], plan["minimum_site_separation_km"])
               for a, b in combinations(records, 2)):
        raise ValueError("Site separation failed")
    write_json(prepared_root / "manifest.json", records)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.plan, args.data, args.output)


if __name__ == "__main__":
    main()
