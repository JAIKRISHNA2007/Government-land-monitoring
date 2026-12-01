"""Versioned DTOs shared by GIS, acquisition, and downstream services."""

import hashlib
import json
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Annotated, Literal
from urllib.parse import urlsplit

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from landwatch.paths import relative_path

if TYPE_CHECKING:
    from pyproj import CRS

Mode = Literal["research", "verified"]
Execution = Literal["replay", "live", "offline_test"]
Sensor = Literal["S2", "S1"]
Method = Literal["A", "B", "C"]
Sha256 = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Fraction = Annotated[float, Field(ge=0, le=1)]
Nonnegative = Annotated[float, Field(ge=0)]
Positive = Annotated[float, Field(gt=0)]
RelativePath = Annotated[str, AfterValidator(relative_path)]


def stable_id(namespace: str, *values: object) -> str:
    canonical = json.dumps(values, sort_keys=True, separators=(",", ":"), allow_nan=False)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"{namespace}-{digest}"


def utc(value: datetime) -> datetime:
    if value.utcoffset() != timedelta(0):
        raise ValueError("Timestamp must be in UTC")
    return value


def _crs(value: str) -> "CRS":
    from pyproj import CRS
    from pyproj.exceptions import CRSError

    try:
        return CRS.from_user_input(value)
    except CRSError:
        raise ValueError("Invalid coordinate reference system") from None


def valid_crs(value: str) -> str:
    _crs(value)
    return value


def metric_crs(value: str) -> str:
    crs = _crs(value)
    if not crs.is_projected or not all(
        axis.unit_conversion_factor == 1 for axis in crs.axis_info[:2]
    ):
        raise ValueError("Expected a projected coordinate system in metres")
    return value


def source_url(value: str) -> str:
    url = urlsplit(value)
    if (
        url.scheme not in {"https", "http"}
        or not url.hostname
        or url.username is not None
        or url.password is not None
        or url.query
        or url.fragment
    ):
        raise ValueError("Source URL must omit credentials, query strings and fragments")
    return value


UTC = Annotated[AwareDatetime, AfterValidator(utc)]
SpatialCRS = Annotated[str, AfterValidator(valid_crs)]
MetricCRS = Annotated[str, AfterValidator(metric_crs)]
SourceURL = Annotated[str, AfterValidator(source_url)]


class Contract(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, frozen=True, allow_inf_nan=False, hide_input_in_errors=True,
    )
    schema_version: Literal[1] = 1


class Grid(Contract):
    crs: MetricCRS
    affine: tuple[float, float, float, float, float, float]
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    spacing_m: Positive
    pixel_origin: Literal["upper_left"] = "upper_left"

    @model_validator(mode="after")
    def check_transform(self) -> "Grid":
        a, b, _, d, e, _ = self.affine
        if (a, b, d, e) != (self.spacing_m, 0, 0, -self.spacing_m):
            raise ValueError("Grid must be north-up with square pixels at the declared spacing")
        return self

    @property
    def grid_id(self) -> str:
        return stable_id("grid", self.model_dump(mode="json"))


class Geometry(Contract):
    """Geometry in WKB with its coordinate reference system declared separately."""

    wkb_hex: str = Field(min_length=10, pattern=r"^(?:[a-fA-F0-9]{2})+$")
    crs: SpatialCRS | None


class StudyArea(Contract):
    area_id: str
    official_village_code: str | None = None
    name: str
    state: str
    district: str
    taluk: str
    research_aoi: Geometry
    source_ref: str
    authorization: str
    purpose: str

    @model_validator(mode="after")
    def check_aoi(self) -> "StudyArea":
        if self.research_aoi.crs is None:
            raise ValueError("Research AOI requires a declared CRS")
        return self


class ReferenceParcel(Contract):
    source_id: str
    village: str
    survey: str
    subdivision: str
    original_geometry: Geometry
    source_ref: str
    source_date: str
    qa_flags: tuple[str, ...] = ()


class Landmark(Contract):
    landmark_id: str
    type: str
    name: str
    geometry: Geometry | None = None
    source_ref: str
    source_date: str
    license: str
    verification: str

    @model_validator(mode="after")
    def check_crs(self) -> "Landmark":
        if self.geometry is not None and self.geometry.crs is None:
            raise ValueError("Mapped landmark requires a declared CRS")
        return self


class Observation(Contract):
    obs_id: str
    sensor: Sensor
    provider: str
    product: str
    scene_ids: tuple[str, ...] = Field(min_length=1)
    acquired_at: UTC
    footprint: Geometry
    native_band_resolution: dict[str, Positive]
    units: str
    scale: dict[str, Positive]
    offset: dict[str, float]
    relative_orbit: int | None = Field(default=None, gt=0)
    orbit_direction: Literal["ascending", "descending"] | None = None
    coefficient: str | None = None
    grid: Grid
    bands: tuple[str, ...] = Field(min_length=1)
    raster_path: RelativePath
    validity_path: RelativePath
    mask_types: tuple[str, ...]
    checksums: dict[RelativePath, Sha256]
    source_urls: tuple[SourceURL, ...]
    license: str
    processing_version: str
    qa: dict[str, int | float | str | bool | None]

    @model_validator(mode="after")
    def check_provenance(self) -> "Observation":
        bands = set(self.bands)
        if len(bands) != len(self.bands) or any(
            set(metadata) != bands
            for metadata in (self.native_band_resolution, self.scale, self.offset)
        ):
            raise ValueError("Each unique band must have resolution, scale and offset metadata")
        if self.raster_path == self.validity_path or not {
            self.raster_path, self.validity_path,
        }.issubset(self.checksums):
            raise ValueError("Observation raster and mask require distinct paths and checksums")
        if self.footprint.crs is None:
            raise ValueError("Observation footprint requires a declared CRS")
        if self.sensor == "S1" and not all(
            (self.relative_orbit, self.orbit_direction, self.coefficient)
        ):
            raise ValueError("Radar observation requires orbit and coefficient metadata")
        return self


class Pair(Contract):
    pair_id: str
    sensor: Sensor
    before_ids: tuple[str, ...] = Field(min_length=1)
    after_ids: tuple[str, ...] = Field(min_length=1)
    before_dates: tuple[UTC, ...] = Field(min_length=1)
    after_dates: tuple[UTC, ...] = Field(min_length=1)
    grid: Grid
    valid_mask: RelativePath
    coverage: Fraction
    registration_residual_m: Nonnegative
    comparison_kind: Literal["single_date", "composite"]
    data_product: str

    @model_validator(mode="after")
    def check_dates(self) -> "Pair":
        if (
            len(self.before_ids) != len(self.before_dates)
            or len(self.after_ids) != len(self.after_dates)
            or set(self.before_ids).intersection(self.after_ids)
            or max(self.before_dates) >= min(self.after_dates)
        ):
            raise ValueError("Before and after observations must be separate and time-ordered")
        return self


class ResearchObservation(Contract):
    research_id: str
    study_area_id: str
    pair_id: str
    geometry: Geometry
    area_m2: Positive
    score: Fraction
    score_type: Literal["uncalibrated_rf_score"] = "uncalibrated_rf_score"
    status: Literal["unvalidated"] = "unvalidated"


class Run(Contract):
    run_id: str = Field(pattern=r"^run-[a-f0-9]{64}$")
    study_area_id: str
    pair_id: str
    model_id: str
    model_hash: Sha256
    config_hash: Sha256
    code_sha256: Sha256
    processing_version: str
    mode: Literal["research"] = "research"
    execution: Literal["replay"] = "replay"
    as_of: UTC
    before_at: UTC
    after_at: UTC
    started_at: UTC
    finished_at: UTC
    scan_kind: Literal["full", "cascade"]
    status: Literal["unvalidated", "abstained"]
    region_pixels: int = Field(gt=0)
    valid_pixels: int = Field(gt=0)
    scored_pixels: int = Field(ge=0)
    registration_residual_m: Nonnegative
    threshold: Fraction
    validation_precision_gate: bool
    warnings: tuple[str, ...]

    @model_validator(mode="after")
    def check_run(self) -> "Run":
        if (
            not self.before_at < self.after_at <= self.as_of
            or not self.scored_pixels <= self.valid_pixels <= self.region_pixels
            or self.started_at > self.finished_at
        ):
            raise ValueError("Research run times or pixel counts are inconsistent")
        return self
