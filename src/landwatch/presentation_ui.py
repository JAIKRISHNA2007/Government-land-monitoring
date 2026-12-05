"""Customer presentation mode, isolated from the scientific research application."""
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components
from shapely.geometry import shape

from landwatch.presentation import (
    METHOD,
    SOURCE,
    STATUSES,
    analysis_time,
    data_url,
    evidence_images,
    prepare,
    record_analysis,
    report,
    reviews,
    save_review,
)

ROOT = Path(__file__).resolve().parents[2] / 'local_data/presentation'
MAP = components.declare_component('landwatch_satellite',
                                   path=str(Path(__file__).parent / 'presentation_component'))


def navigate(page):
    st.session_state['presentation_page'] = page


def satellite(result, mode='map', selected=None, zoom=False, height=470, key='map'):
    observations = result['observations'] if analysis_time(ROOT, result['run_id']) else []
    view = None
    if zoom and selected:
        x0, y0, x1, y1 = shape(selected['pixels']).bounds
        size = max(110, x1-x0+60, y1-y0+60)
        view = [max(0, min(result['width']-size, (x0+x1-size)/2)),
                max(0, min(result['height']-size, (y0+y1-size)/2)), size, size]
    event = MAP(mode=mode, width=result['width'], image_height=result['height'], height=height,
                before=data_url((ROOT / 'before.png').read_bytes()),
                after=data_url((ROOT / 'after.png').read_bytes()), observations=observations,
                selected=selected['id'] if selected else None, view=view, key=key, default=None)
    if event and st.session_state.get('last_map_event_'+key) != event:
        st.session_state['last_map_event_'+key] = event
        st.session_state['selected_observation'] = event['id']
        st.session_state['pending_page'] = 'Inspections'
        st.rerun()


def choose(result, label='Detected location'):
    ids = [r['id'] for r in result['observations']]
    if not ids:
        st.info('No candidates passed this demonstration’s filters. This is not proof of no change.')
        st.stop()
    # Visually inspected teaching example, not a model-selection or accuracy claim.
    example = 'LW-6BD67019' if 'LW-6BD67019' in ids else ids[0]
    selected = st.session_state.get('selected_observation', example)
    if selected not in ids:
        selected = ids[0]
    lookup = {r['id']: r for r in result['observations']}
    oid = st.selectbox(label, ids, index=ids.index(selected),
                       format_func=lambda k: f"{k} · {lookup[k]['area_m2']:,.0f} m²")
    st.session_state['selected_observation'] = oid
    return lookup[oid]


def main():
    st.set_page_config(page_title='Landwatch · Land monitoring', page_icon='🌿', layout='wide')
    if 'pending_page' in st.session_state:
        navigate(st.session_state.pop('pending_page'))
    st.markdown('''<style>
    .block-container{padding:2rem 2.5rem 2rem;max-width:1550px}
    h1{font-size:2.25rem!important;letter-spacing:-.06rem}h2{font-size:1.4rem!important}
    h3{font-size:1.2rem!important}
    [data-testid="stSidebar"]{background:#eef2ec;border-right:1px solid #dce4da}
    [data-testid="stSidebar"] h1{font-size:2rem!important}
    [data-testid="stMetricValue"]{font-size:1.9rem}button{min-height:44px;transition:background .15s}
    [data-testid="stHeader"]{background:transparent}footer{display:none}
    @media(max-width:700px){.block-container{padding:1.5rem 1rem}h1{font-size:1.8rem!important}}
    </style>''', unsafe_allow_html=True)
    with st.sidebar:
        st.title('Landwatch')
        st.caption('LAND MONITORING WORKSPACE')
        st.selectbox('Study area', ['SpaceNet construction study'])
        page = st.radio('Workspace', ['Overview', 'Monitoring', 'Inspections', 'Reports'],
                        key='presentation_page', label_visibility='collapsed')
        st.divider()
        st.caption('HISTORICAL DEMONSTRATION')
        st.write('June 2018 → June 2019')
        st.caption('Real imagery · Experimental analysis\n\nOwnership is not verified.')
        with st.expander('Research & methods'):
            st.write(METHOD)
            st.caption('SpaceNet 7 / Planet · ~4 m imagery · CC BY-SA 4.0. Monthly mosaics; exact days unavailable.')
            st.caption('Original Amone, OSCD and model research tools remain in the separate Research launcher.')
    try:
        result = prepare(ROOT)
    except (OSError, ValueError, KeyError) as error:
        st.title('Demonstration data unavailable')
        st.error('The local imagery could not be verified. Run the documented preparation command to restore it.')
        with st.expander('Technical details'):
            st.code(str(error))
        st.stop()
    timestamp = analysis_time(ROOT, result['run_id'])
    decisions = reviews(ROOT, result['run_id'])
    pending = sum(decisions.get(r['id'], {}).get('status', STATUSES[0])
                  in STATUSES[:3] for r in result['observations'])
    if page == 'Overview':
        st.caption('OVERVIEW / HISTORICAL STUDY')
        st.title('Study area overview')
        st.write('Review visible changes, inspect the evidence and record the next step.')
        a, b, c, d = st.columns(4)
        a.metric('Study area', f"{result['area_km2']} km²")
        b.metric('Latest observation', 'Jun 2019')
        c.metric('Change candidates', result['count'] if timestamp else 'Not analyzed')
        d.metric('Pending inspections', pending if timestamp else '—')
        left, right = st.columns([3.2, 1], gap='large')
        with left:
            satellite(result, height=380)
        with right:
            st.subheader('Monitoring status')
            st.write('Historical analysis ready' if timestamp else 'Ready to analyze')
            st.caption('Offline dataset loaded. Live monitoring is not enabled.')
            st.button('Open monitoring', type='primary', width='stretch',
                      on_click=navigate, args=('Monitoring',))
            if timestamp:
                st.subheader('Review a location')
                selected = choose(result)
                st.caption(f"{selected['priority']} priority · size based")
                st.button('Inspect location', width='stretch', on_click=navigate, args=('Inspections',))
            st.divider()
            st.caption('RECENT ACTIVITY')
            st.caption(f"Analysis saved {timestamp[:10]} UTC" if timestamp else 'No analysis run yet.')
            if decisions:
                latest = max(decisions.items(), key=lambda r: r[1]['recorded_at'])
                st.caption(f"{latest[0]} · {latest[1]['status']}")
    elif page == 'Monitoring':
        st.caption('MONITORING / COMPARE OBSERVATIONS')
        st.title('See what changed')
        st.write('Compare two real observations of the same area.')
        a, b, c = st.columns([1, 1, 1.5], vertical_alignment='bottom')
        a.selectbox('Before observation', ['June 2018'])
        b.selectbox('After observation', ['June 2019'])
        if c.button('Analyze Land Changes', type='primary', width='stretch'):
            with st.spinner('Verifying imagery and comparing mapped building changes…'):
                result = prepare(ROOT)
                record_analysis(ROOT, result)
            st.success(f"{result['count']} change candidates ready for review. No ownership conclusion is made.")
            timestamp = analysis_time(ROOT, result['run_id'])
        st.caption('Monthly mosaics · Only the two verified observations are available in this offline package.')
        satellite(result, mode='compare', height=440, key='comparison')
        if timestamp:
            a, b = st.columns([3, 1], vertical_alignment='bottom')
            with a:
                choose(result, 'Select a location to inspect')
            b.button('Inspect location', type='primary', width='stretch',
                     on_click=navigate, args=('Inspections',))
        else:
            st.info('Choose Analyze Land Changes to generate the review queue.')
    elif page == 'Inspections':
        st.caption('INSPECTIONS / EVIDENCE & REVIEW')
        st.title('Inspect a detected location')
        if not timestamp:
            st.info('Run an analysis in Monitoring to create the inspection queue.')
            st.button('Open monitoring', on_click=navigate, args=('Monitoring',))
            st.stop()
        left, right = st.columns([2, 1], gap='large')
        with right:
            selected = choose(result)
            st.subheader(f"{selected['area_m2']:,.0f} m² of mapped change")
            st.caption(f"{selected['latitude']:.6f}, {selected['longitude']:.6f}")
            st.write(f"{selected['priority']} review priority · based on area")
            current = decisions.get(selected['id'], {'status': STATUSES[0], 'remarks': ''})
            with st.form('inspection_'+selected['id']):
                status = st.selectbox('Inspection status', STATUSES, index=STATUSES.index(current['status']))
                remarks = st.text_area('Officer remarks / next step', value=current['remarks'],
                                       max_chars=4000, height=130,
                                       placeholder='Record what needs checking. Mark practice entries as demo.')
                if st.form_submit_button('Save review', type='primary', width='stretch'):
                    try:
                        save_review(ROOT, result, selected['id'], status, remarks)
                        st.success('Review saved locally. It will remain after restart.')
                    except ValueError as error:
                        st.error(str(error))
            st.button('Open report', width='stretch', on_click=navigate, args=('Reports',))
            st.caption('A physical-change observation is not confirmed encroachment. Permission and ownership remain unknown.')
        with left:
            satellite(result, mode='compare', selected=selected, zoom=True, height=360,
                      key='inspection_'+selected['id'])
            st.caption('June 2018 → June 2019 · Enlarged native imagery, not super-resolution. The outline shows the same location at both dates.')
    else:
        st.caption('REPORTS / INSPECTION EVIDENCE')
        st.title('Inspection reports')
        if not timestamp:
            st.info('Reports become available after the first analysis. Open Monitoring to begin.')
            st.stop()
        selected = choose(result, 'Report for location')
        current = decisions.get(selected['id'], {'status': STATUSES[0], 'remarks': ''})
        left, right = st.columns([2, 1], gap='large')
        with left:
            images = evidence_images(ROOT, selected)
            a, b = st.columns(2)
            a.image(images[0], caption='Before · June 2018', width='stretch')
            b.image(images[1], caption='After · June 2019', width='stretch')
        with right:
            st.subheader(selected['id'])
            st.write(f"{selected['area_m2']:,.0f} m² · {current['status']}")
            st.caption(f"{selected['latitude']:.6f}, {selected['longitude']:.6f}")
            st.write(current['remarks'] or 'No review notes recorded yet.')
            st.download_button('Download inspection report',
                               report(ROOT, result, selected, current).encode('utf-8'),
                               file_name=selected['id']+'-inspection.html', mime='text/html',
                               type='primary', width='stretch')
            st.caption('Self-contained HTML with imagery. Open offline, then Print / Save as PDF.')
            st.button('Update review', on_click=navigate, args=('Inspections',))
    st.caption(SOURCE + ' · Reference-guided changes, not AI detections. No verified public-land boundaries.')


if __name__ == '__main__':
    main()
