"""Select previously qualified optical references for an offline replay clock."""

from datetime import datetime, timedelta
from pathlib import Path

from pydantic import ValidationError

from landwatch.config import Settings
from landwatch.contracts import Grid
from landwatch.errors import InsufficientData, InvalidData
from landwatch.paths import resolve_under
from landwatch.preprocess import PROCESSING_VERSION, PairManifest, quality_report


def choose_pair(
    data_root: Path, as_of: datetime, grid: Grid, aoi_sha256: str, settings: Settings,
) -> PairManifest:
    if as_of.utcoffset() != timedelta(0):
        raise InvalidData("Replay clock must be a timezone-aware UTC timestamp")
    root = data_root.resolve()
    candidates = []
    try:
        for path in resolve_under(root, "aligned").glob("pair-*/manifest.json"):
            relative = path.relative_to(root).as_posix()
            manifest = PairManifest.model_validate_json(resolve_under(root, relative).read_bytes())
            record = manifest.pair
            if (
                manifest.processing_version == PROCESSING_VERSION
                and manifest.study_area_id == settings.study_area_id
                and manifest.aoi_sha256 == aoi_sha256
                and manifest.quality.cloud_dilation_pixels == settings.cloud_dilation_pixels
                and record.grid == grid and max(record.after_dates) <= as_of
                and record.coverage >= settings.min_valid_fraction
                and record.registration_residual_m <= settings.max_alignment_error_m
            ):
                candidates.append((max(record.after_dates), max(record.before_dates), relative))
    except (OSError, ValidationError, ValueError) as exc:
        raise InvalidData(f"Could not read reference inventory ({type(exc).__name__})") from None
    if not candidates:
        raise InsufficientData("No accepted pair is available at the replay timestamp")
    return quality_report(root, max(candidates)[2])
