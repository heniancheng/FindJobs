import hmac
import secrets
import sqlite3
from urllib.parse import urlencode

from flask import Flask, abort, redirect, render_template, request, session, url_for

from .. import board, intake, intent, jobs, sources, storage
from ..collector import CollectionBusy
from .settings import register_settings


BOARD_VIEWS = {"all": "全部", "new": "新增", "closing": "即将截止", "favorite": "收藏"}
BOARD_FILTER_FIELDS = ("location", "organization_type", "degree", "deadline_from", "deadline_to", "match")


def board_query(values):
    view = values.get("view")
    filters = {field: values[field] for field in BOARD_FILTER_FIELDS if values.get(field)}
    return view if view in BOARD_VIEWS else "all", filters


def create_app(database):
    storage.initialize(database)
    app = Flask(__name__)
    app.config.update(SECRET_KEY=secrets.token_hex(32), MAX_CONTENT_LENGTH=450_000,
                      SESSION_COOKIE_SAMESITE="Strict")

    @app.before_request
    def require_local_host():
        if request.host.split(":")[0] not in {"localhost", "127.0.0.1"}:
            abort(400)
        if request.method == "GET" and "source_token" not in session:
            session["source_token"] = secrets.token_urlsafe(32)

    def validate_form():
        if not hmac.compare_digest(request.form.get("token", "").encode(),
                                   session.get("source_token", "").encode()) or "source_token" not in session:
            abort(403)

    @app.get("/")
    def index():
        rows, runs = storage.read_board(database)
        _, criteria = intent.read(database)
        fields = jobs.read_job_fields(database)
        active_view, filters = board_query(request.args)
        ranked = board.entries(database, rows, fields, criteria, filters)
        visible_jobs = ranked if active_view == "all" else [entry for entry in ranked if entry[active_view]]
        return render_template("index.html", jobs=visible_jobs, runs=runs,
                               views=BOARD_VIEWS, active_view=active_view, filters=filters,
                               has_any_jobs=bool(rows),
                               run_sources=storage.recent_run_sources(database),
                               profile_active=any(criteria.values()))

    @app.get("/jobs/<int:job_id>")
    def job_detail(job_id):
        detail = jobs.read_details(database, job_id)
        if detail is None:
            abort(404)
        return render_template("job.html", detail=detail, favorite=job_id in storage.favorite_ids(database))

    @app.post("/jobs/<int:job_id>/favorite")
    def favorite_job(job_id):
        validate_form()
        action = request.form.get("action")
        if action not in {"add", "remove"}:
            abort(400)
        if not storage.set_favorite(database, job_id, action == "add"):
            abort(404)
        if request.form.get("return_to") == "detail":
            return redirect(url_for("job_detail", job_id=job_id), code=303)
        view, filters = board_query(request.form)
        if view != "all":
            filters["view"] = view
        return redirect(url_for("index", **filters), code=303)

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

    register_settings(app, database, validate_form)
    return app
