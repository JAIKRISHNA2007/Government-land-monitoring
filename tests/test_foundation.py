from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from landwatch.cli import main
from landwatch.config import Settings
from landwatch.contracts import Grid, Pair, source_url, stable_id
from landwatch.errors import InvalidData
from landwatch.paths import DATA_DIRECTORIES, initialize_data_root, resolve_under

GRID = {
    "crs": "EPSG:32643",
    "affine": (10, 0, 400000, 0, -10, 1700000),
    "width": 256,
    "height": 256,
    "spacing_m": 10,
}


@pytest.mark.parametrize("crs", ["EPSG:4326", "EPSG:2263", "invented"])
def test_grid_requires_valid_metric_crs(crs):
    with pytest.raises(ValidationError):
        Grid(**(GRID | {"crs": crs}))


def test_grid_validates_transform_and_has_reproducible_id():
    grid = Grid(**GRID)
    assert Grid.model_validate_json(grid.model_dump_json()).grid_id == grid.grid_id
    assert Grid(**(GRID | {"width": 128})).grid_id != grid.grid_id
    assert stable_id("test", {"b": 1, "a": 2}) == stable_id("test", {"a": 2, "b": 1})
    with pytest.raises(ValidationError):
        Grid(**(GRID | {"affine": (10, 0, 0, 0, 10, 0)}))


@pytest.mark.parametrize(
    "value", ["", ".", "/absolute", "x/../escape", "NUL.txt", "x\\unsafe", "file\x00"],
)
def test_config_paths_reject_unsafe_names(value):
    with pytest.raises(ValidationError):
        Settings(data_root=value)


def test_data_directories_and_resolved_paths(tmp_path):
    root = tmp_path / "data"
    initialize_data_root(root)
    initialize_data_root(root)
    assert {item.name for item in root.iterdir() if item.is_dir()} == set(DATA_DIRECTORIES)
    assert resolve_under(root, "raw/source.tif") == root / "raw" / "source.tif"
    try:
        (root / "raw" / "escape").symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        pytest.skip("Creating directory symlinks requires additional permissions on this host")
    with pytest.raises(InvalidData, match="outside"):
        resolve_under(root, "raw/escape/external.tif")


def test_mode_and_execution_are_separate():
    with pytest.raises(ValidationError):
        Settings(mode="live")
    with pytest.raises(ValidationError):
        Settings(execution="verified")


def test_pair_rejects_naive_or_overlapping_dates():
    before = datetime(2024, 1, 1, tzinfo=UTC)
    after = datetime(2024, 2, 1, tzinfo=UTC)
    payload = {
        "pair_id": "test-pair", "sensor": "S2", "before_ids": ("before",), "after_ids": ("after",),
        "before_dates": (before,), "after_dates": (after,), "grid": Grid(**GRID),
        "valid_mask": "aligned/valid.tif", "coverage": 0.9, "registration_residual_m": 4,
        "comparison_kind": "single_date", "data_product": "L2A",
    }
    assert Pair(**payload).after_dates == (after,)
    for invalid_after in (before, after.replace(tzinfo=None)):
        with pytest.raises(ValidationError):
            Pair(**(payload | {"after_dates": (invalid_after,)}))


def test_source_provenance_rejects_signed_urls():
    with pytest.raises(ValueError, match="credentials"):
        source_url("https://example.test/asset.tif?token=secret")


def test_doctor_redacts_invalid_config(tmp_path, capsys):
    config = tmp_path / "bad.yaml"
    config.write_text("mode: sensitive-value\nunexpected-secret: abc123\n", encoding="utf-8")
    assert main(["doctor", "--config", str(config)]) == 1
    error = capsys.readouterr().err
    assert "Configuration validation failed" in error
    assert all(value not in error for value in ("sensitive-value", "unexpected-secret", "abc123"))


def test_replay_requires_explicit_utc_clock(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["replay"])
    assert exc.value.code == 2
    assert "the following arguments are required: --as-of" in capsys.readouterr().err
