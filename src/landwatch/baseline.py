"""Train Method A on OSCD and measure the separate optical research replay."""

import json
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import joblib
import numpy as np
import rasterio
import sklearn
from scipy.ndimage import label
from sklearn.ensemble import RandomForestClassifier

from landwatch.benchmark import BANDS, Dataset, Site, read_dataset, read_site
from landwatch.contracts import stable_id
from landwatch.detectors.registry import TRAINING_VERSION, ModelArtifact, load, predict
from landwatch.errors import InvalidData
from landwatch.hashing import sha256_file
from landwatch.metrics import score_site, summarize
from landwatch.paths import initialize_data_root, resolve_under
from landwatch.preprocess import quality_report
from landwatch.screening import (
    CONNECTIVITY,
    FEATURE_VERSION,
    screen,
    screen_scores,
    temporal_features,
)

TRAIN_PER_CLASS_SITE = 2000
THRESHOLDS = tuple(i / 20 for i in range(1, 20))
VALIDATION_MIN_PRECISION = 0.5


@dataclass(frozen=True)
class ScoredSite:
    name: str
    valid: np.ndarray
    change: np.ndarray
    full: np.ndarray
    screen_score: np.ndarray
    full_seconds: float
    cascade: np.ndarray | None = None
    candidate_pixels: int | None = None
    cascade_seconds: float | None = None


def split_hash(dataset: Dataset) -> str:
    assignments = sorted((site.name, site.split) for site in dataset.sites)
    return sha256(json.dumps(assignments, separators=(",", ":")).encode()).hexdigest()


def _training_samples(root: Path, dataset: Dataset) -> tuple[np.ndarray, np.ndarray, tuple, tuple, dict]:
    rng = np.random.default_rng(dataset.seed)
    samples, targets, unchanged = [], [], []
    counts = {}
    for site in sorted(dataset.sites, key=lambda site: site.name):
        if site.split != "train":
            continue
        image = read_site(root, site)
        features = temporal_features(image.before, image.after, image.valid)
        matrix = features.values.reshape(len(features.values), -1)
        counts[site.name] = {}
        for target in (0, 1):
            choices = np.flatnonzero(features.valid.ravel() & (image.change.ravel() == target))
            selected = rng.choice(choices, min(len(choices), TRAIN_PER_CLASS_SITE), replace=False)
            samples.append(matrix[:, selected].T)
            targets.append(np.full(len(selected), target, dtype=np.uint8))
            counts[site.name]["changed" if target else "unchanged"] = {
                "available": len(choices), "sampled": len(selected),
            }
            if not target:
                unchanged.append(features.signals.reshape(len(features.signals), -1)[:, selected].T)
    background = np.concatenate(unchanged)
    centers = np.median(background, axis=0)
    scales = np.maximum(np.median(np.abs(background - centers), axis=0) * 1.4826, 0.002)
    return np.concatenate(samples), np.concatenate(targets), tuple(centers.tolist()), tuple(scales.tolist()), counts


def _score(root: Path, site: Site, detector, centers: tuple, scales: tuple,
           screen_threshold: float | None = None) -> ScoredSite:
    image = read_site(root, site)
    features = temporal_features(image.before, image.after, image.valid)
    start = perf_counter()
    full = predict(detector, features, features.valid)
    full_seconds = perf_counter() - start
    start = perf_counter()
    screen_score = screen_scores(features, centers, scales)
    if screen_threshold is None:
        return ScoredSite(site.name, features.valid, image.change, full, screen_score, full_seconds)
    candidates, _ = screen(screen_score, features.valid, screen_threshold)
    cascade = predict(detector, features, candidates)
    return ScoredSite(site.name, features.valid, image.change, full, screen_score, full_seconds,
                      cascade, int(candidates.sum()), perf_counter() - start)


def _select_threshold(validation: list[ScoredSite]) -> tuple[float, bool, dict]:
    options = []
    for threshold in THRESHOLDS:
        result = summarize([score_site(item.full >= threshold, item.change, item.valid)
                            for item in validation])
        events = result["events"]["0.1"]
        qualified = events["precision"] >= VALIDATION_MIN_PRECISION and events["tp"] > 0
        options.append((qualified, events["f2"], events["precision"], threshold, result))
    gate, _, _, threshold, result = max(options, key=lambda choice: choice[:4])
    return threshold, gate, result


def train(root: Path, dataset_path: str) -> ModelArtifact:
    dataset = read_dataset(root, dataset_path)
    dataset_hash = sha256_file(resolve_under(root, dataset_path))
    model_id = stable_id("model", "A", dataset_hash, FEATURE_VERSION, TRAINING_VERSION, dataset.seed,
                         TRAIN_PER_CLASS_SITE, sklearn.__version__)
    manifest = f"models/{model_id}/manifest.json"
    root = root.resolve()
    initialize_data_root(root)
    target = resolve_under(root, f"models/{model_id}")
    if target.exists():
        return load(root, manifest)[0]

    values, labels, centers, scales, counts = _training_samples(root, dataset)
    detector = RandomForestClassifier(
        n_estimators=200, max_depth=16, min_samples_leaf=5, class_weight="balanced_subsample",
        random_state=dataset.seed, n_jobs=2,
    )
    start = perf_counter()
    detector.fit(values, labels)
    fit_seconds = perf_counter() - start
    scored = [_score(root, site, detector, centers, scales) for site in dataset.sites
              if site.split == "validation"]
    threshold, passed, validation = _select_threshold(scored)
    validation_positives = np.concatenate([item.screen_score[item.change & item.valid] for item in scored])
    # The largest empirical lower threshold allowing at least 95% validation-pixel recall.
    screen_threshold = float(np.quantile(validation_positives, 0.05, method="lower"))
    validation["screening_positive_recall"] = float(np.mean(validation_positives >= screen_threshold))
    validation["screening_candidate_fraction"] = sum(
        np.count_nonzero(item.screen_score >= screen_threshold) for item in scored
    ) / validation["valid_pixels"]
    with TemporaryDirectory(prefix=".model-", dir=target.parent) as temporary:
        staged = Path(temporary) / model_id
        staged.mkdir()
        model_path = staged / "rf.joblib"
        joblib.dump(detector, model_path, compress=3)
        artifact = ModelArtifact(
            model_id=model_id, artifact_path=f"models/{model_id}/rf.joblib",
            artifact_hash=sha256_file(model_path), dataset_manifest_hash=dataset_hash,
            split_hash=split_hash(dataset), threshold=threshold, screen_center=centers,
            screen_scale=scales, screen_threshold=screen_threshold, validation_precision_gate=passed,
            sklearn_version=sklearn.__version__, validation=validation, training={
                "fit_seconds": fit_seconds, "site_counts": counts, "sample_pixels": len(labels),
                "model_bytes": model_path.stat().st_size, "n_jobs": 2, "seed": dataset.seed,
            },
        )
        (staged / "manifest.json").write_text(artifact.model_dump_json(indent=2), encoding="utf-8")
        staged.rename(target)
    return load(root, manifest)[0]


def evaluate(root: Path, dataset_path: str, model_path: str) -> dict:
    dataset = read_dataset(root, dataset_path)
    artifact, detector = load(root, model_path)
    if (
        sha256_file(resolve_under(root, dataset_path)) != artifact.dataset_manifest_hash
        or split_hash(dataset) != artifact.split_hash
    ):
        raise InvalidData("Evaluation dataset or split differs from the frozen model provenance")
    full_rows, cascade_rows, sites = [], [], []
    for site in dataset.sites:
        if site.split != "test":
            continue
        item = _score(root, site, detector, artifact.screen_center, artifact.screen_scale,
                      artifact.screen_threshold)
        full_detected, cascade_detected = item.full >= artifact.threshold, item.cascade >= artifact.threshold
        full = score_site(full_detected, item.change, item.valid)
        cascade = score_site(cascade_detected, item.change, item.valid)
        regions, total_events = label(full_detected, structure=CONNECTIVITY)
        retained_events = len(np.unique(regions[cascade_detected & full_detected]))
        sites.append({
            "site": item.name, "candidate_pixels": item.candidate_pixels,
            "full_seconds": item.full_seconds, "cascade_seconds": item.cascade_seconds,
            "full_events_untouched_by_cascade": total_events - retained_events,
            "full": full, "cascade": cascade,
        })
        full_rows.append(full)
        cascade_rows.append(cascade)
    full, cascade = summarize(full_rows), summarize(cascade_rows)
    return {
        "model_id": artifact.model_id, "threshold": artifact.threshold,
        "score_type": artifact.score_type, "scope": "held-out urban OSCD L1C benchmark",
        "full": full, "cascade": cascade, "sites": sites,
        "candidate_fraction": sum(row["candidate_pixels"] for row in sites) / full["valid_pixels"],
        "full_seconds": sum(row["full_seconds"] for row in sites),
        "cascade_seconds": sum(row["cascade_seconds"] for row in sites),
    }


def demo(root: Path, pair_path: str, model_path: str) -> dict:
    aligned = quality_report(root, pair_path)
    artifact, detector = load(root, model_path)
    with (
        rasterio.open(resolve_under(root, aligned.before_raster)) as before,
        rasterio.open(resolve_under(root, aligned.after_raster)) as after,
        rasterio.open(resolve_under(root, aligned.pair.valid_mask)) as mask,
    ):
        indices = [aligned.bands.index(band) + 1 for band in BANDS]
        features = temporal_features(before.read(indices), after.read(indices), mask.read(1) == 1)
    start = perf_counter()
    scores = predict(detector, features, features.valid)
    detected = scores >= artifact.threshold
    _, events = label(detected, structure=CONNECTIVITY)
    return {
        "pair_id": aligned.pair.pair_id, "model_id": artifact.model_id,
        "mode": "research", "status": "unvalidated" if events else "abstained",
        "scope": "Amone L2A domain-transfer diagnostic with no independent local change labels",
        "valid_pixels": int(features.valid.sum()), "flagged_pixels": int(detected.sum()),
        "flagged_components": events, "score_type": artifact.score_type,
        "threshold": artifact.threshold, "predict_seconds": perf_counter() - start,
    }
