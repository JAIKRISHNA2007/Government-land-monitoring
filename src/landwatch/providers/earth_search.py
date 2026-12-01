"""Earth Search Sentinel-2 L2A scenes and COG metadata."""

from datetime import date
from math import isfinite
from urllib.parse import urlsplit

import pystac
from pydantic import Field
from shapely import to_wkb
from shapely.geometry.base import BaseGeometry

from landwatch.contracts import (
    UTC,
    Contract,
    Geometry,
    Positive,
    SourceURL,
)
from landwatch.errors import InvalidData
from landwatch.gis import WGS84, geojson_geometry
from landwatch.providers.stac import StacCatalog

ENDPOINT = "https://earth-search.aws.element84.com/v1"
COLLECTIONS = ("sentinel-2-l2a", "sentinel-2-c1-l2a")
BANDS = {
    "B02": ("blue", 10), "B03": ("green", 10), "B04": ("red", 10), "B08": ("nir", 10),
    "B11": ("swir16", 20), "B12": ("swir22", 20), "SCL": ("scl", 20),
}
DEFAULT_COLLECTION = COLLECTIONS[0]
HOSTS = {
    "sentinel-cogs.s3.us-west-2.amazonaws.com",
    "sentinel-cogs.s3.amazonaws.com",
    "e84-earth-search-sentinel-data.s3.us-west-2.amazonaws.com",
    "e84-earth-search-sentinel-data.s3.amazonaws.com",
}


class OpticalAsset(Contract):
    url: SourceURL
    resolution_m: Positive
    scale: Positive
    offset: float
    nodata: float | None


class OpticalScene(Contract):
    scene_id: str
    collection: str
    acquired_at: UTC
    footprint: Geometry
    cloud_cover: float = Field(ge=0, le=100)
    license: str
    assets: dict[str, OpticalAsset]


def _asset_metadata(item: pystac.Item, asset_key: str, band: str, spacing: int) -> OpticalAsset:
    asset = item.assets[asset_key]
    parsed = urlsplit(asset.href)
    if parsed.scheme != "https" or parsed.netloc not in HOSTS:
        raise InvalidData("Earth Search asset is outside the approved public COG hosts")
    if "tiff" not in (asset.media_type or "").lower() or not asset.href.lower().endswith(".tif"):
        raise InvalidData("Earth Search asset is not a GeoTIFF")
    metadata = asset.extra_fields.get("raster:bands", [])
    if not isinstance(metadata, list) or len(metadata) != 1 or not isinstance(metadata[0], dict):
        raise InvalidData("Earth Search band lacks single-band raster metadata")
    info = metadata[0]
    resolution = info.get("spatial_resolution", asset.extra_fields.get("gsd", spacing))
    if resolution != spacing:
        raise InvalidData("Unexpected native resolution for Sentinel-2 band")
    if band == "SCL":
        scale, offset = 1, 0
    else:
        scale, offset = info.get("scale"), info.get("offset")
        if type(scale) not in {float, int} or type(offset) not in {float, int}:
            raise InvalidData("Sentinel-2 spectral band requires explicit scale and offset")
    nodata = info.get("nodata")
    if nodata is not None and (type(nodata) not in {float, int} or not isfinite(nodata)):
        raise InvalidData("Unsupported Sentinel-2 source nodata")
    return OpticalAsset(
        url=asset.href, resolution_m=resolution, scale=scale, offset=offset, nodata=nodata,
    )


def discover(
    catalog: StacCatalog, footprint: BaseGeometry, start: date, end: date,
    collection: str = DEFAULT_COLLECTION,
) -> tuple[list[OpticalScene], int]:
    if collection not in COLLECTIONS or start > end:
        raise InvalidData("Provide an approved Sentinel-2 L2A collection and an ordered interval")
    available = catalog.json("GET", f"collections/{collection}")
    license_name = available.get("license")
    if available.get("id") != collection or not isinstance(license_name, str) or not license_name:
        raise InvalidData("Catalogue collection or license metadata is missing")
    interval = f"{start.isoformat()}T00:00:00Z/{end.isoformat()}T23:59:59Z"
    seen = set()
    scenes = []
    rejected = 0
    for item_data in catalog.search(collection, footprint.bounds, interval):
        try:
            item = pystac.Item.from_dict(item_data)
            if item.id in seen:
                continue
            seen.add(item.id)
            if item.collection_id != collection or item.datetime is None:
                raise InvalidData("Unexpected Sentinel-2 product or acquisition date")
            if not start <= item.datetime.date() <= end:
                raise InvalidData("Unexpected Sentinel-2 acquisition date")
            geometry = geojson_geometry(item.geometry)
            if not geometry.covers(footprint):
                raise InvalidData("Scene footprint does not cover the requested grid")
            assets = {
                band: _asset_metadata(item, name, band, spacing)
                for band, (name, spacing) in BANDS.items()
            }
            scenes.append(OpticalScene(
                scene_id=item.id, collection=collection, acquired_at=item.datetime,
                footprint=Geometry(wkb_hex=to_wkb(geometry, hex=True), crs=WGS84),
                cloud_cover=item.properties["eo:cloud_cover"], license=license_name, assets=assets,
            ))
        except (InvalidData, ValueError, KeyError, TypeError, pystac.STACError):
            rejected += 1
    return sorted(scenes, key=lambda scene: (scene.cloud_cover, scene.acquired_at)), rejected
