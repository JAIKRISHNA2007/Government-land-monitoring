"""Official CDSE discovery and bounded Sentinel Hub terrain-corrected Sentinel-1 reads."""

import json
import os
import re
import tarfile
from datetime import date, timedelta
from io import BytesIO
from math import isfinite
from typing import Literal

import pystac
import requests
from pydantic import Field
from shapely import to_wkb

from landwatch.contracts import UTC, Contract, Geometry, Grid
from landwatch.errors import AccessBlocked, InsufficientData, InvalidData, QuotaExceeded
from landwatch.gis import WGS84, geojson_geometry, grid_polygon, project
from landwatch.providers.stac import StacCatalog

CATALOGUE = "https://stac.dataspace.copernicus.eu/v1"
COLLECTION = "sentinel-1-grd"
TOKEN_ENDPOINT = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
PROCESS_ENDPOINT = "https://sh.dataspace.copernicus.eu/process/v1"
LICENCE = "Copernicus Sentinel Data Legal Notice"
COEFFICIENT = "GAMMA0_TERRAIN"
DEM = "COPERNICUS_30"
BANDS = ("VV", "VH")
PROVIDER_BANDS = (*BANDS, "dataMask", "shadowMask", "localIncidenceAngle")
MAX_RESPONSE_BYTES = 8 * 1024**2
PRODUCT_PATTERN = r"S1[A-D]_IW_GRDH_1SDV_\d{8}T\d{6}_\d{8}T\d{6}_\d{6}_[0-9A-F]{6}_[0-9A-F]{4}"


class RadarScene(Contract):
    product_id: str = Field(pattern=f"^{PRODUCT_PATTERN}$")
    acquired_at: UTC
    relative_orbit: int = Field(gt=0)
    direction: Literal["ascending", "descending"]
    footprint: Geometry

    @property
    def item_id(self) -> str:
        return f"{self.product_id}_COG"

    @property
    def source_url(self) -> str:
        return f"{CATALOGUE}/collections/{COLLECTION}/items/{self.item_id}"


def discover_pair(session, grid: Grid, before: date, after: date) -> tuple[RadarScene, RadarScene]:
    if before >= after:
        raise InvalidData("Select two distinct, chronologically ordered Sentinel-1 dates")
    footprint = project(grid_polygon(grid), grid.crs, WGS84)
    catalogue = StacCatalog(CATALOGUE, session)
    if catalogue.json("GET", f"collections/{COLLECTION}").get("id") != COLLECTION:
        raise InvalidData("CDSE returned a different collection")
    by_date = {}
    for day in (before, after):
        candidates = {}
        interval = f"{day.isoformat()}T00:00:00Z/{day.isoformat()}T23:59:59.999Z"
        for data in catalogue.search(COLLECTION, footprint.bounds, interval):
            try:
                item = pystac.Item.from_dict(data)
                props = item.properties
                if (
                    item.collection_id != COLLECTION or item.datetime is None or item.datetime.date() != day
                    or not re.fullmatch(f"{PRODUCT_PATTERN}_COG", item.id)
                    or props.get("sar:instrument_mode") != "IW"
                    or set(props.get("sar:polarizations", [])) != set(BANDS)
                    or not {"vv", "vh"}.issubset(item.assets)
                    or props.get("sar:pixel_spacing_range") != 10
                    or props.get("sar:pixel_spacing_azimuth") != 10
                ):
                    continue
                geom = geojson_geometry(item.geometry)
                if not geom.covers(footprint):
                    continue
                candidates[item.id] = RadarScene(
                    product_id=item.id.removesuffix("_COG"), acquired_at=item.datetime,
                    relative_orbit=props.get("sat:relative_orbit"), direction=props.get("sat:orbit_state"),
                    footprint=Geometry(wkb_hex=to_wkb(geom, hex=True), crs=WGS84),
                )
            except (InvalidData, ValueError, KeyError, TypeError, pystac.STACError):
                continue
        by_date[day] = tuple(candidates.values())
    pairs = [(left, right) for left in by_date[before] for right in by_date[after]
             if (left.relative_orbit, left.direction, left.product_id[:3])
             == (right.relative_orbit, right.direction, right.product_id[:3])]
    if len(pairs) != 1:
        raise InsufficientData("CDSE did not return one unambiguous full-grid Sentinel-1 repeat pair")
    return pairs[0]


def credentials():
    values = os.environ.get("CDSE_CLIENT_ID"), os.environ.get("CDSE_CLIENT_SECRET")
    if not all(values):
        raise AccessBlocked("Both CDSE OAuth environment bindings must be available in this runtime")
    return values


def _post(session, url, *, headers, maximum, **payload):
    try:
        with session.post(url, headers=headers, stream=True, allow_redirects=False,
                          timeout=(10, 60), **payload) as response:
            if response.status_code == 429:
                raise QuotaExceeded("CDSE request or processing quota reached (HTTP 429)")
            if response.status_code != 200:
                endpoint = "OAuth" if url == TOKEN_ENDPOINT else "Process"
                raise AccessBlocked(f"CDSE {endpoint} returned HTTP {response.status_code}")
            reported = response.headers.get("Content-Length")
            if reported is not None and (not reported.isdecimal() or int(reported) > maximum):
                raise QuotaExceeded("CDSE response exceeds the bounded download allocation")
            result = bytearray()
            for data in response.iter_content(chunk_size=64 * 1024):
                if len(result) + len(data) > maximum:
                    raise QuotaExceeded("CDSE response exceeds the bounded download allocation")
                result += data
            return bytes(result), dict(response.headers)
    except requests.RequestException:
        raise AccessBlocked("CDSE connection failed before a complete verified response") from None


def token(session):
    client_id, secret = credentials()
    body, _ = _post(session, TOKEN_ENDPOINT, headers={"Accept": "application/json"}, maximum=128 * 1024,
                    data={"grant_type": "client_credentials", "client_id": client_id, "client_secret": secret})
    try:
        auth = json.loads(body)
        value = auth["access_token"]
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9._~+/=-]+", value):
            raise ValueError
    except (TypeError, KeyError, ValueError):
        raise InvalidData("CDSE returned invalid OAuth token metadata") from None
    return value


def process_request(scene: RadarScene, grid: Grid) -> dict:
    epsg = re.fullmatch(r"EPSG:(\d+)", grid.crs)
    if not epsg or grid.spacing_m != 10 or max(grid.width, grid.height) > 256:
        raise InvalidData("CDSE repeat acquisition requires an EPSG-based 10 m grid of at most 256 pixels")
    product = json.dumps(scene.product_id)
    bands = json.dumps(list(PROVIDER_BANDS))
    evalscript = f"""//VERSION=3
function setup() {{
  return {{input: [{{bands: {bands}}}], output: {{id: "backscatter", bands: 5, sampleType: "FLOAT32"}}, mosaicking: "ORBIT"}};
}}
function preProcessScenes(collections) {{
  collections.scenes.orbits = collections.scenes.orbits.filter(function(orbit) {{
    return orbit.tiles.length > 0 && orbit.tiles.every(function(tile) {{
      return tile.sentinel1ProductId === {product};
    }});
  }});
  return collections;
}}
function evaluatePixel(samples) {{
  if (!samples.length || !samples[0].dataMask) return [0, 0, 0, 0, 0];
  const s = samples[0];
  return [s.VV, s.VH, s.dataMask, s.shadowMask, s.localIncidenceAngle];
}}
function updateOutputMetadata(scenes, inputMetadata, outputMetadata) {{
  let productIds = [];
  for (const orbit of scenes.orbits) {{
    for (const tile of orbit.tiles) productIds.push(tile.sentinel1ProductId);
  }}
  outputMetadata.userData = {{product_ids: productIds}};
}}
"""
    return {
        "input": {
            "bounds": {"bbox": list(grid_polygon(grid).bounds),
                       "properties": {"crs": f"http://www.opengis.net/def/crs/EPSG/0/{epsg[1]}"}},
            "data": [{
                "type": COLLECTION,
                "dataFilter": {
                    "timeRange": {
                        "from": (scene.acquired_at - timedelta(minutes=2)).isoformat().replace("+00:00", "Z"),
                        "to": (scene.acquired_at + timedelta(minutes=2)).isoformat().replace("+00:00", "Z"),
                    },
                    "acquisitionMode": "IW", "polarization": "DV",
                    "orbitDirection": scene.direction.upper(), "resolution": "HIGH",
                },
                "processing": {"orthorectify": True, "backCoeff": COEFFICIENT, "demInstance": DEM,
                               "radiometricTerrainOversampling": 2, "upsampling": "NEAREST"},
            }],
        },
        "output": {"width": grid.width, "height": grid.height, "responses": [
            {"identifier": "backscatter", "format": {"type": "image/tiff"}},
            {"identifier": "userdata", "format": {"type": "application/json"}},
        ]},
        "evalscript": evalscript,
    }


def process_scene(session, access_token, scene: RadarScene, request: dict):
    body, headers = _post(session, PROCESS_ENDPOINT, maximum=MAX_RESPONSE_BYTES, json=request,
                          headers={"Accept": "application/tar", "Authorization": f"Bearer {access_token}"})
    try:
        with tarfile.open(fileobj=BytesIO(body), mode="r:") as archive:
            files = archive.getmembers()
            names = {item.name for item in files}
            if len(files) != 2 or names != {"backscatter.tif", "userdata.json"} or any(
                not item.isfile() or not 0 < item.size <= MAX_RESPONSE_BYTES for item in files
            ) or archive.getmember("userdata.json").size > 16 * 1024:
                raise ValueError
            metadata = json.load(archive.extractfile("userdata.json"))
            raster_bytes = archive.extractfile("backscatter.tif").read()
        if not isinstance(metadata, dict) or set(metadata) != {"product_ids"}:
            raise ValueError
        ids = metadata["product_ids"]
        if not isinstance(ids, list) or not ids or any(product != scene.product_id for product in ids):
            raise InsufficientData("CDSE did not confirm the exact requested Sentinel-1 source product")
        spent = {name.lower(): value for name, value in headers.items()}.get("x-processingunits-spent")
        units = float(spent) if spent is not None else None
        if units is not None and (not isfinite(units) or units < 0):
            raise ValueError
    except (OSError, tarfile.TarError, TypeError, ValueError, UnicodeError):
        raise InvalidData("CDSE Process returned an invalid raster archive or quota receipt") from None
    return raster_bytes, units
