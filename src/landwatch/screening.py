"""Valid-only temporal features and a robust candidate screen."""

from dataclasses import dataclass

import numpy as np
from scipy.ndimage import label, uniform_filter

from landwatch.errors import InvalidData

FEATURE_VERSION = "rgbnir-single-date-v1"
CONNECTIVITY = np.ones((3, 3), dtype=bool)


@dataclass(frozen=True)
class TemporalFeatures:
    values: np.ndarray
    signals: np.ndarray
    valid: np.ndarray


def _ndvi(values: np.ndarray) -> np.ndarray:
    red, nir = values[2], values[3]
    denominator = nir + red
    result = np.zeros_like(red)
    np.divide(nir - red, denominator, out=result, where=np.abs(denominator) > 0.001)
    return np.clip(result, -1, 1)


def temporal_features(before: np.ndarray, after: np.ndarray, mask: np.ndarray) -> TemporalFeatures:
    if before.shape != after.shape or before.shape != (4, *mask.shape) or mask.ndim != 2:
        raise InvalidData("Temporal features require matching RGBNIR arrays and a two-dimensional mask")
    valid = np.asarray(mask, dtype=bool) & np.isfinite(before).all(axis=0) & np.isfinite(after).all(axis=0)
    first = np.where(valid, before, 0).astype(np.float32, copy=False)
    second = np.where(valid, after, 0).astype(np.float32, copy=False)
    signed = second - first
    absolute = np.abs(signed)
    first_ndvi, second_ndvi = _ndvi(first), _ndvi(second)
    delta_ndvi = second_ndvi - first_ndvi
    support = uniform_filter(valid.astype(np.float32), size=3, mode="constant")
    support = np.maximum(support, np.float32(1 / 9))
    local_mean = uniform_filter(signed, size=(1, 3, 3), mode="constant") / support
    mean_sq = uniform_filter(signed**2, size=(1, 3, 3), mode="constant") / support
    local_std = np.sqrt(np.maximum(0, mean_sq - local_mean**2))
    # Each date contributes one observation. Within-window dispersion is zero.
    counts = np.broadcast_to(valid.astype(np.float32), (2, *valid.shape))
    dispersion = np.zeros((8, *valid.shape), dtype=np.float32)
    ndvi = np.stack([first_ndvi, second_ndvi, delta_ndvi])
    values = np.concatenate(
        [first, second, signed, absolute, ndvi, local_mean, local_std, counts, dispersion],
    )
    signals = np.concatenate([absolute, np.abs(delta_ndvi)[None, ...]])
    return TemporalFeatures(values, signals, valid)


def screen_scores(features: TemporalFeatures, centers: tuple, scales: tuple) -> np.ndarray:
    location = np.asarray(centers, dtype=np.float32)[:, None, None]
    dispersion = np.asarray(scales, dtype=np.float32)[:, None, None]
    scores = ((features.signals - location) / dispersion).max(axis=0)
    return np.where(features.valid, scores, np.nan)


def screen(scores: np.ndarray, valid: np.ndarray, threshold: float) -> tuple[np.ndarray, int]:
    candidates = (scores >= threshold) & valid
    _, components = label(candidates, structure=CONNECTIVITY)
    return candidates, components
