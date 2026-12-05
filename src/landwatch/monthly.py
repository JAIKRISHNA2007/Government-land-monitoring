"""Monthly comparison jobs and a local Panchayat review inbox.

The two workspaces share this device only; no email or government submission.
"""
import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from time import perf_counter

from landwatch.presentation import prepare

CATALOG = Path(__file__).resolve().parents[2] / 'docs/data/presentation_monthly.json'
STATUSES = ('Awaiting review', 'Site visit planned', 'Needs more evidence',
            'Visit completed — change observed', 'Closed — no action indicated')


def catalog():
    return json.loads(CATALOG.read_text())


def month_label(value):
    return datetime.strptime(value, '%Y-%m').strftime('%b %Y')


def pair_root(root, pair_id):
    if pair_id not in {p['id'] for p in catalog()['pairs']}:
        raise ValueError('Unknown comparison')
    return root / 'comparisons' / pair_id


def load_result(root, pair_id):
    return prepare(pair_root(root, pair_id), pair_id=pair_id, source_root=root / 'source')


@contextmanager
def connect(root):
    root.mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(root / 'workflow.sqlite3', timeout=15)
    db.row_factory = sqlite3.Row
    db.executescript('''
    CREATE TABLE IF NOT EXISTS jobs (
      pair_id TEXT PRIMARY KEY, run_id TEXT, status TEXT NOT NULL, processed_at TEXT NOT NULL,
      seconds REAL NOT NULL, count INTEGER NOT NULL, overlap_count INTEGER NOT NULL, error TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS cases (
      case_id TEXT PRIMARY KEY, pair_id TEXT NOT NULL, run_id TEXT NOT NULL,
      observation_id TEXT NOT NULL, raised_at TEXT NOT NULL, priority TEXT NOT NULL,
      area_m2 REAL NOT NULL, overlap_m2 REAL NOT NULL);
    CREATE TABLE IF NOT EXISTS events (
      event_id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT NOT NULL,
      status TEXT NOT NULL, remarks TEXT NOT NULL, visit_date TEXT, recorded_at TEXT NOT NULL);
    ''')
    try:
        with db:
            yield db
    finally:
        db.close()


def run_monitoring(root, site_ids, progress=None):
    """Run all adjacent pairs for selected sites; queue only intersecting regions."""
    pairs = [p for p in catalog()['pairs'] if p['site'] in site_ids]
    if not pairs:
        raise ValueError('Select at least one study area')
    summaries = []
    for index, pair in enumerate(pairs):
        started = perf_counter()
        try:
            result = prepare(pair_root(root, pair['id']), rebuild=True, pair_id=pair['id'],
                             source_root=root / 'source')
            item = {'pair_id': pair['id'], 'run_id': result['run_id'], 'status': 'Completed',
                    'count': result['count'], 'overlap_count': result['overlap_count'], 'error': ''}
        except (OSError, ValueError, KeyError) as error:
            result = None
            item = {'pair_id': pair['id'], 'run_id': None, 'status': 'Unavailable',
                    'count': 0, 'overlap_count': 0, 'error': str(error)}
        item['processed_at'] = datetime.now(UTC).isoformat()
        item['seconds'] = round(perf_counter()-started, 3)
        with connect(root) as db:
            db.execute('INSERT OR REPLACE INTO jobs VALUES (:pair_id,:run_id,:status,:processed_at,'
                       ':seconds,:count,:overlap_count,:error)', item)
            if result:
                for observation in result['observations']:
                    if observation['overlap_m2'] <= 0:
                        continue
                    key = result['run_id']+':'+observation['id']
                    db.execute('INSERT OR IGNORE INTO cases VALUES (?,?,?,?,?,?,?,?)',
                               (key, pair['id'], result['run_id'], observation['id'],
                                item['processed_at'], observation['priority'],
                                observation['area_m2'], observation['overlap_m2']))
        summaries.append(item)
        if progress:
            progress(index+1, len(pairs), pair, item)
    return summaries


def jobs(root):
    with connect(root) as db:
        return [dict(row) for row in db.execute('SELECT * FROM jobs ORDER BY pair_id')]


def inbox(root):
    with connect(root) as db:
        rows = [dict(row) for row in db.execute('''
        SELECT c.*, e.status, e.remarks, e.visit_date, e.recorded_at FROM cases c
        JOIN jobs j ON j.pair_id=c.pair_id AND j.run_id=c.run_id AND j.status='Completed'
        LEFT JOIN events e ON e.event_id=(SELECT max(event_id) FROM events WHERE case_id=c.case_id)
        ORDER BY CASE c.priority WHEN 'High' THEN 0 ELSE 1 END, c.overlap_m2 DESC, c.case_id
        ''')]
    for row in rows:
        row['status'] = row['status'] or STATUSES[0]
        row['remarks'] = row['remarks'] or ''
    return rows


def save_decision(root, case_id, status, remarks, visit_date=None):
    if status not in STATUSES or not remarks.strip() or len(remarks) > 4000:
        raise ValueError('Choose a valid next step and add a short review note.')
    if status in (STATUSES[1], STATUSES[3]) and not visit_date:
        raise ValueError('Choose a date for the planned or completed visit.')
    if visit_date:
        visit_date = date.fromisoformat(str(visit_date))
        if status == STATUSES[3] and visit_date > date.today():
            raise ValueError('A completed visit cannot be dated in the future.')
    with connect(root) as db:
        if not db.execute('SELECT 1 FROM cases WHERE case_id=?', (case_id,)).fetchone():
            raise ValueError('Unknown review record')
        db.execute('INSERT INTO events(case_id,status,remarks,visit_date,recorded_at) VALUES (?,?,?,?,?)',
                   (case_id, status, remarks.strip(), str(visit_date) if visit_date else None,
                    datetime.now(UTC).isoformat()))


def history(root, case_id):
    with connect(root) as db:
        return [dict(row) for row in db.execute('SELECT * FROM events WHERE case_id=? ORDER BY event_id', (case_id,))]
