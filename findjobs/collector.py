"""Collect normalized local announcement samples into the board."""
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from . import storage


class CollectionBusy(RuntimeError):
    """Another collection is already running."""


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def collection_lock(db_path):
    lock_path = Path(str(db_path) + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as handle:
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise CollectionBusy("采集任务正在运行") from exc
        try:
            yield
        finally:
            if os.name == "nt":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def read_fixture(fixture_path):
    with Path(fixture_path).open(encoding="utf-8-sig") as handle:
        records = json.load(handle)
    if not isinstance(records, list) or not records:
        raise ValueError("样本必须是非空岗位列表")
    result = []
    identities = set()
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("岗位必须为对象")
        fields = {}
        for key in ("source_id", "title", "organization", "location", "source_url"):
            value = record.get(key)
            if not isinstance(value, str) or not value.strip():
                raise ValueError("岗位缺少有效字段：" + key)
            fields[key] = value.strip()
        url = urlsplit(fields["source_url"])
        if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password:
            raise ValueError("来源链接必须是有效的 HTTP(S) 地址")
        if fields["source_id"] in identities:
            raise ValueError("样本中存在重复来源岗位编号")
        identities.add(fields["source_id"])
        result.append(fields)
    return result


def collect(db_path, fixture_path):
    storage.initialize(db_path)
    with collection_lock(db_path):
        connection = storage.connect(db_path)
        try:
            started = timestamp()
            with connection:
                connection.execute(
                    "UPDATE runs SET status = 'failed', finished_at = ?, error = ? WHERE status = 'running'",
                    (started, "上次采集异常中断"),
                )
                cursor = connection.execute(
                    "INSERT INTO runs (started_at, status) VALUES (?, 'running')", (started,)
                )
                run_id = cursor.lastrowid
            try:
                records = read_fixture(fixture_path)
                added = updated = 0
                with connection:
                    for record in records:
                        existing = connection.execute(
                            "SELECT * FROM jobs WHERE source_id = ?", (record["source_id"],)
                        ).fetchone()
                        values = tuple(record[key] for key in ("title", "organization", "location", "source_url"))
                        if existing is None:
                            connection.execute(
                                "INSERT INTO jobs (source_id, title, organization, location, source_url, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                                (record["source_id"], *values, started, started),
                            )
                            added += 1
                        elif values != tuple(existing[key] for key in ("title", "organization", "location", "source_url")):
                            connection.execute(
                                "UPDATE jobs SET title = ?, organization = ?, location = ?, source_url = ?, updated_at = ? WHERE id = ?",
                                (*values, started, existing["id"]),
                            )
                            updated += 1
                    connection.execute(
                        "UPDATE runs SET status = 'success', finished_at = ?, added = ?, updated = ? WHERE id = ?",
                        (timestamp(), added, updated, run_id),
                    )
            except (OSError, ValueError, sqlite3.Error) as exc:
                with connection:
                    connection.execute(
                        "UPDATE runs SET status = 'failed', finished_at = ?, error = ? WHERE id = ?",
                        (timestamp(), str(exc), run_id),
                    )
            return dict(connection.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone())
        finally:
            connection.close()
