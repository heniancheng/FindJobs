import hmac
import secrets
import sqlite3
from urllib.parse import urlencode

from flask import Flask, abort, redirect, render_template, request, session, url_for

from .. import intake, intent, jobs, sources, storage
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

    def validate_form():
        if not hmac.compare_digest(request.form.get("token", "").encode(),
                                   session.get("source_token", "").encode()) or "source_token" not in session:
            abort(403)

    @app.get("/")
    def index():
        rows, runs = storage.read_board(database)
        _, criteria = intent.read(database)
        fields = jobs.read_job_fields(database)
        ranked = []
        for row in rows:
            result, score, reasons = intent.match(row, fields.get(row["id"], {}), criteria)
            ranked.append({"job": row, "result": result, "score": score, "reasons": reasons})
        order = {"匹配": 0, "待核实": 1, "不匹配": 2, "未设置": 0}
        ranked.sort(key=lambda entry: (order[entry["result"]], -entry["score"]))
        if request.args.get("match") == "yes":
            ranked = [entry for entry in ranked if entry["result"] == "匹配"]
        return render_template("index.html", jobs=ranked, runs=runs, profile_active=any(criteria.values()))

    @app.get("/jobs/<int:job_id>")
    def job_detail(job_id):
        detail = jobs.read_details(database, job_id)
        if detail is None:
            abort(404)
        return render_template("job.html", detail=detail)

    @app.route("/intent", methods=["GET", "POST"])
    def intent_page():
        if "source_token" not in session:
            session["source_token"] = secrets.token_urlsafe(32)
        original, criteria = intent.read(database)
        notice = error = None
        if request.method == "POST":
            validate_form()
            original = request.form.get("original", "").strip()[:2001]
            action = request.form.get("action")
            try:
                if len(original) > 2000:
                    raise ValueError("求职意向最多 2000 字")
                if action == "preview":
                    criteria = intent.parse(original)
                    notice = "请核对并修改识别结果，保存后才会用于匹配。"
                elif action == "save":
                    intent.save(database, original, request.form)
                    return redirect(url_for("index"), code=303)
                else:
                    abort(400)
            except ValueError as exc:
                error = str(exc)
        return render_template("intent.html", original=original, criteria=criteria,
                               degrees=intent.DEGREES, notice=notice, error=error)


    @app.route("/sources", methods=["GET", "POST"])
    def source_page():
        if "source_token" not in session:
            session["source_token"] = secrets.token_urlsafe(32)
        candidates = []
        error = None
        search_url = None
        if request.method == "POST":
            validate_form()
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
