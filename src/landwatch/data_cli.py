"""Command-line entry points for GIS auditing and data acquisition."""

import json
from argparse import Namespace
from dataclasses import asdict
from datetime import datetime, timedelta
from itertools import pairwise
from pathlib import Path

import requests
from pydantic import ValidationError

from landwatch import acquisition, radar
from landwatch.config import load_settings
from landwatch.errors import InsufficientData, InvalidData
from landwatch.gis import (
    WGS84,
    build_aoi,
    grid_polygon,
    load_landmarks,
    load_reference,
    load_study_area,
    project,
    save_coverage_map,
    study_grid,
)
from landwatch.hashing import sha256_file
from landwatch.paths import resolve_under
from landwatch.providers import planetary_radar
from landwatch.providers.stac import StacCatalog

SEED_SOURCE = (
    "https://github.com/davepaiva/goa-cadaster-search/blob/"
    "48702a5a3de39ce9e99d83e6f45249b409977225/data/Amone.parquet"
)


def _study(settings):
    if settings.research_aoi_path is None or not settings.study_area_id:
        raise InvalidData("Configure a study_area_id and research_aoi_path to resolve an AOI")
    path = resolve_under(Path.cwd(), settings.research_aoi_path)
    try:
        study = load_study_area(path)
    except ValidationError:
        raise InvalidData("Study area metadata failed validation") from None
    if study.area_id != settings.study_area_id:
        raise InvalidData("Study area ID differs from the configured study_area_id")
    aoi = build_aoi(study, settings.mode)
    return study, aoi, study_grid(aoi, settings.tile_pixels, settings.grid_spacing_m)


def data_audit(args: Namespace) -> int:
    settings = load_settings(args.config)
    _, audit = load_reference(
        args.reference, source_ref=args.source_ref, source_date=args.source_date,
    )
    payload = {"reference": asdict(audit)}
    if settings.research_aoi_path:
        study, aoi, grid = _study(settings)
        village = project(aoi, WGS84, grid.crs)
        tile = grid_polygon(grid)
        try:
            landmarks = load_landmarks(args.landmarks) if args.landmarks else []
        except (ValidationError, AttributeError, KeyError, TypeError):
            raise InvalidData("Landmark metadata failed validation") from None
        payload["study_area"] = {
            "id": study.area_id, "source": study.source_ref, "license": study.authorization,
            "bounds_wgs84": aoi.bounds, "village_area_m2": village.area,
            "grid": grid.model_dump(mode="json"), "grid_id": grid.grid_id,
            "tile_bounds_wgs84": project(tile, grid.crs, WGS84).bounds,
            "tile_intersection_m2": village.intersection(tile).area,
            "landmarks": len(landmarks),
        }
        if args.map:
            save_coverage_map(args.map, aoi, grid, landmarks, study)
            payload["study_area"]["map_sha256"] = sha256_file(args.map)
    elif args.map:
        raise InvalidData("Configure a study area before requesting a map")
    print(json.dumps(payload, indent=2))
    return 0


def acquire(args: Namespace) -> int:
    settings = load_settings(args.config)
    _, aoi, grid = _study(settings)
    data_root = resolve_under(Path.cwd(), settings.data_root)
    if args.offline_manifest:
        observation = acquisition.import_offline(data_root, args.offline_manifest)
        if observation.grid != grid:
            raise InvalidData("Offline observation does not match the configured study grid")
        print(observation.model_dump_json(indent=2))
        return 0
    if args.start is None or args.end is None or args.start > args.end:
        raise InvalidData("Provide ordered --start and --end dates, or an --offline-manifest")
    if args.radar_cdse:
        reports = radar.acquire_repeat(data_root, grid, aoi, settings, args.start, args.end)
        print(json.dumps({"observations": [{
            "manifest": f"raw/{row.observation.obs_id}/manifest.json",
            "scene": row.scene.item_id, "acquired_at": row.scene.acquired_at.isoformat(),
            "coverage": row.observation.qa["regional_valid_fraction"], "process_units": row.process_units,
        } for row in reports]}, indent=2))
        return 0
    if args.radar_catalogue:
        footprint = project(grid_polygon(grid), grid.crs, WGS84)
        with requests.Session() as session:
            pairs = planetary_radar.repeat_pairs(
                StacCatalog(planetary_radar.ENDPOINT, session), footprint, args.start, args.end,
            )
        print(json.dumps({
            "repeat_pairs": [pair.model_dump(mode="json") for pair in pairs[:8]],
            "data_acquired": False,
        }, indent=2))
        if not pairs:
            raise InsufficientData("No repeat radar pair met the catalogue filters")
        return 0

    scenes, rejected = acquisition.discover(grid, args.start, args.end, args.collection)
    if args.discover_only:
        print(json.dumps({
            "rejected_items": rejected, "matching_items": len(scenes),
            "scenes": [{"scene": scene.scene_id, "acquired_at": scene.acquired_at.isoformat(),
                        "scene_cloud_percent": scene.cloud_cover} for scene in scenes[:args.limit]],
        }, indent=2))
        return 0
    attempted = set()
    usable = []
    for scene in scenes:
        date = scene.acquired_at.date()
        if date in attempted:
            continue
        if len(attempted) == 8:
            break
        attempted.add(date)
        observation = acquisition.acquire(scene, grid, data_root, aoi, settings.max_raw_cache_bytes)
        coverage = float(observation.qa["regional_valid_fraction"])
        print(json.dumps({
            "scene": scene.scene_id, "acquired_at": scene.acquired_at.isoformat(),
            "observation": observation.obs_id, "coverage": coverage,
            "manifest": f"raw/{observation.obs_id}/manifest.json",
        }))
        if coverage >= settings.min_valid_fraction:
            usable.append(observation.acquired_at)
        if len(usable) == args.limit:
            break
    usable.sort()
    print(json.dumps({
        "attempted_dates": len(attempted), "usable_dates": [date.isoformat() for date in usable],
        "elapsed_days": [(after - before).total_seconds() / 86400
                         for before, after in pairwise(usable)],
    }))
    if len(usable) < args.limit:
        raise InsufficientData(f"Only {len(usable)} usable date(s) met the required regional coverage")
    return 0


def preprocess(args: Namespace) -> int:
    from landwatch.preprocess import aoi_digest, pair, prepare
    from landwatch.reference import choose_pair

    settings = load_settings(args.config)
    study, aoi, grid = _study(settings)
    root = resolve_under(Path.cwd(), settings.data_root)
    as_of = None
    if args.as_of:
        try:
            as_of = datetime.fromisoformat(args.as_of)
        except ValueError:
            raise InvalidData("Supply --as-of as an ISO 8601 UTC timestamp") from None
        if as_of.utcoffset() != timedelta(0):
            raise InvalidData("Supply --as-of as an ISO 8601 UTC timestamp")
    if args.radar:
        if not args.before or not args.after:
            raise InvalidData("Provide both Sentinel-1 observation manifests")
        manifest = radar.make_pair(root, args.before, args.after, aoi, settings, grid=grid, as_of=as_of)
    elif args.before and args.after:
        before = prepare(root, args.before, grid, settings.cloud_dilation_pixels)
        after = prepare(root, args.after, grid, settings.cloud_dilation_pixels)
        if as_of is not None and max(
            before.observation.acquired_at, after.observation.acquired_at,
        ) > as_of:
            raise InvalidData("Observation falls after the declared replay time")
        manifest = pair(before, after, aoi, study.area_id, settings, root)
    elif args.before or args.after or as_of is None:
        raise InvalidData("Provide both observation manifests or an --as-of timestamp")
    else:
        manifest = choose_pair(root, as_of, grid, aoi_digest(aoi), settings)
    print(manifest.model_dump_json(indent=2))
    return 0
