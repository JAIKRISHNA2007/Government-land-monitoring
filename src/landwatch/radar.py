"""Prepare independently verified Sentinel-1 repeat rasters and their signed dB change."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import rasterio
import requests
from pydantic import Field, ValidationError, model_validator
from rasterio.errors import RasterioError
from rasterio.features import geometry_mask
from rasterio.io import MemoryFile
from rasterio.transform import Affine
from scipy.ndimage import gaussian_filter, shift

from landwatch.acquisition import _profile
from landwatch.contracts import (
    UTC as UtcStamp,
)
from landwatch.contracts import (
    Contract,
    Grid,
    Nonnegative,
    Observation,
    Pair,
    RelativePath,
    Sha256,
    stable_id,
)
from landwatch.errors import InsufficientData, InvalidData, QuotaExceeded
from landwatch.gis import WGS84, project
from landwatch.hashing import sha256_file
from landwatch.paths import initialize_data_root, resolve_under
from landwatch.preprocess import MAX_SHIFT_PIXELS, _control_shifts, aoi_digest
from landwatch.providers import copernicus_radar as cdse

SOURCE_VERSION = "cdse-s1-rtc-v1"
PAIR_VERSION = "s1-db-pair-v1"
MAX_MATCH_GAP = timedelta(days=12)
SOURCE_FILENAME = "cdse-gamma0.tif"


class RadarManifest(Contract):
    observation: Observation
    scene: cdse.RadarScene
    source_tiff: RelativePath
    retrieved_at: UtcStamp
    process_units: Nonnegative | None
    artifact_bytes: dict[RelativePath, int]

    @model_validator(mode="after")
    def validate_rtc(self):
        o, s = self.observation, self.scene
        paths = {o.raster_path, o.validity_path, self.source_tiff}
        if (
            o.sensor != "S1" or o.provider != "copernicus-data-space" or o.product != cdse.COLLECTION
            or o.processing_version != SOURCE_VERSION or o.bands != cdse.BANDS
            or o.coefficient != cdse.COEFFICIENT or o.units != "linear_power"
            or o.relative_orbit != s.relative_orbit or o.orbit_direction != s.direction
            or o.scene_ids != (s.item_id,) or o.acquired_at != s.acquired_at or o.footprint != s.footprint
            or o.source_urls != (s.source_url, cdse.PROCESS_ENDPOINT) or o.license != cdse.LICENCE
            or o.scale != dict.fromkeys(cdse.BANDS, 1) or o.offset != dict.fromkeys(cdse.BANDS, 0)
            or o.native_band_resolution != dict.fromkeys(cdse.BANDS, 10)
            or set(self.artifact_bytes) != paths or set(o.checksums) != paths
            or any(size <= 0 for size in self.artifact_bytes.values())
        ):
            raise ValueError("The radar manifest is inconsistent with the verified product")
        return self


class RadarPairManifest(Contract):
    pair: Pair
    study_area_id: str
    aoi_sha256: Sha256
    processing_version: str
    relative_orbit: int = Field(gt=0)
    direction: str
    coefficient: str
    dem: str
    before_db: RelativePath
    after_db: RelativePath
    delta_db: RelativePath
    source_manifests: tuple[RelativePath, RelativePath]
    source_checksums: dict[RelativePath, Sha256]
    checksums: dict[RelativePath, Sha256]
    region_pixels: int = Field(gt=0)
    shared_pixels: int = Field(gt=0)
    shift_row_col_pixels: tuple[float, float]
    estimation_controls: int = Field(ge=2)
    validation_residuals_m: tuple[Nonnegative, ...] = Field(min_length=2)
    absolute_delta_median_db: tuple[Nonnegative, Nonnegative]

    @model_validator(mode="after")
    def validate_pair(self):
        p = self.pair
        rasters = {self.before_db, self.after_db, self.delta_db, p.valid_mask}
        if (
            p.sensor != "S1" or p.data_product != cdse.COLLECTION or p.comparison_kind != "single_date"
            or len(p.before_ids) != 1 or len(p.after_ids) != 1
            or self.processing_version != PAIR_VERSION
            or self.direction not in {"ascending", "descending"}
            or self.coefficient != cdse.COEFFICIENT or self.dem != cdse.DEM
            or set(self.checksums) != rasters or len(rasters) != 4
            or set(self.source_checksums) != set(self.source_manifests) or len(self.source_checksums) != 2
            or p.coverage != self.shared_pixels / self.region_pixels
            or p.registration_residual_m != max(self.validation_residuals_m)
            or np.linalg.norm(self.shift_row_col_pixels) > MAX_SHIFT_PIXELS
        ):
            raise ValueError("Radar pair provenance or quality is inconsistent")
        return self


def _schema_matches(raster, grid, count, dtype):
    return (
        (raster.width, raster.height, raster.count) == (grid.width, grid.height, count)
        and raster.crs == rasterio.crs.CRS.from_string(grid.crs)
        and raster.transform.almost_equals(Affine(*grid.affine), precision=1e-6)
        and set(raster.dtypes) == {dtype}
    )


def _roi(grid, aoi):
    return geometry_mask([project(aoi, WGS84, grid.crs)], (grid.height, grid.width),
                         Affine(*grid.affine), invert=True, all_touched=False)


def _save_tiff(path, grid, data, dtype, names, nodata):
    with rasterio.open(path, "w", **_profile(grid, len(names), dtype, nodata)) as dst:
        dst.write(data)
        dst.descriptions = names


def read_observation(root: Path, relative: str) -> RadarManifest:
    try:
        record = RadarManifest.model_validate_json(resolve_under(root, relative).read_bytes())
        o = record.observation
        if relative != f"raw/{o.obs_id}/manifest.json":
            raise InvalidData("Sentinel-1 observation is outside its canonical data path")
        for name, size in record.artifact_bytes.items():
            file = resolve_under(root, name)
            if file.stat().st_size != size or sha256_file(file) != o.checksums[name]:
                raise InvalidData("Sentinel-1 observation checksum mismatch")
        with rasterio.open(resolve_under(root, o.raster_path)) as raster, rasterio.open(
            resolve_under(root, o.validity_path),
        ) as masks:
            if (not _schema_matches(raster, o.grid, 2, "float32") or raster.descriptions != cdse.BANDS
                    or not _schema_matches(masks, o.grid, 1, "uint8") or masks.descriptions != ("rtc_valid",)):
                raise InvalidData("Sentinel-1 artifact grids or bands differ from the manifest")
        return record
    except (OSError, RasterioError, ValidationError, ValueError) as exc:
        raise InvalidData(f"Could not verify Sentinel-1 observation ({type(exc).__name__})") from None


def acquire_repeat(root, grid, aoi, settings, before_date, after_date):
    initialize_data_root(root)
    with requests.Session() as session:
        scenes = cdse.discover_pair(session, grid, before_date, after_date)
        region = _roi(grid, aoi)
        if not region.any():
            raise InsufficientData("The radar grid has no study-area pixels")
        access = None
        reports = []
        for scene in scenes:
            request = cdse.process_request(scene, grid)
            obs_id = stable_id("s1-obs", scene.model_dump(mode="json"), request, aoi_digest(aoi), SOURCE_VERSION)
            prefix = f"raw/{obs_id}"
            manifest = f"{prefix}/manifest.json"
            target = resolve_under(root, prefix)
            if target.exists():
                reports.append(read_observation(root, manifest))
                continue
            raw = resolve_under(root, "raw")
            used = sum(path.stat().st_size for path in raw.rglob("*") if path.is_file() and not path.is_symlink())
            if used + cdse.MAX_RESPONSE_BYTES + 12 * grid.width * grid.height > settings.max_raw_cache_bytes:
                raise QuotaExceeded("Sentinel-1 request would exceed the configured raw cache")
            access = access or cdse.token(session)
            source, pu, process_ids = cdse.process_scene(session, access, scene, request)
            reports.append(_save_observation(root, target, obs_id, scene, grid, region, source, pu, process_ids))
        return tuple(reports)


def _save_observation(root, target, obs_id, scene, grid, region, source, pu, process_ids):
    try:
        with MemoryFile(source, ext=".tif") as file, file.open(driver="GTiff") as raster:
            if not _schema_matches(raster, grid, len(cdse.PROVIDER_BANDS), "float32"):
                raise InvalidData("CDSE returned a different calibrated output grid or band layout")
            values = raster.read()
    except RasterioError:
        raise InvalidData("CDSE returned an unreadable Sentinel-1 GeoTIFF") from None
    power, data, shadow, angle = values[:2], values[2], values[3], values[4]
    if not np.isin(data, (0, 1)).all() or not np.isin(shadow[data == 1], (0, 1)).all():
        raise InvalidData("CDSE Sentinel-1 masks contain unexpected values")
    valid = (data == 1) & (shadow == 0) & np.isfinite(power).all(axis=0) & (power > 0).all(axis=0)
    valid &= np.isfinite(angle) & (angle > 0) & (angle < 90)
    prefix = target.relative_to(root).as_posix()
    with TemporaryDirectory(prefix=".s1-", dir=target.parent) as directory:
        stage = Path(directory) / target.name
        stage.mkdir()
        (stage / SOURCE_FILENAME).write_bytes(source)
        _save_tiff(stage / "linear.tif", grid, np.where(valid, power, np.nan),
                   "float32", cdse.BANDS, np.nan)
        _save_tiff(stage / "valid.tif", grid, valid[None].astype(np.uint8), "uint8", ("rtc_valid",), None)
        files = {f"{prefix}/{file.name}": file for file in stage.iterdir()}
        observation = Observation(
            obs_id=obs_id, sensor="S1", provider="copernicus-data-space", product=cdse.COLLECTION,
            scene_ids=(scene.item_id,), acquired_at=scene.acquired_at, footprint=scene.footprint,
            native_band_resolution=dict.fromkeys(cdse.BANDS, 10.0), units="linear_power",
            scale=dict.fromkeys(cdse.BANDS, 1.0), offset=dict.fromkeys(cdse.BANDS, 0.0),
            relative_orbit=scene.relative_orbit, orbit_direction=scene.direction, coefficient=cdse.COEFFICIENT,
            grid=grid, bands=cdse.BANDS, raster_path=f"{prefix}/linear.tif", validity_path=f"{prefix}/valid.tif",
            mask_types=("dataMask", "shadowMask", "positive_finite_power", "localIncidenceAngle"),
            checksums={relative: sha256_file(file) for relative, file in files.items()},
            source_urls=(scene.source_url, cdse.PROCESS_ENDPOINT), license=cdse.LICENCE,
            processing_version=SOURCE_VERSION,
            qa={"dem": cdse.DEM, "process_product_ids": ",".join(process_ids), "region_pixels": int(region.sum()),
                "valid_region_pixels": int((valid & region).sum()),
                "shadow_region_pixels": int(((data == 1) & (shadow == 1) & region).sum()),
                "regional_valid_fraction": float((valid & region).sum() / region.sum())},
        )
        proof = RadarManifest(
            observation=observation, scene=scene, source_tiff=f"{prefix}/{SOURCE_FILENAME}",
            retrieved_at=datetime.now(UTC), process_units=pu,
            artifact_bytes={relative: file.stat().st_size for relative, file in files.items()},
        )
        (stage / "manifest.json").write_text(proof.model_dump_json(indent=2), encoding="utf-8")
        if not target.exists():
            stage.rename(target)
    return read_observation(root, f"{prefix}/manifest.json")


def _read_power(root, record):
    with rasterio.open(resolve_under(root, record.raster_path)) as raster, rasterio.open(
        resolve_under(root, record.validity_path),
    ) as mask:
        power, valid = raster.read(), mask.read(1) == 1
    if not np.array_equal(valid, np.isfinite(power).all(axis=0)) or (power[:, valid] <= 0).any():
        raise InvalidData("Radar mask does not match the valid calibrated samples")
    return power, valid


def _decibels(power, valid):
    converted = np.full_like(power, np.nan, dtype=np.float32)
    np.log10(power, out=converted, where=valid)
    return converted * 10


def _registration_signal(power, support):
    values = _decibels(power, support)
    weights = gaussian_filter(support.astype(np.float32), sigma=1.25)
    return gaussian_filter(np.where(support, values, 0), sigma=1.25) / np.maximum(weights, 0.001)


def make_pair(root, before_manifest, after_manifest, aoi, settings, *, grid: Grid, as_of=None):
    root = root.resolve()
    initialize_data_root(root)
    records = [read_observation(root, value) for value in (before_manifest, after_manifest)]
    left, right = (record.observation for record in records)
    if (
        left.grid != grid or
        (left.grid, left.relative_orbit, left.orbit_direction, left.product, left.coefficient)
        != (right.grid, right.relative_orbit, right.orbit_direction, right.product, right.coefficient)
        or records[0].scene.product_id[:3] != records[1].scene.product_id[:3]
    ):
        raise InvalidData("Both radar products must share platform, grid, repeat orbit, and correction")
    if left.acquired_at >= right.acquired_at or (as_of is not None and right.acquired_at > as_of):
        raise InvalidData("Radar observations are out of order for the declared replay timestamp")
    region = _roi(grid, aoi)
    before, before_valid = _read_power(root, left)
    after, after_valid = _read_power(root, right)
    both = region & before_valid & after_valid
    region_pixels = int(region.sum())
    if not region_pixels or both.sum() / region_pixels < settings.min_valid_fraction:
        raise InsufficientData("Pre-registration radar coverage is below the configured threshold")
    anchor = _registration_signal(before[0], before_valid & region)
    signals = _registration_signal(after[0], after_valid & region)
    estimates = _control_shifts(anchor, signals, both, parity=0)
    if len(estimates) < 2:
        raise InsufficientData("Too few stable radar controls estimated repeat-pass alignment")
    offset = np.median(estimates, axis=0)
    shifted_valid = shift(after_valid.astype(np.float32), offset, order=1, prefilter=False) >= 0.999
    aligned = shift(np.where(after_valid, after, 0), (0, *offset), order=1, prefilter=False)
    shared = region & before_valid & shifted_valid
    residuals = _control_shifts(anchor, _registration_signal(aligned[0], shifted_valid & region), shared, parity=1)
    if len(residuals) < 2:
        raise InsufficientData("Too few independent radar controls to measure registration residual")
    residual_m = tuple(float(value) for value in np.linalg.norm(residuals, axis=1) * grid.spacing_m)
    count = int(shared.sum())
    coverage = count / region_pixels
    if coverage < settings.min_valid_fraction or max(residual_m) > settings.max_alignment_error_m:
        raise InsufficientData("Aligned radar coverage or registration does not meet the configured quality gates")

    sources = {name: sha256_file(resolve_under(root, name)) for name in (before_manifest, after_manifest)}
    digest = aoi_digest(aoi)
    pair_id = stable_id("radar", settings.study_area_id, digest, sources, PAIR_VERSION,
                        settings.min_valid_fraction, settings.max_alignment_error_m)
    prefix = f"aligned/{pair_id}"
    target = resolve_under(root, prefix)
    if target.exists():
        return read_pair(root, f"{prefix}/manifest.json")
    before_db, after_db = _decibels(before, shared), _decibels(aligned, shared)
    delta = after_db - before_db
    with TemporaryDirectory(prefix=".s1-pair-", dir=target.parent) as directory:
        stage = Path(directory) / target.name
        stage.mkdir()
        for name, values in (("before-db.tif", before_db), ("after-db.tif", after_db), ("delta-db.tif", delta)):
            _save_tiff(stage / name, grid, values, "float32", cdse.BANDS, np.nan)
        _save_tiff(stage / "valid.tif", grid, shared[None].astype(np.uint8), "uint8", ("shared_valid",), None)
        report = RadarPairManifest(
            pair=Pair(pair_id=pair_id, sensor="S1", before_ids=(left.obs_id,), after_ids=(right.obs_id,),
                      before_dates=(left.acquired_at,), after_dates=(right.acquired_at,), grid=grid,
                      valid_mask=f"{prefix}/valid.tif", coverage=coverage, registration_residual_m=max(residual_m),
                      comparison_kind="single_date", data_product=cdse.COLLECTION),
            study_area_id=settings.study_area_id, aoi_sha256=digest, processing_version=PAIR_VERSION,
            relative_orbit=left.relative_orbit, direction=left.orbit_direction, coefficient=cdse.COEFFICIENT,
            dem=cdse.DEM, before_db=f"{prefix}/before-db.tif", after_db=f"{prefix}/after-db.tif",
            delta_db=f"{prefix}/delta-db.tif", source_manifests=(before_manifest, after_manifest),
            source_checksums=sources, checksums={f"{prefix}/{file.name}": sha256_file(file) for file in stage.iterdir()},
            region_pixels=region_pixels, shared_pixels=count, shift_row_col_pixels=tuple(map(float, offset)),
            estimation_controls=len(estimates), validation_residuals_m=residual_m,
            absolute_delta_median_db=tuple(map(float, np.median(np.abs(delta[:, shared]), axis=1))),
        )
        (stage / "manifest.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")
        if not target.exists():
            stage.rename(target)
    return read_pair(root, f"{prefix}/manifest.json")


def read_pair(root, relative):
    try:
        record = RadarPairManifest.model_validate_json(resolve_under(root, relative).read_bytes())
        p = record.pair
        if relative != f"aligned/{p.pair_id}/manifest.json":
            raise InvalidData("Sentinel-1 pair is outside its canonical data path")
        for name, digest in (record.checksums | record.source_checksums).items():
            if sha256_file(resolve_under(root, name)) != digest:
                raise InvalidData("Radar pair checksum mismatch")
        sources = [read_observation(root, name).observation for name in record.source_manifests]
        for source, obs_id, stamp in zip(sources, p.before_ids + p.after_ids,
                                          p.before_dates + p.after_dates, strict=True):
            if (source.obs_id, source.acquired_at, source.grid, source.relative_orbit, source.orbit_direction) != (
                obs_id, stamp, p.grid, record.relative_orbit, record.direction
            ):
                raise InvalidData("Radar pair does not agree with its source manifests")
        for name, dtype, descriptions in (
            (record.before_db, "float32", cdse.BANDS), (record.after_db, "float32", cdse.BANDS),
            (record.delta_db, "float32", cdse.BANDS), (record.pair.valid_mask, "uint8", ("shared_valid",)),
        ):
            with rasterio.open(resolve_under(root, name)) as file:
                if not _schema_matches(file, record.pair.grid, len(descriptions), dtype) or file.descriptions != descriptions:
                    raise InvalidData("Radar pair artifact grids or bands differ from the manifest")
        return record
    except (OSError, RasterioError, ValidationError, ValueError) as exc:
        raise InvalidData(f"Could not verify Sentinel-1 pair ({type(exc).__name__})") from None


def select_for_replay(root, optical, as_of, settings):
    candidates = []
    try:
        for path in resolve_under(root, "aligned").glob("radar-*/manifest.json"):
            relative = path.relative_to(root).as_posix()
            candidate = RadarPairManifest.model_validate_json(resolve_under(root, relative).read_bytes())
            p, o = candidate.pair, optical.pair
            gaps = tuple(abs(first - second) for first, second in (
                (p.before_dates[0], o.before_dates[0]), (p.after_dates[-1], o.after_dates[-1]),
            ))
            if (
                candidate.study_area_id == optical.study_area_id and candidate.aoi_sha256 == optical.aoi_sha256
                and p.grid == o.grid and p.after_dates[-1] <= as_of and max(gaps) <= MAX_MATCH_GAP
                and max(p.before_dates[0], o.before_dates[0]) < min(p.after_dates[-1], o.after_dates[-1])
                and p.coverage >= settings.min_valid_fraction
                and p.registration_residual_m <= settings.max_alignment_error_m
            ):
                candidates.append((sum(gaps, timedelta()), relative))
    except (OSError, ValidationError, ValueError) as exc:
        raise InvalidData(f"Could not read radar inventory ({type(exc).__name__})") from None
    return read_pair(root, min(candidates)[1]) if candidates else None
