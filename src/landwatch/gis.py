"""Reference QA and independently sourced study-area geometry."""

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from textwrap import fill

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from pyproj import CRS, Transformer
from pyproj.exceptions import CRSError
from shapely import from_wkb, is_valid, to_wkb, transform
from shapely.errors import GEOSException
from shapely.geometry import box, shape
from shapely.geometry.base import BaseGeometry

from landwatch.contracts import Geometry, Grid, Landmark, ReferenceParcel, StudyArea, stable_id
from landwatch.errors import AccessBlocked, InvalidData
from landwatch.hashing import sha256_file

PARCEL_FIELDS = ("taluka", "village", "survey", "subdiv", "geometry")
WGS84 = "OGC:CRS84"


@dataclass(frozen=True)
class ReferenceAudit:
    rows: int
    unique_keys: int
    duplicate_key_rows: int
    excess_duplicate_rows: int
    invalid_geometries: int
    quarantined_rows: int
    source_crs: str | None
    bounds: tuple[float, float, float, float] | None
    sha256: str


def _parquet_crs(schema: pa.Schema) -> str | None:
    geo = (schema.metadata or {}).get(b"geo")
    if geo is None:
        return None
    try:
        metadata = json.loads(geo)
        if metadata["primary_column"] != "geometry":
            raise ValueError
        field = metadata["columns"]["geometry"]
        if field["encoding"] != "WKB":
            raise ValueError
        # GeoParquet defines an omitted CRS as CRS84. Explicit null means unknown.
        if "crs" not in field:
            if metadata["version"] not in {"1.0.0", "1.1.0"}:
                raise ValueError
            return WGS84
        return CRS.from_user_input(field["crs"]).to_string() if field["crs"] is not None else None
    except (CRSError, ValueError, KeyError, TypeError):
        raise InvalidData("Invalid GeoParquet geometry metadata") from None


def load_reference(
    path: Path, *, source_ref: str, source_date: str
) -> tuple[list[ReferenceParcel], ReferenceAudit]:
    """Audit immutable WKB rows. Quarantine every member of an ambiguous key."""
    try:
        table = pq.read_table(path, columns=list(PARCEL_FIELDS))
    except (OSError, pa.ArrowException, ValueError):
        raise InvalidData("Could not read required cadastral Parquet fields") from None
    for field in PARCEL_FIELDS[:-1]:
        if not pa.types.is_string(table.schema.field(field).type):
            raise InvalidData("Cadastral identifiers must be stored as strings")
    source_crs = _parquet_crs(table.schema)
    digest = sha256_file(path)
    parcels = []
    rows = table.to_pylist()
    keys = [tuple(row[field] for field in PARCEL_FIELDS[:-1]) for row in rows]
    counts = Counter(keys)
    invalid = quarantined = 0
    bounds = None
    for row_index, (row, key) in enumerate(zip(rows, keys, strict=True)):
        flags = []
        if source_crs is None:
            flags.append("unknown_crs")
        if counts[key] > 1:
            flags.append("duplicate_key")
        if any(not value for value in key[:3]) or key[3] is None:
            flags.append("missing_key")
        wkb = row["geometry"]
        geometry = from_wkb(wkb, on_invalid="ignore") if isinstance(wkb, bytes) else None
        if not _valid_polygon(geometry):
            invalid += 1
            flags.append("invalid_geometry")
        if geometry is not None and not geometry.is_empty:
            x0, y0, x1, y1 = geometry.bounds
            bounds = (x0, y0, x1, y1) if bounds is None else (
                min(x0, bounds[0]), min(y0, bounds[1]), max(x1, bounds[2]), max(y1, bounds[3])
            )
        quarantined += bool(flags)
        # A missing or malformed field remains traceable to the immutable source by row index.
        if not isinstance(wkb, bytes) or len(wkb) < 5 or any(v is None for v in key):
            continue
        parcels.append(ReferenceParcel(
            source_id=stable_id("reference", digest, row_index),
            village=key[1], survey=key[2], subdivision=key[3],
            original_geometry=Geometry(wkb_hex=wkb.hex(), crs=source_crs),
            source_ref=source_ref, source_date=source_date, qa_flags=tuple(flags),
        ))
    return parcels, ReferenceAudit(
        rows=len(rows), unique_keys=len(counts),
        duplicate_key_rows=sum(n for n in counts.values() if n > 1),
        excess_duplicate_rows=len(rows) - len(counts), invalid_geometries=invalid,
        quarantined_rows=quarantined, source_crs=source_crs, bounds=bounds, sha256=digest,
    )


def _valid_polygon(geometry: BaseGeometry | None) -> bool:
    return (
        geometry is not None and geometry.geom_type in {"Polygon", "MultiPolygon"}
        and not geometry.is_empty and bool(is_valid(geometry))
    )


def geojson_geometry(payload: dict) -> BaseGeometry:
    try:
        geometry = shape(payload)
        west, south, east, north = geometry.bounds
    except (KeyError, GEOSException, AttributeError, TypeError, ValueError):
        raise InvalidData("Invalid WGS84 GeoJSON geometry") from None
    if (
        geometry.is_empty or not is_valid(geometry)
        or not (-180 <= west <= east <= 180 and -90 <= south <= north <= 90)
    ):
        raise InvalidData("GeoJSON geometry must be valid WGS84 longitude/latitude")
    return geometry


def _read_json(path: Path) -> dict:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        raise InvalidData("Could not read GeoJSON input") from None
    if not isinstance(payload, dict) or "crs" in payload:
        raise InvalidData("Input must be RFC 7946 GeoJSON with WGS84 coordinates")
    return payload


def load_study_area(path: Path) -> StudyArea:
    payload = _read_json(path)
    if payload.get("type") != "Feature" or not isinstance(payload.get("properties"), dict):
        raise InvalidData("Study area must be a GeoJSON Feature with study metadata")
    polygon = geojson_geometry(payload.get("geometry"))
    if not _valid_polygon(polygon):
        raise InvalidData("Study area must be a polygon or multipolygon")
    return StudyArea(
        **payload["properties"],
        research_aoi=Geometry(wkb_hex=to_wkb(polygon, hex=True), crs=WGS84),
    )


def load_landmarks(path: Path) -> list[Landmark]:
    payload = _read_json(path)
    if payload.get("type") != "FeatureCollection" or not isinstance(payload.get("features"), list):
        raise InvalidData("Landmarks must be a GeoJSON FeatureCollection")
    landmarks = []
    for feature in payload["features"]:
        location = feature.get("geometry")
        geometry = (
            Geometry(wkb_hex=to_wkb(geojson_geometry(location), hex=True), crs=WGS84)
            if location is not None else None
        )
        landmarks.append(Landmark(**feature["properties"], geometry=geometry))
    return landmarks


def project(geometry: BaseGeometry, source_crs: str, destination_crs: str) -> BaseGeometry:
    transformer = Transformer.from_crs(source_crs, destination_crs, always_xy=True)
    def reproject(coordinates: np.ndarray) -> np.ndarray:
        x, y = transformer.transform(coordinates[:, 0].tolist(), coordinates[:, 1].tolist())
        return np.column_stack((x, y))

    return transform(geometry, reproject)


def build_aoi(study: StudyArea, mode: str) -> BaseGeometry:
    if mode != "research":
        raise AccessBlocked("Acquisition requires validated eligible public parcels in verified mode")
    geometry = study.research_aoi
    polygon = from_wkb(bytes.fromhex(geometry.wkb_hex), on_invalid="ignore")
    if geometry.crs is None or not _valid_polygon(polygon):
        raise InvalidData("Study area needs valid geometry with a known CRS")
    return project(polygon, geometry.crs, WGS84)


def study_grid(aoi: BaseGeometry, pixels: int, spacing: int) -> Grid:
    """Center a snapped tile on the AOI and derive its UTM zone from WGS84."""
    anchor = aoi.centroid
    zone = min(60, int((anchor.x + 180) // 6) + 1)
    if not -80 <= anchor.y <= 84:
        raise InvalidData("Study area is outside the supported UTM latitude range")
    crs = f"EPSG:{(32600 if anchor.y >= 0 else 32700) + zone}"
    centre = project(anchor, WGS84, crs)
    left = (round(centre.x / spacing) - pixels // 2) * spacing
    top = (round(centre.y / spacing) + pixels // 2) * spacing
    return Grid(
        crs=crs, affine=(spacing, 0, left, 0, -spacing, top),
        width=pixels, height=pixels, spacing_m=spacing,
    )


def grid_polygon(grid: Grid) -> BaseGeometry:
    _, _, left, _, _, top = grid.affine
    return box(left, top - grid.height * grid.spacing_m, left + grid.width * grid.spacing_m, top)


def save_coverage_map(
    path: Path, aoi: BaseGeometry, grid: Grid, landmarks: list[Landmark], study: StudyArea,
) -> None:
    """Draw the documented village and request tile independently of the seed CRS."""
    import matplotlib.pyplot as plt

    village = project(aoi, WGS84, grid.crs)
    tile = grid_polygon(grid)
    polygon_sets = ((village, "Research area boundary", "#166789"),
                    (tile, "Sentinel request tile", "#c77816"))
    fig, axes = plt.subplots(figsize=(8, 7), layout="constrained")
    try:
        for polygon, label, color in polygon_sets:
            parts = polygon.geoms if polygon.geom_type == "MultiPolygon" else (polygon,)
            for index, part in enumerate(parts):
                axes.plot(*part.exterior.xy, color=color, label=label if index == 0 else None)
                for hole in part.interiors:
                    axes.plot(*hole.xy, color=color)
        attributions = [study.authorization]
        for landmark in landmarks:
            if landmark.geometry is None:
                continue
            geom = from_wkb(bytes.fromhex(landmark.geometry.wkb_hex))
            if geom.geom_type != "Point":
                continue
            location = project(geom, landmark.geometry.crs, grid.crs)
            attributions.append(landmark.license)
            axes.scatter(location.x, location.y, color="#333333", zorder=3)
            axes.annotate(
                landmark.name, (location.x, location.y), xytext=(6, 6), textcoords="offset points",
            )
        axes.set(
            title=f"{study.name} research area and image request footprint",
            xlabel=f"Easting (m), {grid.crs}", ylabel="Northing (m)", aspect="equal",
        )
        axes.ticklabel_format(style="plain", useOffset=False)
        axes.legend(loc="best")
        fig.text(
            0.04, 0.01,
            "RESEARCH — ownership not verified\n" + fill(" ".join(attributions), width=95),
            fontsize=8,
        )
        fig.get_layout_engine().set(rect=(0, 0.08, 1, 0.92))
        path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(path, dpi=130, metadata={"Software": "Landwatch"})
    finally:
        plt.close(fig)
