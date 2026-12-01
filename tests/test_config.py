from pathlib import Path

import pytest
from pydantic import ValidationError

from landwatch.config import Settings, load_settings


def test_default_config():
    cfg = load_settings(Path("configs/prototype.yaml"))
    assert cfg.mode == "research"
    assert cfg.tile_pixels == 256
    assert cfg.selected_method is None


@pytest.mark.parametrize("kwargs", [
    {"paid_services_allowed": True},
    {"mode": "verified"},
    {"data_root": "../outside"},
    {"data_root": "C:/outside"},
    {"grid_spacing_m": 5},
    {"min_valid_fraction": 0},
    {"full_scan_interval_days": 2},
    {"unknown_key": True},
])
def test_reject_invalid_config(kwargs):
    with pytest.raises(ValidationError):
        Settings(**kwargs)
