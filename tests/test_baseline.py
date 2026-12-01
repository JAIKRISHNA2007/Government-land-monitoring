from datetime import date

import numpy as np
import pytest
from PIL import Image
from pydantic import ValidationError
from sklearn.ensemble import RandomForestClassifier

from landwatch.benchmark import BANDS, Dataset, Site, read_site
from landwatch.detectors.registry import ModelArtifact, load, predict
from landwatch.errors import InvalidData
from landwatch.hashing import sha256_file
from landwatch.metrics import score_site, summarize
from landwatch.screening import screen, screen_scores, temporal_features


def source_site(root, name, split, extent):
    folder = root / name
    folder.mkdir()
    pixels = np.full((8, 8), 2000, dtype=np.uint16)
    paths = [tuple(f"{name}/{date}/{band}.tif" for band in BANDS) for date in ("before", "after")]
    label_path, preview = f"{name}/label.tif", f"{name}/cm.png"
    for path in paths[0] + paths[1]:
        (root / path).parent.mkdir(exist_ok=True)
        Image.fromarray(pixels).save(root / path)
    labels = np.ones((8, 8), dtype=np.uint8)
    labels[3:5, 3:5] = 2
    Image.fromarray(labels).save(root / label_path)
    Image.fromarray(np.where(labels == 2, 255, 0).astype(np.uint8)).save(root / preview)
    return Site(
        name=name, split=split, before=paths[0], after=paths[1],
        dates=(date(2017, 1, 1), date(2018, 1, 1)), label=label_path, preview=preview,
        extent_lonlat=extent, checksums={path: sha256_file(root / path) for path in (
            *paths[0], *paths[1], label_path, preview,
        )},
    )


def test_oscd_labels_use_official_preview_and_checksums(tmp_path):
    site = source_site(tmp_path, "testsite", "test", (0, 0, 1, 1))
    image = read_site(tmp_path, site)
    assert image.change.sum() == 4
    assert image.before[0, 0, 0] == pytest.approx(0.2)
    with Image.open(tmp_path / site.preview) as preview:
        faded = np.array(preview)
    faded[3, 3] = 160
    Image.fromarray(faded).save(tmp_path / site.preview)
    digests = site.checksums | {site.preview: sha256_file(tmp_path / site.preview)}
    edge = read_site(tmp_path, site.model_copy(update={"checksums": digests}))
    assert not edge.valid[3, 3] and edge.change[3, 3]
    Image.new("L", (8, 8)).save(tmp_path / site.preview)
    with pytest.raises(InvalidData, match="checksum"):
        read_site(tmp_path, site)
    digests = site.checksums | {site.preview: sha256_file(tmp_path / site.preview)}
    with pytest.raises(InvalidData, match="disagree"):
        read_site(tmp_path, site.model_copy(update={"checksums": digests}))


def test_geographic_overlap_across_split_is_rejected(tmp_path):
    train = source_site(tmp_path, "training", "train", (0, 0, 1, 1))
    validation = source_site(tmp_path, "validation", "validation", (0.5, 0, 2, 1))
    test = source_site(tmp_path, "testsite", "test", (3, 0, 4, 1))
    with pytest.raises(ValidationError, match="overlap"):
        Dataset(sites=(train, validation, test))


def test_model_bytes_and_layout_are_checked_before_deserializing(tmp_path):
    import sklearn

    model_id = "model-" + "a" * 64
    folder = f"models/{model_id}"
    model_path = f"{folder}/rf.joblib"
    manifest_path = f"{folder}/manifest.json"
    (tmp_path / folder).mkdir(parents=True)
    (tmp_path / model_path).write_bytes(b"not a trusted model")
    artifact = ModelArtifact(
        model_id=model_id, artifact_path=model_path, artifact_hash="b" * 64,
        dataset_manifest_hash="c" * 64, split_hash="d" * 64, threshold=0.5,
        screen_center=(0,) * 5, screen_scale=(1,) * 5, screen_threshold=1,
        validation_precision_gate=False, sklearn_version=sklearn.__version__,
        validation={}, training={},
    )
    (tmp_path / manifest_path).write_text(artifact.model_dump_json())
    with pytest.raises(InvalidData, match="checksum"):
        load(tmp_path, manifest_path)
    (tmp_path / "manifest.json").write_text(artifact.model_dump_json())
    with pytest.raises(InvalidData, match="layout"):
        load(tmp_path, "manifest.json")


def test_screen_and_full_scan_have_explicit_invalid_and_missed_pixels():
    before = np.full((4, 8, 8), 0.25, dtype=np.float32)
    after = before.copy()
    after[:, 3:5, 3:5] += 0.5
    after[:, 0, 0] = np.nan
    features = temporal_features(before, after, np.ones((8, 8), dtype=bool))
    truth = np.zeros((8, 8), dtype=bool)
    truth[3:5, 3:5] = True
    detector = RandomForestClassifier(n_estimators=12, random_state=42)
    detector.fit(features.values[:, features.valid].T, truth[features.valid].astype(int))
    scores = screen_scores(features, (0,) * 5, (0.2,) * 5)
    candidates, components = screen(scores, features.valid, 10)
    assert components == 0
    full = predict(detector, features, features.valid)
    cascade = predict(detector, features, candidates)
    assert np.isnan(full[0, 0]) and np.isnan(cascade).all()
    full_report = summarize([score_site(full >= 0.5, truth, features.valid)])
    cascade_report = summarize([score_site(cascade >= 0.5, truth, features.valid)])
    assert full_report["events"]["0.1"]["tp"] == 1
    assert cascade_report["events"]["0.1"]["fn"] == 1
    assert full_report["abstention_fraction"] == 1 / 64
