"""Run configured public sources independently of the web server."""
import re
from contextlib import closing

from . import intake, nbzhaokao, sources, storage
from .collector import collection_lock, timestamp


def configured_sources(database):
    with closing(storage.connect(database)) as connection:
        return connection.execute(
            "SELECT * FROM collection_sources ORDER BY kind DESC, source"
        ).fetchall()


def parse_keywords(value):
    keywords = list(dict.fromkeys(part.strip() for part in re.split(r"[,，、\n]+", value) if part.strip()))
    if not keywords or len(keywords) > 10 or any(len(word) > 40 for word in keywords):
        raise ValueError("请输入 1 至 10 个关键词，每个最多 40 字")
    return keywords


def ningbo_keywords(database):
    with closing(storage.connect(database)) as connection:
        row = connection.execute(
            "SELECT keywords FROM collection_keywords WHERE source = ?", (nbzhaokao.ROOT,)
        ).fetchone()
    return row["keywords"] if row else "AI 应用、大模型"


def save_sources(database, listings, articles, ningbo_enabled=False, ningbo_keywords=""):
    enabled = set(listings)
    if enabled.difference(sources.LISTINGS):
        raise ValueError("存在不支持的招聘栏目")
    urls = set()
    for line in articles.splitlines():
        if line.strip():
            urls.add(sources.validate_article_url(line.strip()))
    if len(urls) > 10:
        raise ValueError("最多配置 10 条公告或公众号文章链接")
    keywords = parse_keywords(ningbo_keywords) if ningbo_enabled else []
    with closing(storage.connect(database)) as connection, connection:
        connection.execute("DELETE FROM collection_sources")
        connection.executemany(
            "INSERT INTO collection_sources(source, kind, enabled) VALUES (?, ?, ?)",
            [(url, "listing", int(url in enabled)) for url in sources.LISTINGS]
            + [(url, "article", 1) for url in sorted(urls)]
            + ([(nbzhaokao.ROOT, "nbzhaokao", 1)] if ningbo_enabled else []),
        )
        if ningbo_enabled:
            connection.execute("INSERT INTO collection_keywords(source, keywords) VALUES (?, ?)",
                               (nbzhaokao.ROOT, "、".join(keywords)))


def history(database):
    with closing(storage.connect(database)) as connection:
        latest = connection.execute(
            "SELECT * FROM runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        success = connection.execute(
            "SELECT finished_at FROM runs WHERE status = 'success' AND EXISTS"
            " (SELECT 1 FROM run_sources WHERE run_id = runs.id) ORDER BY id DESC LIMIT 1"
        ).fetchone()
        rows = connection.execute("""
            SELECT current.*, runs.started_at, (
                SELECT MAX(previous.finished_at) FROM run_sources AS prior
                JOIN runs AS previous ON previous.id = prior.run_id
                WHERE prior.source = current.source AND prior.status = 'success'
            ) AS last_success
            FROM run_sources AS current JOIN runs ON runs.id = current.run_id
            WHERE current.run_id = (SELECT MAX(o.run_id) FROM run_sources AS o WHERE o.source = current.source)
            ORDER BY current.source
        """).fetchall()
    return latest, success["finished_at"] if success else None, rows


def collect(database, trigger):
    storage.initialize(database)
    with collection_lock(database), closing(storage.connect(database)) as connection:
        configured = configured_sources(database)
        active = sorted((row for row in configured if row["enabled"]),
                        key=lambda row: row["kind"] != "nbzhaokao")
        keywords = parse_keywords(ningbo_keywords(database)) if any(
            row["kind"] == "nbzhaokao" for row in active
        ) else []
        with connection:
            connection.execute(
                "UPDATE runs SET status = 'failed', finished_at = ?, error = ? WHERE status = 'running'",
                (timestamp(), "上次采集异常中断"),
            )
            run_id = connection.execute(
                "INSERT INTO runs(started_at, status, trigger) VALUES (?, 'running', ?)",
                (timestamp(), trigger),
            ).lastrowid
        cached = {}
        total_added, total_updated, states = set(), set(), []
        for row in active:
            url = row["source"]
            added, updated, errors = set(), set(), []
            succeeded = 0
            try:
                if row["kind"] == "nbzhaokao":
                    links = nbzhaokao.discover(keywords)
                elif row["kind"] == "listing":
                    links = sources.listing_links(url)[:5]
                else:
                    links = [url]
                for link in links:
                    if link not in cached:
                        try:
                            if row["kind"] == "nbzhaokao":
                                cached[link] = intake.read_and_store_article(database, link, keywords=keywords)
                            else:
                                cached[link] = intake.read_and_store_article(database, link)
                        except (OSError, ValueError) as exc:
                            cached[link] = "failed", set(), set(), str(exc)
                    status, new, changed, error = cached[link]
                    if status == "read":
                        succeeded += 1
                    else:
                        errors.append(f"{link}：{error or '公告待核实'}")
                    added.update(new)
                    updated.update(changed)
            except (OSError, ValueError) as exc:
                errors.append(str(exc))
            status = "success"
            if errors:
                status = "partial" if succeeded or added or updated else "failed"
            states.append(status)
            total_added.update(added)
            total_updated.update(updated)
            with connection:
                connection.execute(
                    "INSERT INTO run_sources(run_id, source, status, added, updated, error)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (run_id, url, status, len(added), len(updated - added), "\n".join(errors) or None),
                )
        status, error = "success", None
        if not states:
            status, error = "failed", "请先在设置中启用采集来源"
        elif all(state == "failed" for state in states):
            status, error = "failed", "所有来源均未完成采集"
        elif any(state != "success" for state in states):
            status, error = "partial", "部分来源待核实或读取失败"
        with connection:
            connection.execute(
                "UPDATE runs SET finished_at = ?, status = ?, added = ?, updated = ?, error = ? WHERE id = ?",
                (timestamp(), status, len(total_added), len(total_updated - total_added), error, run_id),
            )
        return dict(connection.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone())
