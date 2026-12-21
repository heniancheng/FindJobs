"""Search the public Ningbo recruitment index and project matching roles."""
import json
import re
from datetime import datetime
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from . import evidence, jobs, sources

HOST = "www.nbzhaokao.com"
ROOT = f"https://{HOST}/"
API = "api.nbzhaokao.com"
ARTICLE = re.compile(r"/article/([0-9]{8})/([0-9a-f]{32})")


def article_url(url):
    path = urlsplit(sources.validate_url(url, {HOST})).path
    if not ARTICLE.fullmatch(path):
        raise ValueError("请输入宁波招考网的公告详情链接")
    return ROOT + path.lstrip("/")


def request_data(path, body):
    try:
        payload = json.loads(sources.fetch(
            f"https://{API}/nbzk/ndNews/{path}", {API}, json_body=body,
        ))
        if payload["errorCode"] != 0 or not isinstance(payload["data"], dict):
            raise ValueError("宁波招考网接口未返回有效结果")
        return payload["data"]
    except (KeyError, TypeError, UnicodeError) as exc:
        raise ValueError("宁波招考网响应格式无效") from exc


def discover(keywords):
    found = {}
    errors = []
    for keyword in keywords:
        # The site's index distinguishes whitespace inside a term.
        queries = list(dict.fromkeys([keyword, "".join(keyword.split())]))
        for query in queries:
            try:
                results = request_data("list", {
                    "pageNumber": 1, "pageSize": 10, "titleLike": query,
                    "orderBy": "nn_publish_time", "typeIn": [1],
                }).get("list")
                if not isinstance(results, list):
                    raise ValueError("宁波招考网搜索结果格式无效")
                for result in results:
                    if not isinstance(result, dict):
                        continue
                    date = str(result.get("publishTime") or "")[:10].replace("-", "")
                    identifier = str(result.get("id") or "")
                    path = f"/article/{date}/{identifier}"
                    if ARTICLE.fullmatch(path):
                        found[ROOT + path.lstrip("/")] = date
            except (OSError, ValueError) as exc:
                errors.append(exc)
    if errors:
        raise OSError(f"宁波招考网关键词查询失败：{errors[0]}")
    return sorted(found, key=found.get, reverse=True)[:20]


def read_article(url):
    url = article_url(url)
    data = request_data("detail/" + url.rsplit("/", 1)[1], {}).get("domain")
    if not isinstance(data, dict) or not isinstance(data.get("content"), str):
        raise ValueError("宁波招考网未返回公告正文")
    return {
        "title": data.get("title") or "",
        "body": BeautifulSoup(data["content"], "html.parser").get_text("\n", strip=True),
        "organization": data.get("companyName") or "",
        "status": "read",
        "ningbo": data,
    }


def extracted_fields(article, url, keywords):
    data = article["ningbo"]
    html = BeautifulSoup(data["content"], "html.parser")
    names = list(dict.fromkeys(name.strip() for name in re.split(r"[,，、]", data.get("jobName") or "") if name.strip()))
    terms = [jobs.normalized(word) for word in keywords or ()]
    common = {"单位名称": article["organization"], "单位类型": data.get("labelDesc"),
              "工作地点": data.get("areaCodeDesc"), "发布时间": str(data.get("publishTime") or "")[:10]}
    if (common["工作地点"] or "").isdigit():
        common["工作地点"] = None
    end = data.get("registrationEndTime")
    if isinstance(end, str):
        try:
            parsed = datetime.fromisoformat(end)
            common["报名截止时间"] = parsed.date().isoformat() if (parsed.hour, parsed.minute, parsed.second) in (
                (0, 0, 0), (23, 59, 59)
            ) else parsed.isoformat(" ", timespec="minutes")
        except ValueError:
            pass
    original = data.get("url") or ""
    if isinstance(original, str) and urlsplit(original).scheme in {"http", "https"}:
        common["发布单位原文"] = original
    rows = [(number, [cell.get_text(" ", strip=True) for cell in row.find_all("td", recursive=False)])
            for number, row in enumerate(html.select("tr"), 1)]
    fields = []
    for name in names:
        matching_rows = [(number, cells) for number, cells in rows if name in cells]
        row_text = " ".join(" ".join(cells) for _, cells in matching_rows)
        scope = f"{name} {row_text}"
        if len(names) == 1:
            scope += f" {article['title']} {article['body']}"
        if terms and not any(term in jobs.normalized(scope) for term in terms):
            continue
        values = {"岗位名称": name, **common}
        if matching_rows:
            values["报名条件"] = row_text
        if len(names) == 1:
            for entry in evidence.text_fields(article["body"], url):
                if entry["field"] != "岗位名称":
                    values.setdefault(entry["field"], entry["value"])
            if "学历" not in values:
                match = re.search(r"(博士|硕士研究生|硕士|本科|大专)(?:及以上|学位|学历)", row_text or article["body"])
                if match:
                    values["学历"] = match.group()
        locator = f"公告表格第 {matching_rows[0][0]} 行" if matching_rows else "公告岗位及报名信息"
        fields.extend(evidence.item(key, value, url, locator, "正文")
                      for key, value in values.items() if isinstance(value, str) and value)
    return fields
