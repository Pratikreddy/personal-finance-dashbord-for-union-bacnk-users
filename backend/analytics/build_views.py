from __future__ import annotations

from collections import defaultdict
from datetime import datetime


def monthly_aggregates(rows):
    bucket = defaultdict(lambda: {"debit": 0.0, "credit": 0.0})
    for row in rows:
        date = row.get("txn_date")
        if not date:
            continue
        month = date[:7]
        bucket[month]["debit"] += float(row.get("debit") or 0.0)
        bucket[month]["credit"] += float(row.get("credit") or 0.0)
    points = []
    for month in sorted(bucket.keys()):
        debit = bucket[month]["debit"]
        credit = bucket[month]["credit"]
        points.append({"month": month, "debit": debit, "credit": credit, "net": credit - debit})
    return points


def balance_trend(rows):
    series = []
    for row in sorted(rows, key=lambda r: r.get("txn_date") or ""):
        if row.get("balance") is None:
            continue
        series.append({"date": row.get("txn_date"), "balance": row.get("balance")})
    return series


def monthly_with_gaps(rows):
    bucket = defaultdict(lambda: {"debit": 0.0, "credit": 0.0})
    dates = []
    for row in rows:
        date = row.get("txn_date")
        if not date:
            continue
        dates.append(date)
        month = date[:7]
        bucket[month]["debit"] += float(row.get("debit") or 0.0)
        bucket[month]["credit"] += float(row.get("credit") or 0.0)

    if not dates:
        return []

    parsed = [datetime.fromisoformat(d).date() for d in dates]
    start = min(parsed)
    end = max(parsed)

    months = []
    cur = datetime(start.year, start.month, 1).date()
    end_m = datetime(end.year, end.month, 1).date()
    while cur <= end_m:
        months.append(cur.strftime("%Y-%m"))
        year = cur.year + (cur.month // 12)
        month = 1 if cur.month == 12 else cur.month + 1
        cur = datetime(year, month, 1).date()

    points = []
    for month in months:
        if month in bucket:
            debit = bucket[month]["debit"]
            credit = bucket[month]["credit"]
            points.append({"month": month, "debit": debit, "credit": credit, "net": credit - debit})
        else:
            points.append({"month": month, "debit": None, "credit": None, "net": None})
    return points


def flow_by_interval(rows, interval: str):
    bucket = defaultdict(lambda: {"debit": 0.0, "credit": 0.0})
    for row in rows:
        date = row.get("txn_date")
        if not date:
            continue
        if interval == "day":
            key = date[:10]
        elif interval == "week":
            try:
                dt = datetime.fromisoformat(date)
                iso_year, iso_week, _ = dt.isocalendar()
                key = f"{iso_year}-W{iso_week:02d}"
            except ValueError:
                continue
        else:
            key = date[:7]
        bucket[key]["debit"] += float(row.get("debit") or 0.0)
        bucket[key]["credit"] += float(row.get("credit") or 0.0)
    points = []
    for key in sorted(bucket.keys()):
        debit = bucket[key]["debit"]
        credit = bucket[key]["credit"]
        points.append({"period": key, "debit": debit, "credit": credit, "net": credit - debit})
    return points
