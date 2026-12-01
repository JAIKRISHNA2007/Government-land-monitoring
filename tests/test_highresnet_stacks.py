from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from landwatch.errors import InsufficientData


def test_revisit_selection_rejects_multiple_items_from_same_date(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from acquire_highresnet_stacks import select_revisits

    start = datetime(2018, 5, 1, tzinfo=UTC)
    full = np.ones((2, 2), dtype=bool)
    masked = np.array([[True, False], [True, True]])
    scenes = [(SimpleNamespace(id=f"S2A{i}", datetime=start + timedelta(days=i)), {}, full)
              for i in range(7)]
    duplicate = (SimpleNamespace(id="S2B", datetime=start + timedelta(hours=1)), {}, full)
    with pytest.raises(InsufficientData, match="distinct"):
        select_revisits([*scenes, duplicate], scenes[0][0], full)
    last = (SimpleNamespace(id="S2A7", datetime=start + timedelta(days=7)), {}, masked)
    selected, support = select_revisits([*scenes, duplicate, last], scenes[0][0], full)
    assert len({item.datetime.date() for item, _, _ in selected}) == 8
    np.testing.assert_array_equal(support, masked)
