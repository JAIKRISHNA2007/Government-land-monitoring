"""Build dated, common-grid research inputs from a verified SpaceNet 7/Sentinel cohort."""

import argparse
import json
from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.features import rasterize
from rasterio.transform import Affine
from rasterio.warp import reproject
from shapely import make_valid
from shapely.geometry import box, shape

from landwatch.contracts import Grid
from landwatch.gis import WGS84, grid_polygon, project
from landwatch.hashing import sha256_file
from landwatch.paths import resolve_under
from landwatch.preprocess import quality_report


def occupancy(path, dimensions, transform):
    data = json.loads(path.read_text())
    if data.get("crs", {}).get("properties", {}).get("name") != "urn:ogc:def:crs:EPSG::3857":
        raise ValueError("SpaceNet label CRS differs from the registered mosaic CRS")
    geometries = [make_valid(shape(item["geometry"])) for item in data["features"]]
    return rasterize(((g, 1) for g in geometries if g.area > 0), out_shape=dimensions,
                     transform=transform, dtype="uint8").astype(bool)


def project_average(values, native_affine, native_crs, grid):
    result = np.zeros((grid.height, grid.width), dtype=np.float32)
    reproject(values.astype(np.float32), result, src_transform=native_affine, src_crs=native_crs,
              dst_transform=Affine(*grid.affine), dst_crs=grid.crs, resampling=Resampling.average)
    return result


def verify_disjoint(records):
    footprints = []
    for record in records:
        grid = Grid.model_validate(record["low_grid"], strict=False)
        region = project(grid_polygon(grid), grid.crs, WGS84)
        if any(record["split"] != role and region.intersects(existing) for role, existing in footprints):
            raise ValueError("SpaceNet geographic footprints intersect across splits")
        footprints.append((record["split"], region))


def site_arrays(site, plan, snapshots, sentinel):
    source = json.loads((snapshots / "source.json").read_text())
    role = plan["sites"][site]
    if source["site"] != site or source["split"] != role or source["license"] != "CC BY-SA 4.0":
        raise ValueError("SpaceNet role, source or license differs from the frozen plan")
    for record in source["files"]:
        path = resolve_under(snapshots, record["file"])
        if path.stat().st_size != record["bytes"] or sha256_file(path) != record["sha256"]:
            raise ValueError(f"SpaceNet source checksum mismatch for {site}")
    manifest, = (sentinel / "aligned").glob("*/manifest.json")
    pair = quality_report(sentinel, manifest.relative_to(sentinel).as_posix())
    grid = pair.pair.grid
    dates = pair.pair.before_dates + pair.pair.after_dates
    if [d.strftime("%Y_%m") for d in dates] != plan["endpoint_months"]:
        raise ValueError("Sentinel acquisition falls outside its SpaceNet mosaic month")
    with rasterio.open(sentinel / pair.pair.valid_mask) as raster:
        satellite_valid = raster.read(1) == 1
    names = (pair.before_raster, pair.after_raster)
    rgb, present, known, affinities, lr = [], [], [], [], []
    native_grid = None
    for path, month, brackets in zip(names, plan["endpoint_months"], plan["bracketing_months"], strict=True):
        with rasterio.open(sentinel / path) as raster:
            lr.append(raster.read([1, 2, 3, 4]).astype(np.float32))
        stem = f"global_monthly_{month}_mosaic_{site}"
        with rasterio.open(snapshots / f"{stem}.tif") as mosaic:
            descriptor = (mosaic.transform, mosaic.crs, mosaic.shape)
            if mosaic.crs is None or mosaic.crs.to_epsg() != 3857 or mosaic.count != 4:
                raise ValueError("Expected the official four-band masked Web Mercator mosaic")
            if native_grid is not None and descriptor != native_grid:
                raise ValueError("Mosaic endpoint grids differ")
            native_grid = descriptor
            geographic = project(box(*mosaic.bounds), mosaic.crs.to_string(), WGS84)
            if not geographic.covers(project(grid_polygon(grid), grid.crs, WGS84)):
                raise ValueError("The common Sentinel grid extends outside the labelled mosaic")
            rgb.append(mosaic.read([1, 2, 3]).astype(np.uint8))
            mask = mosaic.read(4) > 0
        affine, crs, dims = native_grid
        monthly = [occupancy(snapshots / f"global_monthly_{d}_mosaic_{site}_Buildings.geojson",
                             dims, affine) for d in brackets]
        stable = np.logical_and.reduce(monthly)
        clear = ~np.logical_or.reduce(monthly)
        present.append(stable)
        known.append((stable | clear) & mask)
        green = project_average(rgb[-1][1], affine, crs, grid)
        complete = project_average(mask, affine, crs, grid) >= 0.99
        common = satellite_valid & complete
        similarity = float(np.corrcoef(green[common], lr[-1][1][common])[0, 1])
        if not np.isfinite(similarity) or similarity < 0.30:
            raise ValueError(f"Weak optical cross-source spatial agreement for {site} ({similarity:.2f})")
        affinities.append(similarity)
    new = ~present[0] & present[1] & known[0] & known[1]
    joint = project_average(known[0] & known[1], affine, crs, grid)
    fraction = project_average(new, affine, crs, grid)
    valid = satellite_valid & (joint >= 0.95) & ((fraction == 0) | (fraction >= 0.20))
    target = fraction >= 0.20
    counts = [int((valid & ~target).sum()), int((valid & target).sum())]
    if not all(counts):
        raise ValueError(f"SpaceNet site lacks both qualified change classes: {site}")
    return {
        "rgb": np.stack(rgb), "occupied": np.stack(present), "known": np.stack(known),
        "optical": np.stack(lr), "valid": valid, "target": target,
    }, {
        "site": site, "split": role, "pair_manifest_sha256": sha256_file(manifest),
        "dates": [d.isoformat() for d in dates], "pair_id": pair.pair.pair_id,
        "coverage": pair.pair.coverage, "residual_m": pair.pair.registration_residual_m,
        "green_band_correlations": affinities, "valid_negative_positive": counts,
        "hr_transform": list(affine)[:6], "hr_crs": crs.to_string(),
        "low_grid": grid.model_dump(mode="json"), "original_sources": source["files"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--spacenet", type=Path, required=True)
    parser.add_argument("--sentinel", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text())
    records = []
    args.output.mkdir(exist_ok=False, parents=True)
    for site in plan["sites"]:
        arrays, record = site_arrays(site, plan, args.spacenet / site, args.sentinel / site)
        output = args.output / f"{site}.npz"
        np.savez_compressed(output, **arrays)
        records.append(record | {"file": output.name, "sha256": sha256_file(output)})
        print(site, record["split"], record["valid_negative_positive"], flush=True)
    verify_disjoint(records)
    (args.output / "manifest.json").write_text(json.dumps(records, indent=2) + "\n")


if __name__ == "__main__":
    main()
