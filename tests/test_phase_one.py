import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from findjobs.collector import collection_lock
from findjobs.web import create_app


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "announcements.json"


class PhaseOneTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.database = Path(temporary.name) / "本地 数据" / "jobs.sqlite"

    def collect(self, fixture):
        return subprocess.run(
            [
                sys.executable, "-m", "findjobs.cli", "--db", str(self.database),
                "collect", "--fixture", str(fixture),
            ],
            cwd=ROOT,
            capture_output=True,
            timeout=15,
        )

    def test_empty_board(self):
        response = create_app(self.database).test_client().get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("暂无岗位", response.get_data(as_text=True))

    def test_cli_writes_jobs_runs_and_preserves_previous_records(self):
        for _ in range(2):
            result = self.collect(FIXTURE)
            self.assertEqual(result.returncode, 0, result.stderr)

        changed = self.database.parent / "changed.json"
        records = json.loads(FIXTURE.read_text(encoding="utf-8"))
        records[0]["title"] = "更新后的岗位"
        changed.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
        result = self.collect(changed)
        self.assertEqual(result.returncode, 0, result.stderr)

        broken = self.database.parent / "broken.json"
        broken.write_text("{", encoding="utf-8")
        result = self.collect(broken)
        self.assertEqual(result.returncode, 1, result.stderr)

        with closing(sqlite3.connect(self.database)) as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 2)
            jobs = connection.execute("SELECT title FROM jobs").fetchall()
            self.assertEqual(len(jobs), 2)
            runs = connection.execute("SELECT status, added, updated FROM runs ORDER BY id").fetchall()
            self.assertEqual(runs, [("success", 2, 0), ("success", 0, 0), ("success", 0, 1), ("failed", 0, 0)])

        response = create_app(self.database).test_client().get("/")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("成功", html)
        self.assertIn("失败", html)
        self.assertIn("查看公告", html)
        for (title,) in jobs:
            self.assertIn(title, html)

    def test_concurrent_collection_returns_busy(self):
        with collection_lock(self.database):
            result = self.collect(FIXTURE)
        self.assertEqual(result.returncode, 2, result.stderr)
        result = self.collect(FIXTURE)
        self.assertEqual(result.returncode, 0, result.stderr)
