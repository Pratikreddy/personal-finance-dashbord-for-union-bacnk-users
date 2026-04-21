from __future__ import annotations

import streamlit as st


def ensure_local_mode() -> str:
    token = st.session_state.get("token") or "local"
    st.session_state.token = token
    return token
