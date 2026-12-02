from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from streamlit.testing.v1 import AppTest

from landwatch import ui
from landwatch.config import Settings


def test_replay_time_survives_reruns(tmp_path, monkeypatch):
    configs = tmp_path / "configs"
    configs.mkdir()
    (configs / "amone.yaml").touch()
    monkeypatch.chdir(tmp_path)
    settings = Settings(study_area_id="amone", research_aoi_path="areas/amone.geojson")
    monkeypatch.setattr(ui, "load_settings", lambda _: settings)
    monkeypatch.setattr(ui, "_study", lambda _: (SimpleNamespace(name="Amone", area_id="amone"), None, None))
    monkeypatch.setattr(ui.store, "list_runs", lambda _: [])

    class Clock(datetime):
        calls = 0

        @classmethod
        def now(cls, tz):
            cls.calls += 1
            return datetime(2026, 12, 2, tzinfo=tz) + timedelta(seconds=cls.calls)

    monkeypatch.setattr(ui, "datetime", Clock)
    recorded = []

    def replay(_, stamp):
        recorded.append(stamp)
        return SimpleNamespace(run=SimpleNamespace(run_id="synthetic-run"))

    monkeypatch.setattr(ui.pipeline, "run_once", replay)
    app = AppTest.from_string("from landwatch.ui import main\nmain()").run()
    expected = "2024-02-25T06:00:00Z"
    app.text_input[0].set_value(expected).run()
    app.button[0].click().run()
    assert not app.exception
    assert app.text_input[0].value == expected
    assert recorded == [datetime(2024, 2, 25, 6, tzinfo=UTC)]
