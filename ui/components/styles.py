from __future__ import annotations

import streamlit as st


def apply_styles():
    st.markdown(
        """
<style>
:root {
  --ink: #121212;
  --muted: #5b5b5b;
  --paper: #f7f5f2;
  --accent: #0f5132;
}

.stApp {
  background: radial-gradient(circle at 20% 20%, #ffffff 0%, #f7f5f2 55%, #efe9e2 100%);
  color: var(--ink);
}

h1, h2, h3 {
  font-family: "Iowan Old Style", "Palatino", "Georgia", serif;
  letter-spacing: 0.3px;
}

.block-container {
  padding-top: 2.5rem;
}

div[data-testid="stSidebar"] {
  background: #f2ede7;
}

.stButton > button {
  border-radius: 999px;
  border: 1px solid #ded6cd;
  background: white;
}
</style>
""",
        unsafe_allow_html=True,
    )
