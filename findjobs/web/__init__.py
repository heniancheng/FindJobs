import hmac
import secrets
import sqlite3
from urllib.parse import urlencode

from flask import Flask, abort, redirect, render_template, request, session, url_for

from .. import intake, sources, storage
from ..collector import CollectionBusy


def create_app(database):
    storage.initialize(database)
    app = Flask(__name__)
    app.config.update(SECRET_KEY=secrets.token_hex(32), MAX_CONTENT_LENGTH=450_000,
                      SESSION_COOKIE_SAMESITE="Strict")

    @app.before_request
    def require_local_host():
        if request.host.split(":")[0] not in {"localhost", "127.0.0.1"}:
            abort(400)

    @app.get("/")
    def index():
        jobs, runs = storage.read_board(database)
        return render_template("index.html", jobs=jobs, runs=runs)

    @app.route("/sources", methods=["GET", "POST"])
    def source_page():
        if "source_token" not in session:
            session["source_token"] = secrets.token_urlsafe(32)
        candidates = []
        error = None
        search_url = None
        if request.method == "POST":
            if not hmac.compare_digest(request.form.get("token", "").encode(),
                                       session["source_token"].encode()):
                abort(403)
            action = request.form.get("action")
            try:
                if action == "search":
                    name = request.form.get("name", "").strip()
                    if not 1 <= len(name) <= 100:
                        raise ValueError("请输入 1 至 100 字的公众号名称")
                    search_url = "https://www.bing.com/search?" + urlencode(
                        {"q": f'site:mp.weixin.qq.com "{name}"', "setlang": "zh-Hans"}
                    )
                    candidates = sources.wechat_search(name)
                    if not candidates:
                        error = "没有找到可读取的公众号文章，仍可输入文章直链。"
                elif action == "article":
                    intake.collect_article(database, request.form.get("url", ""))
                    return redirect(url_for("source_page"), code=303)
                elif action == "supplement":
                    intake.supplement(database, request.form.get("url", ""),
                                      request.form.get("body", ""))
                    return redirect(url_for("source_page"), code=303)
                else:
                    abort(400)
            except CollectionBusy:
                error = "已有采集任务，稍后重试。"
            except (OSError, ValueError, sqlite3.Error) as exc:
                error = str(exc)
        return render_template("sources.html", articles=intake.read_articles(database),
                               candidates=candidates, error=error, search_url=search_url)

    return app
