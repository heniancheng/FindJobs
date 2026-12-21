"""Project source evidence into stable jobs and retain changes."""

import json
import re
import unicodedata
from collections import Counter
from contextlib import closing
from urllib.parse import urlsplit

from . import storage

TRACKED = {"报名条件", "报名截止时间", "学历", "专业", "年龄", "工作经验", "资格证书"}
UNKNOWN = {"未公布", "待核实", "未知", "暂无", "-", "—"}


def normalized(value):
    return "".join(unicodedata.normalize("NFKC", value).split()).casefold()


def split_jobs(fields):
    """Group table cells by row and labeled text by successive job names."""
    tables = {}
    texts = {}
    common_by_article = {}
    for field in fields:
        locator = field["locator"]
        row = re.match(r"^(.*第 \d+ 行)，第 \d+ 列$", locator)
        if row:
            key = (field["url"], row[1])
            tables.setdefault(key, []).append(field)
        else:
            key = (field["url"], field["kind"])
            texts.setdefault(key, []).append(field)
    for (url, _kind), entries in texts.items():
        for entry in entries:
            if entry["field"] == "岗位名称":
                break
            if entry["field"] in {"单位名称", "单位类型", "招聘批次", "更正原公告"}:
                common_by_article.setdefault(url, {})[entry["field"]] = entry
    groups = []
    for (url, locator), entries in tables.items():
        if any(entry["field"] == "岗位名称" for entry in entries):
            groups.append((url + "|表格", list(common_by_article.get(url, {}).values()) + entries))
    for (url, kind), entries in texts.items():
        common = []
        current = None
        for entry in entries:
            if entry["field"] == "岗位名称":
                current = list(common) + [entry]
                key_kind = "正文" if kind == "手工补录" else kind
                groups.append((url + "|" + key_kind, current))
            elif current is None:
                common.append(entry)
            else:
                current.append(entry)
    return groups


def identity_for(values):
    if values.get("岗位编号"):
        keys = ("单位名称", "招聘批次", "岗位编号")
    else:
        keys = ("单位名称", "招聘批次", "岗位名称", "工作地点")
    if not all(values.get(key) for key in keys):
        return None
    return json.dumps([normalized(values[key]) for key in keys], ensure_ascii=False)


def official(url):
    return urlsplit(url).hostname in {"rsc.cuit.edu.cn", "rsc.scu.edu.cn", "edu.sc.gov.cn", "www.cdtc.edu.cn"}


def row_identity(prefix, values):
    keys = ("岗位编号", "招聘批次") if values.get("岗位编号") else ("岗位名称", "工作地点", "招聘批次")
    return prefix + "|" + json.dumps([normalized(values.get(key, "")) for key in keys], ensure_ascii=False)


def project(connection, article_url, fields, checked_at, *, source_alias=None):
    """Apply one article inside the caller's transaction."""
    added_ids, updated_ids = set(), set()
    if fields and all(entry["kind"] == "手工补录" for entry in fields) and not any(
        entry["field"] == "岗位名称" for entry in fields
    ):
        existing = connection.execute(
            "SELECT DISTINCT p.job_id, p.identity, p.fields FROM projected_jobs p"
            " JOIN job_origins o ON o.job_id = p.job_id WHERE o.article_url = ?", (article_url,)
        ).fetchall()
        if len(existing) == 1:
            title = json.loads(existing[0]["fields"]).get("岗位名称")
            if title:
                fields = [{"field": "岗位名称", "value": title, "url": article_url,
                           "locator": "已有岗位", "kind": "手工补录"}] + fields
    groups = []
    unnamed_rows = Counter()
    identities = Counter()
    for prefix, entries in split_jobs(fields):
        selected = {}
        for entry in entries:
            if entry["value"] and entry["value"].strip() not in UNKNOWN:
                selected.setdefault(entry["field"], entry)
        values = {field: entry["value"] for field, entry in selected.items()}
        title = values.get("岗位名称")
        if not title:
            continue
        row_key = row_identity(prefix, values)
        identity = identity_for(values)
        groups.append((row_key, identity, values, selected))
        unnamed_rows[row_key] += 1
        identities[identity] += 1
    occurrences = Counter()
    represented = set()
    for row_key, identity, values, selected in groups:
        title = values["岗位名称"]
        if not values.get("岗位编号") and identities[identity] > 1:
            identity = None
        if identity:
            if identity in represented:
                continue
            represented.add(identity)
        if not identity and unnamed_rows[row_key] > 1:
            occurrences[row_key] += 1
            if occurrences[row_key] > 1:
                row_key += f"|{occurrences[row_key]}"
        origin = connection.execute(
            "SELECT o.job_id, p.identity FROM job_origins o JOIN projected_jobs p ON p.job_id = o.job_id"
            " WHERE o.article_url = ? AND o.row_key = ?",
            (article_url, row_key),
        ).fetchone()
        if not origin and any(entry["kind"] == "手工补录" for entry in selected.values()):
            candidates = connection.execute(
                "SELECT DISTINCT p.job_id, p.identity, p.fields FROM projected_jobs p"
                " JOIN job_origins o ON o.job_id = p.job_id WHERE o.article_url = ?", (article_url,)
            ).fetchall()
            matching = [candidate for candidate in candidates
                        if normalized(json.loads(candidate["fields"]).get("岗位名称", "")) == normalized(title)]
            if len(matching) == 1:
                origin = matching[0]
        if not origin and source_alias:
            candidates = connection.execute(
                "SELECT DISTINCT p.job_id, p.identity, p.fields FROM projected_jobs p"
                " JOIN job_origins o ON o.job_id = p.job_id WHERE o.article_url IN (?, ?)",
                (article_url, source_alias),
            ).fetchall()
            matched_titles = [candidate for candidate in candidates if normalized(
                json.loads(candidate["fields"]).get("岗位名称", "")
            ) == normalized(title)]
            if len(matched_titles) == 1:
                origin = matched_titles[0]
        if origin and identity and origin["identity"] and origin["identity"] != identity:
            origin = None
        matched = connection.execute(
            "SELECT job_id FROM projected_jobs WHERE identity = ?", (identity,)
        ).fetchone() if identity else None
        if origin:
            job_id = origin["job_id"]
        elif matched:
            job_id = matched["job_id"]
        else:
            source_id = "article:" + json.dumps([article_url, row_key, identity], ensure_ascii=False)
            cursor = connection.execute(
                "INSERT INTO jobs (source_id, title, organization, location, source_url, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (source_id, title, values.get("单位名称", ""), values.get("工作地点", ""),
                 article_url, checked_at, checked_at),
            )
            job_id = cursor.lastrowid
            added_ids.add(job_id)
        stored = connection.execute(
            "SELECT * FROM projected_jobs WHERE job_id = ?", (job_id,)
        ).fetchone()
        if not stored:
            connection.execute(
                "INSERT INTO projected_jobs (job_id, identity, fields, evidence) VALUES (?, ?, ?, ?)",
                (job_id, identity, "{}", "{}"),
            )
            previous, provenance = {}, {}
        else:
            previous = json.loads(stored["fields"])
            provenance = json.loads(stored["evidence"])
            if identity and not stored["identity"] and not matched:
                connection.execute("UPDATE projected_jobs SET identity = ? WHERE job_id = ?", (identity, job_id))
        for entry in selected.values():
            field, value = entry["field"], entry["value"]
            if not value:
                continue
            prior = previous.get(field)
            prior_entry = provenance.get(field, {})
            source = prior_entry.get("article_url")
            correction = selected.get("更正原公告", {})
            explicitly_corrected = (
                source and identity and correction.get("value") == source
                and correction.get("kind") != "手工补录"
                and official(article_url) and urlsplit(source).hostname == urlsplit(article_url).hostname
            )
            if prior and entry["kind"] == "手工补录" and prior_entry.get("kind") != "手工补录":
                continue
            if (prior and source != article_url and not explicitly_corrected
                    and (official(source or "") or not official(article_url))):
                continue
            if prior and normalized(prior) != normalized(value) and field in TRACKED:
                connection.execute(
                    "INSERT INTO job_changes (job_id, field, old_value, new_value, source_url, changed_at)"
                    " VALUES (?, ?, ?, ?, ?, ?)", (job_id, field, prior, value, article_url, checked_at),
                )
            if job_id not in added_ids and normalized(prior or "") != normalized(value):
                updated_ids.add(job_id)
            previous[field] = value
            provenance[field] = {**entry, "article_url": article_url}
        connection.execute(
            "UPDATE projected_jobs SET fields = ?, evidence = ? WHERE job_id = ?",
            (json.dumps(previous, ensure_ascii=False), json.dumps(provenance, ensure_ascii=False), job_id),
        )
        connection.execute(
            "UPDATE jobs SET title = ?, organization = ?, location = ?, updated_at = ? WHERE id = ?",
            (previous.get("岗位名称", title), previous.get("单位名称", ""),
             previous.get("工作地点", ""), checked_at, job_id),
        )
        connection.execute(
            "INSERT INTO job_origins (article_url, row_key, job_id) VALUES (?, ?, ?)"
            " ON CONFLICT(article_url, row_key) DO UPDATE SET job_id = excluded.job_id",
            (article_url, row_key, job_id),
        )
    return added_ids, updated_ids - added_ids


def read_job_fields(database):
    with closing(storage.connect(database)) as connection:
        rows = connection.execute("SELECT job_id, fields FROM projected_jobs").fetchall()
    return {row["job_id"]: json.loads(row["fields"]) for row in rows}


def rebuild(database):
    """Project stored article evidence without deleting existing jobs or history."""
    from .collector import collection_lock
    from . import evidence

    storage.initialize(database)
    with collection_lock(database), closing(storage.connect(database)) as connection, connection:
        rows = connection.execute(
            "SELECT * FROM source_articles ORDER BY checked_at, url"
        ).fetchall()
        for row in rows:
            fields = json.loads(row["evidence"])["fields"]
            if row["manual_body"]:
                fields = fields + evidence.text_fields(row["manual_body"], row["url"], "手工补录")
            project(connection, row["url"], fields, row["checked_at"])
    return len(rows)


def read_details(database, job_id):
    with closing(storage.connect(database)) as connection:
        job = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if job is None:
            return None
        projected = connection.execute(
            "SELECT * FROM projected_jobs WHERE job_id = ?", (job_id,)
        ).fetchone()
        sources = connection.execute(
            "SELECT DISTINCT a.url, a.title, a.status, a.checked_at FROM source_articles a JOIN job_origins o"
            " ON a.url = o.article_url WHERE o.job_id = ? ORDER BY a.url", (job_id,)
        ).fetchall()
        changes = connection.execute(
            "SELECT * FROM job_changes WHERE job_id = ? ORDER BY id DESC", (job_id,)
        ).fetchall()
    return {"job": dict(job), "fields": json.loads(projected["fields"]) if projected else {},
            "evidence": json.loads(projected["evidence"]) if projected else {},
            "sources": [dict(row) for row in sources], "changes": [dict(row) for row in changes],
            "missing": "待核实" if any(row["status"] == "pending" for row in sources) else "未公布"}
