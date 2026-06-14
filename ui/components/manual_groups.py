from __future__ import annotations

import html
import re

import pandas as pd
import streamlit as st
from st_aggrid import AgGrid, DataReturnMode, GridOptionsBuilder, GridUpdateMode

from components.api_client import (
    add_transaction_group_members,
    create_transaction_group,
    remove_transaction_group_member,
    transaction_group_members,
    transaction_group_suggestions,
    transaction_groups,
)
from components.finance_ui import amount_label, is_phonepe, signed_amount


SUGGESTION_LABELS = {
    "same_ref": "same bank reference",
    "same_counterparty_direction": "same counterparty and direction",
}


UPI_ID_RE = re.compile(r"(?<![\w.-])[\w.-]+@[\w.-]+", re.IGNORECASE)
LONG_ID_RE = re.compile(r"\b\d{9,18}\b")


@st.cache_data(show_spinner=False, ttl=300)
def _cached_group_suggestions(token: str, txn_key: str, group_id: str):
    return transaction_group_suggestions(token, txn_key, group_id=group_id)


def _state_key(prefix: str, *parts) -> str:
    clean = "_".join(str(part or "").replace("|", "_").replace(":", "_") for part in parts)
    return f"{prefix}_{clean}"


def _short_key(value: str | None, keep: int = 10) -> str:
    if not value:
        return ""
    if len(value) <= keep * 2 + 3:
        return value
    return f"{value[:keep]}...{value[-keep:]}"


def _identity_values(row: dict) -> dict[str, list[str]]:
    description = _display_description(row)
    ref = str(row.get("ref") or "").strip()
    upi_ids = []
    for value in UPI_ID_RE.findall(description):
        if value not in upi_ids:
            upi_ids.append(value)
    long_ids = []
    for value in LONG_ID_RE.findall(description):
        if value != ref and value not in long_ids:
            long_ids.append(value)
    return {
        "bank_ref": [ref] if ref else [],
        "upi_id": upi_ids[:2],
        "long_id": long_ids[:2],
        "app_key": [row.get("txn_key")] if row.get("txn_key") else [],
    }


def _is_upi_row(row: dict) -> bool:
    description = _display_description(row).upper()
    return bool(_identity_values(row)["upi_id"]) or description.startswith("UPI")


def _group_stats(rows: list[dict]) -> dict[str, int | list[str]]:
    upi_ids: set[str] = set()
    account_like_ids: set[str] = set()
    bank_refs: set[str] = set()
    upi_rows = 0
    bank_ref_rows = 0
    other_rows = 0
    for row in rows:
        if is_phonepe(row):
            continue
        values = _identity_values(row)
        upi_ids.update(values["upi_id"])
        account_like_ids.update(values["long_id"])
        bank_refs.update(values["bank_ref"])
        if _is_upi_row(row):
            upi_rows += 1
        elif values["bank_ref"]:
            bank_ref_rows += 1
        else:
            other_rows += 1
    grouping_ids = sorted(upi_ids | account_like_ids)
    return {
        "transactions": upi_rows + bank_ref_rows + other_rows,
        "unique_upi_ids": len(upi_ids),
        "unique_account_like_ids": len(account_like_ids),
        "unique_bank_refs": len(bank_refs),
        "upi_rows": upi_rows,
        "bank_ref_rows": bank_ref_rows,
        "other_rows": other_rows,
        "grouping_ids": grouping_ids[:6],
    }


def _badge(label: str, value: str, background: str, color: str = "#111827") -> str:
    return (
        f'<span style="display:inline-block;margin:0 6px 6px 0;padding:2px 7px;'
        f'border-radius:999px;background:{background};color:{color};font-size:12px;'
        f'line-height:18px;font-weight:600;">{html.escape(label)}: {html.escape(value)}</span>'
    )


def _display_description(row: dict) -> str:
    description = row.get("description") or ""
    return re.sub(r"(?:\s*Balance:\s*)+$", "", description).strip()


def transaction_id_badges(row: dict, include_app_key: bool = False) -> str:
    values = _identity_values(row)
    badges = []
    for value in values["bank_ref"]:
        badges.append(_badge("Bank ref", value, "#dbeafe", "#1d4ed8"))
    for value in values["upi_id"]:
        badges.append(_badge("UPI ID", value, "#d1fae5", "#047857"))
    for value in values["long_id"]:
        badges.append(_badge("Long ID", value, "#fef3c7", "#92400e"))
    if include_app_key:
        for value in values["app_key"]:
            badges.append(_badge("App key", _short_key(value), "#e5e7eb", "#374151"))
    return "".join(badges)


def render_transaction_identity_badges(row: dict, include_app_key: bool = False) -> None:
    badges = transaction_id_badges(row, include_app_key=include_app_key)
    if badges:
        st.markdown(badges, unsafe_allow_html=True)


def _active_group_badge(active_group: dict, member_rows: list[dict]) -> None:
    stats = _group_stats(member_rows)
    ids = stats["grouping_ids"]
    ids_text = ", ".join(ids) if ids else "No UPI/account-like ID found yet"
    st.markdown(
        f"""
<div style="border:1px solid #bfdbfe;background:#eff6ff;border-radius:6px;padding:8px 10px;margin:6px 0 10px 0;">
  <div style="font-size:12px;color:#1d4ed8;font-weight:700;text-transform:uppercase;">Active group</div>
  <div style="font-size:16px;color:#111827;font-weight:750;">{html.escape(active_group.get("name") or "Unnamed")}</div>
  <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px 10px;margin-top:6px;font-size:12px;color:#334155;">
    <div><b>{stats["transactions"]}</b> transactions</div>
    <div><b>{stats["unique_upi_ids"]}</b> unique UPI IDs</div>
    <div><b>{stats["unique_account_like_ids"]}</b> unique account-like IDs</div>
    <div><b>{stats["unique_bank_refs"]}</b> unique bank refs</div>
    <div><b>{stats["upi_rows"]}</b> UPI rows</div>
    <div><b>{stats["bank_ref_rows"]}</b> bank-ref rows, <b>{stats["other_rows"]}</b> other</div>
  </div>
  <div style="font-size:12px;color:#475569;margin-top:6px;">Grouping IDs: {html.escape(ids_text)}</div>
</div>
""",
        unsafe_allow_html=True,
    )


def _render_id_explainer() -> None:
    with st.expander("IDs and what they do", expanded=False):
        st.markdown(
            """
- **Bank ref / UTR**: the bank's transaction reference. Suggestions try this first because matching ref usually means the same payment.
- **UPI ID**: a handle like `name@bank`. It points to the person or merchant when the statement includes it.
- **Long ID**: a long number found in particulars. It can be an account, phone, or payment-side identifier.
- **App key**: this app's internal transaction key. It is only for adding the exact stored row to a group.
- **Source tag**: where the row came from, such as `default` or `phonepe`. This is not your manual group name.
""",
        )


def _grid_selected_keys(grid_result) -> list[str]:
    selected_rows = []
    if isinstance(grid_result, dict):
        selected_rows = grid_result.get("selected_rows") or []
    else:
        selected_rows = getattr(grid_result, "selected_rows", []) or []
    if isinstance(selected_rows, pd.DataFrame):
        selected_rows = selected_rows.to_dict("records")
    return [row.get("txn_key") for row in selected_rows if isinstance(row, dict) and row.get("txn_key")]


def _transaction_frame(rows: list[dict]) -> pd.DataFrame:
    display_rows = []
    for row in rows:
        ids = _identity_values(row)
        id_parts = [
            *[f"Bank ref: {value}" for value in ids["bank_ref"]],
            *[f"UPI: {value}" for value in ids["upi_id"]],
            *[f"Long: {value}" for value in ids["long_id"]],
        ]
        display_rows.append(
            {
                "transaction": " | ".join(
                    [
                        row.get("txn_date") or "No date",
                        amount_label(signed_amount(row)),
                        _display_description(row) or "No description",
                    ]
                ),
                "ids": " | ".join(id_parts),
                "txn_key": row.get("txn_key") or "",
            }
        )
    return pd.DataFrame(display_rows)


def _selection_grid(frame: pd.DataFrame, key: str, height: int):
    builder = GridOptionsBuilder.from_dataframe(frame)
    builder.configure_default_column(sortable=True, filter=True, resizable=True, wrapText=True, autoHeight=True)
    builder.configure_selection(
        selection_mode="multiple",
        use_checkbox=True,
        header_checkbox=True,
        header_checkbox_filtered_only=False,
        suppressRowClickSelection=True,
    )
    builder.configure_grid_options(rowHeight=40)
    builder.configure_column("txn_key", hide=True)
    builder.configure_column("transaction", header_name="Transaction", flex=2, minWidth=430)
    builder.configure_column("ids", header_name="IDs", flex=1, minWidth=260)
    return AgGrid(
        frame,
        gridOptions=builder.build(),
        height=height,
        update_mode=GridUpdateMode.SELECTION_CHANGED,
        data_return_mode=DataReturnMode.FILTERED_AND_SORTED,
        show_toolbar=False,
        show_search=False,
        show_download_button=False,
        key=key,
    )


def _remember_added_suggestions(group_id: str, txn_key: str, keys: list[str]) -> None:
    state_key = _state_key("added_suggestions", group_id, txn_key)
    current = set(st.session_state.get(state_key) or [])
    current.update(key for key in keys if key)
    st.session_state[state_key] = sorted(current)


def _hidden_suggestion_keys(group_id: str, txn_key: str) -> set[str]:
    return set(st.session_state.get(_state_key("added_suggestions", group_id, txn_key)) or [])


def _row_search_blob(row: dict) -> str:
    parts = [
        row.get("description"),
        row.get("ref"),
        row.get("counterparty"),
        row.get("entity_name"),
        row.get("txn_key"),
    ]
    ids = _identity_values(row)
    parts.extend(ids["upi_id"])
    parts.extend(ids["long_id"])
    return " ".join(str(part or "") for part in parts).lower()


def _search_rows(rows: list[dict], query: str, limit: int = 150) -> list[dict]:
    tokens = [token for token in re.split(r"[\s,]+", query.lower().strip()) if token]
    if not tokens:
        return []
    matches = []
    for row in rows:
        if is_phonepe(row):
            continue
        blob = _row_search_blob(row)
        if all(token in blob for token in tokens):
            matches.append(row)
        if len(matches) >= limit:
            break
    return matches


def _add_keys_to_group(token: str, group_id: str, txn_keys: list[str]) -> int | None:
    keys = [key for key in dict.fromkeys(txn_keys) if key]
    if not keys:
        st.warning("Select at least one transaction first.")
        return None
    result = add_transaction_group_members(token, group_id, keys)
    _cached_group_suggestions.clear()
    matched = int(result.get("matched") or 0)
    if matched:
        st.success(f"Added {matched} transaction(s).")
    else:
        st.warning("No matching bank-ledger transactions were added.")
    return matched


def _load_group_members(token: str, active_group: dict | None) -> list[dict]:
    if not active_group:
        return []
    try:
        return transaction_group_members(token, active_group.get("group_id"))
    except Exception as exc:
        st.error(str(exc))
        return []


def _render_id_search(token: str, rows: list[dict], active_group: dict | None, search_rows_loader=None) -> None:
    with st.expander("Find by UPI ID / name / ref", expanded=False):
        query = st.text_input("Search", placeholder="jaluprakash, gauri, safegold, UTR")
        if not query:
            st.caption("Searches all bank-ledger rows for the current Source/Tool filters after you type.")
            return
        source_rows = rows
        if search_rows_loader:
            try:
                source_rows = search_rows_loader()
            except Exception as exc:
                st.warning(f"Could not load full search rows: {exc}")
        search_state_key = _state_key("added_search", active_group.get("group_id") if active_group else "none", query)
        hidden_keys = set(st.session_state.get(search_state_key) or [])
        matches = [row for row in _search_rows(source_rows, query) if row.get("txn_key") not in hidden_keys]
        if not matches:
            st.caption("No matching bank-ledger rows.")
            return
        frame = _transaction_frame(matches)
        grid_result = _selection_grid(
            frame,
            key=_state_key("id_search_grid", active_group.get("group_id") if active_group else "none", query),
            height=min(360, max(170, 36 * (len(frame) + 1))),
        )
        selected_keys = _grid_selected_keys(grid_result)
        if st.button("Add selected search matches", width="stretch", disabled=not active_group):
            if not active_group:
                st.warning("Create or select a group before adding matches.")
                return
            matched = _add_keys_to_group(token, active_group.get("group_id"), selected_keys)
            if matched:
                st.session_state[search_state_key] = sorted(hidden_keys | set(selected_keys))
                st.rerun()


def render_manual_groups_panel(
    token: str,
    rows: list[dict] | None = None,
    search_rows_loader=None,
) -> tuple[list[dict], dict | None, list[dict]]:
    st.subheader("Groups")
    try:
        groups = transaction_groups(token)
    except Exception as exc:
        st.error(str(exc))
        groups = []

    active_group = None
    active_members: list[dict] = []
    if groups:
        group_options = {row.get("name") or row.get("group_id"): row for row in groups}
        selected = st.selectbox("Active group", list(group_options.keys()))
        active_group = group_options[selected]
        active_members = _load_group_members(token, active_group)
        _active_group_badge(active_group, active_members)
    else:
        st.caption("No groups yet.")

    with st.expander("Create group", expanded=False):
        with st.form("create_manual_group", clear_on_submit=True):
            name = st.text_input("New group name")
            submitted = st.form_submit_button("Create group")
            if submitted:
                try:
                    create_transaction_group(token, name)
                    _cached_group_suggestions.clear()
                    st.success("Group saved.")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))

    if groups:
        with st.expander("All groups", expanded=False):
            group_frame = pd.DataFrame(
                [
                    {
                        "group": row.get("name"),
                        "transactions": row.get("member_count") or 0,
                        "created": row.get("created_at"),
                    }
                    for row in groups
                ]
            )
            st.dataframe(group_frame, width="stretch", hide_index=True, height=180)

    _render_id_explainer()
    _render_id_search(token, rows or [], active_group, search_rows_loader)
    return groups, active_group, active_members


def render_selected_transaction_grouping(token: str, selected_row: dict | None, active_group: dict | None) -> None:
    if not selected_row:
        st.caption("Select a transaction to group it.")
        return
    if is_phonepe(selected_row):
        st.info("PhonePe rows are extract-and-view only and are not available for manual grouping.")
        return
    if not active_group:
        st.caption("Create or select a group before adding transactions.")
        return

    txn_key = selected_row.get("txn_key")
    if not txn_key:
        st.warning("This transaction has no stable txn_key, so it cannot be manually grouped.")
        return

    group_id = active_group.get("group_id")
    st.caption(f"Active group: {active_group.get('name')}")
    if st.button("Add selected transaction to group", width="stretch"):
        try:
            matched = _add_keys_to_group(token, group_id, [txn_key])
            if matched:
                st.rerun()
        except Exception as exc:
            st.error(str(exc))

    try:
        suggestions = _cached_group_suggestions(token, txn_key, group_id)
    except Exception as exc:
        st.warning(f"Suggestions unavailable: {exc}")
        suggestions = {"rows": []}

    hidden_keys = _hidden_suggestion_keys(group_id, txn_key)
    rows = [
        row
        for row in suggestions.get("rows") or []
        if not is_phonepe(row) and row.get("txn_key") not in hidden_keys
    ]
    reason = SUGGESTION_LABELS.get(suggestions.get("reason"), suggestions.get("reason") or "same id")
    st.caption(f"Suggestions: {reason}. Use the table header checkbox to select all visible rows.")
    if not rows:
        st.caption("No ungrouped matching transactions found.")
        return

    suggestion_frame = _transaction_frame(rows)
    grid_result = _selection_grid(
        suggestion_frame,
        key=_state_key("suggestions_grid", group_id, txn_key),
        height=min(460, max(180, 37 * (len(suggestion_frame) + 1))),
    )
    selected_keys = _grid_selected_keys(grid_result)
    if st.button("Add selected suggestions", width="stretch"):
        try:
            matched = _add_keys_to_group(token, group_id, selected_keys)
            if matched:
                _remember_added_suggestions(group_id, txn_key, selected_keys)
                st.rerun()
        except Exception as exc:
            st.error(str(exc))


def render_group_members(token: str, active_group: dict | None, rows: list[dict] | None = None) -> None:
    if not active_group:
        return
    rows = rows if rows is not None else _load_group_members(token, active_group)
    bank_rows = [row for row in rows if not is_phonepe(row)]
    with st.expander("Group members", expanded=False):
        if not bank_rows:
            st.caption("Active group has no bank-ledger members yet.")
            return
        member_options = {
            " | ".join(
                [
                    row.get("txn_date") or "No date",
                    amount_label(signed_amount(row)),
                    _display_description(row) or "No description",
                ]
            ): row
            for row in bank_rows
            if row.get("txn_key")
        }
        if member_options:
            selected = st.selectbox("Remove from group", list(member_options.keys()))
            selected_row = member_options[selected]
            if st.button("Remove selected member", width="stretch"):
                try:
                    result = remove_transaction_group_member(
                        token,
                        active_group.get("group_id"),
                        selected_row.get("txn_key"),
                    )
                    _cached_group_suggestions.clear()
                    removed = int(result.get("removed") or 0)
                    if removed:
                        st.success("Removed from group.")
                        st.rerun()
                    else:
                        st.warning("That transaction was not in this group.")
                except Exception as exc:
                    st.error(str(exc))
        frame = pd.DataFrame(
            [
                {
                    "date": row.get("txn_date"),
                    "amount": amount_label(signed_amount(row)),
                    "description": _display_description(row),
                    "bank_ref": row.get("ref"),
                    "upi_id": ", ".join(_identity_values(row)["upi_id"]),
                    "account_like_id": ", ".join(_identity_values(row)["long_id"]),
                    "grouped_at": row.get("grouped_at"),
                }
                for row in bank_rows
            ]
        )
        st.dataframe(frame, width="stretch", hide_index=True, height=260)
        return
