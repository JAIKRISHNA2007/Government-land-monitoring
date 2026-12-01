"""Find and save two independent eight-revisit Sentinel-2 stacks at one training site."""

import argparse
import json
import re
from calendar import monthrange
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pystac
import rasterio
import requests
from acquire_spacenet7 import COLLECTION, write_json
from rasterio.transform import Affine
from scipy.ndimage import binary_dilation
from scipy.signal import convolve2d
from shapely.geometry import shape

from landwatch.acquisition import VALID_SCL, _read_band
from landwatch.config import Settings
from landwatch.contracts import Grid
from landwatch.errors import AccessBlocked, InsufficientData, InvalidData, QuotaExceeded
from landwatch.gis import WGS84, grid_polygon, project
from landwatch.hashing import sha256_file
from landwatch.preprocess import quality_report
from landwatch.providers.earth_search import BANDS, ENDPOINT, _asset_metadata
from landwatch.providers.stac import StacCatalog

# Order pinned to WorldStrat dataset_generation/SentinelDownloader.py at revision 39fe223.
BAND_ORDER = {
    "B01": ("coastal", 60), "B02": BANDS["B02"], "B03": BANDS["B03"], "B04": BANDS["B04"],
    "B05": ("rededge1", 20), "B06": ("rededge2", 20), "B07": ("rededge3", 20),
    "B08": BANDS["B08"], "B8A": ("nir08", 20), "B09": ("nir09", 60),
    "B11": BANDS["B11"], "B12": BANDS["B12"],
}
REVISITS = 8
CHIP = 50
DATE_BUDGET_PER_SIDE = 18
SITE_BUDGET = 2
CONSECUTIVE_ACCESS_FAILURE_LIMIT = 2


def mgrs(item):
    p = item.properties
    return (p["mgrs:utm_zone"], p["mgrs:latitude_band"], p["mgrs:grid_square"])


def interval(months):
    start, end = months[0], months[-1]
    y, m = map(int, end.split("_"))
    return f"{start.replace('_', '-')}-01T00:00:00Z/{y}-{m:02}-{monthrange(y, m)[1]:02}T23:59:59Z"


def catalogue(catalog, footprint, months, reference, cache):
    zone = mgrs(reference)
    entries = {}
    catalog_items = []
    for month in months:
        saved = cache / f"{reference.id}-{month}-catalogue.json"
        if saved.exists():
            items = json.loads(saved.read_text())
        else:
            items = list(catalog.search(COLLECTION, footprint.bounds, interval([month])))
            write_json(saved, items)
        catalog_items.extend(items)
    for obj in catalog_items:
        try:
            item = pystac.Item.from_dict(obj)
            if (item.collection_id != COLLECTION or mgrs(item) != zone
                    or not re.fullmatch(r"S2[A-Z0-9_]+", item.id)):
                continue
            if item.datetime.strftime("%Y_%m") not in months or not shape(item.geometry).covers(footprint):
                continue
            assets = {band: _asset_metadata(item, key, band, spacing)
                      for band, (key, spacing) in (BAND_ORDER | {"SCL": BANDS["SCL"]}).items()}
            key = (item.datetime.date(), item.properties.get("platform"))
            existing = entries.get(key)
            if existing is None or item.id < existing[0].id:
                entries[key] = (item, assets)
        except (InvalidData, KeyError, ValueError, TypeError, pystac.STACError):
            continue
    return sorted(entries.values(), key=lambda x: (
        x[0].id != reference.id, x[0].properties["eo:cloud_cover"],
        abs((x[0].datetime - reference.datetime).total_seconds()), x[0].id,
    ))


def cloud_windows(entries, grid, min_support, cache):
    checked = []
    failures = 0
    for item, assets in entries[:DATE_BUDGET_PER_SIDE]:
        saved = cache / f"{grid.grid_id}-{item.id}-clear.npy"
        if saved.exists():
            clear = np.load(saved, allow_pickle=False)
        else:
            try:
                pixels, valid, _ = _read_band(assets["SCL"], grid, categorical=True)
            except AccessBlocked as error:
                if isinstance(error, QuotaExceeded) or "401/403" in str(error):
                    raise
                print(f"SCL window unavailable for {item.id}", flush=True)
                failures += 1
                if failures >= CONSECUTIVE_ACCESS_FAILURE_LIMIT:
                    raise AccessBlocked("SCL access failed on two successive dates") from None
                continue
            clear = ~binary_dilation(~(valid & np.isin(pixels, VALID_SCL)), iterations=1)
            np.save(saved, clear, allow_pickle=False)
        failures = 0
        if clear.mean() >= min_support:
            checked.append((item, assets, clear))
        if len({entry[0].datetime.date() for entry in checked}) >= REVISITS + 3:
            break
    return checked


def select_revisits(candidates, reference, shared):
    choices = []
    dates = set()
    while len(choices) < REVISITS:
        remaining = [c for c in candidates if c[0].datetime.date() not in dates]
        if not remaining:
            raise InsufficientData("Fewer than eight distinct clear revisit dates")
        pick = max(remaining, key=lambda c: (c[0].id == reference.id, int((c[2] & shared).sum())))
        choices.append(pick)
        dates.add(pick[0].datetime.date())
        shared = shared & pick[2]
    return sorted(choices, key=lambda c: (abs(c[0].datetime - reference.datetime), c[0].datetime)), shared


def read_revisit(item, assets, grid, valid, cache):
    prefix = cache / f"{grid.grid_id}-{item.id}"
    receipt_path = prefix.with_suffix(".json")
    archive_path = prefix.with_suffix(".npz")
    if receipt_path.exists():
        record = json.loads(receipt_path.read_text())
        if sha256_file(archive_path) != record["cache_sha256"]:
            raise ValueError("Temporal scene cache checksum mismatch")
        with np.load(archive_path, allow_pickle=False) as arrays:
            return arrays["values"], arrays["valid"], record["scene"]
    values = []
    sources = {}
    for name in BAND_ORDER:
        asset = assets[name]
        try:
            raw, source_valid, crs = _read_band(asset, grid, categorical=False)
        except AccessBlocked:
            print(f"COG read failed: {item.id} band {name}", flush=True)
            raise
        values.append(raw * asset.scale + asset.offset)
        valid &= source_valid
        sources[name] = asset.model_dump(mode="json") | {"native_crs": crs}
    record = {"item": item.id, "datetime": item.datetime.isoformat(), "band_sources": sources,
              "scl_source": assets["SCL"].model_dump(mode="json")}
    values = np.stack(values).astype(np.float32)
    np.savez_compressed(archive_path, values=values, valid=valid)
    write_json(receipt_path, {"scene": record, "cache_sha256": sha256_file(archive_path)})
    print(f"Fetched 12 bands for {item.id}", flush=True)
    return values, valid, record


def read_revisits(group, grid, rows, cols, cache, minimum, reference):
    reflectance = []
    masks = []
    records = []
    dates = set()
    failures = 0
    for item, assets, clear in group:
        valid = clear[rows, cols].copy()
        if item.datetime.date() in dates or valid.mean() < minimum:
            continue
        try:
            values, valid, record = read_revisit(item, assets, grid, valid, cache)
        except AccessBlocked as error:
            if isinstance(error, QuotaExceeded) or "401/403" in str(error):
                raise
            failures += 1
            if failures >= CONSECUTIVE_ACCESS_FAILURE_LIMIT:
                raise AccessBlocked("Spectral COG access failed on two successive dates") from None
            continue
        failures = 0
        if valid.mean() < minimum:
            continue
        masks.append(valid)
        reflectance.append(values)
        records.append(record)
        dates.add(item.datetime.date())
        if len(dates) == REVISITS:
            order = sorted(range(REVISITS), key=lambda index: (
                abs(datetime.fromisoformat(records[index]["datetime"]) - reference.datetime),
                records[index]["datetime"],
            ))
            return np.stack(reflectance)[order], np.stack(masks)[order], [records[index] for index in order]
    raise InsufficientData("Fewer than eight readable twelve-band scenes within the date budget")


def capture(catalog, plan, site, source_root, target):
    root = source_root / site["site"]
    pair = quality_report(root, f"aligned/{site['pair_id']}/manifest.json")
    grid = pair.pair.grid
    area = project(grid_polygon(grid), grid.crs, WGS84)
    references = []
    for obs in pair.pair.before_ids + pair.pair.after_ids:
        scene_id, = json.loads((root / "raw" / obs / "manifest.json").read_text())["observation"]["scene_ids"]
        references.append(pystac.Item.from_dict(catalog.json("GET", f"collections/{COLLECTION}/items/{scene_id}")))
    min_support = Settings(study_area_id=site["site"]).min_valid_fraction
    cache = target / "frame-cache"
    cache.mkdir(exist_ok=True)
    candidates = [catalogue(catalog, area, months, ref, cache)
                  for months, ref in zip(plan["bracketing_months"], references, strict=True)]
    stats = {"source_catalogue_items": [len(side) for side in candidates],
             "distinct_catalogue_dates": [len({item.datetime.date() for item, _ in side}) for side in candidates]}
    print(f"{site['site']}: {stats}", flush=True)
    if min(stats["distinct_catalogue_dates"]) < REVISITS:
        return stats | {"status": "insufficient_distinct_dates"}
    clear = [cloud_windows(side, grid, min_support, cache) for side in candidates]
    stats["clear_dates"] = [len({item.datetime.date() for item, _, _ in items}) for items in clear]
    try:
        chosen = []
        common = np.ones((grid.height, grid.width), dtype=bool)
        for side, ref in zip(clear, references, strict=True):
            picks, common = select_revisits(side, ref, common)
            chosen.append(picks)
    except InsufficientData as error:
        return stats | {"status": "insufficient_clear_dates", "reason": str(error)}
    # Consider only the original overlap of the qualified optical pair.
    with rasterio.open(root / pair.pair.valid_mask) as raster:
        common &= raster.read(1) == 1
    support = convolve2d(common, np.ones((CHIP, CHIP), dtype=np.int16), mode="valid")
    row, col = map(int, np.unravel_index(support.argmax(), support.shape))
    fraction = float(support[row, col] / CHIP**2)
    stats["scl_and_optical_pair_support"] = fraction
    if fraction < min_support:
        return stats | {"status": "insufficient_joint_support"}
    affine = Affine(*grid.affine) * Affine.translation(col, row)
    chip = Grid(crs=grid.crs, affine=tuple(affine)[:6], width=CHIP, height=CHIP, spacing_m=grid.spacing_m)
    rows, cols = slice(row, row + CHIP), slice(col, col + CHIP)
    try:
        groups = []
        for picks, options, reference in zip(chosen, clear, references, strict=True):
            picked = {item.id for item, _, _ in picks}
            alternatives = [item for item in options if item[0].id not in picked][:3]
            groups.append(read_revisits(picks + alternatives, chip, rows, cols, cache, min_support, reference))
        before, after = groups
    except InsufficientData as error:
        return stats | {"status": "insufficient_readable_dates", "reason": str(error)}
    actual = common[rows, cols] & np.all(before[1], axis=0) & np.all(after[1], axis=0)
    stats["all_bands_joint_support"] = float(actual.mean())
    if actual.mean() < min_support:
        return stats | {"status": "insufficient_all_band_support"}
    if not all(np.isfinite(side[0][..., actual]).all() for side in (before, after)):
        raise ValueError("Nonfinite samples in valid Sentinel-2 support")
    path = target / f"{site['site']}-eight-revisit-pair.npz"
    np.savez_compressed(path, reflectance=np.stack((before[0], after[0])),
                        source_masks=np.stack((before[1], after[1])), shared_valid=actual)
    record = stats | {"status": "acquired", "site": site["site"], "split": site["split"],
                      "retrieved_at": datetime.now(UTC).isoformat(), "grid": chip.model_dump(mode="json"),
                      "window_origin": [row, col], "band_order": list(BAND_ORDER),
                      "stable_bracketing_months": plan["bracketing_months"], "scenes": [before[2], after[2]],
                      "pair_manifest_sha256": site["pair_manifest_sha256"], "collection": COLLECTION,
                      "license": catalog.json("GET", f"collections/{COLLECTION}")["license"],
                      "file": path.name, "sha256": sha256_file(path), "bytes": path.stat().st_size}
    write_json(target / "stack-manifest.json", record)
    return stats | {"status": "acquired", "manifest_sha256": sha256_file(target / "stack-manifest.json")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--cohort", type=Path, required=True)
    parser.add_argument("--sentinel", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text())
    cohort = json.loads(args.cohort.read_text())
    args.output.mkdir(exist_ok=True, parents=True)
    if (args.output / "stack-manifest.json").exists():
        raise ValueError("A completed temporal stack already exists")
    result_path = args.output / "screening.json"
    results = json.loads(result_path.read_text()) if result_path.exists() else {}
    with requests.Session() as session:
        catalog = StacCatalog(ENDPOINT, session)
        for site in [item for item in cohort if item["split"] == "train"][:SITE_BUDGET]:
            name = site["site"]
            if name in results:
                continue
            results[name] = capture(catalog, plan, site, args.sentinel, args.output)
            write_json(result_path, results)
            print(name, results[name], flush=True)
            if results[name]["status"] == "acquired":
                break


if __name__ == "__main__":
    main()
