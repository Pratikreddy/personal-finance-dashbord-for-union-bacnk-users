from __future__ import annotations

import streamlit as st


def apply_styles():
    st.markdown(
        """
<style>
:root {
  --ink: #1f2933;
  --muted: #667085;
  --paper: #f8fafc;
  --line: #d9e2ec;
  --accent: #2563eb;
}

.stApp {
  background: var(--paper);
  color: var(--ink);
}

h1, h2, h3 {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  letter-spacing: 0;
}

.block-container {
  padding-top: 1.25rem;
  max-width: 1280px;
}

div[data-testid="stSidebar"] {
  background: #ffffff;
  border-right: 1px solid var(--line);
}

div[data-testid="stSidebar"] * {
  color: var(--ink);
}

.stButton > button {
  border-radius: 6px;
  border: 1px solid var(--line);
  background: #ffffff;
  min-height: 2.25rem;
}

div[data-testid="stMetric"] {
  background: #ffffff;
  border: 1px solid var(--line);
  border-radius: 6px;
  padding: 0.65rem 0.75rem;
}

div[data-testid="stMetric"] * {
  color: var(--ink);
}

div[data-testid="stMetricLabel"] * {
  color: var(--muted);
}

div[data-baseweb="select"] > div,
div[data-baseweb="input"] > div,
div[data-baseweb="textarea"] textarea {
  background: #ffffff;
  color: var(--ink);
  border-color: var(--line);
}

div[data-baseweb="select"] span,
div[data-baseweb="select"] svg,
div[data-baseweb="input"] input,
div[data-baseweb="textarea"] textarea {
  color: var(--ink);
}

label, p, span {
  letter-spacing: 0;
}
</style>
""",
        unsafe_allow_html=True,
    )
