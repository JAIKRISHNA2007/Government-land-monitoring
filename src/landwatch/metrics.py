"""Pixel and connected-event accounting for independent binary labels."""

import numpy as np
from scipy.ndimage import label

from landwatch.screening import CONNECTIVITY


def _prf(tp: int, fp: int, fn: int) -> dict[str, float]:
    return {
        "precision": tp / (tp + fp) if tp + fp else 0.0,
        "recall": tp / (tp + fn) if tp + fn else 0.0,
        "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.0,
        "f2": 5 * tp / (5 * tp + fp + 4 * fn) if 5 * tp + fp + 4 * fn else 0.0,
        "iou": tp / (tp + fp + fn) if tp + fp + fn else 0.0,
    }


def event_counts(predicted: np.ndarray, target: np.ndarray, thresholds: tuple[float, ...]) -> dict:
    events, n_pred = label(predicted, structure=CONNECTIVITY)
    truth, n_true = label(target, structure=CONNECTIVITY)
    p_size = np.bincount(events.ravel(), minlength=n_pred + 1)
    t_size = np.bincount(truth.ravel(), minlength=n_true + 1)
    overlap = (events > 0) & (truth > 0)
    key, counts = np.unique(events[overlap].astype(np.int64) * (n_true + 1) + truth[overlap],
                            return_counts=True)
    p_idx, t_idx = np.divmod(key, n_true + 1)
    iou = counts / (p_size[p_idx] + t_size[t_idx] - counts)
    matches = sorted(zip(iou.tolist(), p_idx.tolist(), t_idx.tolist(), strict=True), reverse=True)
    result = {}
    for threshold in thresholds:
        matched_pred, matched_true = set(), set()
        for score, p, t in matches:
            if score < threshold:
                break
            if p not in matched_pred and t not in matched_true:
                matched_pred.add(p)
                matched_true.add(t)
        tp = len(matched_pred)
        result[str(threshold)] = {"tp": tp, "fp": n_pred - tp, "fn": n_true - tp}
    return result


def score_site(predicted: np.ndarray, target: np.ndarray, valid: np.ndarray) -> dict:
    detections = predicted & valid
    truth = target & valid
    tp = int(np.count_nonzero(detections & truth))
    fp = int(np.count_nonzero(detections & ~truth))
    fn = int(np.count_nonzero(truth & ~detections))
    tn = int(np.count_nonzero(valid & ~truth & ~detections))
    return {
        "pixel": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
        "events": event_counts(detections, truth, (0.1, 0.25, 0.5)),
        "tile_pixels": valid.size,
        "valid_pixels": int(valid.sum()),
    }


def summarize(sites: list[dict], spacing_m: float = 10) -> dict:
    pixel = {name: sum(site["pixel"][name] for site in sites) for name in ("tp", "fp", "fn", "tn")}
    area_km2 = sum(site["valid_pixels"] for site in sites) * (spacing_m / 1000)**2
    metrics = {}
    for threshold in ("0.1", "0.25", "0.5"):
        counts = {name: sum(site["events"][threshold][name] for site in sites)
                  for name in ("tp", "fp", "fn")}
        metrics[threshold] = counts | _prf(**counts) | {
            "false_alerts_per_km2": counts["fp"] / area_km2 if area_km2 else 0.0,
        }
    valid = sum(site["valid_pixels"] for site in sites)
    total = sum(site["tile_pixels"] for site in sites)
    return {
        "pixel": pixel | _prf(pixel["tp"], pixel["fp"], pixel["fn"]),
        "events": metrics,
        "valid_pixels": valid,
        "valid_area_km2": area_km2,
        "abstention_fraction": (total - valid) / total if total else 0.0,
    }
