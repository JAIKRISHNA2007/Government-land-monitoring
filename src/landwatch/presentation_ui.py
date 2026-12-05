"""Two-role presentation: monthly monitoring and Panchayat inspection workflow."""
from datetime import date
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components
from shapely.geometry import shape

from landwatch import monthly
from landwatch.presentation import METHOD, SOURCE, data_url, evidence_images, report

ROOT = Path(__file__).resolve().parents[2] / 'local_data/presentation/monthly'
MAP = components.declare_component('landwatch_satellite',
                                   path=str(Path(__file__).parent / 'presentation_component'))
PAGES = ['Monitoring', 'Panchayat review']


def navigate(page):
    st.session_state['presentation_page'] = page


def satellite(result, root, selected=None, mode='map', height=340, key='map', workflow_root=None):
    view = None
    if selected and mode == 'compare':
        x0, y0, x1, y1 = shape(selected['pixels']).bounds
        size = max(110, x1-x0+60, y1-y0+60)
        view = [max(0, min(result['width']-size, (x0+x1-size)/2)),
                max(0, min(result['height']-size, (y0+y1-size)/2)), size, size]
    event = MAP(mode=mode, width=result['width'], image_height=result['height'], height=height,
                before=data_url((root / 'before.png').read_bytes()),
                after=data_url((root / 'after.png').read_bytes()), observations=result['observations'],
                dates=[monthly.month_label(d) for d in result['dates']], boundary=result['boundary'],
                selected=selected['id'] if selected else None, view=view, key=key, default=None)
    if event and st.session_state.get('last_map_event_'+key) != event:
        st.session_state['last_map_event_'+key] = event
        matches = [c for c in monthly.inbox(workflow_root or ROOT) if c['run_id'] == result['run_id']
                   and c['observation_id'] == event['id']]
        if matches:
            st.session_state['selected_case'] = matches[0]['case_id']
            st.session_state['pending_page'] = PAGES[1]
            st.session_state['reset_filters'] = True
            st.rerun()
        else:
            st.info('This change is outside the monitored area and is not in the Panchayat inbox.')


def evidence(result, root, observation):
    before, after = evidence_images(root, observation)
    a, b = st.columns(2, gap='small')
    a.markdown('**BEFORE** · '+monthly.month_label(result['dates'][0]))
    b.markdown('**AFTER** · '+monthly.month_label(result['dates'][1]))
    a.image(before, width='stretch')
    b.image(after, width='stretch')


def main(root=None, hosted=False):
    workspace = root or ROOT
    st.set_page_config(page_title='Landwatch · Monthly monitoring', page_icon='🌿', layout='wide')
    if 'pending_page' in st.session_state:
        navigate(st.session_state.pop('pending_page'))
    if st.session_state.get('presentation_page') not in PAGES:
        navigate(PAGES[0])
    st.markdown('''<style>
    .block-container{padding:1.2rem 2.4rem 1.5rem;max-width:1440px}
    [data-testid="stHeader"]{height:0;background:transparent}footer{display:none}
    h1{padding:.25rem 0 .5rem!important;font-size:1.8rem!important;letter-spacing:-.04rem}
    h2{font-size:1.3rem!important}h3{font-size:1.1rem!important}
    [data-testid="stMetricValue"]{font-size:1.5rem}button{min-height:40px}
    [data-testid="stVerticalBlock"]{gap:.65rem}
    [data-testid="stForm"]{padding:14px;border-color:#dae3dd}
    .masthead{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #d9e2dc;padding-bottom:14px;margin-bottom:8px}
    .brand{font-size:27px;font-weight:750;color:#125744;letter-spacing:-1px}
    .tag{font-size:12px;color:#52685d;background:#e8efe9;border-radius:20px;padding:6px 12px}
    @media(max-width:700px){.block-container{padding:1rem}.tag{font-size:10px}}
    </style>''', unsafe_allow_html=True)
    mode = 'ONLINE DEMO' if hosted else 'LOCAL WORKFLOW'
    st.markdown('<div class="masthead"><span class="brand">◈ Landwatch</span>'
                '<span class="tag">MONTHLY HISTORICAL DEMO · '+mode+'</span></div>',
                unsafe_allow_html=True)
    if hosted:
        st.caption('Your demo inbox is separate from other visitors. Notes last only for this '
                   'session and may reset on refresh or restart. Download reports to keep them. '
                   'Use demonstration notes only; nothing is submitted to a government office.')
    page = st.radio('Workspace', PAGES, key='presentation_page', horizontal=True,
                    label_visibility='collapsed')
    catalog = monthly.catalog()
    labels = {s['site']: s['label'] for s in catalog['sites']}
    pairs = {p['id']: p for p in catalog['pairs']}
    jobs = monthly.jobs(workspace)
    cases = monthly.inbox(workspace)
    if page == 'Monitoring':
        st.title('Compare each month. Flag changes for review.')
        left, right = st.columns([3, 1], vertical_alignment='bottom')
        sites = left.multiselect('Monitored study areas', list(labels), default=list(labels),
                                 format_func=lambda k: labels[k])
        if right.button('Run monthly monitoring', type='primary', width='stretch', disabled=not sites):
            progress = st.progress(0, text='Starting image comparisons…')

            def update(i, n, pair, job):
                progress.progress(i/n, text=f"{i}/{n} · {labels[pair['site']]} · {monthly.month_label(pair['dates'][1])} · {job['status']}")

            summaries = monthly.run_monitoring(workspace, sites, update)
            jobs, cases = monthly.jobs(workspace), monthly.inbox(workspace)
            if all(job['status'] == 'Completed' for job in summaries):
                st.success('Monitoring finished. Overlapping changes are available in your Panchayat review inbox.')
            elif any(job['status'] == 'Completed' for job in summaries):
                st.warning('Some comparisons could not finish. See Monthly processing results for the reason. '
                           'Unavailable data does not mean no change.')
            else:
                st.error('Monitoring could not complete any comparisons. See Monthly processing results for the reason. '
                         'Unavailable data does not mean no change.')
        st.caption('8 images · May–Aug 2019 · ~4 m resolution · 6 consecutive-month comparisons. Processing runs now; these are not live satellite acquisitions.')
        if jobs:
            a, b, c = st.columns(3)
            a.metric('Comparisons complete', sum(j['status'] == 'Completed' for j in jobs))
            b.metric('Priority review items', sum(c['priority'] == 'High' for c in cases))
            c.metric('Awaiting review', sum(c['status'] == monthly.STATUSES[0] for c in cases))
            with st.expander('Monthly processing results'):
                st.dataframe([{'Study area': labels[pairs[j['pair_id']]['site']],
                               'Period': ' → '.join(monthly.month_label(d) for d in pairs[j['pair_id']]['dates']),
                               'Status': j['status'], 'Change regions': j['count'],
                               'Inside boundary': j['overlap_count'], 'Seconds': j['seconds'],
                               'Issue': j['error']} for j in jobs], hide_index=True, width='stretch')
            if cases or any(j['status'] == 'Completed' for j in jobs):
                st.button('Open Panchayat inbox', type='primary', on_click=navigate, args=(PAGES[1],))
            completed = [j['pair_id'] for j in jobs if j['status'] == 'Completed']
            if completed:
                default = next((p for p in completed if pairs[p]['site'] == catalog['sites'][0]['site']
                                and pairs[p]['dates'][0] == '2019-06'), completed[0])
                pair_id = st.selectbox('View a monthly comparison', completed, index=completed.index(default),
                                     format_func=lambda p: labels[pairs[p]['site']]+' · '+' → '.join(monthly.month_label(d) for d in pairs[p]['dates']))
                try:
                    result = monthly.load_result(workspace, pair_id)
                    satellite(result, monthly.pair_root(workspace, pair_id), height=360,
                              key='monitoring_map_'+pair_id, workflow_root=workspace)
                    st.caption('Green: monitoring boundary · amber: overlapping image changes · gray: outside. Select an amber region to review it.')
                except (OSError, ValueError, KeyError) as error:
                    st.error('This comparison cannot be verified. Run monitoring to check its inputs.')
                    st.caption(str(error))
        else:
            st.info('Run monthly monitoring to compare all selected areas and create your review inbox.')
    else:
        st.title('Panchayat review inbox')
        st.caption('Review the evidence → plan a site visit → record the outcome. '+
                   ('These are temporary demo records for your session.' if hosted else
                    'Records stay on this computer; nothing has been sent to an external office.'))
        if not cases:
            st.info('No review records are available. Run monthly monitoring first. An empty inbox does not prove there is no change.')
            st.button('Open monitoring', on_click=navigate, args=(PAGES[0],))
            st.stop()
        site_options = ['All areas'] + list(labels)
        priority_options = ['All priorities', 'High', 'Standard']
        status_options = ['All statuses'] + list(monthly.STATUSES)
        if st.session_state.pop('reset_filters', False):
            st.session_state.update(review_site='All areas', review_priority='All priorities',
                                    review_status='All statuses')
        else:
            st.session_state.setdefault('review_site', site_options[1])
            st.session_state.setdefault('review_priority', priority_options[1])
            st.session_state.setdefault('review_status', status_options[0])
        with st.expander('Filter review queue'):
            a, b, c = st.columns([1.6, 1, 1])
            site = a.selectbox('Study area', site_options,
                              format_func=lambda k: labels.get(k, k), key='review_site')
            priority = b.selectbox('Priority', priority_options, key='review_priority')
            status_filter = c.selectbox('Review status', status_options, key='review_status')
        visible = [row for row in cases if (site == 'All areas' or pairs[row['pair_id']]['site'] == site)
                   and (priority == 'All priorities' or row['priority'] == priority)
                   and (status_filter == 'All statuses' or row['status'] == status_filter)]
        st.caption(f"{labels.get(site, site)} · {priority} · {len(visible)} review items. Priority is a screening rule, not confirmation of construction.")
        if not visible:
            st.info('No records match these filters. Try All priorities or All statuses.')
            st.stop()
        ids = [row['case_id'] for row in visible]
        recommended = next((row['case_id'] for row in visible if pairs[row['pair_id']]['site'] == catalog['sites'][0]['site']
                            and pairs[row['pair_id']]['dates'][0] == '2019-06' and row['priority'] == 'High'), ids[0])
        selected_id = st.session_state.get('selected_case', recommended)
        if selected_id not in ids:
            selected_id = recommended
        lookup = {row['case_id']: row for row in visible}
        rank = {case_id: i+1 for i, case_id in enumerate(ids)}
        selected_id = st.selectbox('Review item', ids, index=ids.index(selected_id),
                                  format_func=lambda k: f"{rank[k]:03} · {labels[pairs[lookup[k]['pair_id']]['site']]} · {monthly.month_label(pairs[lookup[k]['pair_id']]['dates'][1])} · {lookup[k]['area_m2']:,.0f} m² · {lookup[k]['priority']}")
        st.session_state['selected_case'] = selected_id
        current = lookup[selected_id]
        try:
            result = monthly.load_result(workspace, current['pair_id'])
            selected = next(o for o in result['observations'] if o['id'] == current['observation_id'])
        except (OSError, ValueError, KeyError, StopIteration):
            st.error('The imagery or detection record cannot be verified. Re-run monitoring before reviewing it.')
            st.stop()
        root = monthly.pair_root(workspace, current['pair_id'])
        left, right = st.columns([2.2, 1], gap='large')
        with left:
            view = st.radio('Evidence view', ['Before / after', 'Swipe', 'Location map'], horizontal=True)
            if view == 'Before / after':
                evidence(result, root, selected)
                st.caption('Yellow outlines the image-derived change. Review whether this is construction, vegetation, shadow or another surface change.')
            else:
                satellite(result, root, selected, 'compare' if view == 'Swipe' else 'map',
                          key='case_'+selected_id+view, workflow_root=workspace)
            st.caption(f"{selected['latitude']:.6f}, {selected['longitude']:.6f} · {selected['id']}")
        with right:
            st.subheader(selected['candidate_type'])
            st.write(f"**{selected['area_m2']:,.0f} m² changed** · **{selected['overlap_fraction']:.0%} inside** the monitoring boundary")
            st.caption('Monitoring extent only. Public ownership and permissions require official records.')
            with st.form('case_'+selected_id):
                status = st.selectbox('Next step', monthly.STATUSES, index=monthly.STATUSES.index(current['status']))
                visit = st.date_input('Site visit date (if applicable)',
                                      value=date.fromisoformat(current['visit_date']) if current['visit_date'] else None)
                notes = st.text_area('Review / field findings', value=current['remarks'], height=90,
                                     max_chars=4000, placeholder='Record what needs checking or what was actually observed.')
                if st.form_submit_button('Save decision', type='primary', width='stretch'):
                    try:
                        monthly.save_decision(workspace, selected_id, status, notes, visit)
                        current.update(monthly.history(workspace, selected_id)[-1])
                        st.success('Decision saved for this demo session. Download the report to keep it.'
                                   if hosted else 'Decision saved. The review history is preserved.')
                    except ValueError as error:
                        st.error(str(error))
            st.download_button('Download inspection report', report(root, result, selected, current).encode(),
                               file_name=selected['id']+'-inspection.html', mime='text/html',
                               on_click='ignore', width='stretch')
            with st.expander('Review history'):
                events = monthly.history(workspace, selected_id)
                if events:
                    st.dataframe([{'Saved': e['recorded_at'], 'Decision': e['status'],
                                   'Visit date': e['visit_date'], 'Notes': e['remarks']} for e in events],
                                 hide_index=True, width='stretch')
                else:
                    st.caption('No officer decision recorded yet.')
    with st.expander('Data & system limits'):
        st.write(METHOD)
        st.write('Today: eight genuine ~4 m monthly images, two historical sites and a monitoring-to-review workflow. Compactness screening lowers the priority of broad or irregular surface changes; accuracy remains unvalidated.')
        st.write('Live Sentinel monitoring needs a configured real area and acquisition setup. Higher-resolution current imagery needs an appropriate source and access. Government delivery needs an authorized recipient or integration; this demo does not send messages.')
        st.caption('The intended final system uses Sentinel-1/2, validated models, official boundaries and field verification. Existing research and the original installed application remain separate.')
    st.caption(SOURCE+' · Historical research imagery; no public-ownership classification.')
    if hosted:
        st.markdown('[Imagery source](https://spacenet.ai/sn7-challenge/) · '
                    '[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). '
                    'Crops and computed overlays by Landwatch.')


if __name__ == '__main__':
    main()
