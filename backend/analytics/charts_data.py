from __future__ import annotations


def to_echarts_monthly(points):
    return {
        "xAxis": {"type": "category", "data": [p["month"] for p in points]},
        "yAxis": {"type": "value"},
        "series": [
            {"name": "Debit", "type": "bar", "data": [p["debit"] for p in points]},
            {"name": "Credit", "type": "bar", "data": [p["credit"] for p in points]},
            {
                "name": "Net",
                "type": "line",
                "data": [p["net"] for p in points],
                "connectNulls": False,
            },
        ],
        "tooltip": {"trigger": "axis"},
        "legend": {"data": ["Debit", "Credit", "Net"]},
    }


def to_echarts_balance(series):
    return {
        "xAxis": {"type": "category", "data": [p["date"] for p in series]},
        "yAxis": {"type": "value"},
        "series": [{"name": "Balance", "type": "line", "data": [p["balance"] for p in series]}],
        "tooltip": {"trigger": "axis"},
        "legend": {"data": ["Balance"]},
    }


def to_echarts_flow(points):
    return {
        "xAxis": {"type": "category", "data": [p["period"] for p in points]},
        "yAxis": {"type": "value"},
        "series": [
            {"name": "Debit", "type": "bar", "data": [p["debit"] for p in points]},
            {"name": "Credit", "type": "bar", "data": [p["credit"] for p in points]},
            {"name": "Net", "type": "line", "data": [p["net"] for p in points]},
        ],
        "tooltip": {"trigger": "axis"},
        "legend": {"data": ["Debit", "Credit", "Net"]},
    }
