"""Produce clipped research observations and evaluate explicit approval evidence."""

from datetime import date
from typing import Literal

import numpy as np
from rasterio.features import shapes
from rasterio.transform import Affine
from scipy.ndimage import label
from shapely import from_wkb, make_valid, normalize, to_wkb
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry

from landwatch.contracts import Contract, Geometry, Grid, ResearchObservation, metric_crs, stable_id
from landwatch.errors import InvalidData
from landwatch.gis import WGS84, project
from landwatch.screening import CONNECTIVITY


def research_observations(
    scores: np.ndarray, grid: Grid, aoi: BaseGeometry, threshold: float,
    study_area_id: str, pair_id: str, model_id: str,
) -> tuple[ResearchObservation, ...]:
    connected, count = label(scores >= threshold, structure=CONNECTIVITY)
    flagged = connected > 0
    maxima = np.full(count + 1, 0, dtype=np.float32)
    np.maximum.at(maxima, connected[flagged], scores[flagged])
    regions = []
    metric_aoi = project(aoi, WGS84, grid.crs)
    for mapping, index in shapes(connected, mask=connected > 0, transform=Affine(*grid.affine), connectivity=8):
        clipped = make_valid(shape(mapping)).intersection(metric_aoi)
        if clipped.is_empty or clipped.area <= 0:
            continue
        # A repaired diagonal connection can yield linework alongside the area.
        polygons = [part for part in getattr(clipped, "geoms", (clipped,))
                    if part.geom_type in {"Polygon", "MultiPolygon"}]
        for polygon in polygons:
            normalized = normalize(project(polygon, grid.crs, WGS84))
            wkb = to_wkb(normalized, hex=True, byte_order=1)
            regions.append(ResearchObservation(
                research_id=stable_id("research", study_area_id, pair_id, model_id, wkb),
                study_area_id=study_area_id, pair_id=pair_id,
                geometry=Geometry(wkb_hex=wkb, crs=WGS84), area_m2=polygon.area,
                score=float(maxima[int(index)]),
            ))
    return tuple(sorted(regions, key=lambda row: row.research_id))


class Approval(Contract):
    parcel_id: str
    activity: str
    authority_ref: str
    starts: date
    ends: date
    geometry: Geometry | None = None


def approval_status(
    parcel_id: str, clipped: BaseGeometry, crs: str, activity: str, action_date: date,
    records: tuple[Approval, ...], *, complete_register: bool = False,
) -> Literal["match", "partial", "unknown", "no_match_on_complete_register"]:
    """Use trusted official records after clipping to an eligible metric parcel."""
    metric_crs(crs)
    partial, unresolved = False, False
    for record in records:
        if record.parcel_id != parcel_id or record.activity != activity:
            continue
        if record.starts > record.ends or not record.authority_ref.strip():
            raise InvalidData("Approval record requires a valid interval and authority reference")
        if not record.starts <= action_date <= record.ends:
            continue
        if record.geometry is None or record.geometry.crs is None:
            unresolved = True
            continue
        geometry = from_wkb(bytes.fromhex(record.geometry.wkb_hex), on_invalid="ignore")
        if geometry is None or not geometry.is_valid or geometry.geom_type not in {"Polygon", "MultiPolygon"}:
            raise InvalidData("Approval record requires valid area geometry")
        eligible = project(geometry, record.geometry.crs, crs)
        if eligible.covers(clipped):
            return "match"
        partial |= eligible.intersection(clipped).area > 0
    if partial:
        return "partial"
    if complete_register and not unresolved:
        return "no_match_on_complete_register"
    return "unknown"
