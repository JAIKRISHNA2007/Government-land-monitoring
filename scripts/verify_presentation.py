"""Real-data offline acceptance on an isolated copy, including restart and corruption."""
import json
import shutil
import tempfile
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from landwatch import presentation_ui as ui
from landwatch.presentation import prepare, report, reviews


def widget(app, kind, label):
    return next(item for item in getattr(app, kind) if item.label == label)


def run():
    output = Path('runs/presentation')
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='landwatch-demo-') as directory:
        root = Path(directory) / 'data'
        shutil.copytree(ui.ROOT, root, ignore=shutil.ignore_patterns('*.sqlite3'))
        ui.ROOT = root
        started = perf_counter()
        original = prepare(root)
        (root / 'result-image-only.json').unlink()
        # Detection must work with every footprint file removed.
        for label in (root / 'source').glob('*.geojson'):
            label.unlink()
        rebuilt = prepare(root)
        assert json.dumps(rebuilt, sort_keys=True) == json.dumps(original, sort_keys=True)
        elapsed = perf_counter() - started
        app = AppTest.from_string('from landwatch.presentation_ui import main\nmain()',
                                  default_timeout=30).run()
        assert not app.exception
        widget(app, 'button', 'Find changes').click().run()
        assert not app.exception and app.success
        assert not app.exception
        oid = widget(app, 'selectbox', 'Choose a location').value
        widget(app, 'selectbox', 'Next step').set_value('Site visit planned')
        widget(app, 'text_area', 'Review note').set_value('AUTOMATED DEMO TEST — no actual visit.')
        widget(app, 'button', 'Save review').click().run()
        assert not app.exception and app.success
        widget(app, 'radio', 'Workspace').set_value('Reports').run()
        assert not app.exception and len(app.get('download_button')) == 1
        saved = reviews(root, original['run_id'])[oid]
        app = AppTest.from_string('from landwatch.presentation_ui import main\nmain()',
                                  default_timeout=30).run()
        assert widget(app, 'selectbox', 'Next step').value == 'Site visit planned'
        assert widget(app, 'text_area', 'Review note').value == saved['remarks']
        # Simulate the component's documented return contract to test callback navigation.
        ui.MAP = lambda **_: {'id': oid, 'nonce': 1}
        widget(app, 'radio', 'Workspace').set_value('Area map').run()
        assert not app.exception
        assert widget(app, 'radio', 'Workspace').value == 'Compare & review'
        chosen = next(r for r in original['observations'] if r['id'] == oid)
        (output / 'verified-inspection.html').write_text(report(root, original, chosen, saved), encoding='utf-8')
        source = next((root / 'source').glob('*.tif'))
        source.write_bytes(b'corrupt test copy')
        try:
            prepare(root)
        except ValueError:
            pass
        else:
            raise AssertionError('Corrupted source was accepted')
        evidence = {'run_id': original['run_id'], 'count': original['count'],
                    'result_sha256': original['result_sha256'], 'rebuild_seconds': round(elapsed, 3),
                    'fresh_rebuild_equal': True, 'ui_journey': 'passed', 'restart': 'passed',
                    'corrupt_source': 'rejected', 'map_callback_navigation': 'passed',
                    'review_test_scope': 'isolated copy, explicitly test-only remarks',
                    'http_requests': 'blocked throughout test; no network required'}
        (output / 'acceptance.json').write_text(json.dumps(evidence, indent=2)+'\n')
        print(json.dumps(evidence, indent=2))


if __name__ == '__main__':
    with patch('requests.sessions.Session.request', side_effect=AssertionError('Offline test: HTTP forbidden')):
        run()
