import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from findjobs import collection, sources, storage
from findjobs.web import create_app


class CollectionSettingsTest(unittest.TestCase):
    def test_ningbo_settings_and_scheduled_discovery(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "jobs.sqlite"
            app = create_app(database)
            client = app.test_client()
            with patch("findjobs.scheduler.task", return_value={}):
                page = client.get("/settings").get_data(as_text=True)
                self.assertIn("AI 应用、大模型", page)
                with client.session_transaction() as session:
                    token = session["source_token"]
                client.post("/settings", data={"action": "sources", "token": token,
                            "ningbo_enabled": "yes", "ningbo_keywords": "AI 应用， 大模型\nAI 应用"})
            self.assertEqual(collection.ningbo_keywords(database), "AI 应用、大模型")
            with self.assertRaises(ValueError):
                collection.save_sources(database, [], "", True, " , ")
            article = "https://www.nbzhaokao.com/article/20261009/01a11fd5878a778287e379bf293df4c2"
            with patch("findjobs.nbzhaokao.discover", return_value=[article]) as discover, patch(
                "findjobs.intake.read_and_store_article", side_effect=[("read", {1}, set(), None),
                                                                     ("read", set(), set(), None)]
            ):
                first = collection.collect(database, "scheduled")
                second = collection.collect(database, "scheduled")
            self.assertEqual((first["added"], second["added"]), (1, 0))
            discover.assert_called_with(["AI 应用", "大模型"])

    def test_settings_validation_and_partial_run(self):
        first, second = sources.LISTINGS[:2]
        article = "https://rsc.scu.edu.cn/info/1102/3074.htm"
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "jobs.sqlite"
            app = create_app(database)
            client = app.test_client()
            with patch("findjobs.scheduler.task", return_value={}) as task:
                self.assertEqual(client.get("/settings").status_code, 200)
                self.assertEqual(client.post("/settings", data={"action": "sources"}).status_code, 403)
                with client.session_transaction() as session:
                    token = session["source_token"]
                self.assertEqual(client.post("/settings", data={
                    "action": "sources", "token": token, "listings": [first, second],
                    "articles": "http://127.0.0.1/",
                }).status_code, 303)
                self.assertFalse(collection.configured_sources(database))
                self.assertEqual(client.post("/settings", data={
                    "action": "sources", "token": token, "listings": [first, second],
                }).status_code, 303)
                self.assertEqual(client.post("/settings", data={
                    "action": "save", "token": token, "mode": "daily", "time": "08:00",
                }).status_code, 303)
                task.assert_called_with(database, "save", "daily", "08:00", None)

            def discover(url):
                if url == second:
                    raise OSError("栏目读取超时")
                return [article]

            with patch("findjobs.sources.listing_links", side_effect=discover), patch(
                "findjobs.sources.read_article",
                return_value={"title": "招聘公告", "body": "岗位名称：科研助理", "status": "read"},
            ):
                run = collection.collect(database, "scheduled")
            self.assertEqual((run["trigger"], run["status"], run["added"]), ("scheduled", "partial", 1))
            latest, success, history = collection.history(database)
            self.assertEqual(latest["id"], run["id"])
            self.assertIsNone(success)
            self.assertEqual({row["status"] for row in history}, {"success", "failed"})
            self.assertEqual(storage.read_board(database)[0][0]["title"], "科研助理")
