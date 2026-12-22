import json
import tempfile
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from findjobs import board, storage
from findjobs.web import create_app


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


class BoardPageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        database = Path(temporary.name) / "board.sqlite"
        self.client = create_app(database).test_client()
        today = date.today()
        with closing(storage.connect(database)) as connection, connection:
            connection.executemany(
                "INSERT INTO jobs (source_id, title, location, created_at, updated_at, organization, source_url)"
                " VALUES (?, ?, ?, ?, ?, '大学', 'https://example.org/job')",
                [
                    ("recent", "近期岗位甲", "宁波", today.isoformat(), today.isoformat()),
                    ("older", "历史岗位乙", "成都", (today - timedelta(days=30)).isoformat(), today.isoformat()),
                ],
            )
            connection.execute(
                "INSERT INTO projected_jobs (job_id, fields, evidence) VALUES (1, ?, '{}')",
                (json.dumps({"报名截止时间": today.isoformat()}),),
            )
        storage.set_favorite(database, 1, True)

    def test_default_and_explicit_views(self):
        for path in ("/", "/?view=unknown"):
            with self.subTest(path=path):
                html = self.client.get(path).get_data(as_text=True)
                self.assertIn("历史岗位乙", html)
                self.assertEqual(html.count(">近期岗位甲</a>"), 1)

        for view in ("new", "closing", "favorite"):
            with self.subTest(view=view):
                html = self.client.get("/", query_string={"view": view}).get_data(as_text=True)
                self.assertIn('aria-current="page"', html)
                self.assertEqual(html.count(">近期岗位甲</a>"), 1)
                self.assertNotIn("历史岗位乙", html)

    def test_classification_and_existing_filters_combine(self):
        filtered = self.client.get("/", query_string={"location": "成都"}).get_data(as_text=True)
        self.assertIn("历史岗位乙", filtered)
        self.assertNotIn("近期岗位甲", filtered)
        closing = self.client.get("/", query_string={"view": "closing", "location": "成都"})
        self.assertNotIn("近期岗位甲", closing.get_data(as_text=True))
        self.assertNotIn("历史岗位乙", closing.get_data(as_text=True))

    def test_favorite_returns_to_the_selected_view_and_filters(self):
        self.client.get("/")
        with self.client.session_transaction() as session:
            token = session["source_token"]

        response = self.client.post("/jobs/1/favorite", data={
            "token": token, "action": "remove", "view": "favorite", "location": "宁波",
        })
        self.assertEqual(response.status_code, 303)
        target = urlsplit(response.location)
        self.assertEqual(target.path, "/")
        self.assertEqual(parse_qs(target.query), {"view": ["favorite"], "location": ["宁波"]})
        self.assertNotIn("近期岗位甲", self.client.get(response.location).get_data(as_text=True))

        detail = self.client.post("/jobs/1/favorite", data={
            "token": token, "action": "add", "return_to": "detail",
        })
        self.assertEqual(detail.status_code, 303)
        self.assertEqual(detail.location, "/jobs/1")
