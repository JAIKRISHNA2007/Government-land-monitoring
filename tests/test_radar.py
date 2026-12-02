import io
import json
import tarfile
from datetime import UTC, date, datetime
from types import SimpleNamespace
from zipfile import ZipFile

import numpy as np
import pytest
import rasterio
from rasterio.io import MemoryFile
from rasterio.transform import Affine
from scipy.ndimage import gaussian_filter
from shapely import to_wkb

from landwatch import pipeline, radar
from landwatch.config import Settings
from landwatch.contracts import Geometry, Grid, Pair
from landwatch.errors import AccessBlocked, InsufficientData, InvalidData, QuotaExceeded
from landwatch.evidence import _write_radar
from landwatch.gis import WGS84, grid_polygon, project
from landwatch.preprocess import REFLECTANCE_BANDS, PairManifest, PairQuality
from landwatch.providers import copernicus_radar as cdse

GRID = Grid(crs="EPSG:32643", affine=(10, 0, 389460, 0, -10, 1718900),
            width=256, height=256, spacing_m=10)
AOI = project(grid_polygon(GRID), GRID.crs, WGS84)
SETTINGS = Settings(study_area_id="synthetic-radar")
SCENES = (
    cdse.RadarScene(product_id="S1A_IW_GRDH_1SDV_20240120T005618_20240120T005643_052183_064ED6_ACBE",
                    acquired_at=datetime(2024, 1, 20, 0, 56, 18, tzinfo=UTC), relative_orbit=136,
                    direction="descending", footprint=Geometry(wkb_hex=to_wkb(AOI, hex=True), crs=WGS84)),
    cdse.RadarScene(product_id="S1A_IW_GRDH_1SDV_20240225T005617_20240225T005642_052708_06609F_64C3",
                    acquired_at=datetime(2024, 2, 25, 0, 56, 17, tzinfo=UTC), relative_orbit=136,
                    direction="descending", footprint=Geometry(wkb_hex=to_wkb(AOI, hex=True), crs=WGS84)),
)


def source_raster(multiplier):
    random = np.random.default_rng(42)
    vv = np.power(10, (gaussian_filter(random.normal(size=(256, 256)), 0.8) * 8 - 14) / 10)
    power = [vv * multiplier, vv * 0.4 * multiplier]
    data, shadow, incidence = np.ones_like(vv), np.zeros_like(vv), np.full_like(vv, 39)
    shadow[:8, :8] = 1
    data[-8:, -8:] = 0
    with MemoryFile() as stream:
        with stream.open(driver="GTiff", count=5, width=GRID.width, height=GRID.height,
                         dtype="float32", crs=GRID.crs, transform=Affine(*GRID.affine)) as raster:
            raster.write(np.stack([*power, data, shadow, incidence]).astype(np.float32))
        return stream.read()


def process_archive(data, product):
    members = {"backscatter.tif": data, "userdata.json": json.dumps({"product_ids": [product]}).encode()}
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:") as archive:
        for name, content in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
    return stream.getvalue()


class Response:
    def __init__(self, content, status=200, **headers):
        self.content = content
        self.status_code = status
        self.headers = headers | {"Content-Length": str(len(content))}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def iter_content(self, **_):
        return iter((self.content,))


def test_cdse_bounded_acquire_prepare_restore_and_evidence(tmp_path, monkeypatch):
    monkeypatch.setenv("CDSE_CLIENT_ID", "synthetic-id")
    monkeypatch.setenv("CDSE_CLIENT_SECRET", "synthetic-secret")
    requests = []
    source = [source_raster(1), source_raster(2)]

    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def post(self, url, **data):
            requests.append(url)
            assert not data["allow_redirects"]
            if url == cdse.TOKEN_ENDPOINT:
                assert data["data"]["client_secret"] == "synthetic-secret"
                return Response(b'{"access_token": "synthetic-token"}')
            assert url == cdse.PROCESS_ENDPOINT
            assert data["headers"]["Authorization"] == "Bearer synthetic-token"
            index = requests.count(cdse.PROCESS_ENDPOINT) - 1
            payload = data["json"]
            assert payload["input"]["data"][0]["processing"]["backCoeff"] == cdse.COEFFICIENT
            assert payload["input"]["data"][0]["dataFilter"]["polarization"] == "DV"
            assert SCENES[index].product_id in payload["evalscript"]
            process_id = f"{SCENES[index].item_id}.SAFE"
            assert process_id in payload["evalscript"]
            return Response(process_archive(source[index], process_id),
                            **{"X-ProcessingUnits-Spent": "0.625"})

    monkeypatch.setattr(radar.requests, "Session", Session)
    monkeypatch.setattr(cdse, "discover_pair", lambda *_: SCENES)
    args = (tmp_path, GRID, AOI, SETTINGS, date(2024, 1, 20), date(2024, 2, 25))
    rows = radar.acquire_repeat(*args)
    assert [row.process_units for row in rows] == [0.625, 0.625]
    assert [row.observation.qa["process_product_ids"] for row in rows] == [
        f"{scene.item_id}.SAFE" for scene in SCENES
    ]
    assert requests == [cdse.TOKEN_ENDPOINT, cdse.PROCESS_ENDPOINT, cdse.PROCESS_ENDPOINT]
    assert radar.acquire_repeat(*args) == rows
    assert len(requests) == 3
    paths = [f"raw/{r.observation.obs_id}/manifest.json" for r in rows]
    for relative in paths:
        saved = (tmp_path / relative).read_text()
        assert "synthetic-token" not in saved and "synthetic-secret" not in saved
    pair = radar.make_pair(tmp_path, *paths, AOI, SETTINGS, grid=GRID)
    assert pair.relative_orbit == 136
    assert pair.shared_pixels == GRID.width * GRID.height - 128
    assert pair.absolute_delta_median_db == pytest.approx((3.0103, 3.0103), abs=0.001)
    with rasterio.open(tmp_path / pair.delta_db) as file:
        data = file.read()
        assert np.isnan(data[:, 0, 0]).all()
        assert np.allclose(data[:, 128, 128], 3.0103, atol=0.001)
    optical = SimpleNamespace(study_area_id=pair.study_area_id, aoi_sha256=pair.aoi_sha256, pair=SimpleNamespace(
        grid=GRID, before_dates=(datetime(2024, 1, 24, 6, tzinfo=UTC),),
        after_dates=(datetime(2024, 2, 23, 6, tzinfo=UTC),),
    ))
    assert radar.select_for_replay(tmp_path, optical, datetime(2024, 2, 23, 6, tzinfo=UTC), SETTINGS) is None
    assert radar.select_for_replay(tmp_path, optical, datetime(2024, 2, 25, 6, tzinfo=UTC), SETTINGS) == pair
    with ZipFile(tmp_path / "fixture.zip", "w") as archive:
        _write_radar(archive, tmp_path, pair)
    with ZipFile(tmp_path / "fixture.zip") as archive:
        assert set(archive.namelist()) == {"radar-before-vv.png", "radar-after-vv.png",
                                          "radar-delta-db.tif", "radar-shared-validity.tif"}
    _replay_with_radar(tmp_path, monkeypatch, pair, optical)
    with pytest.raises(InvalidData, match="out of order"):
        radar.make_pair(tmp_path, *paths, AOI, SETTINGS, grid=GRID, as_of=datetime(2024, 2, 24, tzinfo=UTC))
    with (tmp_path / pair.delta_db).open("ab") as file:
        file.write(b"corrupted")
    with pytest.raises(InvalidData, match="checksum"):
        radar.select_for_replay(tmp_path, optical, datetime(2024, 2, 25, 6, tzinfo=UTC), SETTINGS)


def _replay_with_radar(root, monkeypatch, radar_pair, optical):
    height, width = GRID.height, GRID.width
    pixels = height * width
    raster = np.full((len(REFLECTANCE_BANDS), height, width), 0.2, dtype=np.float32)
    for name in ("before-optical.tif", "after-optical.tif"):
        radar._save_tiff(root / name, GRID, raster, "float32", REFLECTANCE_BANDS, np.nan)
    radar._save_tiff(root / "optical-valid.tif", GRID, np.ones((1, height, width), dtype=np.uint8),
                     "uint8", ("shared_valid",), None)
    optical_pair = PairManifest(
        pair=Pair(pair_id="synthetic-optical", sensor="S2", before_ids=("earlier",), after_ids=("later",),
                  before_dates=optical.pair.before_dates, after_dates=optical.pair.after_dates,
                  grid=GRID, valid_mask="optical-valid.tif", coverage=1., registration_residual_m=0.,
                  comparison_kind="single_date", data_product="fixture"),
        study_area_id=optical.study_area_id, aoi_sha256=optical.aoi_sha256, processing_version="fixture",
        before_raster="before-optical.tif", after_raster="after-optical.tif", bands=REFLECTANCE_BANDS,
        source_checksums={"source.json": "1" * 64},
        checksums=dict.fromkeys(("before-optical.tif", "after-optical.tif", "optical-valid.tif"), "1" * 64),
        quality=PairQuality(region_pixels=pixels, before_valid_pixels=pixels, after_valid_pixels=pixels,
                            shared_valid_pixels=pixels, applied_shift_pixels=(0., 0.),
                            estimation_controls=2, validation_residuals_m=(0., 0.), cloud_dilation_pixels=1),
    )
    study = SimpleNamespace(area_id=optical.study_area_id, source_ref="fixture", authorization="fixture")
    settings = SETTINGS.model_copy(update={"data_root": root.name})
    detector = SimpleNamespace(model_id="fixture", artifact_hash="a" * 64, threshold=0.9,
                               validation_precision_gate=True, screen_center=(0.,) * 5,
                               screen_scale=(1.,) * 5, screen_threshold=0.)
    monkeypatch.chdir(root.parent)
    monkeypatch.setattr(pipeline, "load_settings", lambda _: settings)
    monkeypatch.setattr(pipeline, "_study", lambda _: (study, AOI, GRID))
    monkeypatch.setattr(pipeline, "choose_pair", lambda *_: optical_pair)
    monkeypatch.setattr(pipeline, "load", lambda *_: (detector, None))
    monkeypatch.setattr(pipeline, "predict", lambda model, features, mask: np.where(mask, 0., np.nan))
    early = pipeline.run_once(root, optical.pair.after_dates[0], "fixture")
    late = pipeline.run_once(root, datetime(2024, 2, 25, 6, tzinfo=UTC), "fixture")
    assert early.run.run_id != late.run.run_id
    assert early.run.status == late.run.status == "abstained"
    for saved in (early, late):
        with ZipFile(root / saved.evidence_path) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            assert ("radar" in manifest) == (saved is late)
            if saved is late:
                assert manifest["radar"]["pair"]["pair_id"] == radar_pair.pair.pair_id
                assert "radar-delta-db.tif" in archive.namelist()
    assert pipeline.run_once(root, datetime(2024, 2, 25, 6, tzinfo=UTC), "fixture") == late


def test_cdse_refuses_missing_bindings_quota_and_wrong_provenance(monkeypatch):
    monkeypatch.delenv("CDSE_CLIENT_ID", raising=False)
    monkeypatch.delenv("CDSE_CLIENT_SECRET", raising=False)
    with pytest.raises(AccessBlocked, match="environment bindings"):
        cdse.token(None)

    response = Response(b'{"secret": "must-not-appear"}', status=429)
    session = SimpleNamespace(post=lambda *_args, **_kwargs: response)
    with pytest.raises(QuotaExceeded, match="HTTP 429"):
        cdse.process_scene(session, "unused", SCENES[0], {})

    response = Response(b"raster")
    response.headers["Content-Length"] = str(cdse.MAX_RESPONSE_BYTES + 1)
    with pytest.raises(QuotaExceeded, match="download allocation"):
        cdse.process_scene(session, "unused", SCENES[0], {})

    response = Response(process_archive(b"raster", SCENES[1].product_id))
    with pytest.raises(InsufficientData, match="exact requested"):
        cdse.process_scene(session, "unused", SCENES[0], {})
