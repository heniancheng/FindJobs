import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from findjobs import collection, intake, nbzhaokao, storage


class NingboSourceTest(unittest.TestCase):
    def test_search_combines_and_canonicalizes_results(self):
        identifier = "a" * 32
        result = {"list": [{"id": identifier, "publishTime": "2026-12-01 01:02:03"},
                           {"id": "../bad", "publishTime": "2026-12-01"}]}
        with patch("findjobs.nbzhaokao.request_data", return_value=result) as request:
            links = nbzhaokao.discover(["AI 应用", "大模型"])
        self.assertEqual(links, [nbzhaokao.ROOT + "article/20261201/" + identifier])
        self.assertEqual([call.args[1]["titleLike"] for call in request.call_args_list],
                         ["AI 应用", "AI应用", "大模型"])
        self.assertEqual(nbzhaokao.article_url(links[0] + "?from=share"), links[0])

    def test_filtered_roles_keep_stable_id_and_reconcile_prior_import(self):
        url = nbzhaokao.ROOT + "article/20261201/" + "a" * 32
        article = {
            "title": "公司招聘公告", "body": "技术主管 大模型 财务专员",
            "organization": "某公司", "status": "read",
            "ningbo": {"jobName": "技术主管,财务专员", "areaCodeDesc": "宁波市区",
                       "url": "https://example.org/original",
                       "content": "<table><tr><td>技术主管</td><td>部署大模型</td></tr>"
                                  "<tr><td>财务专员</td><td>会计</td></tr></table>"},
        }
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "jobs.sqlite"
            storage.initialize(db)
            old = dict(article, ningbo={"jobName": "技术主管", "areaCodeDesc": "宁波",
                                       "url": "https://example.org/original", "content": ""})
            with patch("findjobs.sources.read_article", return_value=old):
                intake.read_and_store_article(db, url)
            previous = storage.read_board(db)[0][0]["id"]
            storage.set_favorite(db, previous, True)
            collection.save_sources(db, [], "", True, "大模型")
            with patch("findjobs.nbzhaokao.discover", return_value=[url]), patch(
                "findjobs.sources.read_article", return_value=article,
            ):
                first = collection.collect(db, "scheduled")
                second = collection.collect(db, "scheduled")
            self.assertEqual((first["added"], second["added"], second["updated"]), (0, 0, 0))
            rows, _ = storage.read_board(db)
            self.assertEqual([(row["id"], row["title"]) for row in rows], [(previous, "技术主管")])
            self.assertEqual(storage.favorite_ids(db), {previous})
