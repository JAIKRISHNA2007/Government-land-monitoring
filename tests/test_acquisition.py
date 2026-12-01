from datetime import UTC, date, datetime
from unittest.mock import Mock

import numpy as np
import pytest
import rasterio
import requests
from rasterio.transform import Affine
from shapely import to_wkb
from shapely.geometry import box, mapping

from landwatch import acquisition
from landwatch.contracts import Geometry, Grid
from landwatch.errors import AccessBlocked, InvalidData, QuotaExceeded
from landwatch.gis import WGS84, grid_polygon, project
from landwatch.providers import earth_search, stac

COLLECTION = "sentinel-2-l2a"
SCENE = "S2-test-fixture"
GRID = Grid(
    crs="EPSG:32643", affine=(10, 0, 389460, 0, -10, 1718900),
    width=4, height=4, spacing_m=10,
)


@pytest.fixture
def catalog():
    return stac.StacCatalog(earth_search.ENDPOINT, Mock(spec=requests.Session))


def response(status=200, payload=None, headers=None):
    mock = Mock()
    mock.status_code = status
    mock.json.return_value = payload
    mock.headers = headers or {}
    return mock


def fixture_item():
    polygon = box(73, 15, 75, 16)
    assets = {}
    for key, resolution in earth_search.BANDS.values():
        assets[key] = {
            "href": f"https://sentinel-cogs.s3.us-west-2.amazonaws.com/fixture/{key}.tif",
            "type": "image/tiff; application=geotiff; profile=cloud-optimized",
            "roles": ["data"],
            "raster:bands": [
                {"spatial_resolution": resolution, "scale": 0.0001, "offset": -0.1, "nodata": 0},
            ],
        }
    return {
        "type": "Feature", "stac_version": "1.0.0", "id": SCENE,
        "bbox": list(polygon.bounds), "geometry": mapping(polygon),
        "properties": {"datetime": "2024-01-02T05:03:00Z", "eo:cloud_cover": 12},
        "links": [], "assets": assets, "collection": COLLECTION,
    }


def test_discover_paginates_and_checks_dates_product_and_metadata(catalog):
    item = fixture_item()
    wrong_collection = fixture_item() | {"id": "l1c", "collection": "sentinel-2-l1c"}
    wrong_date = fixture_item() | {
        "id": "different-date", "properties": item["properties"] | {"datetime": "2025-01-01T00:00:00Z"},
    }
    catalog.session.request.side_effect = [
        response(payload={"id": COLLECTION, "license": "Copernicus Sentinel Data"}),
        response(payload={
            "features": [wrong_collection],
            "links": [{"rel": "next", "href": "search?page=2", "method": "POST",
                       "merge": True, "body": {"token": "2"}}],
        }),
        response(payload={"features": [item, wrong_date, item], "links": []}),
    ]
    area = box(73.9, 15.4, 74, 15.6)
    scenes, rejected = earth_search.discover(catalog, area, date(2024, 1, 1), date(2024, 2, 1))
    assert [scene.scene_id for scene in scenes] == [SCENE]
    assert rejected == 2
    assert scenes[0].assets["B11"].resolution_m == 20
    assert scenes[0].assets["B02"].offset == -0.1
    assert scenes[0].assets["SCL"].scale == 1
    pagination = catalog.session.request.call_args
    assert pagination.args[:2] == ("POST", f"{earth_search.ENDPOINT}/search?page=2")
    assert pagination.kwargs["json"]["collections"] == [COLLECTION]
    assert pagination.kwargs["json"]["token"] == "2"


@pytest.mark.parametrize("status", [401, 403])
def test_catalogue_stops_on_access_errors(catalog, status):
    catalog.session.request.return_value = response(status)
    with pytest.raises(AccessBlocked, match=str(status)):
        catalog.json("GET", "collections/sentinel-2-l2a")
    assert catalog.session.request.call_count == 1


def test_catalogue_retries_timeouts_and_429(catalog, monkeypatch):
    delays = []
    monkeypatch.setattr(stac, "sleep", delays.append)
    catalog.session.request.side_effect = [
        requests.Timeout(), response(429, headers={"Retry-After": "3"}), response(payload={}),
    ]
    assert catalog.json("GET", "collections/sentinel-2-l2a") == {}
    assert delays == [1, 3]
    catalog.session.request.side_effect = None
    catalog.session.request.return_value = response(429, headers={"Retry-After": "60"})
    with pytest.raises(QuotaExceeded):
        catalog.json("GET", "collections/sentinel-2-l2a")


def test_pagination_rejects_foreign_catalogue(catalog):
    with pytest.raises(InvalidData, match="outside"):
        catalog.json("GET", "https://untrusted.example/v1/search")
    catalog.session.request.assert_not_called()


def optical_scene():
    item = fixture_item()
    return earth_search.OpticalScene(
        scene_id=item["id"], collection=COLLECTION, acquired_at=datetime(2024, 1, 2, tzinfo=UTC),
        footprint=Geometry(wkb_hex=to_wkb(box(73, 15, 75, 16), hex=True), crs=WGS84),
        cloud_cover=5, license="Synthetic fixture",
        assets={
            band: earth_search.OpticalAsset(
                url=item["assets"][key]["href"], resolution_m=spacing,
                scale=1 if band == "SCL" else 0.0001, offset=0, nodata=0,
            )
            for band, (key, spacing) in earth_search.BANDS.items()
        },
    )


def test_acquire_numeric_crop_masks_cache_and_verify_hash(tmp_path, monkeypatch):
    scene = optical_scene()
    sources = {}
    real_open = rasterio.open
    for band, asset in scene.assets.items():
        size = int(40 / asset.resolution_m)
        path = tmp_path / f"{band}.tif"
        pixels = np.full((size, size), 4 if band == "SCL" else 1024, dtype="uint16")
        if band == "SCL":
            pixels[0, 0] = 8
        step = asset.resolution_m
        transform = Affine(step, 0, GRID.affine[2], 0, -step, GRID.affine[5])
        with real_open(path, "w", driver="GTiff", crs=GRID.crs, transform=transform, width=size,
                       height=size, count=1, dtype="uint16", nodata=0) as dst:
            dst.write(pixels, 1)
        sources[asset.url] = path

    def open_fixture(path, *args, **kwargs):
        return real_open(sources.get(path, path), *args, **kwargs)

    monkeypatch.setattr(rasterio, "open", open_fixture)
    root = tmp_path / "data"
    footprint = project(grid_polygon(GRID), GRID.crs, WGS84)
    with pytest.raises(QuotaExceeded):
        acquisition.acquire(scene, GRID, root, footprint, 10)
    observation = acquisition.acquire(scene, GRID, root, footprint, 2_000_000)
    assert observation.qa["regional_valid_fraction"] == 0.75
    assert observation.units == "encoded_dn"
    with real_open(root / observation.raster_path) as image:
        assert image.read(1)[0, 0] == 1024
        assert set(np.unique(image.read(7))) == {4, 8}
    manifest = f"raw/{observation.obs_id}/manifest.json"
    assert acquisition.import_offline(root, manifest) == observation
    assert acquisition.acquire(scene, GRID, root, footprint, 2_000_000) == observation
    with pytest.raises(InvalidData, match="validate"):
        acquisition.import_offline(root, "../escape.json")
    with (root / observation.raster_path).open("r+b") as file:
        file.write(b"changed")
    with pytest.raises(InvalidData, match="checksum"):
        acquisition.import_offline(root, manifest)


def test_radar_repeat_pairs_require_same_orbit_and_direction():
    from landwatch.providers import planetary_radar

    catalog = Mock()
    catalog.json.return_value = {"id": "sentinel-1-rtc"}
    item = fixture_item()
    item["collection"] = "sentinel-1-rtc"
    item["assets"] = {key: item["assets"]["red"] for key in ("vv", "vh")}
    props = {
        "sar:instrument_mode": "IW", "sat:relative_orbit": 12, "sat:orbit_state": "ascending",
        "sar:polarizations": ["VV", "VH"],
    }
    catalog.search.return_value = [
        item | {"id": "match-before", "properties": props | {"datetime": "2024-01-01T05:00:00Z"}},
        item | {"id": "match-after", "properties": props | {"datetime": "2024-01-13T05:00:00Z"}},
        item | {
            "id": "different-orbit",
            "properties": props | {"datetime": "2024-01-11T05:00:00Z", "sat:relative_orbit": 13},
        },
        item | {
            "id": "different-direction",
            "properties": props | {"datetime": "2024-01-12T05:00:00Z", "sat:orbit_state": "descending"},
        },
    ]
    pairs = planetary_radar.repeat_pairs(
        catalog, box(73.9, 15.4, 74, 15.6), date(2024, 1, 1), date(2024, 1, 31),
    )
    assert len(pairs) == 1
    assert (pairs[0].before, pairs[0].after) == ("match-before", "match-after")
    assert pairs[0].status == "catalogue_only"
