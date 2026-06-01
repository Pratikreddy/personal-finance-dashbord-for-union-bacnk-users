from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Iterable

import pandas as pd
import streamlit as st

LEDGER_SOURCE_KINDS = {"unionbank", "unionbank_liteparse", None, ""}


@dataclass(frozen=True)
class ScopeSelection:
    scope: str
    choice: str | None
    start: str | None
    end: str | None
    label: str


def parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value[:10]).date()
    except ValueError:
        return None


def statement_period(statement_row: dict) -> tuple[date | None, date | None]:
    meta = statement_row.get("statement_meta") or {}
    start = parse_date(meta.get("statement_period_start")) or parse_date(statement_row.get("earliest_date"))
    end = parse_date(meta.get("statement_period_end")) or parse_date(statement_row.get("latest_date"))
    return start, end


def statement_label(statement_row: dict) -> str:
    start, end = statement_period(statement_row)
    if not start and not end:
        return statement_row.get("filename") or "Unknown statement"
    start = start or end
    end = end or start
    if start and end and start.strftime("%Y-%m") == end.strftime("%Y-%m"):
        return start.strftime("%B %Y")
    return f"{start.strftime('%b %Y')} -> {end.strftime('%b %Y')}"


def tool_label(value: str | None) -> str:
    labels = {
        "openai": "OpenAI extraction",
        "liteparse_v2": "LiteParse v2",
    }
    return labels.get(value or "", value or "Unknown")


def amount_label(value) -> str:
    amount = float(value or 0.0)
    return f"{amount:,.2f}"


def signed_amount(row: dict) -> float:
    if row.get("signed_amount") is not None:
        return float(row.get("signed_amount") or 0.0)
    return float(row.get("credit") or 0.0) - float(row.get("debit") or 0.0)


def transaction_option(row: dict) -> str:
    return f"{row.get('txn_date') or 'no-date'} | {amount_label(signed_amount(row))} | {row.get('description') or 'no-description'}"


def is_phonepe(row: dict) -> bool:
    return (row.get("source_kind") or "").lower() == "phonepe" or (row.get("group_id") or "").lower() == "phonepe"


def statement_scope_values(statement_rows: Iterable[dict]) -> tuple[list[str], list[str], date]:
    years: list[str] = []
    months: list[str] = []
    latest_scope_date: date | None = None
    for row in statement_rows:
        start, end = statement_period(row)
        start = start or end
        end = end or start
        if not start or not end:
            continue
        latest_scope_date = end if latest_scope_date is None or end > latest_scope_date else latest_scope_date
        cursor = date(start.year, start.month, 1)
        while cursor <= end:
            year_token = str(cursor.year)
            month_token = cursor.strftime("%Y-%m")
            if year_token not in years:
                years.append(year_token)
            if month_token not in months:
                months.append(month_token)
            cursor = (cursor.replace(day=28) + timedelta(days=4)).replace(day=1)
    return sorted(years, reverse=True), sorted(months, reverse=True), latest_scope_date or date.today()


def scope_bounds(scope: str, choice: str | None) -> tuple[str | None, str | None]:
    if scope == "All" or not choice:
        return None, None
    if scope == "Year":
        start = date(int(choice), 1, 1)
        return start.isoformat(), date(int(choice), 12, 31).isoformat()
    if scope == "Month":
        start = datetime.strptime(choice, "%Y-%m").date().replace(day=1)
        next_month = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
        return start.isoformat(), (next_month - timedelta(days=1)).isoformat()
    day_value = datetime.strptime(choice, "%Y-%m-%d").date()
    return day_value.isoformat(), day_value.isoformat()


def scope_matches_statement(statement_row: dict, start_value: str | None, end_value: str | None) -> bool:
    if not start_value or not end_value:
        return True
    start, end = statement_period(statement_row)
    if not start and not end:
        return False
    start = start or end
    end = end or start
    scope_start = datetime.fromisoformat(start_value).date()
    scope_end = datetime.fromisoformat(end_value).date()
    return not (end < scope_start or start > scope_end)


def render_scope_controls(
    statement_rows: list[dict],
    key_prefix: str = "finance",
    default_scope: str = "Month",
) -> ScopeSelection:
    years, months, latest_scope_date = statement_scope_values(statement_rows)
    scope_options = ["All", "Year", "Month", "Day"]
    default_index = scope_options.index(default_scope) if default_scope in scope_options else 0
    if default_scope == "Month" and not months:
        default_index = 0
    if default_scope == "Year" and not years:
        default_index = 0
    scope = st.radio("View", scope_options, horizontal=True, index=default_index, key=f"{key_prefix}_scope")
    choice = None
    if scope == "Year" and years:
        choice = st.selectbox("Year", years, index=0, key=f"{key_prefix}_year")
    elif scope == "Month" and months:
        choice = st.selectbox(
            "Month",
            months,
            index=0,
            format_func=lambda value: datetime.strptime(value, "%Y-%m").strftime("%b %Y"),
            key=f"{key_prefix}_month",
        )
    elif scope == "Day":
        choice = st.date_input("Day", value=latest_scope_date, key=f"{key_prefix}_day").isoformat()
    start, end = scope_bounds(scope, choice)
    label = scope if scope == "All" else f"{scope}: {choice}"
    return ScopeSelection(scope=scope, choice=choice, start=start, end=end, label=label)


def render_source_controls(statement_rows: list[dict], key_prefix: str = "finance") -> tuple[str | None, str | None, bool]:
    source_values = sorted(
        {
            row.get("source_kind") or "unionbank"
            for row in statement_rows
            if (row.get("source_kind") or "unionbank") != "phonepe"
        }
    )
    source_options = {"Ledger only": None}
    source_options.update({value: value for value in source_values})
    source_label = st.selectbox("Source", list(source_options.keys()), key=f"{key_prefix}_source")

    selected_source = source_options[source_label]
    tool_values = sorted(
        {
            row.get("extraction_tool") or "openai"
            for row in statement_rows
            if not selected_source or (row.get("source_kind") or "unionbank") == selected_source
        }
    )
    tool_options = {"All tools": None}
    tool_options.update({tool_label(value): value for value in tool_values})
    tool_choice = st.selectbox("Extraction tool", list(tool_options.keys()), key=f"{key_prefix}_tool")

    return selected_source, tool_options[tool_choice], True


def render_summary_metrics(rows: list[dict]) -> None:
    inflow = sum(max(signed_amount(row), 0.0) for row in rows if not is_phonepe(row))
    outflow = abs(sum(min(signed_amount(row), 0.0) for row in rows if not is_phonepe(row)))
    net = inflow - outflow
    verified = sum(1 for row in rows if row.get("txn_key") and row.get("txn_date") and row.get("signed_amount") is not None)
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Transactions", len(rows))
    col2.metric("Inflow", amount_label(inflow))
    col3.metric("Outflow", amount_label(outflow))
    col4.metric("Net", amount_label(net), help=f"{verified} rows have stable keys, dates, and signed amounts.")


def timeline_frame(rows: list[dict]) -> pd.DataFrame:
    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame
    frame["signed_amount_value"] = frame.apply(lambda row: signed_amount(row.to_dict()), axis=1)
    frame["txn_day"] = pd.to_datetime(frame["txn_date"], errors="coerce")
    frame["month"] = frame["txn_day"].dt.strftime("%Y-%m")
    return frame.sort_values(["txn_day", "description"], ascending=[False, True])


def render_month_cards(rows: list[dict], max_months: int = 12) -> None:
    frame = timeline_frame([row for row in rows if not is_phonepe(row)])
    if frame.empty:
        st.info("No ledger transactions found for this scope.")
        return
    grouped = frame.groupby("month", dropna=True)
    for month, month_frame in list(grouped)[-max_months:][::-1]:
        inflow = month_frame.loc[month_frame["signed_amount_value"] > 0, "signed_amount_value"].sum()
        outflow = abs(month_frame.loc[month_frame["signed_amount_value"] < 0, "signed_amount_value"].sum())
        top_out = month_frame.sort_values("signed_amount_value").head(3)
        with st.container(border=True):
            c1, c2, c3, c4 = st.columns([1.4, 1, 1, 1])
            c1.subheader(datetime.strptime(month, "%Y-%m").strftime("%B %Y"))
            c2.metric("In", amount_label(inflow))
            c3.metric("Out", amount_label(outflow))
            c4.metric("Count", len(month_frame))
            for _, row in top_out.iterrows():
                st.caption(
                    f"{row.get('txn_date') or ''} | {amount_label(row.get('signed_amount_value'))} | "
                    f"{row.get('entity_name') or row.get('counterparty') or row.get('description') or 'Unknown'}"
                )


def render_flow_bars(rows: list[dict], interval: str = "month", include_phonepe: bool = False) -> None:
    chart_rows = rows if include_phonepe else [row for row in rows if not is_phonepe(row)]
    frame = timeline_frame(chart_rows)
    if frame.empty:
        st.caption("No transactions available for this flow view.")
        return
    if interval == "day":
        frame["period"] = frame["txn_day"].dt.strftime("%Y-%m-%d")
    elif interval == "week":
        frame["period"] = frame["txn_day"].dt.to_period("W").astype(str)
    else:
        frame["period"] = frame["txn_day"].dt.strftime("%Y-%m")
    frame["inflow"] = frame["signed_amount_value"].clip(lower=0)
    frame["outflow"] = frame["signed_amount_value"].clip(upper=0).abs()
    flow = frame.groupby("period", as_index=False)[["inflow", "outflow"]].sum().tail(36)
    st.bar_chart(flow.set_index("period"))


def render_transaction_timeline(rows: list[dict], limit: int = 80) -> None:
    frame = timeline_frame(rows)
    if frame.empty:
        st.info("No transactions found for this scope.")
        return
    for _, row in frame.head(limit).iterrows():
        manual_groups = row.get("manual_groups") if isinstance(row.get("manual_groups"), list) else []
        group_text = ", ".join(group.get("name", "") for group in manual_groups if group.get("name"))
        if manual_groups:
            group_text = f"group_id: {group_text}"
        with st.container(border=True):
            c1, c2, c3 = st.columns([1, 1, 4])
            c1.write(row.get("txn_date") or "No date")
            c2.metric("Amount", amount_label(row.get("signed_amount_value")))
            c3.write(row.get("description") or "No description")
            footer = []
            if row.get("ref"):
                footer.append(f"ref: {row.get('ref')}")
            if group_text:
                footer.append(group_text)
            if footer:
                st.caption(" | ".join(footer))
