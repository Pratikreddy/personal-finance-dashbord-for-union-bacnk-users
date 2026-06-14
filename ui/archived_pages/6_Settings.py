from __future__ import annotations

import streamlit as st

from components.api_client import reload_index
from components.local_mode import ensure_local_mode
from components.styles import apply_styles

apply_styles()
ensure_local_mode()

st.title("Settings")

if st.button("Rebuild index"):
    try:
        data = reload_index(st.session_state.token)
        st.success(f"Indexed {data.get('chunks', 0)} chunks")
    except Exception as exc:
        st.error(str(exc))
