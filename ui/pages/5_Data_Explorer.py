from __future__ import annotations

from datetime import date, datetime, timedelta

import pandas as pd
import streamlit as st

from components.api_client import (
    analytics_alias_candidates,
    analytics_counterparties,
    analytics_txn_types,
    buckets,
    counterparty_aliases,
    create_bucket,
    create_counterparty_alias,
    create_counterparty_aliases_bulk,
    create_entity,
    create_label_rule,
    create_txn_label,
    entities,
    label_rules,
    statements,
    transactions,
    txn_labels,
)
from components.local_mode import ensure_local_mode
from components.tables import render_table
from components.styles import apply_styles

apply_styles()
token = ensure_local_mode()

st.title("Data Explorer")


def _bucket_options(items):
    options = {"No bucket": None}
    for item in items:
        options[f"{item.get('label')} ({item.get('bucket_key')})"] = item.get("bucket_id")
    return options


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value[:10]).date()
    except ValueError:
        return None


def _statement_period(statement_row):
    meta = statement_row.get("statement_meta") or {}
    start = _parse_date(meta.get("statement_period_start")) or _parse_date(statement_row.get("earliest_date"))
    end = _parse_date(meta.get("statement_period_end")) or _parse_date(statement_row.get("latest_date"))
    return start, end


def _statement_label(statement_row):
    start, end = _statement_period(statement_row)
    if not start and not end:
        return statement_row.get("filename")
    start = start or end
    end = end or start
    if start and end and start.strftime("%Y-%m") == end.strftime("%Y-%m"):
        return start.strftime("%B %Y")
    return f"{start.strftime('%b %Y')} -> {end.strftime('%b %Y')}"


def _scope_bounds(scope: str, choice: str | None):
    if scope == "All" or not choice:
        return None, None
    if scope == "Year":
        start = date(int(choice), 1, 1)
        end = date(int(choice), 12, 31)
        return start.isoformat(), end.isoformat()
    if scope == "Month":
        start = datetime.strptime(choice, "%Y-%m").date().replace(day=1)
        next_month = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
        return start.isoformat(), (next_month - timedelta(days=1)).isoformat()
    day_value = datetime.strptime(choice, "%Y-%m-%d").date()
    return day_value.isoformat(), day_value.isoformat()


def _scope_matches_statement(statement_row, start_value: str | None, end_value: str | None):
    if not start_value or not end_value:
        return True
    start, end = _statement_period(statement_row)
    if not start and not end:
        return False
    start = start or end
    end = end or start
    scope_start = datetime.fromisoformat(start_value).date()
    scope_end = datetime.fromisoformat(end_value).date()
    return not (end < scope_start or start > scope_end)


def _amount_label(row):
    amount = float(row.get("signed_amount") or 0.0)
    return f"{amount:,.2f}"


def _transaction_option(row):
    return f"{row.get('txn_date') or 'no-date'} | {_amount_label(row)} | {row.get('description') or 'no-description'}"


def _tool_label(value: str | None) -> str:
    labels = {
        "openai": "OpenAI extraction",
        "liteparse_v2": "LiteParse v2",
    }
    return labels.get(value or "", value or "Unknown")


try:
    statement_rows = statements(token)
except Exception as exc:
    st.error(str(exc))
    st.stop()

years = []
months = []
latest_scope_date = None
for row in statement_rows:
    start, end = _statement_period(row)
    start = start or end
    end = end or start
    if not start or not end:
        continue
    if latest_scope_date is None or end > latest_scope_date:
        latest_scope_date = end
    cursor = date(start.year, start.month, 1)
    while cursor <= end:
        year_token = str(cursor.year)
        month_token = cursor.strftime("%Y-%m")
        if year_token not in years:
            years.append(year_token)
        if month_token not in months:
            months.append(month_token)
        cursor = (cursor.replace(day=28) + timedelta(days=4)).replace(day=1)
years = sorted(years, reverse=True)
months = sorted(months, reverse=True)
latest_scope_date = latest_scope_date or date.today()

scope = st.radio("View", ["All", "Year", "Month", "Day"], horizontal=True, index=0)
scope_choice = None
if scope == "Year" and years:
    scope_choice = st.selectbox("Year", years, index=0)
elif scope == "Month" and months:
    scope_choice = st.selectbox("Month", months, index=0, format_func=lambda value: datetime.strptime(value, "%Y-%m").strftime("%b %Y"))
elif scope == "Day":
    scope_choice = st.date_input("Day", value=latest_scope_date).isoformat()

start_value, end_value = _scope_bounds(scope, scope_choice)
tool_values = sorted({row.get("extraction_tool") or "openai" for row in statement_rows})
tool_options = {"All tools": None}
tool_options.update({_tool_label(value): value for value in tool_values})
tool_choice = st.selectbox("Extraction tool", list(tool_options.keys()))
row_mode = st.radio("Rows", ["All extracted rows", "Canonical ledger"], horizontal=True, index=0)
try:
    rows = transactions(
        token,
        start=start_value,
        end=end_value,
        extraction_tool=tool_options[tool_choice],
        canonical=row_mode == "Canonical ledger",
    )
except Exception as exc:
    st.error(str(exc))
    st.stop()

selected_tool = tool_options[tool_choice]
matching_statements = [
    row
    for row in statement_rows
    if _scope_matches_statement(row, start_value, end_value)
    and (not selected_tool or (row.get("extraction_tool") or "openai") == selected_tool)
]
duplicates_collapsed = sum(int(row.get("occurrence_count") or 1) for row in rows) - len(rows)
verified_count = sum(1 for row in rows if row.get("txn_key") and row.get("txn_date") and row.get("signed_amount") is not None)
tool_counts = {}
for row in rows:
    tool = row.get("extraction_tool") or "unknown"
    tool_counts[tool] = tool_counts.get(tool, 0) + 1

summary_col1, summary_col2, summary_col3, summary_col4 = st.columns(4)
with summary_col1:
    st.metric("Rows", len(rows))
with summary_col2:
    st.metric("OpenAI", tool_counts.get("openai", 0))
with summary_col3:
    st.metric("LiteParse v2", tool_counts.get("liteparse_v2", 0))
with summary_col4:
    st.metric("Verified transactions", verified_count)

scope_label = scope if scope == "All" else f"{scope}: {scope_choice}"
st.caption(
    f"{scope_label}. {row_mode}. Extraction tool tags show which parser produced each row. "
    "Statement PDFs are source documents only."
)

with st.expander("Statement sources for this view", expanded=False):
    if matching_statements:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "period": _statement_label(row),
                        "stored_pdf": row.get("storage_relpath") or row.get("filename"),
                        "original_name": row.get("filename"),
                        "extraction_tool": _tool_label(row.get("extraction_tool") or "openai"),
                        "source_kind": row.get("source_kind"),
                        "group_id": row.get("group_id"),
                        "status": row.get("status"),
                        "alerts": row.get("alerts"),
                    }
                    for row in matching_statements
                ]
            ),
            use_container_width=True,
        )
    else:
        st.caption("No statements matched this scope.")

st.subheader("Manual transaction tagging")
selected_row = None
row_options = {row["txn_key"]: row for row in rows if row.get("txn_key")}
if row_options:
    chosen = st.selectbox(
        "Select transaction",
        list(row_options.keys()),
        format_func=lambda key: _transaction_option(row_options[key]),
    )
    selected_row = row_options[chosen]
    st.write(
        {
            "date": selected_row.get("txn_date"),
            "amount": _amount_label(selected_row),
            "description": selected_row.get("description"),
            "counterparty": selected_row.get("entity_name") or selected_row.get("counterparty"),
            "current_label": selected_row.get("label"),
            "txn_key": selected_row.get("txn_key"),
        }
    )
    label_col1, label_col2 = st.columns(2)
    with label_col1:
        selected_category = st.text_input("Category", key="selected_txn_category")
    with label_col2:
        selected_note = st.text_input("Note", key="selected_txn_note")
    if st.button("Save transaction label"):
        try:
            create_txn_label(token, selected_row["txn_key"], selected_category, selected_note or None)
            st.success("Transaction label saved.")
        except Exception as exc:
            st.error(str(exc))
    try:
        existing = txn_labels(token, txn_key=selected_row["txn_key"])
        if existing:
            st.dataframe(pd.DataFrame(existing), use_container_width=True)
    except Exception as exc:
        st.error(str(exc))
else:
    st.caption("No taggable transactions in this view.")

st.subheader("Transactions")
if rows:
    frame = pd.DataFrame(rows)
    preferred = [
        "txn_date",
        "description",
        "debit",
        "credit",
        "signed_amount",
        "balance",
        "ref",
        "extraction_tool",
        "source_kind",
        "group_id",
        "filename",
        "statement_id",
        "source_page",
        "source_row_idx",
        "txn_key",
        "occurrence_count",
        "source_extraction_tools",
    ]
    ordered = [col for col in preferred if col in frame.columns] + [col for col in frame.columns if col not in preferred]
    render_table(frame[ordered])
else:
    st.info("No transactions found for this scope.")

st.subheader("Scope metrics")
try:
    type_rows = analytics_txn_types(token, start=start_value, end=end_value)
    if type_rows:
        st.dataframe(pd.DataFrame(type_rows), use_container_width=True)
except Exception as exc:
    st.error(str(exc))

counterparty_col1, counterparty_col2 = st.columns(2)
with counterparty_col1:
    try:
        credit_rows = analytics_counterparties(token, direction="credit", limit=10, start=start_value, end=end_value)
        if credit_rows:
            st.caption("Top incoming counterparties")
            st.dataframe(pd.DataFrame(credit_rows), use_container_width=True)
    except Exception as exc:
        st.error(str(exc))
with counterparty_col2:
    try:
        debit_rows = analytics_counterparties(token, direction="debit", limit=10, start=start_value, end=end_value)
        if debit_rows:
            st.caption("Top outgoing counterparties")
            st.dataframe(pd.DataFrame(debit_rows), use_container_width=True)
    except Exception as exc:
        st.error(str(exc))

bucket_rows = []
entity_rows = []
try:
    bucket_rows = buckets(token)
    entity_rows = entities(token)
except Exception as exc:
    st.error(str(exc))

with st.expander("Label rules"):
    rule_pattern = st.text_input("Rule pattern (contains)", key="rule_pattern")
    rule_category = st.text_input("Category", key="rule_category")
    if st.button("Add rule"):
        try:
            create_label_rule(token, rule_pattern, rule_category)
            st.success("Rule saved.")
        except Exception as exc:
            st.error(str(exc))
    try:
        rule_rows = label_rules(token)
        if rule_rows:
            st.dataframe(pd.DataFrame(rule_rows), use_container_width=True)
    except Exception as exc:
        st.error(str(exc))

with st.expander("Buckets and entities"):
    bucket_key = st.text_input("Bucket key", key="bucket_key")
    bucket_label = st.text_input("Bucket label", key="bucket_label")
    if st.button("Save bucket"):
        try:
            create_bucket(token, bucket_key, bucket_label or None)
            st.success("Bucket saved.")
            bucket_rows = buckets(token)
        except Exception as exc:
            st.error(str(exc))
    if bucket_rows:
        st.dataframe(pd.DataFrame(bucket_rows), use_container_width=True)

    entity_name = st.text_input("Canonical entity name", key="entity_name")
    entity_kind = st.selectbox("Entity kind", ["unknown", "person", "merchant", "bank"], key="entity_kind")
    entity_bucket_options = _bucket_options(bucket_rows)
    entity_bucket_label = st.selectbox("Bucket", list(entity_bucket_options.keys()), key="entity_bucket")
    if st.button("Save entity"):
        try:
            create_entity(token, entity_name, entity_bucket_options[entity_bucket_label], entity_kind)
            st.success("Entity saved.")
            entity_rows = entities(token)
        except Exception as exc:
            st.error(str(exc))
    if entity_rows:
        st.dataframe(pd.DataFrame(entity_rows), use_container_width=True)

with st.expander("Counterparty aliases"):
    alias_pattern = st.text_input("Alias pattern (contains)", key="alias_pattern")
    alias_canonical = st.text_input("Canonical name", key="alias_canonical")
    alias_kind = st.selectbox("Alias kind", ["unknown", "person", "merchant", "bank"], key="alias_kind")
    alias_bucket_options = _bucket_options(bucket_rows)
    alias_bucket_label = st.selectbox("Alias bucket", list(alias_bucket_options.keys()), key="alias_bucket")
    if st.button("Add alias"):
        try:
            create_counterparty_alias(
                token,
                alias_pattern,
                alias_canonical,
                alias_bucket_options[alias_bucket_label],
                alias_kind,
            )
            st.success("Alias saved.")
        except Exception as exc:
            st.error(str(exc))
    try:
        alias_rows = counterparty_aliases(token)
        if alias_rows:
            st.dataframe(pd.DataFrame(alias_rows), use_container_width=True)
    except Exception as exc:
        st.error(str(exc))

    try:
        alias_candidates = analytics_alias_candidates(token, limit=10, start=start_value, end=end_value)
        if alias_candidates:
            df_alias = pd.DataFrame(alias_candidates)
            df_alias["variants"] = df_alias["variants"].apply(lambda values: ", ".join(values))
            st.caption("Suggested alias groups")
            st.dataframe(df_alias, use_container_width=True)
            choice = st.selectbox("Alias group", [row["alias_key"] for row in alias_candidates], key="alias_group")
            alias_group_name = st.text_input("Canonical name for alias group", key="alias_group_name")
            alias_group_kind = st.selectbox(
                "Kind for alias group",
                ["unknown", "person", "merchant", "bank"],
                key="alias_group_kind",
            )
            alias_group_bucket = st.selectbox(
                "Bucket for alias group",
                list(alias_bucket_options.keys()),
                key="alias_group_bucket",
            )
            if st.button("Create alias group"):
                try:
                    variants = next((row["variants"] for row in alias_candidates if row["alias_key"] == choice), [])
                    create_counterparty_aliases_bulk(
                        token,
                        alias_group_name,
                        variants,
                        alias_bucket_options[alias_group_bucket],
                        alias_group_kind,
                    )
                    st.success("Alias group saved.")
                except Exception as exc:
                    st.error(str(exc))
    except Exception as exc:
        st.error(str(exc))
