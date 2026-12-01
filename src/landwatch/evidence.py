"""Offline imagery panels and an attributed, checksummed research evidence ZIP."""

import json
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
from matplotlib.figure import Figure
from PIL import Image
from shapely import from_wkb
from shapely.geometry import mapping
from shapely.geometry.base import BaseGeometry

from landwatch.contracts import ResearchObservation, Run, StudyArea
from landwatch.gis import WGS84, grid_polygon, project
from landwatch.hashing import sha256_file
from landwatch.paths import resolve_under
from landwatch.preprocess import PairManifest
from landwatch.store import SavedRun

WATERMARK = "RESEARCH — ownership not verified"


def _png(array: np.ndarray) -> bytes:
    buffer = BytesIO()
    Image.fromarray(array).save(buffer, format="PNG")
    return buffer.getvalue()


def panels(before: np.ndarray, after: np.ndarray, valid: np.ndarray) -> tuple[bytes, bytes, bytes]:
    rgb = (before[[2, 1, 0]], after[[2, 1, 0]])
    combined = np.concatenate([value[:, valid] for value in rgb], axis=1)
    low, high = np.percentile(combined, (2, 98), axis=1)
    span = np.maximum(high - low, 1e-6)[:, None, None]
    images = []
    for value in rgb:
        stretched = np.clip((value - low[:, None, None]) / span, 0, 1)
        image = np.where(valid, stretched, 0.15).transpose(1, 2, 0)
        images.append(_png((image * 255).astype(np.uint8)))
    return images[0], images[1], _png(valid.astype(np.uint8) * 255)


def _map(pair: PairManifest, aoi: BaseGeometry, observations: tuple[ResearchObservation, ...]) -> bytes:
    grid = pair.pair.grid
    region = project(aoi, WGS84, grid.crs)
    tile = grid_polygon(grid)
    fig = Figure(figsize=(6, 6), layout="constrained")
    axes = fig.subplots()
    def draw(geometry, **style):
        for part in getattr(geometry, "geoms", (geometry,)):
            if part.geom_type == "Polygon":
                axes.plot(*part.exterior.xy, **style)
                for ring in part.interiors:
                    axes.plot(*ring.xy, **style)

    draw(region, color="#176c64", linewidth=2)
    draw(tile, color="#526583", linestyle="--", linewidth=1)
    for observation in observations:
        geometry = from_wkb(bytes.fromhex(observation.geometry.wkb_hex))
        draw(project(geometry, WGS84, grid.crs), color="#bc4928", linewidth=2)
    axes.set_aspect("equal")
    axes.ticklabel_format(style="plain", useOffset=False)
    axes.set_xlabel(f"Easting (m), {grid.crs}")
    axes.set_ylabel("Northing (m)")
    axes.set_title(WATERMARK)
    out = BytesIO()
    fig.savefig(out, format="png", dpi=125)
    return out.getvalue()


def build_bundle(
    root: Path, run: Run, pair: PairManifest, study: StudyArea, aoi: BaseGeometry,
    observations: tuple[ResearchObservation, ...], before: np.ndarray, after: np.ndarray,
    valid: np.ndarray,
) -> SavedRun:
    relative = f"evidence/{run.run_id}.zip"
    target = resolve_under(root, relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    before_png, after_png, mask_png = panels(before, after, valid)
    years = ", ".join(str(year) for year in sorted({run.before_at.year, run.after_at.year}))
    features = [{"type": "Feature", "geometry": mapping(aoi), "properties": {"kind": "research_aoi"}}]
    for item in observations:
        features.append({
            "type": "Feature", "geometry": mapping(from_wkb(bytes.fromhex(item.geometry.wkb_hex))),
            "properties": {"id": item.research_id, "area_m2": item.area_m2,
                           "score": item.score, "status": item.status},
        })
    manifest = {
        "schema_version": 1, "watermark": WATERMARK, "run": run.model_dump(mode="json"),
        "pair": pair.model_dump(mode="json"), "study_area_source": study.source_ref,
        "study_area_licence": study.authorization, "attribution": f"Contains modified Copernicus Sentinel data {years}",
        "observations": [item.model_dump(mode="json") for item in observations],
        "thumbnail_stretch": "shared 2nd–98th percentile, valid RGB pixels only",
    }
    with TemporaryDirectory(prefix=".evidence-", dir=target.parent) as temporary:
        staged = Path(temporary) / target.name
        with ZipFile(staged, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(manifest, indent=2, allow_nan=False))
            archive.writestr("observations.geojson", json.dumps({"type": "FeatureCollection", "features": features}))
            archive.writestr("before.png", before_png)
            archive.writestr("after.png", after_png)
            archive.writestr("shared-validity.png", mask_png)
            archive.writestr("map.png", _map(pair, aoi, observations))
            archive.write(resolve_under(root, pair.pair.valid_mask), "shared-validity.tif")
        staged.replace(target)
    return SavedRun(run=run, observations=observations, evidence_path=relative,
                    evidence_sha256=sha256_file(target))
