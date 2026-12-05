"""Synthetic interface fixtures only; real-data browser checks are recorded separately."""
from datetime import UTC, date, datetime
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree

import pytest
from PIL import Image
from shapely import to_wkb
from shapely.geometry import box
from streamlit.testing.v1 import AppTest
from test_research_workflow import GRID, fake_run

from landwatch import ui
from landwatch.config import Settings
from landwatch.contracts import Geometry, ResearchObservation
from landwatch.errors import InsufficientData, InvalidData
from landwatch.gis import WGS84, project
from landwatch.operator_views import (
    comparison_image,
    map_svg,
    observation_rows,
    outcome,
    replay_cutoff,
    report_html,
)


def png(color):
    out = BytesIO()
    Image.new('RGB', (3, 3), color).save(out, format='PNG')
    return out.getvalue()


@pytest.fixture
def screen(tmp_path, monkeypatch):
    saved = fake_run(tmp_path / 'data')
    study = SimpleNamespace(name='Fixture village', area_id='synthetic', source_ref='<source>',
                            authorization='test only')
    aoi = project(box(389460, 1718870, 389490, 1718900), GRID.crs, WGS84)
    settings = Settings(study_area_id='synthetic', research_aoi_path='fixture.geojson')
    monkeypatch.setattr(ui, '_choices', lambda: {study.name: (Path('fixture.yaml'), settings, study, aoi, GRID)})
    monkeypatch.setattr(ui.store, 'list_runs', lambda _: (saved,))
    assets = {'before.png': png('red'), 'after.png': png('blue'), 'shared-validity.png': png('white'),
              'manifest': {}, 'zip': b'synthetic zip'}
    monkeypatch.setattr(ui, '_assets', lambda *args: assets)
    app = AppTest.from_string('from landwatch.ui import main\nmain()', default_timeout=15)
    return app, saved, study, aoi, assets


def widget(app, kind, label):
    return next(item for item in getattr(app, kind) if item.label == label)


def test_navigation_and_calendar_replay(screen, monkeypatch):
    app, saved, *_ = screen
    app.run()
    assert not app.exception
    assert app.radio[0].options == ['Overview', 'Monitoring', 'Reports', 'Research']
    widget(app, 'button', 'Open monitoring').click().run()
    assert not app.exception
    day = date(2024, 2, 25)
    widget(app, 'date_input', 'Analyse images available by').set_value(day).run()
    seen = []
    def run(config, cutoff):
        seen.append(cutoff)
        return saved
    monkeypatch.setattr(ui.pipeline, 'run_once', run)
    widget(app, 'button', 'Run analysis').click().run()
    assert not app.exception
    assert seen == [datetime(2024, 2, 25, 6, tzinfo=UTC)]
    assert widget(app, 'date_input', 'Analyse images available by').value == day
    assert any('result uncertain' in item.value for item in app.markdown)
    widget(app, 'radio', 'Comparison view').set_value('Swipe comparison').run()
    assert not app.exception and app.slider
    widget(app, 'button', 'View reports').click().run()
    assert not app.exception
    assert len(app.get('download_button')) == 2


def test_no_data_and_failed_analysis_are_not_no_change(screen, monkeypatch):
    app, *_ = screen
    monkeypatch.setattr(ui.store, 'list_runs', lambda _: ())
    monkeypatch.setattr(ui, '_assets', lambda *args: None)
    app.run()
    widget(app, 'radio', 'Navigation').set_value('Reports').run()
    assert 'No report is available' in app.info[0].value
    widget(app, 'radio', 'Navigation').set_value('Monitoring').run()
    def fail(*args):
        raise InsufficientData('fixture missing pair')
    monkeypatch.setattr(ui.pipeline, 'run_once', fail)
    widget(app, 'button', 'Run analysis').click().run()
    assert not app.exception and 'No suitable image pair' in app.warning[0].value
    assert not app.success


def test_corrupt_evidence_fails_closed(screen, monkeypatch):
    app, *_ = screen
    def fail(*args):
        raise InvalidData('checksum mismatch')
    monkeypatch.setattr(ui, '_assets', fail)
    app.run()
    assert not app.exception
    assert 'missing or damaged' in app.error[0].value
    assert not any('No changes flagged' in item.value for item in app.markdown)
    widget(app, 'radio', 'Navigation').set_value('Reports').run()
    assert not app.get('download_button')


def test_research_missing_radar_and_disabled_verified_mode(screen):
    app, *_ = screen
    app.run()
    widget(app, 'radio', 'Navigation').set_value('Research').run()
    assert not app.exception
    table = app.table[0].value.to_string()
    assert 'Unavailable in selected evidence' in table
    assert 'Not enabled; authoritative eligibility review required' in table
    assert not any('verified' in item.label.lower() for item in app.button)


def test_synthetic_location_map_and_report(screen):
    _, saved, study, aoi, assets = screen
    shape = project(box(389470, 1718880, 389480, 1718890), GRID.crs, WGS84)
    observation = ResearchObservation(research_id='synthetic-change', study_area_id='synthetic',
        pair_id='pair-fixture', geometry=Geometry(wkb_hex=to_wkb(shape, hex=True), crs=WGS84),
        area_m2=100, score=.95)
    changed = saved.model_copy(update={'observations': (observation,),
                                       'run': saved.run.model_copy(update={'status': 'unvalidated'})})
    rows = observation_rows(changed)
    assert rows[0]['Approx. area (m²)'] == 100
    assert 'encroachment' not in str(rows)
    svg = map_svg(aoi, GRID, assets['after.png'], changed.observations, 1)
    xml = ElementTree.fromstring(svg)
    assert len(xml.findall('{http://www.w3.org/2000/svg}circle')) == 1
    assert 'data:image/png;base64' in svg and 'https://' not in svg
    report = report_html(study, changed, assets['before.png'], assets['after.png'], svg)
    assert '&lt;source&gt;' in report and '<source>' not in report
    assert saved.evidence_sha256 in report and 'not live monitoring' in report
    assert '1 change to review' == outcome(changed)[0]


def test_swipe_endpoints_preserve_actual_pixels():
    before, after = png('red'), png('blue')
    for percent, expected in ((0, (0, 0, 255)), (100, (255, 0, 0))):
        with Image.open(BytesIO(comparison_image(before, after, percent))) as image:
            assert image.getpixel((1, 1)) == expected
    assert replay_cutoff(date(2024, 2, 25)).isoformat() == '2024-02-25T06:00:00+00:00'
