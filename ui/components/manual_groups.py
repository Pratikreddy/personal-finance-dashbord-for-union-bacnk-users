from __future__ import annotations

import pandas as pd
import streamlit as st

from components.api_client import (
    add_transaction_group_members,
    create_transaction_group,
    transaction_group_members,
    transaction_group_suggestions,
    transaction_groups,
)
from components.finance_ui import amount_label, is_phonepe, signed_amount, transaction_option


SUGGESTION_LABELS = {
    "same_ref": "same ref",
    "same_counterparty_direction": "same counterparty and direction",
}


def render_manual_groups_panel(token: str) -> tuple[list[dict], dict | None]:
    st.subheader("Group IDs")
    with st.form("create_manual_group", clear_on_submit=True):
        name = st.text_input("New group_id name")
        submitted = st.form_submit_button("Create group_id")
        if submitted:
            try:
                create_transaction_group(token, name)
                st.success("Group saved.")
            except Exception as exc:
                st.error(str(exc))

    try:
        groups = transaction_groups(token)
    except Exception as exc:
        st.error(str(exc))
        groups = []

    active_group = None
    if groups:
        group_options = {f"{row.get('name')} ({row.get('member_count') or 0})": row for row in groups}
        selected = st.selectbox("Active group_id", list(group_options.keys()))
        active_group = group_options[selected]
        st.dataframe(pd.DataFrame(groups), use_container_width=True, hide_index=True)
    else:
        st.caption("No group_ids yet.")
    return groups, active_group


def render_selected_transaction_grouping(token: str, selected_row: dict | None, active_group: dict | None) -> None:
    if not selected_row:
        st.caption("Select a transaction to group it.")
        return
    if is_phonepe(selected_row):
        st.info("PhonePe rows are extract-and-view only and are not available for manual grouping.")
        return
    if not active_group:
        st.caption("Create or select a group_id before adding transactions.")
        return

    txn_key = selected_row.get("txn_key")
    if not txn_key:
        st.warning("This transaction has no stable txn_key, so it cannot be manually grouped.")
        return

    group_id = active_group.get("group_id")
    st.caption(f"Active group_id: {active_group.get('name')} | {group_id}")
    if st.button("Add selected transaction to group_id"):
        try:
            add_transaction_group_members(token, group_id, [txn_key])
            st.success("Transaction added to group_id.")
        except Exception as exc:
            st.error(str(exc))

    try:
        suggestions = transaction_group_suggestions(token, txn_key, group_id=group_id)
    except Exception as exc:
        st.warning(f"Suggestions unavailable: {exc}")
        suggestions = {"rows": []}

    rows = [row for row in suggestions.get("rows") or [] if not is_phonepe(row)]
    reason = SUGGESTION_LABELS.get(suggestions.get("reason"), suggestions.get("reason") or "same id")
    st.caption(f"Suggestions: {reason}. PhonePe excluded.")
    if not rows:
        st.caption("No ungrouped matching transactions found.")
        return

    selected_keys: list[str] = []
    for row in rows:
        key = row.get("txn_key")
        if not key:
            continue
        label = f"{transaction_option(row)}"
        if row.get("ref"):
            label = f"{label} | ref: {row.get('ref')}"
        if st.checkbox(label, key=f"suggest_{group_id}_{key}"):
            selected_keys.append(key)

    if st.button("Add selected suggestions", disabled=not selected_keys):
        try:
            add_transaction_group_members(token, group_id, selected_keys)
            st.success(f"Added {len(selected_keys)} suggestion(s).")
        except Exception as exc:
            st.error(str(exc))


def render_group_members(token: str, active_group: dict | None) -> None:
    if not active_group:
        return
    try:
        rows = transaction_group_members(token, active_group.get("group_id"))
    except Exception as exc:
        st.error(str(exc))
        return
    if not rows:
        st.caption("Active group has no members yet.")
        return
    frame = pd.DataFrame(
        [
            {
                "date": row.get("txn_date"),
                "amount": amount_label(signed_amount(row)),
                "description": row.get("description"),
                "ref": row.get("ref"),
                "grouped_at": row.get("grouped_at"),
                "txn_key": row.get("txn_key"),
            }
            for row in rows
            if not is_phonepe(row)
        ]
    )
    st.dataframe(frame, use_container_width=True, hide_index=True)
