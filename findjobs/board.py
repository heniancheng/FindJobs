"""Dashboard grouping and filters for local job records."""

import re
from contextlib import closing
from datetime import date, datetime, timedelta, timezone

from . import intent, storage


def deadline_date(value):
    """Read explicit calendar dates without inventing a time."""
    match = re.search(r"(?<!\d)(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})(?:日)?(?!\d)", value or "")
    if not match:
        return None
    try:
        return date(*(int(part) for part in match.groups()))
    except ValueError:
        return None


def local_created_date(value):
    try:
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        return timestamp.astimezone().date()
    except ValueError:
        return None


def entries(database, rows, fields, criteria, filters):
    favorites = storage.favorite_ids(database)
    with closing(storage.connect(database)) as connection:
        changed = {row[0] for row in connection.execute("SELECT DISTINCT job_id FROM job_changes")}
    today = date.today()
    first_new = today - timedelta(days=6)
    last_closing = today + timedelta(days=6)
    lower = deadline_date(filters.get("deadline_from"))
    upper = deadline_date(filters.get("deadline_to"))
    result = []
    for row in rows:
        values = fields.get(row["id"], {})
        deadline = deadline_date(values.get("报名截止时间", ""))
        created = local_created_date(row["created_at"])
        match, score, reasons = intent.match(row, values, criteria)
        entry = {
            "job": row, "fields": values, "result": match, "score": score, "reasons": reasons,
            "favorite": row["id"] in favorites, "changed": row["id"] in changed,
            "deadline": deadline, "new": bool(created and first_new <= created <= today),
            "closing": bool(deadline and today <= deadline <= last_closing),
        }
        if filters.get("match") == "yes" and match != "匹配":
            continue
        for key, value in (("location", row["location"]), ("organization_type", values.get("单位类型", "")),
                           ("degree", values.get("学历", ""))):
            term = filters.get(key, "").strip().casefold()
            if term and term not in value.casefold():
                break
        else:
            if (lower or upper) and not deadline:
                continue
            if (lower and deadline < lower) or (upper and deadline > upper):
                continue
            result.append(entry)
    order = {"匹配": 0, "待核实": 1, "不匹配": 2, "未设置": 0}
    result.sort(key=lambda entry: (order[entry["result"]], -entry["score"], -entry["job"]["id"]))
    return result
