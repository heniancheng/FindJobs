"""Settings and collection history for the local board."""
import secrets
import sqlite3
from datetime import datetime

from flask import abort, flash, jsonify, redirect, render_template, request, session, url_for

from .. import collection, nbzhaokao, scheduler, sources


def local_time(value):
    if value:
        return datetime.fromisoformat(value).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    return "暂无记录"


def register_settings(app, database, validate_form):
    app.add_template_filter(local_time)
    statuses = {"running": "进行中", "success": "成功", "failed": "失败",
                "partial": "部分成功", "interrupted": "中断"}

    def run_status_context():
        latest, success, history = collection.history(database)
        return dict(latest=latest, success=success, history=history,
                    local_time=local_time, statuses=statuses)

    @app.route("/settings", methods=["GET", "POST"])
    def settings_page():
        session.setdefault("source_token", secrets.token_urlsafe(32))
        if request.method == "POST":
            validate_form()
            action = request.form.get("action")
            try:
                if action == "sources":
                    collection.save_sources(database, request.form.getlist("listings"),
                                            request.form.get("articles", ""),
                                            request.form.get("ningbo_enabled") == "yes",
                                            request.form.get("ningbo_keywords", ""))
                    flash("已保存采集来源")
                elif action == "save":
                    if not any(row["enabled"] for row in collection.configured_sources(database)):
                        raise ValueError("请先保存至少一个启用的采集来源")
                    scheduler.task(database, "save", request.form.get("mode"),
                                   request.form.get("time"), request.form.get("hours"))
                    flash("已登记 Windows 计划任务")
                elif action == "disable":
                    scheduler.task(database, "disable")
                    flash("已停用 Windows 计划任务")
                elif action == "run":
                    if not any(row["enabled"] for row in collection.configured_sources(database)):
                        raise ValueError("请先保存至少一个启用的采集来源")
                    scheduler.run_now(database)
                    flash("已请求后台采集，运行状态将自动更新。已有采集运行时，本次请求会退出。")
                else:
                    abort(400)
            except OSError as exc:
                message = scheduler.task_error(exc) if action in {"save", "disable"} else exc
                flash(str(message), "error")
            except (ValueError, sqlite3.Error) as exc:
                flash(str(exc), "error")
            return redirect(url_for("settings_page"), code=303)

        configured = collection.configured_sources(database)
        return render_template(
            "settings.html",
            listings=sources.LISTINGS, enabled={row["source"] for row in configured if row["enabled"]},
            ningbo_root=nbzhaokao.ROOT, ningbo_keywords=collection.ningbo_keywords(database),
            articles="\n".join(row["source"] for row in configured if row["kind"] == "article"),
            **run_status_context(),
        )

    @app.get("/settings/run-status")
    def run_status():
        response = app.make_response(render_template("_run_status.html", **run_status_context()))
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/settings/schedule")
    def schedule_status():
        try:
            plan = scheduler.task(database)
        except OSError as exc:
            return jsonify(error=str(scheduler.task_error(exc))), 503
        start = plan.get("start") or ""
        interval = plan.get("interval") or ""
        hours = interval[2:-1] if interval.startswith("PT") and interval.endswith("H") else ""
        response = jsonify(
            registered=bool(plan), enabled=bool(plan.get("enabled")), next=plan.get("next"),
            mode="interval" if plan.get("type") == 1 else "daily",
            time=start[11:16] or "09:00", hours=hours if hours.isdigit() else "4",
        )
        response.headers["Cache-Control"] = "no-store"
        return response
