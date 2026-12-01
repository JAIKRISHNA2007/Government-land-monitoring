"""Verify trusted local detector artifacts before running inference."""

from pathlib import Path
from typing import Literal

import joblib
import numpy as np
import sklearn
from pydantic import Field, ValidationError
from sklearn.ensemble import RandomForestClassifier

from landwatch.benchmark import BANDS
from landwatch.contracts import Contract, Fraction, Positive, RelativePath, Sha256
from landwatch.errors import ArtifactUnavailable, InvalidData
from landwatch.hashing import sha256_file
from landwatch.paths import resolve_under
from landwatch.screening import FEATURE_VERSION, TemporalFeatures

TRAINING_VERSION = "oscd-random-forest-v1"


class ModelArtifact(Contract):
    model_id: str = Field(pattern=r"^model-[a-f0-9]{64}$")
    method: Literal["A"] = "A"
    feature_version: Literal["rgbnir-single-date-v1"] = FEATURE_VERSION
    training_version: Literal["oscd-random-forest-v1"] = TRAINING_VERSION
    bands: tuple[str, str, str, str] = BANDS
    artifact_path: RelativePath
    artifact_hash: Sha256
    dataset_manifest_hash: Sha256
    split_hash: Sha256
    threshold: Fraction
    score_type: Literal["uncalibrated_rf_score"] = "uncalibrated_rf_score"
    screen_center: tuple[float, float, float, float, float]
    screen_scale: tuple[Positive, Positive, Positive, Positive, Positive]
    screen_threshold: float
    validation_precision_gate: bool
    sklearn_version: str
    license: str = "Research use with OSCD CC BY-NC-SA label provenance"
    validation: dict
    training: dict


def load(root: Path, manifest_path: str) -> tuple[ModelArtifact, RandomForestClassifier]:
    """Load a model made by the local training command. Never import third-party joblib files."""
    try:
        manifest_file = resolve_under(root, manifest_path)
        artifact = ModelArtifact.model_validate_json(manifest_file.read_bytes())
        expected = f"models/{artifact.model_id}/manifest.json"
        if manifest_path != expected or artifact.artifact_path != f"models/{artifact.model_id}/rf.joblib":
            raise InvalidData("Model files must use the local trained-model layout")
        if artifact.bands != BANDS or artifact.sklearn_version != sklearn.__version__:
            raise InvalidData("Model bands or software version do not match this runtime")
        path = resolve_under(root, artifact.artifact_path)
        if sha256_file(path) != artifact.artifact_hash:
            raise InvalidData("Local model checksum mismatch")
    except FileNotFoundError:
        raise ArtifactUnavailable("Train Method A locally before loading its artifact") from None
    except (OSError, ValueError, ValidationError) as exc:
        raise InvalidData(f"Could not verify model artifact ({type(exc).__name__})") from None
    try:
        detector = joblib.load(path)
    except (OSError, ValueError, EOFError, ImportError) as exc:
        raise InvalidData(f"Could not read the local trained model ({type(exc).__name__})") from None
    if not isinstance(detector, RandomForestClassifier) or not np.array_equal(detector.classes_, [0, 1]):
        raise InvalidData("Local artifact is not the expected fitted classifier")
    return artifact, detector


def predict(detector: RandomForestClassifier, features: TemporalFeatures, region: np.ndarray) -> np.ndarray:
    mask = features.valid & region
    values = features.values.reshape(len(features.values), -1)
    scores = np.full(mask.size, np.nan, dtype=np.float32)
    indices = np.flatnonzero(mask.ravel())
    if detector.n_features_in_ != values.shape[0]:
        raise InvalidData("Detector feature count differs from the registered feature version")
    for offset in range(0, len(indices), 32768):
        chunk = indices[offset:offset + 32768]
        scores[chunk] = detector.predict_proba(values[:, chunk].T)[:, 1]
    return scores.reshape(mask.shape)
