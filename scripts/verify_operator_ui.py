"""Opt-in, offline UI check against the restored Amone presentation data.

Run from the checkout: uv run --locked --offline python scripts/verify_operator_ui.py
Writes reports and a sanitized summary under ignored runs/. Does not train models.
"""
import json
from pathlib import Path

from streamlit.testing.v1 import AppTest

from landwatch import store
from landwatch.config import load_settings
from landwatch.data_cli import _study
from landwatch.hashing import sha256_file
from landwatch.operator_views import map_svg, report_html
from landwatch.showcase import build_benchmark
from landwatch.ui import _assets


def widget(app, kind, label):
    return next(item for item in getattr(app, kind) if item.label == label)


def main():
    output = Path('runs/p1-ui')
    output.mkdir(parents=True, exist_ok=True)
    settings = load_settings(Path('configs/amone.yaml'))
    root = Path(settings.data_root).resolve()
    study, aoi, grid = _study(settings)
    saved = next(row for row in store.list_runs(root)
                 if row.run.study_area_id == study.area_id and row.run.as_of.isoformat().startswith('2024-02-25'))
    assets = _assets(root, saved)
    report = report_html(study, saved, assets['before.png'], assets['after.png'],
                         map_svg(aoi, grid, assets['after.png'], saved.observations))
    (output / 'amone-report.html').write_text(report, encoding='utf-8')
    checks = {'evidence_sha256': saved.evidence_sha256,
              'report_sha256': sha256_file(output / 'amone-report.html')}
    app = AppTest.from_file(str(Path('src/landwatch/ui.py').resolve()), default_timeout=45).run()
    assert not app.exception
    print('Overview passed', flush=True)
    widget(app, 'button', 'Open monitoring').click().run()
    assert not app.exception
    widget(app, 'button', 'Run analysis').click().run()
    assert not app.exception
    widget(app, 'radio', 'Comparison view').set_value('Swipe comparison').run()
    assert not app.exception
    print('Monitoring, replay and swipe passed', flush=True)
    widget(app, 'button', 'View reports').click().run()
    assert not app.exception and len(app.get('download_button')) == 2
    widget(app, 'radio', 'Navigation').set_value('Research').run()
    assert not app.exception
    widget(app, 'selectbox', 'Research section').set_value('Model comparison').run()
    assert not app.exception
    print('Reports, readiness and frozen comparison passed', flush=True)
    widget(app, 'selectbox', 'Research section').set_value('Urban benchmark').run()
    assert not app.exception
    for site in ('rio', 'dubai'):
        widget(app, 'selectbox', 'OSCD test site').set_value(site).run()
        for overlay in ('Predictions', 'Ground truth', 'Pixel agreement'):
            widget(app, 'radio', 'Overlay').set_value(overlay).run()
            assert not app.exception
        result = build_benchmark(root, site)
        events = result.manifest['result']['events']['0.1']
        expected = (21, 390, 13) if site == 'rio' else (71, 787, 56)
        assert tuple(events[k] for k in ('tp', 'fp', 'fn')) == expected
        checks[site] = events
        print(f'{site}: all overlays and frozen counts passed', flush=True)
    checks['real_data_ui'] = 'passed'
    (output / 'verification.json').write_text(json.dumps(checks, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
