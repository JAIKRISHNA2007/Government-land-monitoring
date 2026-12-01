import pytest


def test_optional_temporal_models_and_no_distillation_control():
    torch = pytest.importorskip("torch")
    pytest.importorskip("torchvision")

    from landwatch.detectors.temporal import (
        OccupancyTeacher,
        TemporalStudent,
        distillation_objective,
        masked_objective,
    )

    teacher = OccupancyTeacher(None).eval()
    student = TemporalStudent().eval()
    with torch.inference_mode():
        rgb = torch.zeros((1, 3, 64, 64))
        optical = torch.zeros((1, 5, 64, 64))
        assert teacher(rgb).shape == (1, 1, 64, 64)
        scores = student(optical, optical)
        assert scores.shape == (1, 3, 64, 64)
        target = torch.zeros_like(scores[:, 2:])
        support = torch.ones_like(target, dtype=torch.bool)
        base = distillation_objective(scores, target, support, None)
        distilled = distillation_objective(scores, target, support, torch.full_like(scores[:, :2], 0.4))
        assert distilled > base >= 0
        empty = torch.zeros_like(support)
        unknown = torch.full_like(target, float("nan"))
        assert masked_objective(scores[:, 2:], unknown, empty) == 0


def test_expanded_hysteresis_respects_sensor_nodata(monkeypatch):
    from pathlib import Path

    import numpy as np

    pytest.importorskip("torch")
    pytest.importorskip("torchvision")
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from train_spacenet7_expanded import postprocess

    scores = np.array([[0.90, 0.76, 0.84, 0.76, 0.76]])
    valid = np.array([[True, True, False, True, True]])
    np.testing.assert_array_equal(
        postprocess(scores, valid, threshold=0.8, minimum=2, hysteresis=0.05),
        np.array([[True, True, False, False, False]]),
    )
    np.testing.assert_array_equal(
        postprocess(scores, valid, threshold=0.8, minimum=1, hysteresis=0.),
        np.array([[True, False, False, False, False]]),
    )
