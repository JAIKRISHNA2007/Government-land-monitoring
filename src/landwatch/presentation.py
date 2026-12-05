"""Isolated image-only historical presentation service and local review store."""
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
from rasterio.features import geometry_mask, shapes
from rasterio.transform import Affine
from shapely.geometry import box, mapping, shape
from shapely.ops import transform, unary_union

from landwatch.image_changes import detect

VERSION = 'image-only-texture-change-v2'
STATUSES = ('Pending inspection', 'Site visit planned', 'Needs further evidence',
            'Reviewed physical change', 'Dismissed after review')
SOURCE = 'SpaceNet 7 / Planet monthly RGB mosaics · CC BY-SA 4.0'
METHOD = ('Image-only computer vision: registration, brightness normalization, RGB difference '
          'and new texture identify possible construction. No building footprints are used. '
          'This is not U-Net inference; accuracy is not independently evaluated. '
          'Boundary overlap is a separate geometric check, not proof of encroachment.')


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


def prepare(root, rebuild=False, pair_id=None, source_root=None):
    """Verify every source on each load; reuse only checksum-valid derived assets."""
    root.mkdir(parents=True, exist_ok=True)
    project = Path(__file__).resolve().parents[2]
    if pair_id:
        catalog = json.loads((project / 'docs/data/presentation_monthly.json').read_text())
        pair = next((p for p in catalog['pairs'] if p['id'] == pair_id), None)
        if pair is None:
            raise ValueError('Unknown monthly observation pair')
        cohort = next(s for s in catalog['sites'] if s['site'] == pair['site'])
        dates = pair['dates']
        sources = [r for r in cohort['frames'] if r['month'] in dates]
    else:
        sources = [r for r in json.loads((root / 'sources.json').read_text())
                   if r['file'].endswith('.tif')]
        cohort = json.loads((project / 'docs/reviews/m5/cohort.json').read_text())[-1]
        expected = [r for r in cohort['original_sources'] if r['file'].endswith('.tif')]
        if sources != expected:
            raise ValueError('Presentation source manifest differs from pinned research sources')
        dates = ['2018-06', '2019-06']
    source_root = source_root or root / 'source'
    for source in sources:
        if digest(source_root / source['file']) != source['sha256']:
            raise ValueError('Satellite source verification failed; restore the pinned file.')
    boundary_grid = cohort['low_grid']
    version = VERSION + ('-monthly-structure-v2' if pair_id else '')
    run_id = sha256((version + json.dumps(boundary_grid, sort_keys=True) +
                     ''.join(r['sha256'] for r in sources)).encode()).hexdigest()[:20]
    manifest = root / 'result-image-only.json'
    if manifest.exists() and not rebuild:
        result = json.loads(manifest.read_text())
        if (result['run_id'] == run_id and all(digest(root / f) == h
                                             for f, h in result['assets'].items())):
            # result content is regenerated below if its own integrity marker fails.
            payload = dict(result)
            expected_hash = payload.pop('result_sha256', None)
            if sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest() == expected_hash:
                return result
    images = sorted(source_root / r['file'] for r in sources)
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
        pixel_w, pixel_h = a.width, a.height
    registered, change, score, diagnostic = detect(*arrays, valid, match_sharpness=bool(pair_id))
    for name, array in zip(('before.png', 'after.png'), (registered, arrays[1])):
        Image.fromarray(array).save(root / name)
    # Real pre-existing research tile extent. It is NOT a cadastral/public parcel.
    boundary_affine = Affine(*boundary_grid['affine'])
    west, north = boundary_affine * (0, 0)
    east, south = boundary_affine * (boundary_grid['width'], boundary_grid['height'])
    boundary_metric = box(west, south, east, north)
    boundary_projected = transform(Transformer.from_crs(boundary_grid['crs'], 3857,
                                  always_xy=True).transform, boundary_metric)
    boundary_wgs = transform(to_wgs, boundary_projected)
    boundary_pixel = transform(lambda x, y, z=None: (~affine)*(x, y), boundary_projected)
    observations = []
    for value, code in shapes(change.astype(np.uint8), mask=change, transform=affine):
        if code != 1:
            continue
        geometry = shape(value)
        metric = transform(to_metric, geometry)
        area = metric.area
        mask = geometry_mask([mapping(geometry)], out_shape=valid.shape,
                             transform=affine, invert=True)
        if area < 150 or not mask.any():
            continue
        image_change = float(np.median(score[mask]))
        overlap = metric.intersection(boundary_metric).area
        rectangle = list(metric.minimum_rotated_rectangle.exterior.coords)
        lengths = [np.linalg.norm(np.subtract(rectangle[i+1], rectangle[i])) for i in range(4)]
        elongated = max(lengths) / max(min(lengths), .001) > 6
        compact = (not elongated and metric.area / metric.convex_hull.area >= .6 and
                   4*np.pi*metric.area / metric.length**2 >= .15 and area <= 5000)
        candidate_type = 'Linear surface change' if elongated else 'Possible construction'
        priority = 'High' if overlap >= 500 and not elongated else 'Standard' if overlap > 0 else 'Context only'
        if pair_id:
            candidate_type = 'Compact structural change' if compact else 'Other surface change'
            priority = 'High' if overlap >= 300 and compact else 'Standard' if overlap > 0 else 'Context only'
        wgs = transform(to_wgs, geometry)
        point = wgs.representative_point()
        # Screen-coordinate polygons map exactly onto the source raster, no resampling.
        pixel = transform(lambda x, y, z=None: (~affine) * (x, y), geometry)
        oid = 'LW-' + sha256((run_id + geometry.wkb_hex).encode()).hexdigest()[:8].upper()
        observations.append({'id': oid, 'area_m2': round(area, 1), 'latitude': point.y,
                                 'longitude': point.x, 'geometry': mapping(wgs),
                                 'image_change': round(image_change, 3),
                                 'overlap_m2': round(overlap, 1),
                                 'overlap_fraction': round(overlap/area, 4),
                                 'candidate_type': candidate_type,
                                 'boundary_status': 'Overlaps monitored area' if overlap > 0 else 'Outside monitored area',
                                 'pixels': mapping(pixel),
                                 'priority': priority})
    observations.sort(key=lambda r: (r['overlap_m2'] <= 0,
                                    r['candidate_type'] == 'Linear surface change',
                                    -(r['area_m2'] ** .5 * r['image_change'])))
    if pair_id:
        diagnostic['priority_screening'] = {'minimum_solidity': .6, 'minimum_circularity': .15,
                                             'maximum_area_m2': 5000, 'minimum_overlap_m2': 300,
                                             'validated': False}
    result = {'run_id': run_id, 'method': METHOD, 'version': version, 'source': SOURCE,
                  'site': cohort['site'], 'dates': dates,
                  'bounds': bounds, 'width': pixel_w, 'height': pixel_h,
                  'extent': mapping(transform(to_wgs, extent)),
                  'area_km2': round(transform(to_metric, extent).area / 1e6, 2),
                  'boundary': {'name': 'Existing research monitoring extent',
                               'source': 'Original SpaceNet pilot low_grid, '+boundary_grid['crs'],
                               'geometry': mapping(boundary_wgs), 'pixels': mapping(boundary_pixel),
                               'area_km2': round(boundary_metric.area/1e6, 2),
                               'legal_status': 'Research monitoring boundary — ownership not verified'},
                  'diagnostic': diagnostic,
                  'overlap_count': sum(r['overlap_m2'] > 0 for r in observations),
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
        enlarged = image.crop(crop).resize((600, 600), Image.Resampling.NEAREST)
        draw = ImageDraw.Draw(enlarged)
        polygons = [geom] if geom.geom_type == 'Polygon' else geom.geoms
        for poly in polygons:
            points = [((x-left)*600/size, (y-top)*600/size) for x, y in poly.exterior.coords]
            draw.line(points, fill='#FFD566', width=3)
        buffer = io.BytesIO()
        enlarged.save(buffer, format='PNG')
        results.append(buffer.getvalue())
    return results


def report(root, result, observation, review):
    before, after = evidence_images(root, observation)
    e = html.escape
    dates = [datetime.strptime(d, '%Y-%m').strftime('%B %Y') for d in result.get('dates', ['2018-06', '2019-06'])]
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
<b>Image-change area</b> {observation['area_m2']:,.0f} m² · <b>Priority</b> {observation['priority']} (overlap, shape and area)</p>
<p><b>Monitored-area overlap:</b> {observation.get('overlap_m2', 0):,.0f} m².
Boundary: original research tile extent, not verified public land. Candidate: {e(observation.get('candidate_type', 'Image change'))}.</p>
<p>Study: {e(result['site'])} · {dates[0]} → {dates[1]} (monthly mosaics; exact acquisition days unavailable).</p>
<div class="pair"><figure><img src="{data_url(before)}"><figcaption>Before · {dates[0]}</figcaption></figure>
<figure><img src="{data_url(after)}"><figcaption>After · {dates[1]}</figcaption></figure></div>
<p>Yellow outline: independently computed image-change region. Enlarged native pixels; no super-resolution.
The before image is registered to the after image. No building footprints were used for detection.</p>
<h2>Review notes</h2><pre>{e(review.get('remarks') or 'No review has been recorded.')}</pre>
<p>Recorded: {e(review.get('recorded_at') or 'Not yet recorded')}</p>
<p>Visit date (operator entered): {e(str(review.get('visit_date') or 'Not recorded'))}</p>
<h2>Interpretation</h2><p>Physical-change review only. Ownership and permission are unknown.
This record does not confirm encroachment or a field inspection. Demonstration review decisions are operator-entered.</p>
<p>{e(METHOD)} This demonstration is not an accuracy evaluation. Nominal source resolution: ~4 m.
Area estimated in local UTM; not a cadastral survey. The intended final system uses Sentinel-1/2,
validated learned detection, authorized land records and field verification; those capabilities are not demonstrated here.</p>
<footer><p>{e(SOURCE)}. <a href="https://spacenet.ai/sn7-challenge/">Source</a> ·
<a href="https://creativecommons.org/licenses/by-sa/4.0/">License</a>. Cropped imagery and computed overlays by Landwatch.</p>
<p>Run {e(result['run_id'])} · Result SHA256 {e(result['result_sha256'])}</p></footer>
<button onclick="window.print()">Print / Save as PDF</button></html>'''
