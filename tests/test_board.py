import json
import tempfile
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from findjobs import board, storage


class BoardTests(unittest.TestCase):
    def test_groups_filters_and_favorites(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "board.sqlite"
            storage.initialize(database)
            today = date.today()
            with closing(storage.connect(database)) as connection, connection:
                connection.execute(
                    "INSERT INTO jobs (source_id, title, organization, location, source_url, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ("one", "科研助理", "大学", "成都", "https://example.org/job", today.isoformat(), today.isoformat()),
                )
                connection.execute(
                    "INSERT INTO projected_jobs (job_id, fields, evidence) VALUES (1, ?, ?)",
                    (json.dumps({"单位类型": "高校", "学历": "硕士",
                                 "报名截止时间": (today + timedelta(days=6)).isoformat()}), "{}"),
                )
            self.assertTrue(storage.set_favorite(database, 1, True))
            rows, _ = storage.read_board(database)
            fields = {1: {"单位类型": "高校", "学历": "硕士",
                          "报名截止时间": (today + timedelta(days=6)).isoformat()}}
            result = board.entries(database, rows, fields, {}, {"location": "成都", "degree": "硕士"})
            self.assertEqual(len(result), 1)
            self.assertTrue(all(result[0][key] for key in ("new", "closing", "favorite")))
            self.assertEqual(board.entries(database, rows, fields, {}, {"location": "北京"}), [])
            self.assertEqual(board.entries(database, rows, fields, {}, {
                "deadline_from": (today + timedelta(days=7)).isoformat(),
            }), [])
            self.assertTrue(storage.set_favorite(database, 1, False))
            self.assertEqual(storage.favorite_ids(database), set())

    def test_deadline_dates(self):
        self.assertEqual(board.deadline_date("2027年1月5日 17:00"), date(2027, 1, 5))
        self.assertIsNone(board.deadline_date("2027-02-30"))
        self.assertIsNone(board.deadline_date("待核实"))
