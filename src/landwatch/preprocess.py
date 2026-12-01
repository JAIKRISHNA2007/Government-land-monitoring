"""Prepare and register validated offline Sentinel-2 observations."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import rasterio
from pydantic import Field, ValidationError, model_validator
from rasterio.errors import RasterioError
from rasterio.features import geometry_mask
from rasterio.transform import Affine
from scipy.ndimage import binary_dilation, gaussian_filter, shift
from shapely import normalize, to_wkb
from shapely.geometry.base import BaseGeometry
from skimage.registration import phase_cross_correlation

from landwatch.acquisition import BANDS, VALID_SCL, _profile, import_offline
from landwatch.config import Settings
from landwatch.contracts import Contract, Grid, Observation, Pair, RelativePath, Sha256, stable_id
from landwatch.errors import InsufficientData, InvalidData
from landwatch.gis import WGS84, project
from landwatch.hashing import sha256_file
from landwatch.paths import initialize_data_root, resolve_under

REFLECTANCE_BANDS = tuple(band for band in BANDS if band != "SCL")
REGISTRATION_BAND = REFLECTANCE_BANDS.index("B08")
PROCESSING_VERSION = "optical-pair-v1"
CONTROL_SIZE = 64
MAX_SHIFT_PIXELS = 2.0


@dataclass(frozen=True)
class PreparedOptical:
    observation: Observation
    manifest_path: str
    manifest_sha256: str
    reflectance: np.ndarray
    valid: np.ndarray
    stable_surface: np.ndarray


class PairQuality(Contract):
    region_pixels: int = Field(gt=0)
    before_valid_pixels: int = Field(gt=0)
    after_valid_pixels: int = Field(gt=0)
    shared_valid_pixels: int = Field(gt=0)
    applied_shift_pixels: tuple[float, float]
    estimation_controls: int = Field(ge=2)
    validation_residuals_m: tuple[float, ...] = Field(min_length=2)
    cloud_dilation_pixels: int = Field(ge=0)


class PairManifest(Contract):
    pair: Pair
    study_area_id: str
    aoi_sha256: Sha256
    processing_version: str
    before_raster: RelativePath
    after_raster: RelativePath
    bands: tuple[str, ...]
    source_checksums: dict[RelativePath, Sha256]
    checksums: dict[RelativePath, Sha256]
    quality: PairQuality

    @model_validator(mode="after")
    def check_files_and_quality(self) -> "PairManifest":
        files = {self.before_raster, self.after_raster, self.pair.valid_mask}
        qa = self.quality
        if (
            self.pair.sensor != "S2" or self.pair.comparison_kind != "single_date"
            or len(files) != 3 or set(self.checksums) != files or self.bands != REFLECTANCE_BANDS
            or not self.source_checksums or qa.before_valid_pixels > qa.region_pixels
            or qa.after_valid_pixels > qa.region_pixels
            or qa.shared_valid_pixels > min(qa.before_valid_pixels, qa.after_valid_pixels)
            or self.pair.coverage != qa.shared_valid_pixels / qa.region_pixels
            or self.pair.registration_residual_m != max(qa.validation_residuals_m)
            or any(value < 0 for value in qa.validation_residuals_m)
            or np.linalg.norm(qa.applied_shift_pixels) > MAX_SHIFT_PIXELS
        ):
            raise ValueError("Pair files and quality metadata are inconsistent")
        return self


def aoi_digest(aoi: BaseGeometry) -> str:
    return sha256(to_wkb(normalize(aoi), byte_order=1)).hexdigest()


def prepare(data_root: Path, manifest: str, grid: Grid, dilation_pixels: int) -> PreparedOptical:
    observation = import_offline(data_root, manifest)
    if observation.grid != grid or observation.units != "encoded_dn":
        raise InvalidData("Preparation requires raw Sentinel-2 values on the study grid")
    with (
        rasterio.open(resolve_under(data_root, observation.raster_path)) as bands,
        rasterio.open(resolve_under(data_root, observation.validity_path)) as masks,
    ):
        samples = bands.read()
        source_mask = (masks.read() == 1).all(axis=0)
    scl = samples[-1]
    usable = source_mask & np.isfinite(samples).all(axis=0) & np.isin(scl, VALID_SCL)
    if dilation_pixels:
        clouds = np.isin(scl, (3, 8, 9, 10))
        usable &= ~binary_dilation(clouds, np.ones((3, 3), dtype=bool), iterations=dilation_pixels)
    scale = np.array([observation.scale[band] for band in REFLECTANCE_BANDS], dtype=np.float32)
    offset = np.array([observation.offset[band] for band in REFLECTANCE_BANDS], dtype=np.float32)
    reflectance = samples[:-1] * scale[:, None, None] + offset[:, None, None]
    usable &= np.isfinite(reflectance).all(axis=0)
    reflectance[:, ~usable] = np.nan
    return PreparedOptical(
        observation, manifest, sha256_file(resolve_under(data_root, manifest)),
        reflectance, usable, usable & np.isin(scl, (4, 5)),
    )


def _high_pass(values: np.ndarray, support: np.ndarray) -> np.ndarray:
    weights = gaussian_filter(support.astype(np.float32), sigma=2)
    safe = np.where(support, values, 0).astype(np.float32, copy=False)
    background = gaussian_filter(safe, sigma=2) / np.maximum(weights, 0.001)
    return np.where(support, safe - background, 0)


def _control_shifts(
    before: np.ndarray, after: np.ndarray, support: np.ndarray, parity: int,
) -> np.ndarray:
    shifts = []
    taper = np.outer(np.hanning(CONTROL_SIZE), np.hanning(CONTROL_SIZE))
    for row in range(0, support.shape[0] - CONTROL_SIZE + 1, CONTROL_SIZE):
        for col in range(0, support.shape[1] - CONTROL_SIZE + 1, CONTROL_SIZE):
            if (row // CONTROL_SIZE + col // CONTROL_SIZE) % 2 != parity:
                continue
            window = np.s_[row:row + CONTROL_SIZE, col:col + CONTROL_SIZE]
            valid = support[window]
            if valid.mean() < 0.5:
                continue
            first = _high_pass(before[window], valid)
            second = _high_pass(after[window], valid)
            if min(first[valid].std(), second[valid].std()) < 0.003:
                continue
            offset, _, _ = phase_cross_correlation(
                first * taper, second * taper, upsample_factor=20, normalization=None,
            )
            if not np.isfinite(offset).all():
                continue
            adjusted = shift(second, offset, order=1, prefilter=False)
            # Use the interior where both controls still have source support.
            shared = valid & (shift(valid.astype(np.float32), offset, order=1) >= 0.999)
            if shared.mean() < 0.45:
                continue
            correlation = np.corrcoef(first[shared], adjusted[shared])[0, 1]
            if np.linalg.norm(offset) > MAX_SHIFT_PIXELS:
                if correlation >= 0.75:
                    raise InsufficientData("A stable control shows displacement beyond the search bound")
                continue
            if correlation >= 0.5:
                shifts.append(offset)
    return np.asarray(shifts).reshape(-1, 2)


def _align(
    before: PreparedOptical, after: PreparedOptical, region: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, tuple[float, float], int, tuple[float, ...]]:
    first = before.reflectance[REGISTRATION_BAND]
    second = after.reflectance[REGISTRATION_BAND]
    support = region & before.stable_surface & after.stable_surface
    estimates = _control_shifts(first, second, support, parity=0)
    if len(estimates) < 2:
        raise InsufficientData("Too few stable estimation controls for registration")
    offset = np.median(estimates, axis=0)
    weights = shift(after.valid.astype(np.float32), offset, order=1, prefilter=False)
    valid = weights >= 0.999
    aligned = shift(
        np.where(after.valid, after.reflectance, 0), (0, *offset), order=1, prefilter=False,
    )
    aligned[:, ~valid] = np.nan
    stable = shift(after.stable_surface, offset, order=0, prefilter=False)
    validation = _control_shifts(
        first, aligned[REGISTRATION_BAND], region & before.stable_surface & stable & valid, parity=1,
    )
    if len(validation) < 2:
        raise InsufficientData("Too few independent controls to measure registration residual")
    spacing_m = before.observation.grid.spacing_m
    residuals = tuple(float(value) for value in np.linalg.norm(validation, axis=1) * spacing_m)
    return aligned, valid, (float(offset[0]), float(offset[1])), len(estimates), residuals


def pair(
    before: PreparedOptical, after: PreparedOptical, aoi: BaseGeometry,
    study_area_id: str, settings: Settings, data_root: Path,
) -> PairManifest:
    first, second = before.observation, after.observation
    grid = first.grid
    if first.grid != second.grid or first.sensor != second.sensor or first.product != second.product:
        raise InvalidData("Pair requires the same sensor, product and study grid")
    if first.acquired_at >= second.acquired_at or first.obs_id == second.obs_id:
        raise InvalidData("Pair observations must be distinct and strictly time-ordered")
    region = geometry_mask(
        [project(aoi, WGS84, grid.crs)], out_shape=(grid.height, grid.width),
        transform=Affine(*grid.affine), invert=True,
    )
    region_pixels = int(region.sum())
    if not region_pixels:
        raise InsufficientData("Study area has no grid pixels")
    preliminary_coverage = np.count_nonzero(region & before.valid & after.valid) / region_pixels
    if preliminary_coverage < settings.min_valid_fraction:
        raise InsufficientData("Shared optical coverage is below threshold before registration")
    aligned, after_valid, offset, count, residuals = _align(before, after, region)
    before_valid = region & before.valid
    after_valid &= region
    shared = before_valid & after_valid
    valid_pixels = int(shared.sum())
    coverage = valid_pixels / region_pixels
    residual = max(residuals)
    if coverage < settings.min_valid_fraction:
        raise InsufficientData(f"Aligned optical coverage {coverage:.2%} is below threshold")
    if residual > settings.max_alignment_error_m:
        raise InsufficientData(f"Held-out registration residual {residual:.2f} m exceeds threshold")

    geometry_hash = aoi_digest(aoi)
    source_checksums = first.checksums | second.checksums | {
        before.manifest_path: before.manifest_sha256,
        after.manifest_path: after.manifest_sha256,
    }
    pair_id = stable_id(
        "pair", study_area_id, geometry_hash, first.obs_id, second.obs_id, source_checksums,
        PROCESSING_VERSION,
        settings.cloud_dilation_pixels, settings.min_valid_fraction, settings.max_alignment_error_m,
    )
    root = data_root.resolve()
    initialize_data_root(root)
    parent = resolve_under(root, "aligned")
    target = resolve_under(root, f"aligned/{pair_id}")
    manifest_path = f"aligned/{pair_id}/manifest.json"
    if target.exists():
        return quality_report(root, manifest_path)

    with TemporaryDirectory(prefix=".pair-", dir=parent) as temporary:
        stage = Path(temporary) / pair_id
        stage.mkdir()
        before_path = stage / "before-reflectance.tif"
        after_path = stage / "after-reflectance.tif"
        mask_path = stage / "valid.tif"
        for path, values, valid in (
            (before_path, before.reflectance, before_valid), (after_path, aligned, after_valid),
        ):
            with rasterio.open(path, "w", **_profile(grid, len(REFLECTANCE_BANDS), "float32", np.nan)) as dst:
                dst.write(np.where(valid, values, np.nan))
                dst.descriptions = REFLECTANCE_BANDS
        with rasterio.open(mask_path, "w", **_profile(grid, 1, "uint8", None)) as dst:
            dst.write(shared.astype(np.uint8), 1)
            dst.descriptions = ("shared_valid",)
        manifest = PairManifest(
            pair=Pair(
                pair_id=pair_id, sensor=first.sensor, before_ids=(first.obs_id,),
                after_ids=(second.obs_id,), before_dates=(first.acquired_at,),
                after_dates=(second.acquired_at,), grid=grid,
                valid_mask=f"aligned/{pair_id}/{mask_path.name}", coverage=coverage,
                registration_residual_m=residual, comparison_kind="single_date",
                data_product=first.product,
            ),
            study_area_id=study_area_id, aoi_sha256=geometry_hash, processing_version=PROCESSING_VERSION,
            before_raster=f"aligned/{pair_id}/{before_path.name}",
            after_raster=f"aligned/{pair_id}/{after_path.name}", bands=REFLECTANCE_BANDS,
            source_checksums=source_checksums,
            checksums={f"aligned/{pair_id}/{path.name}": sha256_file(path)
                       for path in (before_path, after_path, mask_path)},
            quality=PairQuality(
                region_pixels=region_pixels, before_valid_pixels=int(before_valid.sum()),
                after_valid_pixels=int(after_valid.sum()), shared_valid_pixels=valid_pixels,
                applied_shift_pixels=offset, estimation_controls=count,
                validation_residuals_m=residuals, cloud_dilation_pixels=settings.cloud_dilation_pixels,
            ),
        )
        (stage / "manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
        stage.rename(target)
    return quality_report(root, manifest_path)


def quality_report(data_root: Path, path: str) -> PairManifest:
    """Load a pair only if its checksums and raster contracts still verify."""
    try:
        manifest = PairManifest.model_validate_json(resolve_under(data_root, path).read_bytes())
        record = manifest.pair
        for relative, names, dtype in (
            (manifest.before_raster, manifest.bands, "float32"),
            (manifest.after_raster, manifest.bands, "float32"),
            (record.valid_mask, ("shared_valid",), "uint8"),
        ):
            artifact = resolve_under(data_root, relative)
            if sha256_file(artifact) != manifest.checksums[relative]:
                raise InvalidData("Aligned raster checksum mismatch")
            with rasterio.open(artifact, driver="GTiff") as raster:
                if (
                    (raster.width, raster.height) != (record.grid.width, record.grid.height)
                    or raster.crs != rasterio.crs.CRS.from_string(record.grid.crs)
                    or raster.transform != Affine(*record.grid.affine)
                    or raster.descriptions != names or set(raster.dtypes) != {dtype}
                ):
                    raise InvalidData("Aligned raster metadata differs from the manifest")
    except (OSError, RasterioError, ValidationError, ValueError) as exc:
        raise InvalidData(f"Could not verify aligned pair ({type(exc).__name__})") from None
    return manifest
