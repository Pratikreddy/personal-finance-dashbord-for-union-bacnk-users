from __future__ import annotations

import streamlit as st

from components.styles import apply_styles

st.set_page_config(page_title="Statement Workspace", layout="wide")
apply_styles()

navigation = st.navigation(
    [
        st.Page("views/2_Extract.py", title="Extract"),
        st.Page("views/3_Extraction_Viewer.py", title="Extraction Viewer"),
        st.Page("views/5_Data_Explorer.py", title="Ledger"),
    ]
)
navigation.run()
