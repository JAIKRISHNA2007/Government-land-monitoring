"""Validated prototype configuration loaded from YAML."""
from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field, ValidationError, model_validator

from landwatch.contracts import Contract, Execution, Method, Mode, RelativePath
from landwatch.errors import InvalidData


class Settings(Contract):
    mode: Mode = "research"
    execution: Execution = "replay"
    study_area_id: str | None = None
    research_aoi_path: RelativePath | None = None
    verified_parcels_path: RelativePath | None = None
    data_root: RelativePath = "local_data"
    grid_spacing_m: Literal[10] = 10
    tile_pixels: Literal[128, 256, 512] = 256
    patch_pixels: Literal[64, 128] = 64
    context_buffer_m: float = Field(default=20, ge=0, le=100)
    min_valid_fraction: float = Field(default=0.8, gt=0, le=1)
    max_alignment_error_m: float = Field(default=10, gt=0, le=10)
    cloud_dilation_pixels: int = Field(default=1, ge=0, le=5)
    full_scan_interval_days: int = Field(default=20, ge=15, le=30)
    poll_interval_hours: int = Field(default=24, ge=1)
    selected_method: Method | None = None
    max_concurrent_requests: int = Field(default=2, ge=1, le=2)
    max_raw_cache_bytes: int = Field(default=2147483648, gt=0)
    paid_services_allowed: Literal[False] = False
    seed: int = 42

    @model_validator(mode="after")
    def check_consistency(self) -> "Settings":
        if self.mode == "verified" and not self.verified_parcels_path:
            raise ValueError("Verified mode requires authoritative parcel input")
        if self.patch_pixels > self.tile_pixels:
            raise ValueError("Patch cannot exceed tile")
        return self


def load_settings(path: Path) -> Settings:
    try:
        with path.open(encoding="utf-8") as handle:
            return Settings.model_validate(yaml.safe_load(handle))
    except ValidationError as exc:
        kinds = sorted({error["type"] for error in exc.errors()})
        raise InvalidData(f"Configuration validation failed ({', '.join(kinds)})") from None
    except (OSError, UnicodeError, yaml.YAMLError, RecursionError) as exc:
        raise InvalidData(f"Configuration could not be read ({type(exc).__name__})") from None
