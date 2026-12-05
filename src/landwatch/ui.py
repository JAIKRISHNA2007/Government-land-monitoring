"""Landwatch: an offline, map-first interface for local research review."""

import json
from datetime import UTC, datetime, time
from html import escape
from pathlib import Path
from zipfile import BadZipFile, ZipFile

import streamlit as st

from landwatch import pipeline, store
from landwatch.benchmark import read_dataset
from landwatch.config import load_settings
from landwatch.data_cli import _study
from landwatch.errors import InsufficientData, LandwatchError
from landwatch.hashing import sha256_file
from landwatch.operator_views import (
    comparison_image,
    map_svg,
    observation_rows,
    outcome,
    replay_cutoff,
    report_html,
)
from landwatch.paths import resolve_under
from landwatch.showcase import AGREEMENT_COLORS, SITE_NAMES, build_benchmark, comparison_rows

STYLE = """
<style>
.block-container {max-width:1440px;padding:2rem 3rem 3rem;}
[data-testid="stSidebar"] {background:#eef2ec;border-right:1px solid #dce4da;}
[data-testid="stSidebar"] h1 {font-size:2rem;letter-spacing:-.08rem;margin-bottom:0;}
h1,h2,h3 {letter-spacing:-.035em;font-weight:600!important;}
h1 {font-size:2.35rem!important;} h2 {font-size:1.55rem!important;} h3 {font-size:1.15rem!important;}
[data-testid="stCaptionContainer"] {color:#5c6b61;}
[data-testid="stSidebar"] [role="radiogroup"] {gap:.35rem;}
[data-testid="stSidebar"] [role="radiogroup"] label {padding:.65rem .6rem;border-radius:8px;width:100%;}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) {background:#dce8dc;}
[data-testid="stSidebar"] [role="radiogroup"] label:hover {background:#e1e9df;}
[data-testid="stButton"] button,[data-testid="stDownloadButton"] button {min-height:44px;transition:background .16s,border-color .16s;}
[data-testid="stImage"] img {border-radius:7px;}
.lw-mode {font-size:.78rem;letter-spacing:.09em;text-transform:uppercase;color:#626f63;margin-bottom:.6rem;}
.lw-summary {border-left:3px solid #a17d45;padding:.2rem 0 .2rem 1.2rem;margin:1rem 0 1.5rem;}
.lw-summary strong {font-size:1.13rem;font-weight:600;}
.lw-summary p {color:#59665c;margin:.45rem 0 0;line-height:1.6;}
.lw-foot {font-size:.8rem;color:#657368;line-height:1.6;margin-top:2.5rem;}
.lw-legend {font-size:.82rem;color:#5a6b60;display:flex;gap:1.4rem;flex-wrap:wrap;margin:.4rem 0 1rem;}
.lw-legend b {color:#16634e;} .lw-legend .amber {color:#9a4b16;}
@media (max-width:700px) {.block-container{padding:1.2rem 1rem 2rem;}h1{font-size:1.9rem!important;}}
</style>
"""


def _navigate(page):
    st.session_state.page = page


def _choices():
    choices = {}
    for path in sorted(Path("configs").glob("*.yaml")):
        try:
            settings = load_settings(path)
            if settings.mode == "research" and settings.execution == "replay" and settings.research_aoi_path:
                study, aoi, grid = _study(settings)
                choices[study.name] = (path, settings, study, aoi, grid)
        except (LandwatchError, OSError):
            continue
    return choices


def _summary(saved):
    title, description = outcome(saved)
    st.markdown(f'<div class="lw-summary"><strong>{escape(title)}</strong>'
                f'<p>{escape(description)}</p></div>', unsafe_allow_html=True)


def _map(aoi, grid, assets=None, saved=None, selected=None):
    image = map_svg(aoi, grid, assets.get("after.png") if assets else None,
                    saved.observations if saved else (), selected)
    st.image(image, width="stretch")
    extent = "Image coverage" if assets else "Configured analysis extent (no image loaded)"
    st.markdown('<div class="lw-legend"><span><b>━</b> Village outline</span>'
                f'<span>┄ {extent}</span><span><b class="amber">━</b> Change for review, if present</span>'
                '</div>', unsafe_allow_html=True)
    st.caption("Research outline only · Not a public-land boundary. Blank areas have no image coverage.")
    if assets:
        st.caption("Contains modified Copernicus Sentinel data · Village outline: DataMeet, ODbL.")
    return image


def _assets(root, saved):
    if saved is None:
        return None
    path = store.evidence_file(root, saved)  # Always verify the immutable bundle before display.
    with ZipFile(path) as archive:
        values = {name: archive.read(name) for name in (
            "before.png", "after.png", "shared-validity.png", "manifest.json",
        )}
        for name in ("radar-before-vv.png", "radar-after-vv.png"):
            if name in archive.namelist():
                values[name] = archive.read(name)
    values["manifest"] = json.loads(values["manifest.json"])
    values["zip"] = path.read_bytes()
    return values


def main():
    st.set_page_config(page_title="Landwatch", page_icon="🌿", layout="wide")
    st.markdown(STYLE, unsafe_allow_html=True)
    with st.sidebar:
        st.title("Landwatch")
        st.caption("Village land monitoring")
        st.divider()
        page = st.radio("Navigation", ("Overview", "Monitoring", "Reports", "Research"),
                        key="page", label_visibility="collapsed")
        st.divider()
        choices = _choices()
        if not choices:
            st.info("No villages are configured yet.")
            st.caption("A documented village outline is needed before analysis can begin.")
            return
        picked = st.selectbox("Village", tuple(choices), key="village")
        st.caption("Only villages with a configured research area are listed.")
        st.markdown('<div class="lw-foot">HISTORICAL RESEARCH<br>Saved satellite images, not live monitoring.<br>'
                    'Land ownership is not verified.</div>', unsafe_allow_html=True)
    config, settings, study, aoi, grid = choices[picked]
    root = resolve_under(Path.cwd(), settings.data_root)
    st.markdown('<div class="lw-mode">Historical research · '+escape(study.name)+'</div>',
                unsafe_allow_html=True)
    records = ()
    load_error = False
    try:
        records = tuple(row for row in store.list_runs(root) if row.run.study_area_id == study.area_id)
    except (LandwatchError, OSError) as exc:
        load_error = True
        st.session_state.diagnostic = str(exc)
        st.error("Saved analyses could not be opened. No result is being shown. See Research for details.")
    saved = records[0] if records else None
    if page in ("Monitoring", "Reports") and records:
        st.title(page)
        ids = [row.run.run_id for row in records]
        pending = st.session_state.pop("pending_result", None)
        if pending in ids:
            st.session_state.active_result = pending
        selected = st.session_state.get("active_result", ids[0])
        if selected not in ids:
            selected = ids[0]
        if page == "Reports":
            selected = st.selectbox("Saved analysis", ids, index=ids.index(selected),
                                format_func=lambda key: _run_label(next(r for r in records if r.run.run_id == key)))
        saved = next(row for row in records if row.run.run_id == selected)
    else:
        st.title("Your village at a glance" if page == "Overview" else page)
    try:
        assets = _assets(root, saved)
    except (LandwatchError, OSError, BadZipFile, KeyError, ValueError) as exc:
        assets = None
        load_error = True
        st.session_state.diagnostic = str(exc)
        st.error("The saved evidence is missing or damaged. Restore the verified backup before reviewing this result.")
    if load_error:
        saved = None
    if page == "Overview":
        st.caption("See the covered area and the latest saved analysis.")
        main_column, context = st.columns([3, 1.2], gap="large")
        with main_column:
            _map(aoi, grid, assets, saved)
        with context:
            st.subheader(study.name)
            if saved:
                st.write(f"**Images compared**\n\n{saved.run.before_at:%d %b %Y} → {saved.run.after_at:%d %b %Y}")
                st.caption(f"Analysis recorded {saved.run.finished_at:%d %b %Y}")
                _summary(saved)
            elif not load_error:
                _summary(None)
            st.button("Open monitoring", type="primary", on_click=_navigate, args=("Monitoring",),
                      width="stretch")
            st.caption("Experimental results need independent checking.")
        st.divider()
        st.subheader("Before you use these results")
        st.write("Live monitoring is not enabled. Official land records and field checks are needed "
                 "before any conclusion about land ownership or encroachment.")
    elif page == "Monitoring":
        _monitor(config, study, saved, assets, aoi, grid, load_error)
    elif page == "Reports":
        _reports(study, saved, assets, aoi, grid, load_error)
    else:
        _research(config, settings, study, saved, assets)


def _run_label(saved):
    run = saved.run
    return f"{run.before_at:%d %b %Y} → {run.after_at:%d %b %Y} · historical date {run.as_of:%d %b %Y}"


def _monitor(config, study, saved, assets, aoi, grid, load_error):
    st.caption("Compare saved satellite images. This does not fetch new imagery.")
    date_key = f"analysis_date_{study.area_id}"
    if date_key not in st.session_state:
        st.session_state[date_key] = saved.run.as_of.date() if saved else datetime.now(UTC).date()
    date_column, action = st.columns([2, 1], vertical_alignment="bottom")
    with date_column:
        day = st.date_input("Analyse images available by", key=date_key,
                            max_value=datetime.now(UTC).date(), format="DD/MM/YYYY")
    with action:
        clicked = st.button("Run analysis", type="primary", width="stretch")
    st.caption("Uses the latest suitable image pair available by the morning of this date.")
    if clicked:
        try:
            with st.spinner("Comparing the available images…"):
                result = pipeline.run_once(config, replay_cutoff(day))
            st.session_state.pop("diagnostic", None)
            st.session_state.pending_result = result.run.run_id
            st.session_state.analysis_notice = (
                f"Analysis ready: {result.run.before_at:%d %b %Y} to {result.run.after_at:%d %b %Y}. "
                "Find the saved result below or in Reports."
            )
            st.rerun()
        except InsufficientData as exc:
            st.session_state.diagnostic = str(exc)
            st.warning("No suitable image pair is available for that date. Choose a later date, "
                       "or ask the project operator to restore qualified images. No new result was produced.")
        except (LandwatchError, OSError) as exc:
            st.session_state.diagnostic = str(exc)
            st.error("Analysis could not finish. The required data or model may be unavailable. "
                     "See Research for details. No new result was produced.")
    if "analysis_notice" in st.session_state:
        st.success(st.session_state.pop("analysis_notice"))
    st.divider()
    if not saved or not assets:
        if not load_error:
            _summary(None)
            st.caption("If images or the saved model are missing, the project operator must restore the verified package.")
        return
    st.caption(f"SAVED RESULT · {saved.run.before_at:%d %b %Y} to {saved.run.after_at:%d %b %Y}")
    _summary(saved)
    st.subheader("Compare satellite images")
    layout = st.radio("Comparison view", ("Side by side", "Swipe comparison"), horizontal=True)
    if layout == "Side by side":
        for column, side, stamp in zip(st.columns(2), ("before", "after"),
                                       (saved.run.before_at, saved.run.after_at), strict=True):
            with column:
                st.markdown(f"**{side.title()} · {stamp:%d %b %Y}**")
                st.image(assets[f"{side}.png"], width="stretch")
    else:
        split = st.slider("Before image visible (%)", 0, 100, 50)
        st.image(comparison_image(assets["before.png"], assets["after.png"], split), width=650)
        st.caption(f"Left: {saved.run.before_at:%d %b %Y} · Right: {saved.run.after_at:%d %b %Y}")
    st.caption("Both images use the same colour scale. Grey areas could not be assessed. "
               "Contains modified Copernicus Sentinel data.")
    st.subheader("Locations for review")
    rows = observation_rows(saved)
    selected = None
    if rows:
        selected = st.selectbox("Select a change on the map", range(1, len(rows) + 1),
                                format_func=lambda n: f"Change {n}")
        st.dataframe(rows, hide_index=True, width="stretch")
        st.caption("Coordinates identify a point within each observed area; they are not surveyed boundaries.")
        _map(aoi, grid, assets, saved, selected)
    else:
        st.write("No locations were flagged in this analysis. This is not a confirmation of no change.")
    st.button("View reports", on_click=_navigate, args=("Reports",))


def _reports(study, saved, assets, aoi, grid, load_error):
    st.caption("Keep a readable summary and the original evidence together.")
    if not saved or not assets:
        if not load_error:
            st.info("No report is available yet. Run an analysis in Monitoring first.")
        return
    _summary(saved)
    st.subheader(f"{study.name} · {saved.run.before_at:%d %b %Y} to {saved.run.after_at:%d %b %Y}")
    summary = report_html(study, saved, assets["before.png"], assets["after.png"],
                          map_svg(aoi, grid, assets["after.png"], saved.observations))
    one, two = st.columns(2)
    one.download_button("Download report", summary, f"landwatch-{study.area_id}-{saved.run.as_of.date()}.html",
                        "text/html", icon=":material/download:", on_click="ignore", width="stretch")
    two.download_button("Download evidence ZIP", assets["zip"], f"{saved.run.run_id}.zip",
                        "application/zip", icon=":material/folder_zip:", on_click="ignore", width="stretch")
    st.caption("Report: opens offline in a browser and can be printed to PDF. "
               "Evidence ZIP: original imagery, maps and source records for independent review.")
    st.divider()
    st.write("**Research use only.** These files do not establish land ownership, permission to build, "
             "or an encroachment finding.")


def _research(config, settings, study, saved, assets):
    st.caption("Data readiness, methods and evidence for the project team.")
    section = st.selectbox("Research section", ("Data & methods", "Urban benchmark", "Model comparison"))
    if section == "Urban benchmark":
        _benchmark_view()
        return
    if section == "Model comparison":
        _comparison_view()
        return
    st.subheader("Data readiness")
    st.table([
        {"Input": "Village outline", "Status": "Research area available; ownership not verified"},
        {"Input": "Optical imagery", "Status": "Available in selected evidence" if assets else "No verified evidence loaded"},
        {"Input": "Radar imagery", "Status": "Independent context only" if assets and "radar" in assets["manifest"] else "Unavailable in selected evidence; not evidence of no change"},
        {"Input": "Verified public parcels", "Status": "Not enabled; authoritative eligibility review required"},
        {"Input": "Approvals and field checks", "Status": "Not established by this research replay"},
    ])
    st.write("**Why live and verified monitoring are unavailable**")
    st.write("This version replays archived images. Official parcel boundaries, current public-land "
             "classification, survey accuracy and independent field evidence must be verified first. "
             "The village outline cannot substitute for those records.")
    with st.expander("Records to request from the responsible office"):
        st.markdown("- Village and survey / subdivision identifiers\n"
                    "- Official parcel geometry, coordinate system and survey accuracy\n"
                    "- Current land classification, record date and authority reference\n"
                    "- Public asset records and data-use permission\n"
                    "- Approved works: location, activity, dates and official reference\n"
                    "- Independently dated field observations")
    with st.expander("Source and technical details"):
        st.write(f"Village outline source: {study.source_ref}")
        st.write(f"Licence / authorisation: {study.authorization}")
        st.write("The existing Amone cadastral reference is quarantined: its source coordinate "
                 "system is undeclared. It is not shown as public land.")
        if assets and saved:
            run = saved.run
            st.write(f"Optical usable coverage: {run.valid_pixels / run.region_pixels:.2%}; "
                     f"alignment residual: {run.registration_residual_m:.2f} m.")
            st.write(f"{run.scan_kind.title()} scan; {run.scored_pixels:,} scored pixels; "
                     f"uncalibrated score threshold {run.threshold:.2f}.")
            st.write(f"Exact saved UTC cutoff: {run.as_of.isoformat()}")
            st.image(assets["shared-validity.png"], caption="White pixels were usable on both optical dates.", width=400)
            if "radar" in assets["manifest"]:
                pair = assets["manifest"]["radar"]["pair"]
                st.write(f"Radar usable coverage: {pair['coverage']:.2%}. Radar has not been fused into the detector.")
                for side, column in zip(("before", "after"), st.columns(2), strict=True):
                    column.image(assets[f"radar-{side}-vv.png"],
                                 caption=f"Sentinel-1 VV · {pair[f'{side}_dates'][0][:10]}", width="stretch")
            st.json(assets["manifest"])
            st.code(saved.evidence_sha256, language=None)
    st.subheader("Research limitations")
    st.write("The experimental detector has not met the required accuracy standard. "
             "A blank result does not prove that no change occurred. "
             "Precision measures how many flagged events matched the labels; recall measures "
             "how many labelled events were found. Local accuracy remains unverified.")
    with st.expander("Advanced replay and diagnostics"):
        st.caption("For exact reproduction only. The simple calendar in Monitoring uses 06:00 UTC.")
        day = st.date_input("Advanced replay date", value=saved.run.as_of.date() if saved else datetime.now(UTC).date())
        clock = st.time_input("UTC time", value=time(6))
        if st.button("Run exact historical replay"):
            try:
                result = pipeline.run_once(config, replay_cutoff(day, clock))
                st.session_state.pending_result = result.run.run_id
                st.success("Replay saved. Open Reports to inspect its evidence.")
            except (LandwatchError, OSError) as exc:
                st.session_state.diagnostic = str(exc)
                st.error("Replay could not complete.")
        if "diagnostic" in st.session_state:
            st.code(st.session_state.diagnostic, language=None)
        st.caption("No background polling or automatic live acquisition is enabled.")


@st.cache_data(show_spinner=False, max_entries=4)
def _cached_benchmark(root: str, site: str, fingerprint: tuple):
    return build_benchmark(Path(root), site)


def _benchmark_view() -> None:
    st.subheader("Held-out urban benchmark")
    st.caption("OSCD · Sentinel-2 L1C · Independent change labels from Caye Daudt et al.")
    site = st.selectbox("OSCD test site", tuple(SITE_NAMES), format_func=SITE_NAMES.__getitem__, index=1)
    try:
        settings = load_settings(Path("configs/amone.yaml"))
        root = resolve_under(Path.cwd(), settings.data_root)
        dataset = read_dataset(root, "labels/oscd-dataset.json")
        record = next(row for row in dataset.sites if row.name == site)
        paths = [resolve_under(root, name) for name in record.checksums]
        paths += list((root / "models").glob("model-*/*"))
        paths.append(root / "labels/oscd-dataset.json")
        fingerprint = tuple((str(path), sha256_file(path)) for path in sorted(paths) if path.is_file())
        result = _cached_benchmark(str(root), site, fingerprint)
    except (LandwatchError, OSError) as exc:
        st.warning(str(exc))
        return
    record = result.manifest
    stats = record["result"]
    events = stats["events"]["0.1"]
    metrics = st.columns(4)
    metrics[0].metric("Matched events", f"{events['tp']} / {events['tp'] + events['fn']}")
    metrics[1].metric("False positive events", events["fp"])
    metrics[2].metric("Event precision", f"{events['precision']:.1%}")
    metrics[3].metric("Event recall", f"{events['recall']:.1%}")
    st.caption(f"Method A full scan at the frozen {record['threshold']:.2f} score threshold. "
               "Events match at intersection over union ≥ 0.10.")
    selected = st.radio("Overlay", ("Pixel agreement", "Predictions", "Ground truth"), horizontal=True)
    overlays = {"Pixel agreement": result.agreement_png, "Predictions": result.prediction_png,
                "Ground truth": result.truth_png}
    before, after, overlay = st.columns(3)
    before.image(result.before_png, caption=f"Before · {record['dates'][0]}", width="stretch")
    after.image(result.after_png, caption=f"After · {record['dates'][1]}", width="stretch")
    overlay.image(overlays[selected], caption=f"{selected} on the after image", width="stretch")
    if selected == "Pixel agreement":
        legend = st.columns(3)
        for column, (name, color), key in zip(legend, AGREEMENT_COLORS, ("tp", "fp", "fn"), strict=True):
            column.markdown(f'<span style="color:{color}">■</span> **{name}**  '
                            f'{stats["pixel"][key]:,} pixels', unsafe_allow_html=True)
    elif selected == "Predictions":
        st.caption("Amber marks pixels above the frozen research score threshold.")
    else:
        st.caption("Purple marks change pixels in the published independent OSCD labels.")
    st.caption("OSCD measures urban physical change. Local Amone accuracy and land status remain unverified.")
    st.download_button("Download benchmark evidence", result.evidence_zip,
                       f"oscd-{site}-evidence.zip", "application/zip", on_click="ignore")
    with st.expander("Source and model provenance"):
        st.json({key: value for key, value in record.items() if key != "result"})


def _comparison_view() -> None:
    st.subheader("Model comparison on SpaceNet 7")
    st.caption("Frozen expanded cohort · two held-out sites · 68 labelled events · event IoU ≥ 0.10")
    source = Path("docs/reviews/m5-expanded/comparison.json")
    try:
        rows = comparison_rows(source)
    except LandwatchError as exc:
        st.warning(str(exc))
        return
    display = [{key: (f"{value:.1%}" if isinstance(value, float) else value) for key, value in row.items()}
               for row in rows]
    st.dataframe(display, hide_index=True, width="stretch")
    st.info("All three methods fell below 50% precision on these held-out sites. "
            "Method C remains unevaluated for detection after the radiometry checks failed.")
    st.caption("The comparison uses SpaceNet building-footprint labels. The separate OSCD view uses urban-change labels.")
    st.download_button("Download frozen comparison", source.read_bytes(), "spacenet7-comparison.json",
                       "application/json", on_click="ignore")


if __name__ == "__main__":
    main()
