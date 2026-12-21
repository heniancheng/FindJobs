"""Persist source articles separately from the normalized jobs board."""

import json
from contextlib import closing
from itertools import islice
from urllib.parse import urlsplit

from . import evidence, jobs, nbzhaokao, sources, storage
from .collector import collection_lock, timestamp


def read_articles(database):
    with closing(storage.connect(database)) as connection:
        rows = connection.execute(
            "SELECT * FROM source_articles ORDER BY checked_at DESC, url LIMIT 50"
        ).fetchall()
    articles = []
    for row in rows:
        article = dict(row)
        article["evidence"] = json.loads(row["evidence"])
        article["evidence"]["fields"].extend(
            evidence.text_fields(row["manual_body"], row["url"], "手工补录")
        )
        articles.append(article)
    return articles


def collect_article(database, url):
    url = sources.validate_article_url(url)
    storage.initialize(database)
    with collection_lock(database):
        status, _, _, _ = read_and_store_article(database, url)
    return status


def read_and_store_article(database, url, *, keywords=None):
    """Read and project an article while the caller holds the collection lock."""
    article = sources.read_article(url)
    body = article.get("body") or ""
    ningbo = article.get("ningbo")
    fields = (nbzhaokao.extracted_fields(article, url, keywords) if ningbo
              else evidence.text_fields(body, url))
    warnings = []
    for attachment in islice(dict.fromkeys(article.get("attachments", [])), 5):
        try:
            data = sources.fetch(attachment, {urlsplit(url).hostname}, max_bytes=5_000_000)
            extracted = evidence.attachment_fields(attachment, data)
            if not extracted:
                warnings.append({"url": attachment, "error": "附件没有可识别的字段，待核实"})
            fields.extend(extracted)
        except evidence.ATTACHMENT_ERRORS as error:
            warnings.append({"url": attachment, "error": str(error)})
    status = "pending" if article["status"] == "pending" or warnings else "read"
    fresh_fields = list(fields)
    checked_at = timestamp()
    with closing(storage.connect(database)) as connection, connection:
        existing = connection.execute(
            "SELECT evidence FROM source_articles WHERE url = ?", (url,)
        ).fetchone()
        if existing:
            prior = json.loads(existing["evidence"])["fields"]
            checked = {(field["url"], field["kind"]) for field in fields}
            fields.extend(field for field in prior if (field["url"], field["kind"]) not in checked)
        connection.execute(
            """INSERT INTO source_articles
                (url, title, organization, body, status, error, evidence, checked_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(url) DO UPDATE SET
                  title = COALESCE(NULLIF(excluded.title, ''), source_articles.title),
                  organization = COALESCE(NULLIF(excluded.organization, ''), source_articles.organization),
                  body = COALESCE(NULLIF(excluded.body, ''), source_articles.body),
                  status = excluded.status, error = excluded.error,
                  evidence = excluded.evidence, checked_at = excluded.checked_at""",
            (url, article.get("title") or "", article.get("organization") or "", body,
             status, article.get("error"), json.dumps({"fields": fields, "warnings": warnings},
                                                      ensure_ascii=False), checked_at),
        )
        added, updated = jobs.project(
            connection, url, fresh_fields, checked_at,
            source_alias=ningbo.get("url") if ningbo else None,
        )
    errors = [warning["error"] for warning in warnings]
    if article.get("error"):
        errors.insert(0, article["error"])
    return status, added, updated, "；".join(errors) or None


def supplement(database, url, body):
    url = sources.validate_article_url(url)
    body = body.strip()
    if not body or len(body) > 100_000:
        raise ValueError("请输入 1 至 100000 字的正文")
    with collection_lock(database), closing(storage.connect(database)) as connection, connection:
        cursor = connection.execute(
            "UPDATE source_articles SET manual_body = ? WHERE url = ?", (body, url)
        )
        if cursor.rowcount != 1:
            raise ValueError("请先采集文章链接，再补录正文")
        jobs.project(connection, url, evidence.text_fields(body, url, "手工补录"), timestamp())
