"""Evaluate a fixed Method A ablation grid without opening held-out imagery or labels."""

import argparse
import json
from pathlib import Path

import numpy as np
from scipy.ndimage import label

from landwatch.baseline import _score, split_hash
from landwatch.benchmark import read_dataset
from landwatch.detectors.registry import load
from landwatch.errors import InvalidData
from landwatch.hashing import sha256_file
from landwatch.metrics import score_site, summarize
from landwatch.paths import resolve_under
from landwatch.screening import CONNECTIVITY

THRESHOLDS = (0.80, 0.85, 0.90, 0.925, 0.95, 0.975, 0.99)
MIN_PIXELS = (1, 2, 4, 9)


def component_summary(predicted, truth):
    components, count = label(predicted, structure=CONNECTIVITY)
    sizes = np.bincount(components.ravel(), minlength=count + 1)[1:]
    overlaps = np.bincount(components[truth & predicted], minlength=count + 1)[1:] > 0
    return {
        "components": count,
        "zero_label_overlap": int((~overlaps).sum()),
        "isolated_one_pixel_components": int((sizes == 1).sum()),
        "one_pixel_components_without_overlap": int(((sizes == 1) & ~overlaps).sum()),
    }


def diagnose(root, dataset_path, model_path):
    dataset = read_dataset(root, dataset_path)
    artifact, detector = load(root, model_path)
    if (
        sha256_file(resolve_under(root, dataset_path)) != artifact.dataset_manifest_hash
        or split_hash(dataset) != artifact.split_hash
    ):
        raise InvalidData("Dataset identity differs from the training record")
    scored = [_score(root, site, detector, artifact.screen_center, artifact.screen_scale)
              for site in dataset.sites if site.split == "validation"]
    per_site = []
    for site in scored:
        predicted = (site.full >= artifact.threshold) & site.valid
        truth = site.change & site.valid
        per_site.append({"site": site.name, **component_summary(predicted, truth),
                         **score_site(predicted, truth, site.valid)})
    results = []
    for threshold in THRESHOLDS:
        components = [label((site.full >= threshold) & site.valid, structure=CONNECTIVITY)[0]
                      for site in scored]
        for minimum in MIN_PIXELS:
            comparisons = []
            for site, indexed in zip(scored, components, strict=True):
                counts = np.bincount(indexed.ravel())
                keep = counts >= minimum
                keep[0] = False
                comparisons.append(score_site(keep[indexed], site.change, site.valid))
            summary = summarize(comparisons)
            results.append({"threshold": threshold, "min_component_pixels": minimum,
                            "pixel": summary["pixel"], "events": summary["events"]})
    training = artifact.training["site_counts"]
    totals = {name: sum(counts[name]["available"] for counts in training.values())
              for name in ("changed", "unchanged")}
    return {
        "model_id": artifact.model_id, "model_sha256": artifact.artifact_hash,
        "dataset_manifest_sha256": artifact.dataset_manifest_hash, "split_sha256": artifact.split_hash,
        "training_available": totals, "training_samples": artifact.training["sample_pixels"],
        "original_threshold": artifact.threshold, "validation_sites": per_site,
        "ablations": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--dataset-manifest", required=True)
    parser.add_argument("--model-manifest", required=True)
    args = parser.parse_args()
    print(json.dumps(diagnose(args.root, args.dataset_manifest, args.model_manifest), indent=2))


if __name__ == "__main__":
    main()
