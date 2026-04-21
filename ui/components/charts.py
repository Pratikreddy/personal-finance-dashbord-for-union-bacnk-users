from __future__ import annotations

from streamlit_echarts5 import st_echarts


def render_chart(options, height: int = 360):
    st_echarts(options=options, height=f"{height}px", width="100%")
