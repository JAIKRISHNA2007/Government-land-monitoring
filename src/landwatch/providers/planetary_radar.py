"""Check compatible repeat Sentinel-1 RTC metadata before requesting any raster."""

from collections import defaultdict
from datetime import date
from itertools import combinations
from typing import Literal

import pystac
from pydantic import Field
from shapely.geometry.base import BaseGeometry

from landwatch.contracts import UTC, Contract
from landwatch.errors import InvalidData
from landwatch.gis import geojson_geometry
from landwatch.providers.stac import StacCatalog

ENDPOINT = "https://planetarycomputer.microsoft.com/api/stac/v1"
COLLECTION = "sentinel-1-rtc"


class CataloguePair(Contract):
    before: str
    after: str
    before_time: UTC
    after_time: UTC
    orbit: int = Field(gt=0)
    direction: Literal["ascending", "descending"]
    product: Literal["sentinel-1-rtc"] = COLLECTION
    status: Literal["catalogue_only"] = "catalogue_only"


def repeat_pairs(
    catalog: StacCatalog, footprint: BaseGeometry, start: date, end: date,
) -> list[CataloguePair]:
    collection = catalog.json("GET", f"collections/{COLLECTION}")
    if collection.get("id") != COLLECTION:
        raise InvalidData("Radar catalogue returned a different product")
    interval = f"{start.isoformat()}T00:00:00Z/{end.isoformat()}T23:59:59Z"
    groups = defaultdict(set)
    for item_data in catalog.search(COLLECTION, footprint.bounds, interval):
        try:
            item = pystac.Item.from_dict(item_data)
            props = item.properties
            orbit = props.get("sat:relative_orbit")
            direction = props.get("sat:orbit_state")
            polarizations = props.get("sar:polarizations") or ()
            if (
                item.collection_id != COLLECTION or item.datetime is None
                or not start <= item.datetime.date() <= end
                or props.get("sar:instrument_mode") != "IW"
                or type(orbit) is not int or orbit <= 0
                or direction not in {"ascending", "descending"}
                or set(polarizations) != {"VV", "VH"}
                or not {"vv", "vh"} <= set(item.assets)
                or not geojson_geometry(item.geometry).covers(footprint)
            ):
                continue
            groups[(orbit, direction)].add((item.datetime, item.id))
        except (InvalidData, ValueError, KeyError, TypeError, pystac.STACError):
            continue
    return [
        CataloguePair(
            before=before_id, after=after_id, before_time=before, after_time=after,
            orbit=orbit, direction=direction,
        )
        for (orbit, direction), scenes in sorted(groups.items())
        for (before, before_id), (after, after_id) in combinations(sorted(scenes), 2)
        if before.date() < after.date()
    ]
