"""Offline real-data acceptance for monthly monitoring and local officer handoff."""
import json
import shutil
import sqlite3
import tempfile
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from landwatch import monthly
from landwatch import presentation_ui as ui
from landwatch.presentation import report


def widget(app, kind, label):
    return next(item for item in getattr(app, kind) if item.label == label)


def run():
    output = Path('runs/presentation')
    with tempfile.TemporaryDirectory(prefix='landwatch-monthly-') as directory:
        root = Path(directory)
        shutil.copytree(ui.ROOT / 'source', root / 'source')
        ui.ROOT = root
        app = AppTest.from_string('from landwatch.presentation_ui import main\nmain()',
                                  default_timeout=90).run()
        assert not app.exception
        widget(app, 'button', 'Run monthly monitoring').click().run()
        assert not app.exception and app.success
        jobs = monthly.jobs(root)
        assert len(jobs) == 6 and all(j['status'] == 'Completed' for j in jobs)
        rows = monthly.inbox(root)
        assert rows and all(row['overlap_m2'] > 0 for row in rows)
        count = len(rows)
        widget(app, 'button', 'Open Panchayat inbox').click().run()
        assert not app.exception
        key = widget(app, 'selectbox', 'Review item').value
        widget(app, 'selectbox', 'Next step').set_value('Site visit planned')
        widget(app, 'date_input', 'Site visit date (if applicable)').set_value(date.today())
        widget(app, 'text_area', 'Review / field findings').set_value('AUTOMATED TEST ONLY — no real visit or submission.')
        widget(app, 'button', 'Save decision').click().run()
        assert not app.exception and app.success
        app = AppTest.from_string('from landwatch.presentation_ui import main\nmain()',
                                  default_timeout=90).run()
        widget(app, 'radio', 'Workspace').set_value('Panchayat review').run()
        assert widget(app, 'selectbox', 'Review item').value == key
        assert widget(app, 'selectbox', 'Next step').value == 'Site visit planned'
        assert len(app.get('download_button')) == 1
        current = next(c for c in monthly.inbox(root) if c['case_id'] == key)
        result = monthly.load_result(root, current['pair_id'])
        observation = next(o for o in result['observations'] if o['id'] == current['observation_id'])
        value = report(monthly.pair_root(root, current['pair_id']), result, observation, current)
        assert 'June 2018' not in value and 'July 2019' in value and 'Visit date' in value
        assert value.count('data:image/png;base64,') == 2
        (output / 'monthly-verified-report.html').write_text(value, encoding='utf-8')
        try:
            monthly.save_decision(root, key, monthly.STATUSES[3], 'test', date.today()+timedelta(days=1))
        except ValueError:
            pass
        else:
            raise AssertionError('Future completed visit was accepted')
        ui.MAP = lambda **_: {'id': observation['id'], 'nonce': 1}
        widget(app, 'radio', 'Workspace').set_value('Monitoring').run()
        assert not app.exception and widget(app, 'radio', 'Workspace').value == 'Panchayat review'
        # Rerunning the same inputs must not duplicate cases or discard decisions.
        monthly.run_monitoring(root, [s['site'] for s in monthly.catalog()['sites']])
        assert len(monthly.inbox(root)) == count
        assert monthly.history(root, key)[0]['status'] == 'Site visit planned'
        with sqlite3.connect(root / 'workflow.sqlite3') as db:
            assert db.execute('SELECT count(*) FROM events').fetchone()[0] == 1
        db.close()
        frame = monthly.catalog()['sites'][0]['frames'][0]
        (root / 'source' / frame['file']).write_bytes(b'corrupt isolated copy')
        failed = monthly.run_monitoring(root, [monthly.catalog()['sites'][0]['site']])[0]
        assert failed['status'] == 'Unavailable' and 'verification failed' in failed['error']
        evidence = {'pairs_completed': len(jobs), 'change_regions': sum(j['count'] for j in jobs),
                    'overlapping_review_items': count, 'high_priority': sum(c['priority']=='High' for c in rows),
                    'jobs': jobs, 'offline_handoff': 'passed', 'review_restart': 'passed',
                    'duplicate_prevention': 'passed', 'report_months': 'passed',
                    'future_completed_visit': 'rejected', 'corrupt_source': 'rejected',
                    'map_routing': 'passed', 'test_scope': 'isolated temporary copy; no real field visits',
                    'network': 'HTTP requests blocked throughout'}
        (output / 'monthly-acceptance.json').write_text(json.dumps(evidence, indent=2)+'\n')
        print(json.dumps({k:v for k,v in evidence.items() if k != 'jobs'}, indent=2))


if __name__ == '__main__':
    with patch('requests.sessions.Session.request', side_effect=AssertionError('Offline: HTTP forbidden')):
        run()
