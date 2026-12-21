import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook

from findjobs import intake, intent, jobs, storage
from findjobs.web import create_app

OFFICIAL = "https://rsc.scu.edu.cn/info/1102/3074.htm"
REPOST = "https://mp.weixin.qq.com/s/repost"
NEXT_BATCH = "https://rsc.scu.edu.cn/info/1102/3075.htm"
ATTACHMENT = "https://rsc.scu.edu.cn/jobs.xlsx"


def sample(batch="2027春", degree="本科", deadline="2027-01-05", two_jobs=False):
    return (
        f"招聘单位：样本大学\n单位类型：事业单位\n招聘批次：{batch}\n"
        "岗位名称：科研助理\n岗位编号：A01\n工作地点：成都\n"
        f"学历：{degree}\n报名条件：熟悉数据分析\n报名截止日期：{deadline}"
        + ("\n岗位名称：行政岗\n岗位编号：A02\n工作地点：重庆\n学历：本科" if two_jobs else "")
    )


class JobProjectionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "test.sqlite"

    def collect(self, url, body, attachments=(), status="read"):
        article = {"title": "招聘公告", "body": body, "status": status,
                   "attachments": attachments, "organization": "样本大学"}
        with patch("findjobs.sources.read_article", return_value=article):
            return intake.collect_article(self.db, url)

    def all_jobs(self):
        return storage.read_board(self.db)[0]

    def test_split_deduplicate_keep_batch_and_record_updates(self):
        body = sample(two_jobs=True)
        self.collect(OFFICIAL, body)
        self.collect(OFFICIAL, body)
        self.collect(REPOST, sample(degree="博士", deadline="2027-02-01"))
        self.collect(NEXT_BATCH, sample(batch="2027秋"))
        rows = self.all_jobs()
        self.assertEqual(len(rows), 3)
        old_id = next(row["id"] for row in rows if row["source_url"] == OFFICIAL and row["title"] == "科研助理")
        detail = jobs.read_details(self.db, old_id)
        self.assertEqual({source["url"] for source in detail["sources"]}, {REPOST, OFFICIAL})
        self.assertEqual(detail["fields"]["报名截止时间"], "2027-01-05")
        self.assertEqual(detail["changes"], [])

        amended = sample(degree="硕士", deadline="2027-01-12", two_jobs=True)
        amended = amended.replace("熟悉数据分析", "具备统计研究经验")
        self.collect(OFFICIAL, amended)
        self.collect(OFFICIAL, amended.replace("具备统计研究经验", "具备 统计研究经验"))
        self.collect(OFFICIAL, "", status="pending")
        detail = jobs.read_details(self.db, old_id)
        self.assertEqual(len(self.all_jobs()), 3)
        self.assertEqual(detail["fields"]["报名截止时间"], "2027-01-12")
        self.assertEqual({(item["field"], item["old_value"], item["new_value"]) for item in detail["changes"]},
                         {("学历", "本科", "硕士"), ("报名截止时间", "2027-01-05", "2027-01-12"),
                          ("报名条件", "熟悉数据分析", "具备统计研究经验")})
        self.assertTrue(all(item["source_url"] == OFFICIAL for item in detail["changes"]))
        response = create_app(self.db).test_client().get(f"/jobs/{old_id}")
        self.assertIn("2027-01-05 → 2027-01-12", response.get_data(as_text=True))

    def test_attachment_rows_are_separate_and_keep_field_proof(self):
        book = Workbook()
        sheet = book.active
        sheet.title = "岗位表"
        sheet.append(["岗位名称", "岗位编号", "报名截止日期"])
        sheet.append(["科研助理", "A01", "2027-01-05"])
        sheet.append(["科研助理", "A02", "2027-01-10"])
        contents = io.BytesIO()
        book.save(contents)
        with patch("findjobs.sources.fetch", return_value=contents.getvalue()):
            self.collect(OFFICIAL, "招聘单位：样本大学\n招聘批次：2027春", [ATTACHMENT])
        details = [jobs.read_details(self.db, row["id"]) for row in self.all_jobs()]
        self.assertEqual(len(details), 2)
        proof = next(detail["evidence"]["报名截止时间"] for detail in details
                     if detail["fields"]["岗位编号"] == "A02")
        self.assertEqual(proof["url"], ATTACHMENT)
        self.assertIn("第 3 行", proof["locator"])

    def test_numberless_merge_requires_evidence_and_unambiguous_group(self):
        unnumbered = sample().replace("岗位编号：A01\n", "")
        self.collect(OFFICIAL, unnumbered)
        self.collect(REPOST, unnumbered)
        self.assertEqual(len(self.all_jobs()), 1)
        article = unnumbered.replace("招聘批次：2027春\n", "")
        article += "\n岗位名称：科研助理\n工作地点：成都"
        self.collect(NEXT_BATCH, article)
        self.collect(NEXT_BATCH, article)
        self.assertEqual(len(self.all_jobs()), 3)

    def test_explicit_official_correction_survives_replaying_original(self):
        original = sample()
        self.collect(OFFICIAL, original)
        correction = f"更正原公告：{OFFICIAL}\n" + sample(deadline="2027-02-15")
        self.collect(NEXT_BATCH, correction)
        self.collect(OFFICIAL, original)
        self.assertEqual(jobs.rebuild(self.db), 2)
        self.assertEqual(len(self.all_jobs()), 1)
        detail = jobs.read_details(self.db, self.all_jobs()[0]["id"])
        self.assertEqual(detail["fields"]["报名截止时间"], "2027-02-15")
        self.assertEqual(len(detail["changes"]), 1)
        self.assertEqual(detail["changes"][0]["source_url"], NEXT_BATCH)

    def test_local_intent_preview_save_and_matching(self):
        self.collect(OFFICIAL, sample(two_jobs=True))
        client = create_app(self.db).test_client()
        client.get("/intent")
        with client.session_transaction() as session:
            token = session["source_token"]
        original = "找成都的高校行政岗和科研助理岗，优先事业单位，硕士可报，排除销售"
        response = client.post("/intent", data={"token": token, "action": "preview", "original": original})
        self.assertIn("科研助理岗", response.get_data(as_text=True))
        self.assertEqual(intent.read(self.db)[0], "")
        form = {"token": token, "action": "save", "original": original, "locations": "成都",
                "keywords": "行政岗，科研助理岗", "organization_types": "事业单位",
                "degree": "硕士", "excluded": "销售"}
        self.assertEqual(client.post("/intent", data=form).status_code, 303)
        response = client.get("/?match=yes").get_data(as_text=True)
        self.assertIn("科研助理", response)
        self.assertNotIn("行政岗", response)
        criteria = intent.read(self.db)[1]
        self.assertEqual(intent.match({"title": "科研助理", "location": "", "organization": "样本大学"},
                                      {}, criteria)[0], "待核实")
        self.assertEqual(intent.match({"title": "科研助理销售", "location": "成都", "organization": "样本大学"},
                                      {"学历": "本科"}, criteria)[0], "不匹配")
