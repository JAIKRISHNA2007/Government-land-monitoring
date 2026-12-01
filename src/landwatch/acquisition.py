"""Acquire bounded numerical windows and verify self-contained offline observations."""

from datetime import UTC, date, datetime
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import rasterio
import requests
from pydantic import ValidationError
from rasterio.enums import Resampling
from rasterio.errors import RasterioError
from rasterio.features import geometry_mask
from rasterio.transform import Affine
from rasterio.vrt import WarpedVRT
from shapely import normalize, to_wkb
from shapely.geometry.base import BaseGeometry

from landwatch.contracts import UTC as UtcTimestamp
from landwatch.contracts import Contract, Grid, Observation, stable_id
from landwatch.errors import AccessBlocked, InsufficientData, InvalidData, QuotaExceeded
from landwatch.gis import WGS84, grid_polygon, project
from landwatch.hashing import sha256_file
from landwatch.paths import initialize_data_root, resolve_under
from landwatch.providers.earth_search import (
    BANDS,
    DEFAULT_COLLECTION,
    ENDPOINT,
    OpticalAsset,
    OpticalScene,
)
from landwatch.providers.earth_search import discover as discover_optical
from landwatch.providers.stac import StacCatalog

PROCESSING_VERSION = "optical-window-v1"
VALID_SCL = (4, 5, 6)


class OpticalManifest(Contract):
    observation: Observation
    retrieved_at: UtcTimestamp
    requested_grid_id: str
    artifact_bytes: dict[str, int]
    native_crs: dict[str, str]
    band_valid_samples: dict[str, int]
    band_min_max: dict[str, tuple[float, float] | None]
    regional_valid_fraction: float


def discover(grid: Grid, start: date, end: date, collection: str = DEFAULT_COLLECTION):
    footprint = project(grid_polygon(grid), grid.crs, WGS84)
    with requests.Session() as session:
        return discover_optical(StacCatalog(ENDPOINT, session), footprint, start, end, collection)


def _read_band(
    asset: OpticalAsset, grid: Grid, categorical: bool,
) -> tuple[np.ndarray, np.ndarray, str]:
    try:
        with (
            rasterio.Env(
                GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
                CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
                GDAL_HTTP_CONNECTTIMEOUT="10",
                GDAL_HTTP_TIMEOUT="30",
                GDAL_HTTP_MAX_RETRY="3",
                GDAL_HTTP_RETRY_DELAY="1",
                GDAL_HTTP_RETRY_CODES="429,500,502,503,504",
            ),
            rasterio.open(asset.url, sharing=False) as source,
        ):
            if source.crs is None or not source.crs.is_projected or source.count != 1:
                raise InvalidData("Expected a single-band COG with a projected source CRS")
            _, unit_factor = source.crs.linear_units_factor
            if unit_factor != 1 or any(
                not isclose(step, asset.resolution_m, abs_tol=0.01) for step in source.res
            ):
                raise InvalidData("Source grid does not match its catalogue resolution in metres")
            source_crs = source.crs.to_string()
            nodata = source.nodata if asset.nodata is None else asset.nodata
            if asset.nodata is not None and source.nodata not in (None, asset.nodata):
                raise InvalidData("COG nodata differs from the catalogue")
            with WarpedVRT(
                source, crs=grid.crs, transform=Affine(*grid.affine), width=grid.width,
                height=grid.height, src_nodata=nodata, nodata=np.nan, dtype="float32",
                resampling=Resampling.nearest if categorical else Resampling.bilinear,
            ) as window:
                pixels = window.read(1, masked=True)
                valid = ~np.ma.getmaskarray(pixels) & np.isfinite(pixels.data)
                return np.where(valid, pixels.data, np.nan), valid, source_crs
    except RasterioError as exc:
        # GDAL diagnostics can contain full URLs. Retain only status and exception type.
        detail = str(exc)
        if "429" in detail:
            raise QuotaExceeded("COG service rate-limited the window request") from None
        if "401" in detail or "403" in detail:
            raise AccessBlocked("COG window request rejected (HTTP 401/403)") from None
        raise AccessBlocked(f"COG window could not be read ({type(exc).__name__})") from None


def _profile(grid: Grid, count: int, dtype: str, nodata) -> dict:
    return {
        "driver": "GTiff", "width": grid.width, "height": grid.height,
        "crs": grid.crs, "transform": Affine(*grid.affine), "count": count,
        "dtype": dtype, "nodata": nodata, "compress": "deflate",
    }


def acquire(
    scene: OpticalScene, grid: Grid, data_root: Path, aoi: BaseGeometry, max_cache_bytes: int,
) -> Observation:
    """Store original encoded values (warped to the request grid) and per-source masks."""
    if set(scene.assets) != set(BANDS):
        raise InvalidData("Scene does not provide the required Sentinel-2 bands")
    if not (grid.width <= 512 and grid.height <= 512 and grid.spacing_m == 10):
        raise InvalidData("Acquisition requires a 10 m grid of at most 512 pixels per side")
    root = data_root.resolve()
    initialize_data_root(root)
    raw_root = resolve_under(root, "raw")
    obs_id = stable_id(
        "obs", "earth-search", scene.collection, scene.scene_id, grid.grid_id, PROCESSING_VERSION,
        to_wkb(normalize(aoi), hex=True),
    )
    prefix = f"raw/{obs_id}"
    target = resolve_under(root, prefix)
    manifest = f"{prefix}/manifest.json"
    if target.exists():
        return import_offline(root, manifest)
    used_bytes = sum(path.stat().st_size for path in raw_root.rglob("*") if not path.is_symlink() and path.is_file())
    # Bound allocation before reading data. This also allows for small TIFF headers and metadata.
    reserve = grid.width * grid.height * len(BANDS) * 6 + 131_072
    if used_bytes + reserve > max_cache_bytes:
        raise QuotaExceeded("Acquisition window would exceed the configured local raw cache")

    order = tuple(BANDS)
    shape = (len(order), grid.height, grid.width)
    pixels = np.empty(shape, dtype="float32")
    masks = np.empty(shape, dtype=bool)
    native_crs = {}
    stats = {}
    counts = {}
    for index, band in enumerate(order):
        pixels[index], masks[index], native_crs[band] = _read_band(
            scene.assets[band], grid, categorical=band == "SCL",
        )
        samples = pixels[index][masks[index]]
        counts[band] = samples.size
        stats[band] = (float(samples.min()), float(samples.max())) if samples.size else None

    roi = geometry_mask(
        [project(aoi, WGS84, grid.crs)], out_shape=shape[1:],
        transform=Affine(*grid.affine), invert=True,
    )
    if not roi.any():
        raise InsufficientData("The image grid has no study-area sample pixels")
    valid = np.all(masks, axis=0) & np.isin(pixels[order.index("SCL")], VALID_SCL)
    coverage = float(np.count_nonzero(roi & valid) / np.count_nonzero(roi))

    raster_path, mask_path = f"{prefix}/band-values.tif", f"{prefix}/source-masks.tif"
    with TemporaryDirectory(prefix=".acquire-", dir=raw_root) as temp:
        stage = Path(temp) / obs_id
        stage.mkdir()
        raster, mask = stage / "band-values.tif", stage / "source-masks.tif"
        with rasterio.open(raster, "w", **_profile(grid, len(order), "float32", np.nan)) as dst:
            dst.write(pixels)
            dst.descriptions = order
        with rasterio.open(mask, "w", **_profile(grid, len(order), "uint8", None)) as dst:
            dst.write(masks.astype("uint8"))
            dst.descriptions = order
        files = {raster_path: raster, mask_path: mask}
        observation = Observation(
            obs_id=obs_id, sensor="S2", provider="earth-search", product=scene.collection,
            scene_ids=(scene.scene_id,), acquired_at=scene.acquired_at,
            footprint=scene.footprint, grid=grid, bands=order,
            native_band_resolution={band: asset.resolution_m for band, asset in scene.assets.items()},
            units="encoded_dn", scale={band: asset.scale for band, asset in scene.assets.items()},
            offset={band: asset.offset for band, asset in scene.assets.items()},
            raster_path=raster_path, validity_path=mask_path,
            mask_types=("per_band_source_validity", "SCL"),
            checksums={path: sha256_file(file) for path, file in files.items()},
            source_urls=tuple(scene.assets[band].url for band in order),
            license=scene.license, processing_version=PROCESSING_VERSION,
            qa={"scene_cloud_percent": scene.cloud_cover, "regional_valid_fraction": coverage,
                "region_pixels": int(roi.sum()), "valid_region_pixels": int((roi & valid).sum())},
        )
        evidence = OpticalManifest(
            observation=observation, retrieved_at=datetime.now(UTC), requested_grid_id=grid.grid_id,
            artifact_bytes={path: file.stat().st_size for path, file in files.items()},
            native_crs=native_crs, band_valid_samples=counts,
            band_min_max=stats, regional_valid_fraction=coverage,
        )
        (stage / "manifest.json").write_text(evidence.model_dump_json(indent=2), encoding="utf-8")
        if used_bytes + sum(path.stat().st_size for path in stage.iterdir()) > max_cache_bytes:
            raise QuotaExceeded("Saved window exceeds the configured local raw cache")
        stage.rename(target)
    return observation


def import_offline(data_root: Path, manifest_path: str) -> Observation:
    """Validate manifest structure, file digests and raster metadata before replay."""
    try:
        path = resolve_under(data_root, manifest_path)
        evidence = OpticalManifest.model_validate_json(path.read_bytes())
        observation = evidence.observation
        grid = observation.grid
        if grid.grid_id != evidence.requested_grid_id or observation.sensor != "S2":
            raise InvalidData("Observation does not match the declared optical grid")
        if len(observation.bands) != len(BANDS) or observation.bands != tuple(BANDS):
            raise InvalidData("Unexpected Sentinel-2 band names or order")
        for relative, digest in observation.checksums.items():
            artifact = resolve_under(data_root, relative)
            if artifact.stat().st_size != evidence.artifact_bytes.get(relative):
                raise InvalidData("Observation file size mismatch")
            if sha256_file(artifact) != digest:
                raise InvalidData("Observation file checksum mismatch")
        for relative, dtype in (
            (observation.raster_path, "float32"), (observation.validity_path, "uint8"),
        ):
            with rasterio.open(resolve_under(data_root, relative), driver="GTiff") as ds:
                if (
                    (ds.width, ds.height, ds.count) !=
                    (grid.width, grid.height, len(observation.bands))
                    or ds.transform != Affine(*grid.affine)
                    or ds.crs != rasterio.crs.CRS.from_string(grid.crs)
                    or ds.descriptions != observation.bands
                    or set(ds.dtypes) != {dtype}
                ):
                    raise InvalidData("Observation raster metadata does not match its manifest")
    except (OSError, ValidationError, ValueError, RasterioError) as exc:
        raise InvalidData(f"Could not validate offline observation ({type(exc).__name__})") from None
    return observation
