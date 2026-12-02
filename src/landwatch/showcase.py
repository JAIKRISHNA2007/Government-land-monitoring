"""Present frozen benchmark results and reproduce held-out Method A predictions."""

import json
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
from PIL import Image

from landwatch.benchmark import read_dataset, read_site
from landwatch.detectors.registry import load, predict
from landwatch.errors import ArtifactUnavailable, InvalidData
from landwatch.evidence import panels
from landwatch.hashing import sha256_file
from landwatch.metrics import score_site, summarize
from landwatch.paths import resolve_under
from landwatch.screening import temporal_features

DATASET_MANIFEST = "labels/oscd-dataset.json"
SITE_NAMES = {"dubai": "Dubai, UAE", "rio": "Rio de Janeiro, Brazil"}
OSCD_SOURCE = "https://rcdaudt.github.io/oscd/"
AGREEMENT_COLORS = (
    ("Matched change", "#24bfa1"),
    ("False positive", "#ffbd61"),
    ("Missed change", "#ce9af3"),
)
COMPARISON_METHODS = (
    ("A · Random Forest", "rf-baseline"),
    ("B · Distilled student", "student-focal-distilled"),
    ("B control · No distillation", "student-focal-no-distillation"),
)


@dataclass(frozen=True)
class BenchmarkDemo:
    before_png: bytes
    after_png: bytes
    prediction_png: bytes
    truth_png: bytes
    agreement_png: bytes
    manifest: dict
    evidence_zip: bytes


def _overlay(base: bytes, layers: tuple[tuple[np.ndarray, str], ...]) -> bytes:
    with Image.open(BytesIO(base)) as image:
        pixels = np.asarray(image).copy()
    for mask, color in layers:
        rgb = np.frombuffer(bytes.fromhex(color.removeprefix("#")), dtype=np.uint8)
        pixels[mask] = np.rint(0.22 * pixels[mask] + 0.78 * rgb).astype(np.uint8)
    output = BytesIO()
    Image.fromarray(pixels).save(output, format="PNG")
    return output.getvalue()


def build_benchmark(root: Path, site_name: str) -> BenchmarkDemo:
    dataset = read_dataset(root, DATASET_MANIFEST)
    site = next((site for site in dataset.sites if site.name == site_name and site.split == "test"), None)
    if site is None:
        raise InvalidData("Choose an official held-out OSCD site")
    models = sorted(resolve_under(root, "models").glob("model-*/manifest.json"))
    if len(models) != 1:
        raise ArtifactUnavailable("Restore the presentation's verified Method A model and manifest")
    artifact, model = load(root, models[0].relative_to(root).as_posix())
    manifest_digest = sha256_file(resolve_under(root, DATASET_MANIFEST))
    if artifact.dataset_manifest_hash != manifest_digest:
        raise InvalidData("Method A and the OSCD manifest use different frozen splits")

    case = read_site(root, site)
    features = temporal_features(case.before, case.after, case.valid)
    valid = features.valid
    scores = predict(model, features, valid)
    detected = (scores >= artifact.threshold) & valid
    truth = case.change & valid
    matched = detected & truth
    falsely_detected = detected & ~truth
    missed = truth & ~detected
    stats = summarize([score_site(detected, truth, valid)])
    before, after, validity = panels(case.before, case.after, valid)
    prediction = _overlay(after, ((detected, AGREEMENT_COLORS[1][1]),))
    labels = _overlay(after, ((truth, AGREEMENT_COLORS[2][1]),))
    agreement = _overlay(
        after, tuple((mask, color) for mask, (_, color) in
                     zip((matched, falsely_detected, missed), AGREEMENT_COLORS, strict=True)),
    )
    manifest = {
        "scope": "Held-out urban research benchmark",
        "site": site.name,
        "split": site.split,
        "dates": [day.isoformat() for day in site.dates],
        "published_extent_lonlat": list(site.extent_lonlat),
        "source": OSCD_SOURCE,
        "input_product": dataset.product,
        "label_license": dataset.label_license,
        "imagery_attribution": "Contains modified Copernicus Sentinel data",
        "label_source": "Onera Satellite Change Detection Dataset, Caye Daudt et al.",
        "label_sha256": site.checksums[site.label],
        "dataset_manifest_sha256": manifest_digest,
        "model_id": artifact.model_id,
        "model_sha256": artifact.artifact_hash,
        "threshold": artifact.threshold,
        "scan": "full",
        "result": stats,
    }
    arrays = BytesIO()
    np.savez_compressed(arrays, model_score=scores, valid=valid, predicted=detected, ground_truth=truth)
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, indent=2, allow_nan=False))
        archive.writestr("before.png", before)
        archive.writestr("after.png", after)
        archive.writestr("validity.png", validity)
        archive.writestr("predictions.png", prediction)
        archive.writestr("ground-truth.png", labels)
        archive.writestr("pixel-agreement.png", agreement)
        archive.writestr("pixel-outputs.npz", arrays.getvalue())
    return BenchmarkDemo(before, after, prediction, labels, agreement, manifest, output.getvalue())


def comparison_rows(path: Path) -> list[dict]:
    """Summarize published expanded-cohort checkpoints with one shared event rule."""
    try:
        comparison = json.loads(path.read_text(encoding="utf-8"))
        rows = []
        for name, key in COMPARISON_METHODS:
            events = comparison["test"][key]["events"]["0.1"]
            validation = comparison["validation"][key]["metrics"]["events"]["0.1"]
            rows.append({
                "Method": name,
                "Validation precision": validation["precision"],
                "Held-out precision": events["precision"],
                "Held-out recall": events["recall"],
                "Matched": events["tp"],
                "Predicted": events["tp"] + events["fp"],
                "Labelled": events["tp"] + events["fn"],
            })
        return rows
    except (OSError, ValueError, KeyError, TypeError):
        raise InvalidData("Could not read the frozen SpaceNet 7 comparison") from None
