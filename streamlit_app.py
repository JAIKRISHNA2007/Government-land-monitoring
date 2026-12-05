"""Community Cloud entry point. Local launcher keeps its durable, offline workspace."""
import sys
from pathlib import Path

import requests
import streamlit as st

SRC = Path(__file__).resolve().parent / 'src'
if SRC.is_dir() and str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from landwatch.hosting import create_workspace, resolve_source_root, restore_sources
from landwatch.presentation_ui import main

st.set_page_config(page_title='Landwatch · Monthly monitoring', page_icon='🌿', layout='wide')


@st.cache_resource(show_spinner='Preparing verified satellite imagery for the demo…')
def sources():
    preferred = Path(__file__).resolve().parent / 'local_data/presentation/monthly/source'
    return restore_sources(resolve_source_root(preferred))


try:
    workspace = st.session_state.get('_hosted_workspace')
    if workspace is None or not (Path(workspace.name) / 'source').exists():
        workspace = create_workspace(sources())
        st.session_state['_hosted_workspace'] = workspace
except (OSError, ValueError, requests.RequestException):
    st.title('Landwatch')
    st.error('The verified demonstration imagery could not be loaded. '
             'No monitoring result is available. Please retry when the image source is reachable.')
    if st.button('Retry loading imagery'):
        sources.clear()
        st.session_state.pop('_hosted_workspace', None)
        st.rerun()
    st.stop()

main(Path(workspace.name), hosted=True)
