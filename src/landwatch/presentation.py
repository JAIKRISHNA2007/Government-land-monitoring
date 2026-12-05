"""Isolated historical presentation service. Reference differencing, NOT model inference.

Uses published footprint additions with >=80% new area and >=100 m² ground area.
No research registry, policy, trained model or original database is modified.
"""
import base64
import html
import io
import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image, ImageDraw
from pyproj import Transformer
from rasterio.features import geometry_mask
from shapely.geometry import box, mapping, shape
from shapely.ops import transform, unary_union

VERSION = 'reference-guided-rgb-change-v2'
STATUSES = ('Pending inspection', 'Site visit planned', 'Needs further evidence',
            'Reviewed physical change', 'Dismissed after review')
SOURCE = 'SpaceNet 7 / Planet monthly mosaics and published building footprints · CC BY-SA 4.0'
METHOD = ('Reference-guided image differencing, not AI inference. New mapped building areas '
          'between June 2018 and June 2019 are screened by RGB change and ranked by size × contrast. '
          'Labels are inputs, so this demonstration is not an accuracy evaluation.')


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


@contextmanager
def connect(root):
    root.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(root / 'inspections.sqlite3', timeout=15)
    connection.executescript('''
        CREATE TABLE IF NOT EXISTS analyses (
            run_id TEXT PRIMARY KEY, analyzed_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS reviews (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL,
            observation_id TEXT NOT NULL, status TEXT NOT NULL, remarks TEXT NOT NULL,
            recorded_at TEXT NOT NULL);
    ''')
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def record_analysis(root, result):
    with connect(root) as db:
        db.execute('INSERT OR IGNORE INTO analyses VALUES (?,?)',
                   (result['run_id'], datetime.now(UTC).isoformat()))


def analysis_time(root, run_id):
    with connect(root) as db:
        row = db.execute('SELECT analyzed_at FROM analyses WHERE run_id=?', (run_id,)).fetchone()
    return row[0] if row else None


def reviews(root, run_id):
    with connect(root) as db:
        rows = db.execute('SELECT observation_id,status,remarks,recorded_at FROM reviews '
                          'WHERE run_id=? ORDER BY event_id', (run_id,)).fetchall()
    return {r[0]: {'status': r[1], 'remarks': r[2], 'recorded_at': r[3]} for r in rows}


def save_review(root, result, observation_id, status, remarks):
    if observation_id not in {r['id'] for r in result['observations']}:
        raise ValueError('Unknown observation')
    if status not in STATUSES or len(remarks) > 4000:
        raise ValueError('Invalid review')
    if not remarks.strip():
        raise ValueError('Add a brief reason or next step before saving.')
    with connect(root) as db:
        db.execute('INSERT INTO reviews(run_id,observation_id,status,remarks,recorded_at) '
                   'VALUES (?,?,?,?,?)', (result['run_id'], observation_id, status,
                                         remarks.strip(), datetime.now(UTC).isoformat()))


def additions(before, after, extent, to_metric, minimum_area=100):
    """Deterministic geometric change extraction, independent of UI or test labels."""
    existing = unary_union(before)
    candidates = []
    for footprint in after:
        if not footprint.is_valid or footprint.is_empty or not extent.covers(footprint):
            continue
        new = footprint.difference(existing)
        if new.area < footprint.area * .8:
            continue
        area = transform(to_metric, new).area
        if area >= minimum_area:
            candidates.append((new, area))
    return sorted(candidates, key=lambda r: (-r[1], r[0].wkb_hex))


def prepare(root):
    """Verify every source on each load; reuse only checksum-valid derived assets."""
    sources = json.loads((root / 'sources.json').read_text())
    pinned = json.loads((Path(__file__).resolve().parents[2] /
                         'docs/reviews/m5/cohort.json').read_text())[-1]['original_sources']
    expected = [r for r in pinned if '_06_' in r['file']]
    if sources != expected:
        raise ValueError('Presentation source manifest differs from pinned research sources')
    for source in sources:
        if digest(root / 'source' / source['file']) != source['sha256']:
            raise ValueError('Satellite source verification failed; restore the pinned file.')
    run_id = sha256((VERSION + ''.join(r['sha256'] for r in sources)).encode()).hexdigest()[:20]
    manifest = root / 'result.json'
    if manifest.exists():
        result = json.loads(manifest.read_text())
        if (result['run_id'] == run_id and all(digest(root / f) == h
                                             for f, h in result['assets'].items())):
            # result content is regenerated below if its own integrity marker fails.
            payload = dict(result)
            expected_hash = payload.pop('result_sha256', None)
            if sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest() == expected_hash:
                return result
    images = sorted((root / 'source').glob('*.tif'))
    with rasterio.open(images[0]) as a, rasterio.open(images[1]) as b:
        if (a.crs, a.transform, a.shape) != (b.crs, b.transform, b.shape):
            raise ValueError('Source image grids differ')
        if a.crs.to_epsg() != 3857 or a.count != 4 or b.count != 4:
            raise ValueError('Unexpected image CRS or band layout')
        before, after = a.read(), b.read()
        affine, bounds = a.transform, list(a.bounds)
        extent = box(*bounds)
        to_wgs = Transformer.from_crs(a.crs, 4326, always_xy=True).transform
        center = transform(to_wgs, extent.centroid)
        utm = 32600 + int((center.x + 180) // 6) + 1 if center.y >= 0 else (
            32700 + int((center.x + 180) // 6) + 1)
        to_metric = Transformer.from_crs(a.crs, utm, always_xy=True).transform
        valid = (before[3] > 0) & (after[3] > 0)
        arrays = [before[:3].transpose(1, 2, 0), after[:3].transpose(1, 2, 0)]
        for name, array in zip(('before.png', 'after.png'), arrays):
            Image.fromarray(array).save(root / name)
        pixel_w, pixel_h = a.width, a.height
    labels = sorted((root / 'source').glob('*.geojson'))
    sets = []
    for path in labels:
        value = json.loads(path.read_text())
        if '3857' not in str(value.get('crs', '')):
            raise ValueError('Footprint CRS is not explicitly EPSG:3857')
        polygons = [shape(f['geometry']) for f in value['features']]
        if any(not g.is_valid for g in polygons):
            raise ValueError('Invalid source footprint')
        sets.append(polygons)
    difference = arrays[1].astype(float) - arrays[0].astype(float)
    difference -= np.median(difference[valid], axis=0)
    contrast = np.mean(np.abs(difference), axis=2)
    observations = []
    for geometry, area in additions(*sets, extent, to_metric):
        mask = geometry_mask([mapping(geometry)], out_shape=valid.shape,
                             transform=affine, invert=True)
        if not mask.any() or not valid[mask].all():
            continue
        image_change = float(np.median(contrast[mask]))
        if image_change < 12:
            continue
        wgs = transform(to_wgs, geometry)
        point = wgs.representative_point()
        # Screen-coordinate polygons map exactly onto the source raster, no resampling.
        pixel = transform(lambda x, y, z=None: (~affine) * (x, y), geometry)
        oid = 'LW-' + sha256((run_id + geometry.wkb_hex).encode()).hexdigest()[:8].upper()
        observations.append({'id': oid, 'area_m2': round(area, 1), 'latitude': point.y,
                                 'longitude': point.x, 'geometry': mapping(wgs),
                                 'image_change': round(image_change, 3),
                                 'pixels': mapping(pixel), 'priority': 'High' if area >= 1000 else 'Standard'})
    observations.sort(key=lambda r: -(r['area_m2'] ** .5 * r['image_change']))
    result = {'run_id': run_id, 'method': METHOD, 'version': VERSION, 'source': SOURCE,
                  'site': 'L15-1203E-1203N_4815_3378_13', 'dates': ['2018-06', '2019-06'],
                  'bounds': bounds, 'width': pixel_w, 'height': pixel_h,
                  'extent': mapping(transform(to_wgs, extent)),
                  'area_km2': round(transform(to_metric, extent).area / 1e6, 2),
                  'nominal_resolution_m': 4, 'projected_pixel_spacing_m': abs(affine.a),
                  'count': len(observations), 'observations': observations,
                  'assets': {f: digest(root / f) for f in ('before.png', 'after.png')}}
    result['result_sha256'] = sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
    temp = root / 'result.tmp'
    temp.write_text(json.dumps(result, indent=2), encoding='utf-8')
    temp.replace(manifest)
    return result


def data_url(value):
    return 'data:image/png;base64,' + base64.b64encode(value).decode()


def evidence_images(root, observation):
    geom = shape(observation['pixels'])
    x0, y0, x1, y1 = geom.bounds
    cx, cy = (x0+x1)/2, (y0+y1)/2
    half = max(55, (x1-x0)/2+25, (y1-y0)/2+25)
    results = []
    for name in ('before.png', 'after.png'):
        with Image.open(root / name) as source:
            image = source.convert('RGB')
        size = min(int(half*2), image.width, image.height)
        left = max(0, min(image.width-size, int(cx-half)))
        top = max(0, min(image.height-size, int(cy-half)))
        crop = (left, top, left+size, top+size)
        draw = ImageDraw.Draw(image)
        polygons = [geom] if geom.geom_type == 'Polygon' else geom.geoms
        for poly in polygons:
            draw.line(list(poly.exterior.coords), fill='#FFD566', width=2)
        buffer = io.BytesIO()
        image.crop(crop).resize((600, 600), Image.Resampling.NEAREST).save(buffer, format='PNG')
        results.append(buffer.getvalue())
    return results


def report(root, result, observation, review):
    before, after = evidence_images(root, observation)
    e = html.escape
    return f'''<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Landwatch inspection report</title>
<style>body{{font:16px/1.6 system-ui;color:#203d32;max-width:1000px;margin:40px auto;padding:24px}}
h1{{font-size:36px;margin:0}}h2{{font-size:22px}}.eyebrow{{color:#67786f}}header{{border-bottom:3px solid #17634e;padding-bottom:24px}}
.pair{{display:flex;gap:20px}}figure{{margin:0;flex:1}}img{{width:100%}}pre{{white-space:pre-wrap;font:inherit}}
footer{{border-top:1px solid #ccd6cf;font-size:12px;margin-top:30px}}button{{padding:12px;border:0;background:#17634e;color:white;cursor:pointer}}
@media print{{button{{display:none}}body{{margin:0;padding:10px}}}}@media(max-width:600px){{.pair{{display:block}}}}</style>
<header><span class="eyebrow">LANDWATCH / HISTORICAL DEMONSTRATION</span><h1>Inspection report</h1>
<p>{e(observation['id'])} · {e(review['status'])}</p></header>
<p><b>Location</b> {observation['latitude']:.6f}, {observation['longitude']:.6f} ·
<b>Estimated added footprint</b> {observation['area_m2']:,.0f} m² · <b>Priority</b> {observation['priority']} (size based)</p>
<p>Study: {e(result['site'])} · June 2018 → June 2019 (monthly mosaics; exact acquisition days unavailable).</p>
<div class="pair"><figure><img src="{data_url(before)}"><figcaption>Before · June 2018</figcaption></figure>
<figure><img src="{data_url(after)}"><figcaption>After · June 2019</figcaption></figure></div>
<p>Yellow outline: added area in published reference footprints. Enlarged native pixels; no super-resolution.</p>
<h2>Review notes</h2><pre>{e(review.get('remarks') or 'No review has been recorded.')}</pre>
<p>Recorded: {e(review.get('recorded_at', 'Not yet recorded'))}</p>
<h2>Interpretation</h2><p>Physical-change review only. Ownership and permission are unknown.
This record does not confirm encroachment or a field inspection. Demonstration review decisions are operator-entered.</p>
<p>{e(METHOD)} Nominal source resolution: ~4 m. Area estimated in local UTM; not a cadastral survey.</p>
<footer><p>{e(SOURCE)}. <a href="https://spacenet.ai/sn7-challenge/">Source</a> ·
<a href="https://creativecommons.org/licenses/by-sa/4.0/">License</a>. Cropped imagery and computed overlays by Landwatch.</p>
<p>Run {e(result['run_id'])} · Result SHA256 {e(result['result_sha256'])}</p></footer>
<button onclick="window.print()">Print / Save as PDF</button></html>'''
