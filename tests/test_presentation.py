"""Synthetic geometry and persistence fixtures; not accuracy evidence."""
import sqlite3

import pytest
from PIL import Image
from shapely.geometry import box, mapping

from landwatch.presentation import (
    STATUSES,
    additions,
    analysis_time,
    record_analysis,
    report,
    reviews,
    save_review,
)


def fixture_result():
    return {'run_id': 'synthetic-test', 'site': '<synthetic>', 'result_sha256': 'test-only',
            'observations': [{'id': 'LW-TEST', 'area_m2': 400, 'latitude': 0, 'longitude': 0,
                              'priority': 'Standard', 'pixels': mapping(box(10, 10, 30, 30))}]}


def test_geometric_additions_reject_existing_small_and_outside():
    before = [box(0, 0, 20, 20)]
    after = before + [box(30, 30, 50, 50), box(60, 60, 61, 61), box(99, 99, 110, 110)]
    found = additions(before, after, box(0, 0, 100, 100), lambda x, y: (x, y))
    assert len(found) == 1 and found[0][1] == 400
    assert found[0][0].equals(after[1])


def test_review_persistence_idempotence_and_append_only(tmp_path):
    result = fixture_result()
    assert analysis_time(tmp_path, result['run_id']) is None
    record_analysis(tmp_path, result)
    first = analysis_time(tmp_path, result['run_id'])
    record_analysis(tmp_path, result)
    assert analysis_time(tmp_path, result['run_id']) == first
    save_review(tmp_path, result, 'LW-TEST', STATUSES[1], 'Synthetic test only')
    save_review(tmp_path, result, 'LW-TEST', STATUSES[2], 'Updated synthetic test')
    assert reviews(tmp_path, result['run_id'])['LW-TEST']['status'] == STATUSES[2]
    with sqlite3.connect(tmp_path / 'inspections.sqlite3') as db:
        assert db.execute('SELECT count(*) FROM reviews').fetchone()[0] == 2
    assert reviews(tmp_path, 'different-run') == {}
    for oid, status, remarks in [('unknown', STATUSES[0], 'test'),
                                 ('LW-TEST', 'confirmed encroachment', 'test'),
                                 ('LW-TEST', STATUSES[0], '')]:
        with pytest.raises(ValueError):
            save_review(tmp_path, result, oid, status, remarks)


def test_offline_report_escapes_notes_and_embeds_evidence(tmp_path):
    for filename in ('before.png', 'after.png'):
        Image.new('RGB', (100, 100), 'gray').save(tmp_path / filename)
    result = fixture_result()
    value = report(tmp_path, result, result['observations'][0],
                   {'status': STATUSES[0], 'remarks': '<script>unsafe</script>'})
    assert value.count('data:image/png;base64,') == 2
    assert '<script>unsafe' not in value and '&lt;script&gt;' in value
    assert 'does not confirm encroachment' in value
    assert 'not an accuracy evaluation' in value
