"""Public recruitment discovery and article reading."""
import http.client
import ipaddress
import json
import socket
import ssl
from urllib.parse import quote, urlencode, urljoin, urlsplit, urlunsplit
from xml.etree.ElementTree import ParseError

import certifi
from bs4 import BeautifulSoup
from defusedxml.ElementTree import fromstring
from defusedxml.common import DefusedXmlException

PILOT = "https://zhgx.sc.edu.cn/"
WECHAT_HOSTS = {"mp.weixin.qq.com"}
SEARCH_HOSTS = {"www.bing.com"}
ARTICLE_HOSTS = {"edu.sc.gov.cn", "www.cdtc.edu.cn", "rsc.cuit.edu.cn", "rsc.scu.edu.cn"}
LISTINGS = (
    "https://rsc.cuit.edu.cn/rczp.htm",
    "https://rsc.scu.edu.cn/index/tzgg.htm",
    PILOT,
)


def validate_url(url, allowed_hosts):
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if (parts.scheme not in ("http", "https") or host not in allowed_hosts
            or parts.username or parts.password or parts.port not in (None, 80, 443)):
        raise ValueError("不允许的来源地址")
    return urlunsplit((parts.scheme, host, parts.path or "/", parts.query, ""))


def public_addresses(host, port):
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
        raise ValueError("来源地址解析到非公网地址")
    return addresses


class PublicConnection(http.client.HTTPSConnection):
    def connect(self):
        addresses = public_addresses(self.host, self.port)
        last_error = None
        for family, kind, protocol, _, address in addresses:
            sock = socket.socket(family, kind, protocol)
            sock.settimeout(self.timeout)
            try:
                sock.connect(address)
                self.sock = self._context.wrap_socket(sock, server_hostname=self.host) if self.secure else sock
                return
            except OSError as error:
                sock.close()
                last_error = error
        raise last_error or OSError("连接失败")


def fetch(url, allowed_hosts, max_bytes=2_000_000, *, json_body=None):
    """Fetch only explicitly allowed public hosts, validating each redirect."""
    headers = {"User-Agent": "FindJobs/0.1", "Accept-Encoding": "identity"}
    body = None
    if json_body is not None:
        body = json.dumps(json_body).encode("utf-8")
        headers.update({"Content-Type": "application/json", "jsonType": "jsonType"})
    for _ in range(5):
        url = validate_url(url, allowed_hosts)
        parts = urlsplit(url)
        secure = parts.scheme == "https"
        connection = PublicConnection(parts.hostname, parts.port or (443 if secure else 80),
                                      timeout=15, context=ssl.create_default_context(cafile=certifi.where()))
        connection.secure = secure
        try:
            path = urlunsplit(("", "", parts.path, parts.query, ""))
            connection.request("POST" if body is not None else "GET",
                               quote(path, safe="/%?=&:+,;@!$'()*~-._"), body=body, headers=headers)
            response = connection.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                if body is not None:
                    raise OSError("来源搜索接口返回了重定向")
                location = response.getheader("Location")
                if not location:
                    raise ValueError("重定向缺少目标")
                url = urljoin(url, location)
                continue
            if response.status != 200:
                raise OSError(f"来源返回 HTTP {response.status}")
            data = response.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise ValueError("来源内容超过大小限制")
            return data
        except http.client.HTTPException as error:
            raise OSError("来源 HTTP 响应无效") from error
        finally:
            connection.close()
    raise ValueError("来源重定向次数过多")


def search_links(query, hosts):
    url = "https://www.bing.com/search?" + urlencode(
        {"q": query, "format": "rss", "setlang": "zh-Hans", "cc": "CN"}
    )
    content = fetch(url, SEARCH_HOSTS)
    try:
        root = fromstring(content, forbid_dtd=True)
    except (ParseError, DefusedXmlException) as error:
        raise ValueError("搜索响应格式无效") from error
    result = []
    for item in root.findall(".//item"):
        target = item.findtext("link", "")
        try:
            target = validate_url(target, hosts)
        except ValueError:
            continue
        if target not in result:
            result.append(target)
    return result


def listing_links(listing, keyword=""):
    if listing not in LISTINGS:
        raise ValueError("不支持的招聘栏目")
    host = urlsplit(listing).hostname
    soup = BeautifulSoup(fetch(listing, {host}), "html.parser")
    found = []
    for link in soup.select("a[href]"):
        title = link.get_text(" ", strip=True)
        if "招聘" not in title or (keyword and keyword not in title):
            continue
        try:
            target = validate_url(urljoin(listing, link["href"]), ARTICLE_HOSTS)
        except ValueError:
            continue
        if ("/info/" in urlsplit(target).path or "/scedu/" in urlsplit(target).path) and target not in found:
            found.append(target)
    return found


def discover(keyword="", search=False):
    result = []
    listings = []
    failures = []
    for listing in LISTINGS:
        try:
            listings.append(listing_links(listing, keyword))
        except (OSError, ValueError) as error:
            failures.append(error)
    for index in range(max((len(items) for items in listings), default=0)):
        for items in listings:
            if index < len(items) and items[index] not in result:
                result.append(items[index])
    if search:
        extra = []
        for host in sorted(ARTICLE_HOSTS):
            try:
                for target in search_links("site:" + host + " 招聘 " + keyword, {host}):
                    if target not in result and target not in extra and urlsplit(target).path.endswith((".htm", ".html", ".shtml")):
                        extra.append(target)
            except (OSError, ValueError):
                continue
        if extra:
            return (result[:3] + extra[:5 - len(result[:3])] + result[3:])[:5]
    if len(failures) == len(LISTINGS) and not result:
        raise OSError("招聘栏目均无法读取") from failures[0]
    return result[:5]


def validate_article_url(url):
    from . import nbzhaokao

    if urlsplit(url).hostname == nbzhaokao.HOST:
        return nbzhaokao.article_url(url)
    return validate_url(url, WECHAT_HOSTS | ARTICLE_HOSTS)


def wechat_search(name):
    return search_links("site:mp.weixin.qq.com " + name, WECHAT_HOSTS)


def read_article(url):
    from . import nbzhaokao

    url = validate_article_url(url)
    if urlsplit(url).hostname == nbzhaokao.HOST:
        return nbzhaokao.read_article(url)
    return read_page(url, WECHAT_HOSTS | ARTICLE_HOSTS)


def read_page(url, allowed_hosts):
    """Read a public article, retaining attachment URLs for separate validation."""
    url = validate_url(url, allowed_hosts)
    try:
        soup = BeautifulSoup(fetch(url, allowed_hosts), "html.parser")
        title = soup.select_one("#activity-name, .arti_title, .article-title")
        if not title or not title.get_text(strip=True):
            title = soup.title or soup.select_one("h1")
        title_text = title.get_text(" ", strip=True) if title else ""
        if "-四川大学人事处" in title_text:
            title_text = title_text.split("-四川大学人事处", 1)[0]
        body = soup.select_one("#js_content, #articleContent, .v_news_content, .article-content")
        organization = soup.select_one("#js_name")
        attachments = []
        for link in soup.select("a[href]"):
            target = urljoin(url, link["href"])
            path = urlsplit(target).path.lower()
            if path.endswith((".pdf", ".xlsx", ".csv", ".docx", ".xls")) or (
                path.endswith("download.jsp") and "downloadattach" in target.lower()
            ):
                if target not in attachments:
                    attachments.append(target)
        return {
            "title": title_text,
            "body": body.get_text("\n", strip=True) if body else "",
            "organization": organization.get_text(" ", strip=True) if organization else "",
            "attachments": attachments,
            "status": "read" if body and body.get_text(strip=True) else "pending",
        }
    except (OSError, ValueError, http.client.HTTPException) as error:
        return {"title": "", "body": "", "organization": "", "attachments": [],
                "status": "pending", "error": str(error)}
