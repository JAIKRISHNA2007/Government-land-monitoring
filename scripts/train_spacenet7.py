"""Train and compare A, distillation, and no-distillation on a frozen SpaceNet pilot."""

import argparse
import json
from copy import deepcopy
from pathlib import Path
from time import perf_counter

import joblib
import numpy as np
import torch
from prepare_spacenet7 import project_average, verify_disjoint
from rasterio.transform import Affine
from sklearn.ensemble import RandomForestClassifier
from torchvision.models import ResNet18_Weights

from landwatch.baseline import THRESHOLDS, VALIDATION_MIN_PRECISION
from landwatch.contracts import Grid
from landwatch.detectors.registry import predict
from landwatch.detectors.temporal import (
    OccupancyTeacher,
    TemporalStudent,
    distillation_objective,
    masked_objective,
)
from landwatch.hashing import sha256_file
from landwatch.metrics import score_site, summarize
from landwatch.paths import resolve_under
from landwatch.screening import temporal_features

SEED = 42
BATCH = 4
PATCH = 64


def blocks(height, width, size, step):
    row_starts = sorted(set(range(0, height - size + 1, step)) | {height - size})
    col_starts = sorted(set(range(0, width - size + 1, step)) | {width - size})
    return [(slice(y, y + size), slice(x, x + size)) for y in row_starts for x in col_starts]


def as_tensor(array):
    return torch.as_tensor(array, dtype=torch.float32)


def sample_teacher(data, seed):
    rng = np.random.default_rng(seed)
    examples = []
    for side in range(2):
        occupied = data["occupied"][side]
        known = data["known"][side]
        windows = [s for s in blocks(*known.shape, PATCH, PATCH) if known[s].mean() >= 0.8]
        positive = [s for s in windows if (occupied[s] & known[s]).any()]
        negative = [s for s in windows if not (occupied[s] & known[s]).any()]
        for group, cap in ((positive, 16), (negative, 8)):
            for index in rng.permutation(len(group))[:cap]:
                region = group[index]
                examples.append((data["rgb"][side][(slice(None), *region)] / 255,
                                 occupied[region][None], known[region][None]))
    if not examples:
        raise ValueError("No usable teacher patches")
    return tuple(as_tensor(np.stack(items)) for items in zip(*examples, strict=True))


def fit_teacher(train, validation, output, epochs):
    torch.manual_seed(SEED)
    model = OccupancyTeacher(ResNet18_Weights.IMAGENET1K_V1)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-4)
    inputs, masks, valid = sample_teacher(train, SEED)
    val_images, val_targets, val_valid = sample_teacher(validation, SEED + 1)
    trials = []
    best = float("inf")
    for epoch in range(epochs):
        model.train()
        for batch in torch.randperm(len(inputs)).split(BATCH):
            optimizer.zero_grad()
            loss = masked_objective(model(inputs[batch]), masks[batch], valid[batch])
            loss.backward()
            optimizer.step()
        model.eval()
        with torch.inference_mode():
            score = float(masked_objective(model(val_images), val_targets, val_valid))
        trials.append(score)
        torch.save(model.state_dict(), output / "teacher-last.pt")
        if score < best:
            best = score
            torch.save(model.state_dict(), output / "teacher.pt")
    model.load_state_dict(torch.load(output / "teacher.pt", weights_only=True))
    return model.eval(), {"validation_loss": trials, "train_patches": len(inputs), "validation_patches": len(val_images)}


def teacher_targets(model, train, record):
    affine = Affine(*record["hr_transform"])
    grid = Grid.model_validate(record["low_grid"], strict=False)
    values = []
    with torch.inference_mode():
        for image, known in zip(train["rgb"], train["known"], strict=True):
            windows = blocks(*known.shape, 128, 112)
            soft = np.zeros(known.shape, dtype=np.float32)
            weights = np.zeros_like(soft)
            for start in range(0, len(windows), BATCH):
                batch = windows[start:start + BATCH]
                patch = np.stack([image[:, y, x] for y, x in batch])
                inferred = model(as_tensor(patch) / 255).sigmoid().numpy()[:, 0]
                for (y, x), prediction in zip(batch, inferred, strict=True):
                    soft[y, x] += prediction
                    weights[y, x] += 1
            soft = project_average((soft / weights) * known, affine, record["hr_crs"], grid)
            support = project_average(known, affine, record["hr_crs"], grid)
            values.append(np.divide(soft, support, out=np.zeros_like(soft), where=support > 0))
    return np.stack(values)


def inputs(data):
    optical = np.where(data["valid"][None, None], data["optical"], 0)
    masks = np.broadcast_to(data["valid"], (2, 1, *data["valid"].shape))
    return np.concatenate((optical, masks), axis=1)


def student_scores(model, data):
    image = inputs(data)
    windows = blocks(*data["valid"].shape, PATCH, 48)
    total = np.zeros(data["valid"].shape, dtype=np.float32)
    counts = np.zeros_like(total)
    model.eval()
    with torch.inference_mode():
        for start in range(0, len(windows), BATCH):
            group = windows[start:start + BATCH]
            batch = as_tensor(np.stack([image[:, :, y, x] for y, x in group]))
            outputs = model(batch[:, 0], batch[:, 1]).sigmoid().numpy()[:, 2]
            for (y, x), output in zip(group, outputs, strict=True):
                total[y, x] += output
                counts[y, x] += 1
    return total / counts


def select_threshold(scores, data):
    rows = [(threshold, summarize([score_site(scores >= threshold, data["target"], data["valid"])]))
            for threshold in THRESHOLDS]
    def rank(row):
        threshold, report = row
        event = report["events"]["0.1"]
        return (event["precision"] >= VALIDATION_MIN_PRECISION, event["f2"], event["precision"], threshold)

    return max(rows, key=rank)


def fit_student(train, validation, initial, teacher, output, label, epochs):
    torch.manual_seed(SEED)
    model = TemporalStudent()
    model.load_state_dict(initial)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3)
    values = inputs(train)
    patches = [region for region in blocks(*train["valid"].shape, PATCH, 32)
               if train["valid"][region].mean() >= 0.7]
    if not patches:
        raise ValueError("No usable temporal student patches")
    stats = []
    best = None
    for epoch in range(epochs):
        model.train()
        for indices in torch.randperm(len(patches)).split(BATCH):
            group = [patches[int(index)] for index in indices]
            batch = as_tensor(np.stack([values[:, :, y, x] for y, x in group]))
            change = as_tensor(np.stack([train["target"][y, x] for y, x in group]))[:, None]
            valid = as_tensor(np.stack([train["valid"][y, x] for y, x in group]))[:, None]
            targets = None if teacher is None else as_tensor(np.stack([teacher[:, y, x] for y, x in group]))
            optimizer.zero_grad()
            loss = distillation_objective(model(batch[:, 0], batch[:, 1]), change, valid, targets)
            loss.backward()
            optimizer.step()
        threshold, report = select_threshold(student_scores(model, validation), validation)
        event = report["events"]["0.1"]
        key = (event["precision"] >= VALIDATION_MIN_PRECISION, event["f2"], event["precision"], -epoch)
        stats.append({"threshold": threshold, "metrics": report})
        torch.save(model.state_dict(), output / f"{label}-last.pt")
        if best is None or key > best[0]:
            best = (key, epoch, threshold)
            torch.save(model.state_dict(), output / f"{label}.pt")
    model.load_state_dict(torch.load(output / f"{label}.pt", weights_only=True))
    return model.eval(), best[2], {"epochs": stats, "selected_epoch": best[1] + 1, "train_patches": len(patches)}


def fit_rf(train):
    features = temporal_features(*train["optical"], train["valid"])
    rng = np.random.default_rng(SEED)
    groups = []
    for target in (False, True):
        positions = np.flatnonzero(features.valid.ravel() & (train["target"].ravel() == target))
        groups.extend(rng.choice(positions, size=min(2000, len(positions)), replace=False))
    values = features.values.reshape(len(features.values), -1)[:, groups].T
    labels = train["target"].ravel()[groups].astype(np.uint8)
    model = RandomForestClassifier(n_estimators=200, max_depth=16, min_samples_leaf=5,
                                   class_weight="balanced_subsample", random_state=SEED, n_jobs=2)
    return model.fit(values, labels)


def load_site(root, record):
    path = resolve_under(root, record["file"])
    if sha256_file(path) != record["sha256"]:
        raise ValueError("Prepared pilot site checksum differs from the frozen manifest")
    with np.load(path, allow_pickle=False) as archive:
        return {key: archive[key] for key in archive.files}


def run_dataset(root, output, epochs):
    manifest = root / "manifest.json"
    entries = json.loads(manifest.read_text())
    records = {entry["split"]: entry for entry in entries}
    if len(entries) != 3 or set(records) != {"train", "validation", "test"}:
        raise ValueError("Expected three disjoint roles in the SpaceNet pilot")
    if len({entry["site"] for entry in entries}) != len(entries):
        raise ValueError("Site identity cannot appear in multiple splits")
    verify_disjoint(entries)
    output.mkdir(exist_ok=False, parents=True)
    torch.set_num_threads(2)
    train, validation = (load_site(root, records[split]) for split in ("train", "validation"))
    start = perf_counter()
    teacher, teacher_validation = fit_teacher(train, validation, output, epochs)
    targets = teacher_targets(teacher, train, records["train"])
    torch.manual_seed(SEED)
    initial = deepcopy(TemporalStudent().state_dict())
    distilled, b_threshold, b_validation = fit_student(train, validation, initial, targets, output, "distilled", epochs)
    independent, n_threshold, n_validation = fit_student(train, validation, initial, None, output, "no-distillation", epochs)
    rf = fit_rf(train)
    val_features = temporal_features(*validation["optical"], validation["valid"])
    a_threshold, a_validation = select_threshold(predict(rf, val_features, val_features.valid), validation)
    selection = {"rf": a_threshold, "distilled": b_threshold, "no-distillation": n_threshold}
    fit_seconds = perf_counter() - start
    (output / "selected-thresholds.json").write_text(json.dumps(selection, indent=2) + "\n")
    test = load_site(root, records["test"])
    test_features = temporal_features(*test["optical"], test["valid"])
    report = {}
    for name, scorer in (
        ("rf", lambda: predict(rf, test_features, test_features.valid)),
        ("distilled", lambda: student_scores(distilled, test)),
        ("no-distillation", lambda: student_scores(independent, test)),
    ):
        start = perf_counter()
        prediction = scorer() >= selection[name]
        elapsed = perf_counter() - start
        report[name] = summarize([score_site(prediction, test["target"], test["valid"])]) | {"cpu_seconds": elapsed}
    joblib.dump(rf, output / "rf.joblib", compress=3)
    return {
        "cohort_sha256": sha256_file(manifest), "seed": SEED, "epochs": epochs, "thresholds": selection,
        "validation": {"teacher": teacher_validation, "rf": a_validation,
                       "distilled": b_validation, "no-distillation": n_validation},
        "test": report, "fit_seconds": fit_seconds,
        "artifact_hashes": {p.name: sha256_file(p) for p in output.iterdir() if p.suffix in {".pt", ".joblib"}},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--epochs", type=int, choices=range(1, 11), default=3)
    args = parser.parse_args()
    results = run_dataset(args.root, args.output, args.epochs)
    (args.output / "comparison.json").write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    main()
