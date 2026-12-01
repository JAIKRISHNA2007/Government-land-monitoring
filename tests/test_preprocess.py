from datetime import UTC, datetime

import numpy as np
import pytest
import rasterio
from scipy.ndimage import gaussian_filter, shift
from shapely import to_wkb

from landwatch.acquisition import BANDS, OpticalManifest, _profile
from landwatch.config import Settings
from landwatch.contracts import Geometry, Grid, Observation
from landwatch.errors import InsufficientData, InvalidData
from landwatch.gis import WGS84, grid_polygon, project
from landwatch.hashing import sha256_file
from landwatch.preprocess import aoi_digest, pair, prepare, quality_report
from landwatch.reference import choose_pair

GRID = Grid(crs="EPSG:32643", affine=(10, 0, 389460, 0, -10, 1718900),
            width=128, height=128, spacing_m=10)
AOI = project(grid_polygon(GRID), GRID.crs, WGS84)
SETTINGS = Settings(study_area_id="synthetic", tile_pixels=128)


def write_observation(root, day, values, scl=None, valid=None):
    order = tuple(BANDS)
    name = f"raw/synthetic-{day}"
    directory = root / name
    directory.mkdir(parents=True)
    raster, masks = directory / "band-values.tif", directory / "source-masks.tif"
    if scl is None:
        scl = np.full(values.shape, 4)
    if valid is None:
        valid = np.ones(values.shape, dtype=np.uint8)
    pixels = np.stack([values] * 6 + [scl]).astype(np.float32)
    with rasterio.open(raster, "w", **_profile(GRID, 7, "float32", np.nan)) as dst:
        dst.write(pixels)
        dst.descriptions = order
    with rasterio.open(masks, "w", **_profile(GRID, 7, "uint8", None)) as dst:
        dst.write(np.stack([valid] * 7).astype(np.uint8))
        dst.descriptions = order
    files = {f"{name}/{path.name}": path for path in (raster, masks)}
    acquired_at = datetime(2024, 1, day, tzinfo=UTC)
    observation = Observation(
        obs_id=f"synthetic-{day}", sensor="S2", provider="test", product="sentinel-2-l2a",
        scene_ids=(f"fixture-{day}",), acquired_at=acquired_at,
        footprint=Geometry(wkb_hex=to_wkb(AOI, hex=True), crs=WGS84),
        native_band_resolution={band: spacing for band, (_, spacing) in BANDS.items()},
        units="encoded_dn", scale={band: 0.0001 if band != "SCL" else 1 for band in order},
        offset={band: -0.1 if band != "SCL" else 0 for band in order}, grid=GRID, bands=order,
        raster_path=f"{name}/{raster.name}", validity_path=f"{name}/{masks.name}",
        mask_types=("per_band_source_validity", "SCL"),
        checksums={key: sha256_file(path) for key, path in files.items()}, source_urls=(),
        license="Synthetic test fixture", processing_version="optical-window-v1", qa={},
    )
    evidence = OpticalManifest(
        observation=observation, retrieved_at=acquired_at, requested_grid_id=GRID.grid_id,
        artifact_bytes={key: path.stat().st_size for key, path in files.items()},
        native_crs={}, band_valid_samples={}, band_min_max={}, regional_valid_fraction=1.0,
    )
    (directory / "manifest.json").write_text(evidence.model_dump_json(), encoding="utf-8")
    return f"{name}/manifest.json"


def test_prepare_scales_once_and_dilates_clouds(tmp_path):
    values = np.full((128, 128), 2000)
    scl = np.full(values.shape, 4)
    scl[40, 40], scl[70, 70], scl[90, 90] = 8, 7, 6
    valid = np.ones(values.shape, dtype=np.uint8)
    valid[90, 92] = 0
    source = write_observation(tmp_path, 1, values, scl=scl, valid=valid)
    obs = prepare(tmp_path, source, GRID, dilation_pixels=1)
    assert obs.reflectance[0, 0, 0] == pytest.approx(0.1)
    assert np.isnan(obs.reflectance[0, 39:42, 39:42]).all()
    assert not obs.valid[70, 70] and not obs.valid[90, 92]
    assert obs.valid[90, 90] and not obs.stable_surface[90, 90]


@pytest.fixture
def texture():
    rng = np.random.default_rng(42)
    return 2500 + gaussian_filter(rng.normal(size=(128, 128)), sigma=1) * 1500


def test_pair_registers_and_replays_with_no_future_data(tmp_path, texture):
    new = shift(texture, (0.65, -0.7), order=1, mode="nearest")
    before = prepare(tmp_path, write_observation(tmp_path, 1, texture), GRID, 1)
    after = prepare(tmp_path, write_observation(tmp_path, 2, new), GRID, 1)
    manifest = pair(before, after, AOI, "synthetic", SETTINGS, tmp_path)
    assert manifest.quality.applied_shift_pixels == pytest.approx((-0.65, 0.7), abs=0.2)
    assert manifest.pair.registration_residual_m < 3
    assert manifest.pair.coverage > 0.95
    assert pair(before, after, AOI, "synthetic", SETTINGS, tmp_path) == manifest
    with pytest.raises(InsufficientData, match="replay timestamp"):
        choose_pair(tmp_path, before.observation.acquired_at, GRID, aoi_digest(AOI), SETTINGS)
    chosen = choose_pair(tmp_path, after.observation.acquired_at, GRID, aoi_digest(AOI), SETTINGS)
    assert chosen == manifest
    (tmp_path / manifest.after_raster).write_bytes(b"tampered")
    with pytest.raises(InvalidData, match="checksum"):
        quality_report(tmp_path, f"aligned/{manifest.pair.pair_id}/manifest.json")


def test_pair_rejects_reversed_or_insufficient_inputs(tmp_path, texture):
    before = prepare(tmp_path, write_observation(tmp_path, 1, texture), GRID, 1)
    scl = np.full(texture.shape, 4)
    scl[:70, :] = 8
    cloudy = prepare(tmp_path, write_observation(tmp_path, 2, texture, scl=scl), GRID, 1)
    with pytest.raises(InvalidData, match="time-ordered"):
        pair(cloudy, before, AOI, "synthetic", SETTINGS, tmp_path)
    with pytest.raises(InsufficientData, match="coverage"):
        pair(before, cloudy, AOI, "synthetic", SETTINGS, tmp_path)


def test_pair_rejects_unmeasurable_and_excessive_registration(tmp_path, texture):
    before = prepare(tmp_path, write_observation(tmp_path, 1, texture), GRID, 1)
    flat = np.full(texture.shape, 2500)
    stagnant = prepare(tmp_path, write_observation(tmp_path, 2, flat), GRID, 1)
    with pytest.raises(InsufficientData, match="estimation controls"):
        pair(before, stagnant, AOI, "synthetic", SETTINGS, tmp_path)
    shifted = shift(texture, (4, 0), order=1, mode="nearest")
    far = prepare(tmp_path, write_observation(tmp_path, 3, shifted), GRID, 1)
    with pytest.raises(InsufficientData, match="search bound"):
        pair(before, far, AOI, "synthetic", SETTINGS, tmp_path)
