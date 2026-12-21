import io
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook

from findjobs import intake, storage
from findjobs.web import create_app

WECHAT = "https://mp.weixin.qq.com/s/example"
ATTACHMENT = "https://mp.weixin.qq.com/files/jobs.xlsx"


class SourceIntakeTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.db = Path(temporary.name) / "jobs.sqlite"
        storage.initialize(self.db)

    def test_attachment_fields_retain_sheet_row_and_url(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "岗位表"
        sheet.append(["岗位名称", "学历要求", "报名截止日期"])
        sheet.append(["科研助理", "硕士", "2027-01-05"])
        sheet.append(["行政岗", "本科", "2027-01-10"])
        data = io.BytesIO()
        workbook.save(data)
        page = ('<meta charset="utf-8"><h1 id="activity-name">公开招聘</h1>'
                '<div id="js_content"><p>招聘单位：样本学院</p>'
                '<a href="/files/jobs.xlsx">岗位表</a></div>')
        with patch("findjobs.sources.fetch", side_effect=[page.encode(), data.getvalue()]):
            self.assertEqual(intake.collect_article(self.db, WECHAT), "read")
        stored = intake.read_articles(self.db)[0]
        fields = stored["evidence"]["fields"]
        self.assertIn({"field": "学历", "value": "硕士", "url": ATTACHMENT,
                       "locator": "岗位表，第 2 行，第 2 列", "kind": "附件"}, fields)
        self.assertIn({"field": "报名截止时间", "value": "2027-01-10", "url": ATTACHMENT,
                       "locator": "岗位表，第 3 行，第 3 列", "kind": "附件"}, fields)
        self.assertEqual(fields[0]["url"], WECHAT)
        self.assertIn("岗位表", create_app(self.db).test_client().get("/sources").get_data(as_text=True))

    def test_pending_article_can_be_supplemented_through_web(self):
        article = {"title": "公众号样本", "body": "", "organization": "",
                   "attachments": [], "status": "pending", "error": "正文需登录"}
        client = create_app(self.db).test_client()
        client.get("/sources")
        with client.session_transaction() as session:
            token = session["source_token"]
        with patch("findjobs.sources.read_article", return_value=article):
            response = client.post("/sources", data={"action": "article", "url": WECHAT, "token": token})
        self.assertEqual(response.status_code, 303)
        form = {"action": "supplement", "url": WECHAT, "body": "岗位名称：科研助理"}
        self.assertEqual(client.post("/sources", data=form).status_code, 403)
        form["token"] = token
        self.assertEqual(client.post("/sources", data=form).status_code, 303)
        self.assertIn("已补录正文", client.get("/sources").get_data(as_text=True))
        stored = intake.read_articles(self.db)[0]
        self.assertEqual(stored["status"], "pending")
        self.assertEqual(stored["evidence"]["fields"][0]["kind"], "手工补录")

    def test_schema_upgrade_keeps_existing_jobs(self):
        with closing(sqlite3.connect(self.db)) as connection, connection:
            connection.execute("DROP TABLE favorites")
            connection.execute("DROP TABLE run_sources")
            connection.execute("DROP TABLE collection_keywords")
            connection.execute("DROP TABLE collection_sources")
            connection.execute("ALTER TABLE runs DROP COLUMN trigger")
            connection.execute("DROP TABLE job_origins")
            connection.execute("DROP TABLE projected_jobs")
            connection.execute("DROP TABLE job_changes")
            connection.execute("DROP TABLE job_profile")
            connection.execute("DROP TABLE source_articles")
            connection.execute("PRAGMA user_version = 1")
            connection.execute(
                "INSERT INTO jobs (source_id, title, organization, location, source_url, created_at, updated_at)"
                " VALUES ('sample', '旧岗位', '样本学院', '成都', ?, '2026', '2026')", (WECHAT,)
            )
        storage.initialize(self.db)
        jobs, _ = storage.read_board(self.db)
        self.assertEqual(jobs[0]["title"], "旧岗位")
        self.assertEqual(intake.read_articles(self.db), [])

    def test_public_search_offers_candidates_without_importing_them(self):
        client = create_app(self.db).test_client()
        client.get("/sources")
        with client.session_transaction() as session:
            token = session["source_token"]
        with patch("findjobs.sources.wechat_search", return_value=[WECHAT]) as search:
            response = client.post("/sources", data={"action": "search", "name": "样本公众号", "token": token})
        search.assert_called_once_with("样本公众号")
        self.assertIn(WECHAT, response.get_data(as_text=True))
        self.assertEqual(intake.read_articles(self.db), [])
