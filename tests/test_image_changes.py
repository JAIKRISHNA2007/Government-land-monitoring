"""Synthetic detector behavior checks, not construction accuracy measurements."""
import numpy as np
import pytest

from landwatch.image_changes import detect


def scene():
    rng = np.random.default_rng(42)
    return rng.integers(60, 100, (128, 128, 3), dtype=np.uint8)


def test_unchanged_image_has_no_candidates():
    before = scene()
    _, mask, _, diagnostic = detect(before, before.copy(), np.ones((128, 128), bool))
    assert not mask.any()
    assert diagnostic['registration_shift_yx_pixels'] == [0, 0]


def test_added_structure_detected_without_labels_and_invalid_data_rejected():
    before = scene()
    after = before.copy()
    after[50:70, 50:70] = 220
    _, mask, score, _ = detect(before, after, np.ones((128, 128), bool))
    assert mask[45:75, 45:75].any()
    assert np.median(score[mask]) > 0
    with pytest.raises(ValueError, match='Too little'):
        detect(before, after, np.zeros((128, 128), bool))

