"""One-shot offline research replay with persistent scan cadence and provenance."""

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import numpy as np
import rasterio

from landwatch import evidence, policy, radar, store
from landwatch.benchmark import BANDS
from landwatch.config import load_settings
from landwatch.contracts import Run, stable_id
from landwatch.data_cli import _study
from landwatch.detectors.registry import load, predict
from landwatch.errors import AccessBlocked, ArtifactUnavailable, InvalidData
from landwatch.hashing import sha256_file
from landwatch.paths import resolve_under
from landwatch.preprocess import aoi_digest
from landwatch.reference import choose_pair
from landwatch.screening import screen, screen_scores, temporal_features

PROCESSING_VERSION = "research-replay-v1"


def parse_as_of(text: str) -> datetime:
    try:
        stamp = datetime.fromisoformat(text)
    except ValueError:
        raise InvalidData("Supply --as-of as an ISO 8601 UTC timestamp") from None
    if stamp.utcoffset() != timedelta(0):
        raise InvalidData("Supply --as-of as an ISO 8601 UTC timestamp")
    return stamp


def _code_digest() -> str:
    package = Path(__file__).parent
    hashes = [sha256_file(path) for path in sorted(package.rglob("*.py"))]
    return sha256("\n".join(hashes).encode()).hexdigest()


def _scan_kind(db, area_id, as_of, interval):
    last = store.last_full_scan(db, area_id, as_of)
    return "full" if last is None or as_of - last >= timedelta(days=interval) else "cascade"


def run_once(config_path: Path, as_of: datetime, model_path: str | None = None, *, dry_run: bool = False):
    settings = load_settings(config_path)
    if settings.mode != "research" or settings.execution != "replay":
        raise AccessBlocked("Verified or live runs require separately validated eligibility and inputs")
    if settings.selected_method not in (None, "A"):
        raise ArtifactUnavailable("The selected detector has no verified local artifact")
    study, aoi, grid = _study(settings)
    root = resolve_under(Path.cwd(), settings.data_root)
    aligned = choose_pair(root, as_of, grid, aoi_digest(aoi), settings)
    record = aligned.pair
    radar_warning = "Sentinel-1 replay is unavailable for this pair."
    try:
        radar_pair = radar.select_for_replay(root, aligned, as_of, settings)
    except InvalidData:
        radar_pair = None
        radar_warning = "Sentinel-1 data failed the local integrity checks."
    if model_path is None:
        candidates = sorted(resolve_under(root, "models").glob("model-*/manifest.json"))
        if len(candidates) != 1:
            raise ArtifactUnavailable("Train one local Method A model or supply --model-manifest")
        model_path = candidates[0].relative_to(root).as_posix()
    artifact, detector = load(root, model_path)
    config = settings.model_dump(mode="json", exclude={"data_root"})
    config_hash = sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
    code_hash = _code_digest()
    radar_ids = (radar_pair.pair.pair_id,) if radar_pair else ()
    run_id = stable_id("run", study.area_id, record.pair_id, artifact.artifact_hash, config_hash,
                       PROCESSING_VERSION, *radar_ids)
    if dry_run:
        if resolve_under(root, store.DB_PATH).exists():
            with closing(store.connect(root)) as db:
                existing = store.read_run(db, run_id)
                kind = existing.run.scan_kind if existing else _scan_kind(
                    db, study.area_id, as_of, settings.full_scan_interval_days,
                )
        else:
            existing, kind = None, "full"
        plan = {"run_id": run_id, "pair_id": record.pair_id, "model_id": artifact.model_id,
                "as_of": as_of.isoformat(), "scan_kind": kind, "already_recorded": existing is not None}
        if radar_pair:
            plan["radar_pair_id"] = radar_pair.pair.pair_id
        return plan
    try:
        with closing(store.connect(root, create=True)) as db, store.transaction(db):
            existing = store.read_run(db, run_id)
            if existing is not None:
                store.evidence_file(root, existing)
                return existing
            kind = _scan_kind(db, study.area_id, as_of, settings.full_scan_interval_days)
            started = datetime.now(UTC)
            with (
                rasterio.open(resolve_under(root, aligned.before_raster)) as first,
                rasterio.open(resolve_under(root, aligned.after_raster)) as second,
                rasterio.open(resolve_under(root, record.valid_mask)) as validity,
            ):
                indices = [aligned.bands.index(band) + 1 for band in BANDS]
                before, after, valid = first.read(indices), second.read(indices), validity.read(1) == 1
            features = temporal_features(before, after, valid)
            if not features.valid.any():
                raise InvalidData("The paired raster has no usable research pixels")
            if kind == "cascade":
                scores = screen_scores(features, artifact.screen_center, artifact.screen_scale)
                candidates, _ = screen(scores, features.valid, artifact.screen_threshold)
            else:
                candidates = features.valid
            scores = predict(detector, features, candidates)
            observations = policy.research_observations(
                scores, grid, aoi, artifact.threshold, study.area_id, record.pair_id, artifact.model_id,
            )
            warnings = ["The local L2A transfer has no independent local change labels."]
            warnings.append("Sentinel-1 is shown as independent research evidence." if radar_pair else radar_warning)
            if not artifact.validation_precision_gate:
                warnings.append("Method A missed the provisional benchmark event precision threshold.")
            run = Run(
                run_id=run_id, study_area_id=study.area_id, pair_id=record.pair_id,
                as_of=as_of, before_at=min(record.before_dates), after_at=max(record.after_dates),
                model_id=artifact.model_id, model_hash=artifact.artifact_hash, config_hash=config_hash,
                processing_version=PROCESSING_VERSION, code_sha256=code_hash,
                started_at=started, finished_at=datetime.now(UTC), scan_kind=kind,
                status="unvalidated" if observations else "abstained",
                region_pixels=aligned.quality.region_pixels, valid_pixels=int(features.valid.sum()),
                scored_pixels=int(np.count_nonzero(np.isfinite(scores))),
                registration_residual_m=record.registration_residual_m, threshold=artifact.threshold,
                validation_precision_gate=artifact.validation_precision_gate, warnings=tuple(warnings),
            )
            saved = evidence.build_bundle(root, run, aligned, study, aoi, observations, before, after, valid,
                                          radar_pair=radar_pair)
            store.write_run(db, saved)
            return saved
    except sqlite3.OperationalError as exc:
        if "locked" in str(exc).lower():
            raise AccessBlocked("Another local process holds the research database lock") from None
        raise InvalidData("SQLite could not persist the research run") from None
