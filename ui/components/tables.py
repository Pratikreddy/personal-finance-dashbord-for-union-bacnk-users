from __future__ import annotations

from st_aggrid import AgGrid, GridOptionsBuilder


def render_table(rows):
    if rows is None:
        return
    if hasattr(rows, "empty"):
        if rows.empty:
            return
    elif not rows:
        return
    builder = GridOptionsBuilder.from_dataframe(rows)
    builder.configure_pagination(enabled=True)
    options = builder.build()
    AgGrid(rows, gridOptions=options, height=400)
