"""Guided presentation workspace; scientific research remains separate."""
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
PAGES = ['Compare & review', 'Area map', 'Reports', 'Research']


def navigate(page):
    st.session_state['presentation_page'] = page


def satellite(result, mode='map', selected=None, zoom=False, height=360, key='map'):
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
                boundary=result['boundary'], selected=selected['id'] if selected else None,
                view=view, key=key, default=None)
    if event and st.session_state.get('last_map_event_'+key) != event:
        st.session_state['last_map_event_'+key] = event
        st.session_state['selected_observation'] = event['id']
        st.session_state['pending_page'] = PAGES[0]
        st.rerun()


def choose(result, label='Choose a location'):
    ids = [r['id'] for r in result['observations']]
    if not ids:
        st.info('No changes passed the review filters. This does not prove there was no change.')
        st.stop()
    # Clear visual example, not a detector threshold or accuracy claim.
    example = 'LW-2735AE3A' if 'LW-2735AE3A' in ids else ids[0]
    selected = st.session_state.get('selected_observation', example)
    if selected not in ids:
        selected = example
    lookup = {r['id']: r for r in result['observations']}
    ranks = {oid: i+1 for i, oid in enumerate(ids)}
    oid = st.selectbox(label, ids, index=ids.index(selected),
                       format_func=lambda k: f"Location {ranks[k]:02} · {lookup[k]['priority']} · {lookup[k]['area_m2']:,.0f} m²")
    st.session_state['selected_observation'] = oid
    return lookup[oid]


def download(result, selected, current):
    st.download_button('Download report', report(ROOT, result, selected, current).encode('utf-8'),
                       file_name=selected['id']+'-inspection.html', mime='text/html',
                       width='stretch')


def evidence(selected):
    before, after = evidence_images(ROOT, selected)
    a, b = st.columns(2, gap='small')
    a.markdown('**BEFORE** · June 2018')
    b.markdown('**AFTER** · June 2019')
    a.image(before, width='stretch')
    b.image(after, width='stretch')


def main():
    st.set_page_config(page_title='Landwatch · Compare & review', page_icon='🌿', layout='wide')
    if 'pending_page' in st.session_state:
        navigate(st.session_state.pop('pending_page'))
    if st.session_state.get('presentation_page') not in PAGES:
        navigate(PAGES[0])
    st.markdown('''<style>
    .block-container{padding:1.2rem 2.5rem 1.5rem;max-width:1440px}
    [data-testid="stHeader"]{height:0;background:transparent}footer{display:none}
    h1{padding:.25rem 0 .5rem!important;font-size:1.9rem!important;letter-spacing:-.05rem;margin:0!important}
    h2{font-size:1.45rem!important}h3{font-size:1.15rem!important}
    [data-testid="stMetricValue"]{font-size:1.6rem}button{min-height:40px}
    [data-testid="stForm"]{padding:14px;border-color:#dae3dd}
    [data-testid="stVerticalBlock"]{gap:.65rem}
    .masthead{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #d9e2dc;padding-bottom:16px;margin-bottom:10px}
    .brand{font-size:26px;font-weight:750;color:#125744;letter-spacing:-1px}
    .tag{font-size:12px;color:#52685d;background:#e8efe9;border-radius:20px;padding:6px 12px}
    .guide{padding:10px 14px;border-left:3px solid #17634e;background:#eef4ee;font-size:14px;margin:12px 0 18px}
    @media(max-width:700px){.block-container{padding:1rem}.masthead{gap:10px}.tag{font-size:10px}}
    </style><div class="masthead"><span class="brand">◈ Landwatch</span><span class="tag">HISTORICAL DEMO · WORKS OFFLINE</span></div>''', unsafe_allow_html=True)
    page = st.radio('Workspace', PAGES, key='presentation_page', horizontal=True,
                    label_visibility='collapsed')
    try:
        result = prepare(ROOT)
    except (OSError, ValueError, KeyError) as error:
        st.error('The local imagery could not be verified. Run scripts/prepare_presentation.py to restore the pinned files.')
        with st.expander('Technical details'):
            st.code(str(error))
        st.stop()
    timestamp = analysis_time(ROOT, result['run_id'])
    decisions = reviews(ROOT, result['run_id'])
    if page == PAGES[0]:
        st.title('Find changes. Decide what needs a visit.')
        st.markdown('<div class="guide"><b>1.</b> Run the comparison &nbsp; → &nbsp; <b>2.</b> Look at the highlighted change &nbsp; → &nbsp; <b>3.</b> Save a review or download a report</div>', unsafe_allow_html=True)
        a, b, c, d = st.columns([1.4, 1, 1, 1.4], vertical_alignment='bottom')
        a.selectbox('Study area', ['SpaceNet construction study'])
        b.selectbox('Before', ['June 2018'])
        c.selectbox('After', ['June 2019'])
        if d.button('Find changes', type='primary', width='stretch'):
            with st.spinner('Comparing the images and checking the monitored boundary…'):
                result = prepare(ROOT, rebuild=True)
                record_analysis(ROOT, result)
            timestamp = analysis_time(ROOT, result['run_id'])
            st.success('Comparison complete. Choose a location below to review the evidence.')
        if not timestamp:
            st.info('Start with Find changes. Two verified satellite observations are ready on this computer.')
            satellite(result, mode='compare', key='start')
            st.stop()
        st.caption(f"{result['count']} possible changes found · {result['overlap_count']} touch the monitored area · Saved analysis available. These are review candidates, not confirmed violations.")
        left, right = st.columns([2.3, 1], gap='large')
        with right:
            selected = choose(result)
            st.subheader('Needs a closer look' if selected['overlap_m2'] else 'Outside the monitored area')
            st.write(f"**{selected['area_m2']:,.0f} m²** of image change")
            st.write(f"**{selected['overlap_fraction']:.0%} inside** the monitored boundary · {selected['priority']} priority")
            st.caption('Boundary = research monitoring area. Ownership and construction permission are unknown.')
            current = decisions.get(selected['id'], {'status': STATUSES[0], 'remarks': ''})
            with st.form('inspection_'+selected['id']):
                status = st.selectbox('Next step', STATUSES, index=STATUSES.index(current['status']))
                remarks = st.text_area('Review note', value=current['remarks'], height=80, max_chars=4000,
                                       placeholder='What should the officer check on site?')
                if st.form_submit_button('Save review', type='primary', width='stretch'):
                    try:
                        save_review(ROOT, result, selected['id'], status, remarks)
                        current = reviews(ROOT, result['run_id'])[selected['id']]
                        st.success('Review saved on this computer.')
                    except ValueError as error:
                        st.error(str(error))
            download(result, selected, current)
        with left:
            view = st.radio('Image view', ['Side by side', 'Swipe comparison'], horizontal=True,
                             label_visibility='collapsed')
            if view == 'Side by side':
                evidence(selected)
                st.caption('Yellow outline = the same automatically detected region at both dates. Look for structures appearing in the later image.')
            else:
                satellite(result, mode='compare', selected=selected, zoom=True, height=330,
                          key='inspection_'+selected['id'])
            with st.expander('Where is this change?'):
                st.write(f"Location: {selected['latitude']:.6f}, {selected['longitude']:.6f} · {selected['id']}")
                st.caption(f"{selected['overlap_m2']:,.0f} m² intersects the monitored area. Green dashed line = monitoring boundary; amber = overlapping changes.")
                satellite(result, selected=selected, height=310, key='location_map')
    elif page == 'Area map':
        st.title('Which changes touch monitored land?')
        st.write('Green is the monitoring boundary. Amber changes overlap it; gray changes sit outside.')
        a, b, c = st.columns(3)
        a.metric('Monitored area', f"{result['boundary']['area_km2']} km²")
        b.metric('Overlapping changes', result['overlap_count'] if timestamp else 'Run comparison')
        c.metric('Changes outside', result['count']-result['overlap_count'] if timestamp else '—')
        satellite(result, height=440, key='overview')
        st.caption('Select any outlined region to open its before-and-after evidence. This is not a government ownership map.')
    elif page == 'Reports':
        st.title('Take the evidence with you')
        if not timestamp:
            st.info('Run Find changes in Compare & review first.')
            st.stop()
        selected = choose(result, 'Report for location')
        current = decisions.get(selected['id'], {'status': STATUSES[0], 'remarks': ''})
        left, right = st.columns([2.3, 1], gap='large')
        with left:
            evidence(selected)
        with right:
            st.subheader(current['status'])
            st.write(current['remarks'] or 'No review note saved yet.')
            st.write(f"{selected['area_m2']:,.0f} m² changed · {selected['overlap_fraction']:.0%} inside the boundary")
            download(result, selected, current)
            st.caption('Includes images, location, overlap and review notes. Opens offline; use Print / Save as PDF for a printable copy.')
            st.button('Back to review', on_click=navigate, args=(PAGES[0],))
    else:
        st.title('What this prototype demonstrates')
        a, b = st.columns(2, gap='large')
        with a:
            st.subheader('Working today')
            st.write('Two genuine SpaceNet / Planet monthly images, approximately 4 m resolution. Independent image comparison highlights possible construction, checks a monitoring boundary and supports officer review.')
            st.write(METHOD)
            st.caption('The teacher weights were not available in the recovered package. The fallback uses existing computer-vision libraries, without training or building-footprint labels.')
        with b:
            st.subheader('Intended final system')
            st.write('Sentinel-1 radar and Sentinel-2 optical monitoring, validated learned detection, authorized government land records and field verification.')
            st.write('This historical demo does not establish live monitoring, public ownership, construction permission or confirmed encroachment. No accuracy figure is claimed.')
        with st.expander('Method details & provenance'):
            st.json(result['diagnostic'])
            st.caption(f"Run: {result['run_id']} · {result['boundary']['source']}")
            st.write('Original model evaluations and research tools are preserved in Launch Research.cmd.')
    st.caption(SOURCE + ' · Experimental image-based detection. Verify changes and ownership before acting.')


if __name__ == '__main__':
    main()
