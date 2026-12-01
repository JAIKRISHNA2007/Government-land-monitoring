"""Fit expanded SpaceNet A/B and freeze validation choices before new test inference."""

import argparse
import json
import platform
from copy import deepcopy
from itertools import combinations, product
from pathlib import Path
from time import perf_counter

import joblib
import numpy as np
import sklearn
import torch
import torch.nn.functional as F
from acquire_spacenet7 import separated, write_json
from prepare_spacenet7 import verify_disjoint
from scipy.ndimage import label, maximum
from sklearn.ensemble import RandomForestClassifier
from torchvision.models import ResNet18_Weights
from train_spacenet7 import (
    BATCH,
    PATCH,
    SEED,
    as_tensor,
    blocks,
    inputs,
    load_site,
    sample_teacher,
    student_scores,
    teacher_targets,
)

from landwatch.baseline import THRESHOLDS, VALIDATION_MIN_PRECISION
from landwatch.detectors.registry import predict
from landwatch.detectors.temporal import OccupancyTeacher, TemporalStudent, masked_objective
from landwatch.hashing import sha256_file
from landwatch.metrics import event_counts, score_site, summarize
from landwatch.screening import CONNECTIVITY, screen_scores, temporal_features

OPERATING_POINTS = tuple(product((*THRESHOLDS, 0.975, 0.99), (1, 2, 4, 8), (0., 0.05)))


def sensor_valid(data):
    return np.isfinite(data["optical"]).all(axis=(0, 1))


def postprocess(scores, valid, threshold, minimum, hysteresis):
    foreground = valid & (scores >= threshold - hysteresis)
    if minimum == 1 and not hysteresis:
        return foreground
    regions, count = label(foreground, structure=CONNECTIVITY)
    sizes = np.bincount(regions.ravel())
    keep = sizes >= minimum
    keep[0] = False
    if hysteresis and count:
        keep[1:] &= maximum(scores, labels=regions, index=np.arange(1, count + 1)) >= threshold
    return keep[regions]


def rank(metrics):
    event = metrics["events"]["0.1"]
    return (event["precision"] >= VALIDATION_MIN_PRECISION and event["tp"] > 0,
            event["f2"], event["precision"])


def assess(scores, data, settings):
    threshold, minimum, hysteresis = settings
    prediction = postprocess(scores, sensor_valid(data), threshold, minimum, hysteresis)
    return score_site(prediction, data["target"], data["valid"])


def select(scores, validation, options=OPERATING_POINTS):
    trials = []
    for settings in options:
        report = summarize([assess(score, data, settings)
                            for score, data in zip(scores, validation, strict=True)])
        trials.append({"settings": list(settings), "metrics": report})
    return max(trials, key=lambda row: rank(row["metrics"])), trials


def event_diagnostics(scores, data, settings):
    pred = postprocess(scores, sensor_valid(data), *settings) & data["valid"]
    truth = data["target"] & data["valid"]
    regions, count = label(pred, structure=CONNECTIVITY)
    targets, true_count = label(truth, structure=CONNECTIVITY)
    pairs = np.unique(np.column_stack((regions[pred & truth], targets[pred & truth])), axis=0)
    p_hits = np.bincount(pairs[:, 0], minlength=count + 1)[1:]
    t_hits = np.bincount(pairs[:, 1], minlength=true_count + 1)[1:]
    matched = event_counts(pred, truth, (0.1,))["0.1"]["tp"]
    return {"predicted": count, "actual": true_count, "false_no_overlap": int((p_hits == 0).sum()),
            "false_overlap_without_match": int((p_hits > 0).sum()) - matched,
            "truth_split_across_predictions": int((t_hits > 1).sum()),
            "predictions_with_multiple_truth_events": int((p_hits > 1).sum())}


def background(train):
    samples = []
    rng = np.random.default_rng(SEED)
    for data in train:
        features = temporal_features(*data["optical"], sensor_valid(data))
        values = features.signals[:, data["valid"] & ~data["target"]].T
        samples.append(values[rng.choice(len(values), min(len(values), 3000), replace=False)])
    values = np.concatenate(samples)
    center = np.median(values, axis=0)
    scale = np.maximum(np.median(np.abs(values - center), axis=0) * 1.4826, 0.002)
    return center.tolist(), scale.tolist()


def fit_forest(train, variant, center, scale):
    rng = np.random.default_rng(SEED)
    values, labels, sizes = [], [], []
    for data in train:
        features = temporal_features(*data["optical"], sensor_valid(data))
        positive = np.flatnonzero(data["valid"] & data["target"])
        negative = np.flatnonzero(data["valid"] & ~data["target"])
        p = rng.choice(positive, min(len(positive), 2000), replace=False)
        if variant == "baseline":
            pool = rng.choice(negative, min(len(negative), 2000), replace=False)
        else:
            robust = screen_scores(features, center, scale).ravel()
            ordered = negative[np.argsort(robust[negative], kind="stable")]
            hard = ordered[-min(2000, len(ordered) // 2):]
            broad = ordered[:len(ordered) - len(hard)]
            pool = np.concatenate((hard, rng.choice(broad, min(len(broad), 4000), replace=False)))
        matrix = features.values.reshape(len(features.values), -1)
        values.append(matrix[:, np.concatenate((p, pool))].T)
        labels.append(np.repeat([1, 0], [len(p), len(pool)]))
        sizes.append({"positive": len(p), "negative": len(pool)})
    forest = RandomForestClassifier(n_estimators=200, max_depth=16, min_samples_leaf=5,
                                    class_weight="balanced_subsample", random_state=SEED, n_jobs=2)
    return forest.fit(np.concatenate(values), np.concatenate(labels)), sizes


def forest_scores(model, data):
    features = temporal_features(*data["optical"], sensor_valid(data))
    return predict(model, features, features.valid)


def fit_teacher(train, validation, output, epochs):
    torch.manual_seed(SEED)
    teacher = OccupancyTeacher(ResNet18_Weights.IMAGENET1K_V1)
    optimizer = torch.optim.AdamW(teacher.parameters(), lr=1e-4)
    items = [sample_teacher(data, SEED + i) for i, data in enumerate(train)]
    values, target, valid = tuple(torch.cat(parts) for parts in zip(*items, strict=True))
    subsets = [sample_teacher(data, SEED + i) for i, data in enumerate(validation)]
    losses = []
    for epoch in range(epochs):
        teacher.train()
        for group in torch.randperm(len(values)).split(BATCH):
            optimizer.zero_grad()
            loss = masked_objective(teacher(values[group]), target[group], valid[group])
            loss.backward()
            optimizer.step()
        teacher.eval()
        with torch.inference_mode():
            loss = np.mean([float(masked_objective(teacher(x[idx]), y[idx], m[idx]))
                           for x, y, m in subsets for idx in torch.arange(len(x)).split(BATCH)])
        torch.save(teacher.state_dict(), output / "teacher-last.pt")
        if not losses or loss < min(losses):
            torch.save(teacher.state_dict(), output / "teacher.pt")
        losses.append(float(loss))
        print(f"Teacher epoch {epoch + 1} validation loss {loss:.4f}", flush=True)
    teacher.load_state_dict(torch.load(output / "teacher.pt", weights_only=True))
    return teacher, {"train_patches_per_site": [len(x[0]) for x in items],
                     "validation_patches_per_site": [len(x[0]) for x in subsets],
                     "validation_loss": losses, "selected_epoch": int(np.argmin(losses)) + 1}


def sensor_inputs(data):
    return inputs(data | {"valid": sensor_valid(data)})


def temporal_scores(model, data):
    return student_scores(model, data | {"valid": sensor_valid(data)})


def patch_data(train, soft):
    patches = []
    counts = []
    for index, data in enumerate(train):
        values = sensor_inputs(data)
        accepted = [s for s in blocks(*data["valid"].shape, PATCH, 32) if data["valid"][s].mean() >= 0.7]
        positive = [s for s in accepted if (data["valid"][s] & data["target"][s]).any()]
        negative = [s for s in accepted if not (data["valid"][s] & data["target"][s]).any()]
        counts.append({"positive_patches": len(positive), "negative_patches": len(negative)})
        for y, x in accepted:
            patches.append((values[:, :, y, x], data["target"][None, y, x],
                            data["valid"][None, y, x], soft[index][:, y, x]))
    return tuple(as_tensor(np.stack(part)) for part in zip(*patches, strict=True)), counts


def focal_dice(logits, target, valid):
    safe_target = torch.where(valid.bool(), target, 0)
    safe_logits = torch.where(valid.bool(), logits, 0)
    probability = safe_logits.sigmoid()
    pt = torch.where(safe_target.bool(), probability, 1 - probability)
    ce = F.binary_cross_entropy_with_logits(safe_logits, safe_target, reduction="none")
    alpha = torch.where(safe_target.bool(), 0.75, 0.25)
    loss = (ce * (1 - pt).square() * alpha * valid).sum() / valid.sum().clamp_min(1)
    probability = probability * valid
    return loss + 1 - (2 * (probability * safe_target).sum() + 1) / (probability.sum() + safe_target.sum() + 1)


def fit_student(data, validation, initial, output, variant, distilled, epochs):
    (image, target, valid, occupancy), _ = data
    model = TemporalStudent()
    model.load_state_dict(initial)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3)
    rng = np.random.default_rng(SEED)
    name = f"student-{variant}-{'distilled' if distilled else 'no-distillation'}"
    history = []
    best = None
    for epoch in range(epochs):
        model.train()
        indices = rng.permutation(len(image))
        for batch in torch.as_tensor(indices).split(BATCH):
            optimizer.zero_grad()
            output_values = model(image[batch, 0], image[batch, 1])
            objective = focal_dice if variant == "focal" else masked_objective
            loss = objective(output_values[:, 2:], target[batch], valid[batch])
            if distilled:
                loss = loss + 0.5 * masked_objective(output_values[:, :2], occupancy[batch], valid[batch], dice=False)
            loss.backward()
            optimizer.step()
        scores = [temporal_scores(model, site) for site in validation]
        selected, trials = select(scores, validation)
        torch.save(model.state_dict(), output / f"{name}-last.pt")
        key = rank(selected["metrics"])
        history.append(selected | {"epoch": epoch + 1, "sampled_patches": len(indices)})
        if best is None or key > rank(best["metrics"]):
            best = selected | {"epoch": epoch + 1, "trials": trials}
            torch.save(model.state_dict(), output / f"{name}.pt")
        print(f"{name} epoch {epoch + 1} validation {key}", flush=True)
    model.load_state_dict(torch.load(output / f"{name}.pt", weights_only=True))
    return name, model, best | {"history": history}


def evaluate(model, score_fn, data, names, settings):
    count = []
    timing = 0.
    per_site = {}
    for site, values in zip(names, data, strict=True):
        start = perf_counter()
        scores = score_fn(model, values)
        timing += perf_counter() - start
        result = assess(scores, values, settings)
        count.append(result)
        per_site[site] = summarize([result]) | {"diagnostics": event_diagnostics(scores, values, settings)}
    return summarize(count) | {"per_site": per_site, "cpu_inference_seconds": timing}


def select_screen(validation, center, scale):
    positives = []
    for data in validation:
        features = temporal_features(*data["optical"], sensor_valid(data))
        positives.extend(screen_scores(features, center, scale)[data["valid"] & data["target"]])
    cutoff = float(np.quantile(positives, 0.05, method="lower"))
    return {"cutoff": cutoff, "validation_positive_screen_recall":
            float(np.mean(np.asarray(positives) >= cutoff)), "center": center, "scale": scale}


def cascade_result(model, test, screening, settings):
    reports = []
    counts = []
    seconds = 0.
    for data in test:
        start = perf_counter()
        mask = sensor_valid(data)
        features = temporal_features(*data["optical"], mask)
        selected = screen_scores(features, screening["center"], screening["scale"]) >= screening["cutoff"]
        scores = predict(model, features, selected)
        result = assess(scores, data, settings)
        seconds += perf_counter() - start
        reports.append(result)
        counts.append((int(selected.sum()), int(mask.sum())))
    return summarize(reports) | {"candidate_pixels": sum(a for a, _ in counts),
                                 "eligible_optical_pixels": sum(b for _, b in counts),
                                 "cpu_pipeline_seconds": seconds}


def run(root, plan_path, output, epochs):
    manifest = root / "manifest.json"
    records = json.loads(manifest.read_text())
    plan = json.loads(plan_path.read_text())
    names = [record["site"] for record in records]
    if len(set(names)) != len(names) or set(names) & set(plan["excluded_pilot_sites"]):
        raise ValueError("The expanded split contains repeated or pilot sites")
    if any(plan["sites"].get(row["site"]) != row["split"] for row in records):
        raise ValueError("The prepared site role differs from the frozen plan")
    if not all(separated(a["center_lonlat"], b["center_lonlat"], plan["minimum_site_separation_km"])
               for a, b in combinations(records, 2)):
        raise ValueError("The expanded split violates the geographic buffer")
    verify_disjoint(records)
    roles = {r: [row for row in records if row["split"] == r] for r in ("train", "validation", "test")}
    if not all(roles.values()):
        raise ValueError("No usable independent split")
    output.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(2)
    cohort = sha256_file(manifest)
    write_json(output / "frozen-cohort.json", {"plan_sha256": sha256_file(plan_path), "cohort_sha256": cohort,
                                               "roles": {r: [row["site"] for row in members]
                                                         for r, members in roles.items()}})
    train, validation = ([load_site(root, row) for row in roles[role]] for role in ("train", "validation"))
    start = perf_counter()
    center, scale = background(train)
    models = {}
    validation_results = {}
    for variant in ("baseline", "hard-negatives"):
        name = f"rf-{variant}"
        model, sizes = fit_forest(train, variant, center, scale)
        scores = [forest_scores(model, site) for site in validation]
        selected, trials = select(scores, validation)
        plain, _ = select(scores, validation, tuple((threshold, 1, 0.) for threshold in THRESHOLDS))
        validation_results[name] = selected | {"threshold_only": plain, "training_samples_per_site": sizes,
                                               "trials": trials}
        models[name] = (model, forest_scores)
        joblib.dump(model, output / f"{name}.joblib", compress=3)
        print(f"{name} validation {rank(selected['metrics'])}", flush=True)
    teacher, teacher_validation = fit_teacher(train, validation, output, epochs)
    soft = [teacher_targets(teacher, site, row) for site, row in zip(train, roles["train"], strict=True)]
    data = patch_data(train, soft)
    torch.manual_seed(SEED)
    initial = deepcopy(TemporalStudent().state_dict())
    for loss, distill in product(("bce", "focal"), (True, False)):
        name, model, stats = fit_student(data, validation, initial, output, loss, distill, epochs)
        validation_results[name] = stats
        models[name] = (model, temporal_scores)
    def choose(members):
        return max(members, key=lambda name: rank(validation_results[name]["metrics"]))

    rf = choose([name for name in models if name.startswith("rf-")])
    b = choose([name for name in models if name.endswith("-distilled")])
    ablation = b.replace("-distilled", "-no-distillation")
    diagnostics = {}
    val_names = [row["site"] for row in roles["validation"]]
    for name, (model, scorer) in models.items():
        diagnostics[name] = {site: event_diagnostics(scorer(model, values), values,
                                                     validation_results[name]["settings"])
                             for site, values in zip(val_names, validation, strict=True)}
    choices = {
        "method_a": rf, "method_b": b, "matched_no_distillation": ablation,
        "minimum_validation_precision": VALIDATION_MIN_PRECISION,
        "stage1": select_screen(validation, center, scale),
        "experiment_selection": {n: {"settings": row["settings"], "validation_gate": rank(row["metrics"])[0],
                                     "epoch": row.get("epoch")} for n, row in validation_results.items()},
        "artifact_hashes": {p.name: sha256_file(p) for p in output.iterdir()
                            if p.suffix in {".pt", ".joblib"} and not p.stem.endswith("-last")},
    }
    write_json(output / "validation-selection.json", choices)
    fit_seconds = perf_counter() - start
    test = [load_site(root, row) for row in roles["test"]]
    test_names = [row["site"] for row in roles["test"]]
    report = {
        name: evaluate(*models[name], test, test_names, validation_results[name]["settings"])
        for name in (rf, b, ablation)
    }
    cascade = cascade_result(models[rf][0], test, choices["stage1"], validation_results[rf]["settings"])
    return {"cohort_sha256": cohort, "seed": SEED, "fit_seconds": fit_seconds, "epochs": epochs,
            "software": {"python": platform.python_version(), "torch": torch.__version__,
                         "scikit_learn": sklearn.__version__, "platform": platform.platform()},
            "validation_selection_sha256": sha256_file(output / "validation-selection.json"),
            "validation_selection": choices, "validation": validation_results,
            "validation_diagnostics": diagnostics, "teacher": teacher_validation,
            "training_patch_support_per_site": data[-1], "test": report, "method_a_cascade": cascade}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--epochs", choices=range(1, 11), type=int, default=5)
    args = parser.parse_args()
    result = run(args.root, args.plan, args.output, args.epochs)
    write_json(args.output / "comparison.json", result)


if __name__ == "__main__":
    main()
