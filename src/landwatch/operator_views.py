"""Read-only presentation helpers; never infer legal status from imagery."""

import base64
from datetime import UTC, datetime, time
from html import escape
from io import BytesIO

from PIL import Image
from shapely import from_wkb

from landwatch.gis import WGS84, grid_polygon, project


def replay_cutoff(day, clock=time(6)):
    """A friendly calendar date maps to an explicit UTC historical clock."""
    return datetime.combine(day, clock, tzinfo=UTC)


def outcome(saved):
    if saved is None:
        return "No analysis yet", "Run a historical analysis to compare the available satellite images."
    if saved.run.status == "abstained":
        return (
            "No changes flagged · result uncertain",
            ("No changes were flagged, but this does not prove the land is unchanged. "
             "Check independently before taking action."),
        )
    return (
        f"{len(saved.observations)} {'change' if len(saved.observations) == 1 else 'changes'} to review",
        "Possible physical changes need an on-site check. They are not findings of encroachment.",
    )


def observation_rows(saved):
    rows = []
    for index, item in enumerate(saved.observations, 1):
        geometry = project(from_wkb(bytes.fromhex(item.geometry.wkb_hex)), item.geometry.crs, WGS84)
        point = geometry.representative_point()
        rows.append({
            "Location": f"Change {index}", "Latitude": round(point.y, 6),
            "Longitude": round(point.x, 6), "Approx. area (m²)": round(item.area_m2, 1),
            "Review": "Independent check needed",
        })
    return rows


def map_svg(aoi, grid, after_png=None, observations=(), selected=None):
    """Offline map in the actual projected grid; satellite image is georeferenced."""
    region = project(aoi, WGS84, grid.crs)
    tile = grid_polygon(grid)
    xmin, ymin, xmax, ymax = region.union(tile).bounds
    width, height = 960, 520
    scale = min((width - 100) / (xmax - xmin), (height - 70) / (ymax - ymin))
    ox = (width - (xmax - xmin) * scale) / 2
    oy = (height - (ymax - ymin) * scale) / 2

    def xy(x, y):
        return ox + (x - xmin) * scale, height - oy - (y - ymin) * scale

    def path(geometry):
        chunks = []
        for polygon in getattr(geometry, "geoms", (geometry,)):
            for ring in (polygon.exterior, *polygon.interiors):
                points = [xy(x, y) for x, y in ring.coords]
                chunks.append("M" + " L".join(f"{x:.2f},{y:.2f}" for x, y in points) + " Z")
        return " ".join(chunks)

    parts = [(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
             'role="img" aria-label="Research village outline, satellite coverage and any recorded changes">'),
             '<rect width="960" height="520" fill="#e9eee8"/>',
             f'<path d="{path(region)}" fill="#dbe4d8" fill-rule="evenodd"/>']
    tx0, ty0, tx1, ty1 = tile.bounds
    x, y = xy(tx0, ty1)
    tw, th = (tx1 - tx0) * scale, (ty1 - ty0) * scale
    if after_png:
        encoded = base64.b64encode(after_png).decode()
        parts.append(f'<image href="data:image/png;base64,{encoded}" x="{x}" y="{y}" '
                     f'width="{tw}" height="{th}" preserveAspectRatio="none"/>')
    parts.extend([
        (f'<rect x="{x}" y="{y}" width="{tw}" height="{th}" fill="none" '
        'stroke="#64756c" stroke-width="1.5" stroke-dasharray="6 5"/>'),
        f'<path d="{path(region)}" fill="none" stroke="#16634e" stroke-width="2.5"/>',
    ])
    for index, item in enumerate(observations, 1):
        geometry = project(from_wkb(bytes.fromhex(item.geometry.wkb_hex)), item.geometry.crs, grid.crs)
        parts.append(f'<path d="{path(geometry)}" fill="#bf692d" fill-opacity="0.35" '
                     f'stroke="#9a4b16" stroke-width="{4 if selected == index else 2}"/>')
        point = geometry.representative_point()
        px, py = xy(point.x, point.y)
        parts.append(f'<circle cx="{px}" cy="{py}" r="11" fill="#853e13"/>'
                     f'<text x="{px}" y="{py + 4}" text-anchor="middle" fill="white" '
                     f'font-size="12" font-family="sans-serif">{index}</text>')
    parts.append('<text x="924" y="30" fill="#345447" font-size="13" '
                 'font-family="sans-serif" text-anchor="middle">N ↑</text></svg>')
    return "".join(parts)


def comparison_image(before, after, percent):
    """Reveal actual aligned images without inventing pixels or a different stretch."""
    with Image.open(BytesIO(before)) as left, Image.open(BytesIO(after)) as right:
        result = right.convert("RGB")
        split = round(result.width * percent / 100)
        result.paste(left.convert("RGB").crop((0, 0, split, result.height)), (0, 0))
        output = BytesIO()
        result.save(output, format="PNG")
    return output.getvalue()


def report_html(study, saved, before, after, map_image):
    title, explanation = outcome(saved)
    run = saved.run
    images = "".join(
        f'<figure><img alt="{label} satellite image" src="data:image/png;base64,'
        f'{base64.b64encode(data).decode()}"><figcaption>{label} · {stamp:%d %b %Y}</figcaption></figure>'
        for label, stamp, data in (("Before", run.before_at, before), ("After", run.after_at, after))
    )
    rows = observation_rows(saved)
    locations = "".join(
        f'<li>{escape(row["Location"])} — {row["Latitude"]}, {row["Longitude"]}; '
        f'{row["Approx. area (m²)"]} m²; independent check needed.</li>' for row in rows
    ) or '<li>No locations flagged. This is not proof of no change.</li>'
    return f'''<!doctype html><html lang="en"><meta charset="utf-8">
<title>Landwatch — {escape(study.name)} report</title>
<style>body{{font:16px/1.6 Arial,sans-serif;color:#203b31;max-width:960px;margin:40px auto;padding:24px}}
h1{{font-size:32px}}h2{{font-size:22px}}.images{{display:flex;gap:24px}}figure{{margin:0;flex:1}}
img{{width:100%}}svg{{width:100%}}small{{overflow-wrap:anywhere}}@media print{{body{{margin:0;padding:0}}}}</style>
<h1>Landwatch</h1><p>{escape(study.name)} · Historical research report</p>
<h2>{escape(title)}</h2><p>{escape(explanation)}</p>
<p>Images: {run.before_at:%d %b %Y} to {run.after_at:%d %b %Y}. Analysis recorded: {run.finished_at:%d %b %Y}.
Historical cutoff: {run.as_of.isoformat()}. This report is not live monitoring.</p>
{map_image}<p>Green: research village outline. Dashed: image coverage. Amber: changes for review, if present.
The outline is not a public-land boundary.</p><div class="images">{images}</div>
<h2>Locations for review</h2><ul>{locations}</ul>
<h2>Limitations</h2><p>Land ownership and permissions are not verified. The experimental model has not
met the required accuracy standard. No legal or enforcement conclusion can be drawn from this report.
Satellite images cannot reliably show every small change; cloudy or missing areas are not assessed.</p>
<p>Contains modified Copernicus Sentinel data {run.before_at.year}, {run.after_at.year}.
Village outline: {escape(study.source_ref)}. Licence: {escape(study.authorization)}.</p>
<h2>Evidence reference</h2><small>Run: {escape(run.run_id)}<br>Evidence ZIP SHA-256:
{saved.evidence_sha256}</small><p>Keep the evidence ZIP with this report. Open this HTML file in a browser
and use Print to save a PDF if needed.</p></html>'''
