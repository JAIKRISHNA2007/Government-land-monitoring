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


def main() -> None:
    st.set_page_config(page_title="Landwatch Research", layout="wide")
    st.title("Landwatch Research")
    st.caption(WATERMARK)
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
        st.info("Abstained. The experimental model produced no observations above its selected threshold.")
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
    st.download_button("Download evidence ZIP", evidence.read_bytes(), f"{run.run_id}.zip", "application/zip")


if __name__ == "__main__":
    main()
