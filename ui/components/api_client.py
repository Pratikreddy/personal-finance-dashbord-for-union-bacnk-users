from __future__ import annotations

import os

import requests


def _api_base():
    host = os.getenv("API_HOST", "localhost")
    port = os.getenv("API_PORT", "8071")
    return os.getenv("API_URL", f"http://{host}:{port}")


def _headers(token: str | None):
    if not token:
        return {}
    return {"Authorization": f"Bearer {token}"}


def request(method: str, path: str, token: str | None = None, **kwargs):
    url = _api_base() + path
    timeout = kwargs.pop("timeout", 60)
    resp = requests.request(method, url, headers=_headers(token), timeout=timeout, **kwargs)
    if resp.status_code >= 400:
        raise RuntimeError(resp.text)
    return resp.json()


def register(email: str, password: str):
    return request("POST", "/auth/register", json={"email": email, "password": password})


def login(email: str, password: str):
    return request("POST", "/auth/login", json={"email": email, "password": password})


def me(token: str):
    return request("GET", "/auth/me", token)


def extract(token: str, folder_path: str, password: str | None, account_hint: str | None = None):
    return request(
        "POST",
        "/extract",
        token,
        json={"folder_path": folder_path, "password": password, "account_hint": account_hint},
        timeout=1800,
    )


def addnewdata(token: str, folder_path: str, password: str | None, account_hint: str | None = None):
    return request(
        "POST",
        "/addnewdata",
        token,
        json={"folder_path": folder_path, "password": password, "account_hint": account_hint},
        timeout=1800,
    )


def extract_uploads(token: str, files, password: str | None, account_hint: str | None = None):
    upload_files = []
    for file in files:
        upload_files.append(("files", (file.name, file.getvalue(), "application/pdf")))
    data = {}
    if password:
        data["password"] = password
    if account_hint:
        data["account_hint"] = account_hint
    return request(
        "POST",
        "/extract_upload",
        token,
        files=upload_files,
        data=data,
        timeout=1800,
    )


def import_phonepe_paths(
    token: str,
    paths: list[str],
    password: str | None = None,
    account_hint: str | None = None,
    group_id: str = "phonepe",
):
    return request(
        "POST",
        "/phonepe/import_paths",
        token,
        json={
            "paths": paths,
            "password": password,
            "account_hint": account_hint,
            "group_id": group_id,
        },
        timeout=1800,
    )


def reload_index(token: str):
    return request("POST", "/reload", token)


def local_settings(token: str):
    return request("GET", "/settings/local", token)


def save_local_settings(
    token: str,
    folder_path: str | None = None,
    account_number: str | None = None,
    customer_id: str | None = None,
    account_hint: str | None = None,
    extra_passwords: list[str] | None = None,
):
    payload = {}
    if folder_path is not None:
        payload["folder_path"] = folder_path
    if account_number is not None:
        payload["account_number"] = account_number
    if customer_id is not None:
        payload["customer_id"] = customer_id
    if account_hint is not None:
        payload["account_hint"] = account_hint
    if extra_passwords is not None:
        payload["extra_passwords"] = extra_passwords
    return request("POST", "/settings/local", token, json=payload)


def start_extract_folder_job(
    token: str,
    folder_path: str,
    password: str | None,
    account_hint: str | None = None,
    only_new: bool = False,
):
    params = {"only_new": "true"} if only_new else None
    return request(
        "POST",
        "/extract/jobs/folder",
        token,
        params=params,
        json={"folder_path": folder_path, "password": password, "account_hint": account_hint},
        timeout=60,
    )


def start_extract_upload_job(token: str, files, password: str | None, account_hint: str | None = None):
    upload_files = []
    for file in files:
        upload_files.append(("files", (file.name, file.getvalue(), "application/pdf")))
    data = {}
    if password:
        data["password"] = password
    if account_hint:
        data["account_hint"] = account_hint
    return request(
        "POST",
        "/extract/jobs/upload",
        token,
        files=upload_files,
        data=data,
        timeout=60,
    )


def current_extract_job(token: str):
    return request("GET", "/extract/jobs/current", token)


def extract_job(token: str, job_id: str):
    return request("GET", f"/extract/jobs/{job_id}", token)


def retry_extract_job(token: str, job_id: str, password: str | None = None):
    data = {}
    if password:
        data["password"] = password
    return request("POST", f"/extract/jobs/{job_id}/retry", token, data=data, timeout=60)


def statements(token: str):
    return request("GET", "/statements", token)


def statement(token: str, statement_id: str):
    return request("GET", f"/statements/{statement_id}", token)


def transactions(
    token: str,
    account_id: str | None = None,
    start: str | None = None,
    end: str | None = None,
    group_id: str | None = None,
    source_kind: str | None = None,
    extraction_tool: str | None = None,
    canonical: bool = True,
):
    params = {}
    if account_id:
        params["account_id"] = account_id
    if group_id:
        params["source_group_id"] = group_id
    if source_kind:
        params["source_kind"] = source_kind
    if extraction_tool:
        params["extraction_tool"] = extraction_tool
    if not canonical:
        params["canonical"] = "false"
    if start:
        params["from"] = start
    if end:
        params["to"] = end
    return request("GET", "/transactions", token, params=params)


def transaction_groups(token: str):
    return request("GET", "/transaction_groups", token)


def create_transaction_group(token: str, name: str):
    return request("POST", "/transaction_groups", token, json={"name": name})


def transaction_group_members(token: str, group_id: str):
    return request("GET", f"/transaction_groups/{group_id}/members", token)


def add_transaction_group_members(token: str, group_id: str, txn_keys: list[str]):
    return request("POST", f"/transaction_groups/{group_id}/members", token, json={"txn_keys": txn_keys})


def remove_transaction_group_member(token: str, group_id: str, txn_key: str):
    return request("DELETE", f"/transaction_groups/{group_id}/members/{txn_key}", token)


def transaction_group_suggestions(token: str, txn_key: str, group_id: str | None = None, limit: int = 50):
    params = {"txn_key": txn_key, "limit": limit}
    if group_id:
        params["group_id"] = group_id
    return request("GET", "/transaction_group_suggestions", token, params=params)


def transactions_by_counterparty(
    token: str,
    counterparty: str,
    account_id: str | None = None,
    start: str | None = None,
    end: str | None = None,
):
    params = {"counterparty": counterparty}
    if account_id:
        params["account_id"] = account_id
    if start:
        params["from"] = start
    if end:
        params["to"] = end
    return request("GET", "/transactions", token, params=params)


def alerts(token: str, severity: str | None = None):
    params = {"severity": severity} if severity else None
    return request("GET", "/alerts", token, params=params)


def analytics_monthly(token: str, account_id: str | None = None):
    params = {"account_id": account_id} if account_id else None
    return request("GET", "/analytics/monthly", token, params=params)


def analytics_charts(token: str, account_id: str | None = None):
    params = {"account_id": account_id} if account_id else None
    return request("GET", "/analytics/charts", token, params=params)


def analytics_flow(token: str, interval: str = "month", account_id: str | None = None):
    params = {"interval": interval}
    if account_id:
        params["account_id"] = account_id
    return request("GET", "/analytics/flow", token, params=params)


def analytics_txn_types(token: str, start: str | None = None, end: str | None = None):
    params = {}
    if start:
        params["from"] = start
    if end:
        params["to"] = end
    return request("GET", "/analytics/txn_types", token, params=params)


def analytics_counterparties(
    token: str,
    direction: str = "both",
    sort: str = "count",
    limit: int = 10,
    start: str | None = None,
    end: str | None = None,
):
    params = {"direction": direction, "sort": sort, "limit": limit}
    if start:
        params["from"] = start
    if end:
        params["to"] = end
    return request("GET", "/analytics/counterparties", token, params=params)


def analytics_counterparty_series(
    token: str,
    counterparty: str,
    interval: str = "month",
    start: str | None = None,
    end: str | None = None,
):
    params = {"counterparty": counterparty, "interval": interval}
    if start:
        params["from"] = start
    if end:
        params["to"] = end
    return request("GET", "/analytics/counterparty/series", token, params=params)


def analytics_alias_candidates(token: str, limit: int = 15, start: str | None = None, end: str | None = None):
    params = {"limit": limit}
    if start:
        params["from"] = start
    if end:
        params["to"] = end
    return request("GET", "/analytics/counterparty_alias_candidates", token, params=params)


def analytics_statement_metrics(token: str):
    return request("GET", "/analytics/statement_metrics", token)


def analytics_extraction(token: str, statement_id: str | None = None):
    params = {"statement_id": statement_id} if statement_id else None
    return request("GET", "/analytics/extraction", token, params=params)


def buckets(token: str):
    return request("GET", "/buckets", token)


def create_bucket(token: str, bucket_key: str, label: str | None = None):
    return request("POST", "/buckets", token, json={"bucket_key": bucket_key, "label": label})


def entities(token: str):
    return request("GET", "/entities", token)


def create_entity(token: str, canonical_name: str, bucket_id: str | None = None, kind: str = "unknown"):
    return request(
        "POST",
        "/entities",
        token,
        json={"canonical_name": canonical_name, "bucket_id": bucket_id, "kind": kind},
    )


def label_rules(token: str):
    return request("GET", "/labels/rules", token)


def create_label_rule(token: str, pattern: str, category: str):
    return request("POST", "/labels/rules", token, json={"pattern": pattern, "category": category})


def txn_labels(token: str, txn_key: str | None = None):
    params = {"txn_key": txn_key} if txn_key else None
    return request("GET", "/labels/txns", token, params=params)


def create_txn_label(token: str, txn_key: str, category: str, note: str | None = None):
    return request(
        "POST",
        "/labels/txns",
        token,
        json={"txn_key": txn_key, "category": category, "note": note},
    )


def counterparty_aliases(token: str):
    return request("GET", "/aliases/counterparties", token)


def create_counterparty_alias(
    token: str,
    pattern: str,
    canonical: str,
    bucket_id: str | None = None,
    kind: str | None = None,
):
    return request(
        "POST",
        "/aliases/counterparties",
        token,
        json={"pattern": pattern, "canonical": canonical, "bucket_id": bucket_id, "kind": kind},
    )


def create_counterparty_aliases_bulk(
    token: str,
    canonical: str,
    patterns: list[str],
    bucket_id: str | None = None,
    kind: str | None = None,
):
    return request(
        "POST",
        "/aliases/counterparties/bulk",
        token,
        json={"canonical": canonical, "patterns": patterns, "bucket_id": bucket_id, "kind": kind},
    )
