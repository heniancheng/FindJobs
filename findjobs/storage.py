"""SQLite storage for the local board."""
import sqlite3
from pathlib import Path


def connect(db_path):
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path), timeout=5)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize(db_path):
    connection = connect(db_path)
    try:
        connection.execute("PRAGMA journal_mode = WAL")
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version > 5:
                raise RuntimeError("数据库版本高于应用支持的版本")
            if version == 0:
                connection.execute("""CREATE TABLE jobs (
                    id INTEGER PRIMARY KEY, source_id TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL, organization TEXT NOT NULL,
                    location TEXT NOT NULL, source_url TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                )""")
                connection.execute("""CREATE TABLE runs (
                    id INTEGER PRIMARY KEY, started_at TEXT NOT NULL,
                    finished_at TEXT, status TEXT NOT NULL,
                    added INTEGER NOT NULL DEFAULT 0,
                    updated INTEGER NOT NULL DEFAULT 0, error TEXT
                )""")
                connection.execute("PRAGMA user_version = 1")
            if version < 2:
                connection.execute("""CREATE TABLE source_articles (
                    url TEXT PRIMARY KEY, title TEXT NOT NULL, organization TEXT NOT NULL,
                    body TEXT NOT NULL, manual_body TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL, error TEXT, evidence TEXT NOT NULL,
                    checked_at TEXT NOT NULL
                )""")
                connection.execute("PRAGMA user_version = 2")
            if version < 3:
                connection.execute("""CREATE TABLE projected_jobs (
                    job_id INTEGER PRIMARY KEY REFERENCES jobs(id),
                    identity TEXT UNIQUE, fields TEXT NOT NULL, evidence TEXT NOT NULL
                )""")
                connection.execute("""CREATE TABLE job_origins (
                    article_url TEXT NOT NULL REFERENCES source_articles(url),
                    row_key TEXT NOT NULL, job_id INTEGER NOT NULL REFERENCES jobs(id),
                    PRIMARY KEY (article_url, row_key)
                )""")
                connection.execute("""CREATE TABLE job_changes (
                    id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL REFERENCES jobs(id),
                    field TEXT NOT NULL, old_value TEXT NOT NULL, new_value TEXT NOT NULL,
                    source_url TEXT NOT NULL, changed_at TEXT NOT NULL
                )""")
                connection.execute("""CREATE TABLE job_profile (
                    id INTEGER PRIMARY KEY CHECK (id = 1), original TEXT NOT NULL, criteria TEXT NOT NULL
                )""")
                connection.execute("PRAGMA user_version = 3")
            if version < 4:
                connection.execute("""CREATE TABLE favorites (
                    job_id INTEGER PRIMARY KEY REFERENCES jobs(id),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )""")
                connection.execute("ALTER TABLE runs ADD COLUMN trigger TEXT NOT NULL DEFAULT 'manual'")
                connection.execute("""CREATE TABLE run_sources (
                    run_id INTEGER NOT NULL REFERENCES runs(id), source TEXT NOT NULL,
                    status TEXT NOT NULL, added INTEGER NOT NULL DEFAULT 0,
                    updated INTEGER NOT NULL DEFAULT 0, error TEXT,
                    PRIMARY KEY (run_id, source)
                )""")
                connection.execute("""CREATE TABLE collection_sources (
                    source TEXT PRIMARY KEY, kind TEXT NOT NULL DEFAULT 'article',
                    enabled INTEGER NOT NULL DEFAULT 1
                )""")
                connection.execute("PRAGMA user_version = 4")
            if version < 5:
                connection.execute("""CREATE TABLE collection_keywords (
                    source TEXT PRIMARY KEY REFERENCES collection_sources(source) ON DELETE CASCADE,
                    keywords TEXT NOT NULL
                )""")
                connection.execute("PRAGMA user_version = 5")
    finally:
        connection.close()


def read_board(db_path):
    connection = connect(db_path)
    try:
        jobs = connection.execute("SELECT * FROM jobs ORDER BY id DESC").fetchall()
        runs = connection.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 20").fetchall()
        return jobs, runs
    finally:
        connection.close()


def set_favorite(db_path, job_id, favorite):
    connection = connect(db_path)
    try:
        with connection:
            if connection.execute("SELECT 1 FROM jobs WHERE id = ?", (job_id,)).fetchone() is None:
                return False
            if favorite:
                connection.execute("INSERT OR IGNORE INTO favorites (job_id) VALUES (?)", (job_id,))
            else:
                connection.execute("DELETE FROM favorites WHERE job_id = ?", (job_id,))
        return True
    finally:
        connection.close()


def favorite_ids(db_path):
    connection = connect(db_path)
    try:
        return {row[0] for row in connection.execute("SELECT job_id FROM favorites")}
    finally:
        connection.close()


def recent_run_sources(db_path):
    connection = connect(db_path)
    try:
        result = {}
        for row in connection.execute(
            "SELECT * FROM run_sources WHERE run_id IN (SELECT id FROM runs ORDER BY id DESC LIMIT 20)"
            " ORDER BY run_id DESC, source"
        ):
            result.setdefault(row["run_id"], []).append(row)
        return result
    finally:
        connection.close()
