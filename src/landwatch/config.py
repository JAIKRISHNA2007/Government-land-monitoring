"""Bootstrap configuration. Extend typed contracts in M0."""
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: Literal[1] = 1
    mode: Literal["research", "verified"] = "research"
    execution: Literal["replay", "live", "offline_test"] = "replay"
    study_area_id: str | None = None
    research_aoi_path: str | None = None
    verified_parcels_path: str | None = None
    data_root: str = "local_data"
    grid_spacing_m: Literal[10] = 10
    tile_pixels: Literal[128, 256, 512] = 256
    patch_pixels: Literal[64, 128] = 64
    context_buffer_m: float = Field(default=20, ge=0, le=100)
    min_valid_fraction: float = Field(default=0.8, gt=0, le=1)
    max_alignment_error_m: float = Field(default=10, gt=0, le=10)
    full_scan_interval_days: int = Field(default=20, ge=15, le=30)
    poll_interval_hours: int = Field(default=24, ge=1)
    selected_method: Literal["A", "B", "C"] | None = None
    max_concurrent_requests: int = Field(default=2, ge=1, le=2)
    max_raw_cache_bytes: int = Field(default=2147483648, gt=0)
    paid_services_allowed: Literal[False] = False
    seed: int = 42

    @model_validator(mode="after")
    def check_paths(self):
        for value in (self.data_root, self.research_aoi_path, self.verified_parcels_path):
            if value is not None:
                path = Path(value)
                if path.is_absolute() or ".." in path.parts or "\\" in value or ":" in value:
                    raise ValueError("Use safe repository-relative paths")
        if self.mode == "verified" and not self.verified_parcels_path:
            raise ValueError("Verified mode requires authoritative parcel input")
        if self.patch_pixels > self.tile_pixels:
            raise ValueError("Patch cannot exceed tile")
        return self


def load_settings(path: Path) -> Settings:
    with path.open(encoding="utf-8") as handle:
        return Settings.model_validate(yaml.safe_load(handle))
