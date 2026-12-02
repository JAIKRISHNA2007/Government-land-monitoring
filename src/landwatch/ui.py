"""Local Streamlit view for the offline Landwatch research workflow."""

import json
from datetime import UTC, datetime
from pathlib import Path
from zipfile import ZipFile

import streamlit as st

from landwatch import pipeline, store
from landwatch.config import load_settings
from landwatch.data_cli import _study
from landwatch.errors import LandwatchError
from landwatch.evidence import WATERMARK
from landwatch.paths import resolve_under
from landwatch.showcase import AGREEMENT_COLORS, SITE_NAMES, build_benchmark, comparison_rows


def main() -> None:
    st.set_page_config(page_title="Landwatch Research", layout="wide")
    st.title("Landwatch Research")
    st.caption(WATERMARK)
    view = st.sidebar.radio("Demonstration", ("Amone monitoring", "Held-out benchmark", "Model comparison"))
    if view == "Held-out benchmark":
        _benchmark_view()
    elif view == "Model comparison":
        _comparison_view()
    else:
        _amone_view()


def _amone_view() -> None:
    st.subheader("Amone satellite monitoring")
    choices = {}
    for path in sorted(Path("configs").glob("*.yaml")):
        try:
            settings = load_settings(path)
            if settings.mode == "research" and settings.research_aoi_path:
                study, _, _ = _study(settings)
                choices[study.name] = (path, study.area_id, settings.data_root)
        except LandwatchError:
            continue
    if not choices:
        st.warning("No research areas are configured in this checkout.")
        return
    picked = st.sidebar.selectbox("Research area", tuple(choices))
    config, area_id, relative_root = choices[picked]
    if "replay_time_utc" not in st.session_state:
        st.session_state.replay_time_utc = datetime.now(UTC).isoformat(timespec="seconds")
    label = st.sidebar.text_input("Replay time (UTC)", key="replay_time_utc")
    if st.sidebar.button("Run offline replay", type="primary"):
        try:
            result = pipeline.run_once(config, pipeline.parse_as_of(label))
            st.success(f"Saved run {result.run.run_id[:16]}")
        except LandwatchError as exc:
            st.warning(str(exc))
    root = resolve_under(Path.cwd(), relative_root)
    try:
        records = [saved for saved in store.list_runs(root) if saved.run.study_area_id == area_id]
        if not records:
            st.info("Restore a qualified optical pair and train Method A before replaying.")
            return
        selected = st.sidebar.selectbox(
            "Saved replay", range(len(records)),
            format_func=lambda index: (
                f"{records[index].run.before_at.date()} → {records[index].run.after_at.date()} "
                f"({records[index].run.scan_kind})"
            ),
        )
        saved = records[selected]
        evidence = store.evidence_file(root, saved)
    except LandwatchError as exc:
        st.error(str(exc))
        return
    run = saved.run
    metrics = st.columns(3)
    metrics[0].metric("Shared usable coverage", f"{run.valid_pixels / run.region_pixels:.1%}")
    metrics[1].metric("Registration residual", f"{run.registration_residual_m:.2f} m")
    metrics[2].metric("Experimental observations", len(saved.observations))
    if run.status == "abstained":
        st.info("The run abstained. The model found no observations above its threshold. Local change remains unverified.")
    else:
        st.info("These observations require independent research review.")
    if not run.validation_precision_gate:
        st.warning("Method A missed the provisional benchmark event precision threshold.")
    comparisons, map_tab, status_tab = st.tabs(("Imagery", "Research map", "Run details"))
    with ZipFile(evidence) as archive:
        with comparisons:
            before, after = st.columns(2)
            before.image(archive.read("before.png"), caption=str(run.before_at.date()), width="stretch")
            after.image(archive.read("after.png"), caption=str(run.after_at.date()), width="stretch")
            if st.checkbox("Show the shared validity mask"):
                st.image(archive.read("shared-validity.png"), caption="White pixels are usable on both dates.")
            if "radar-before-vv.png" in archive.namelist():
                radar = json.loads(archive.read("manifest.json"))["radar"]
                radar_pair = radar["pair"]
                st.subheader("Sentinel-1 VV")
                st.caption(f"Relative orbit {radar['relative_orbit']} · "
                           f"{radar_pair['coverage']:.1%} shared radar coverage · −25 to 0 dB")
                for side, column in zip(("before", "after"), st.columns(2), strict=True):
                    column.image(archive.read(f"radar-{side}-vv.png"),
                                 caption=radar_pair[f"{side}_dates"][0][:10], width="stretch")
        with map_tab:
            st.image(archive.read("map.png"), caption="Research area in teal and optical tile in dashed blue.")
        with status_tab:
            st.write(f"{run.scan_kind.title()} scan · {run.scored_pixels:,} scored pixels · 10 m grid")
            st.write(f"Uncalibrated RF score threshold {run.threshold:.2f}")
            for warning in run.warnings:
                st.caption(warning)
            st.code(run.run_id, language=None)
    st.download_button("Download evidence ZIP", evidence.read_bytes(), f"{run.run_id}.zip",
                       "application/zip", on_click="ignore")


def _benchmark_view() -> None:
    st.subheader("Held-out urban benchmark")
    st.caption("OSCD · Sentinel-2 L1C · Independent change labels from Caye Daudt et al.")
    site = st.sidebar.selectbox("OSCD test site", tuple(SITE_NAMES), format_func=SITE_NAMES.__getitem__, index=1)
    try:
        settings = load_settings(Path("configs/amone.yaml"))
        result = build_benchmark(resolve_under(Path.cwd(), settings.data_root), site)
    except LandwatchError as exc:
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
