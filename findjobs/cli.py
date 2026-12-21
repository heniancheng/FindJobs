import argparse
import sqlite3
import sys
from pathlib import Path

from . import collection, collector, intake, jobs, sources
from .web import create_app


def main(argv=None):
    parser = argparse.ArgumentParser(description="个人求职看板")
    parser.add_argument("--db", type=Path, default=Path("data/findjobs.sqlite"))
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="启动本地看板")
    serve.add_argument("--port", type=int, default=5000)
    collect = commands.add_parser("collect", help="采集本地结构化公告样本")
    collect.add_argument("--fixture", type=Path, required=True)
    run = commands.add_parser("run", help="采集设置中启用的招聘来源")
    run.add_argument("--trigger", choices=("manual", "scheduled"), default="manual")
    scan = commands.add_parser("scan", help="采集试点招聘栏目及搜索补充")
    scan.add_argument("--keyword", default="")
    scan.add_argument("--search", action="store_true", help="用公开搜索补充栏目结果")
    article = commands.add_parser("article", help="采集招聘公告或公众号文章链接")
    article.add_argument("url")
    commands.add_parser("project", help="从已存公告补建尚未归并的岗位")
    args = parser.parse_args(argv)
    database = args.db.resolve()
    try:
        if args.command == "serve":
            create_app(database).run(host="127.0.0.1", port=args.port, debug=False)
            return 0
        if args.command == "project":
            print(f"已处理 {jobs.rebuild(database)} 篇已存公告。")
            return 0
        if args.command in {"scan", "article"}:
            urls = ([args.url] if args.command == "article"
                    else sources.discover(keyword=args.keyword, search=args.search))
            if not urls:
                print("没有找到公告。", file=sys.stderr)
                return 1
            pending = 0
            for url in urls:
                state = intake.collect_article(database, url)
                pending += state == "pending"
                print(f"{'待核实' if state == 'pending' else '已读取'} {url}")
            return 1 if pending == len(urls) else 0
        if args.command == "run":
            result = collection.collect(database, args.trigger)
        else:
            result = collector.collect(database, args.fixture.resolve())
    except collector.CollectionBusy:
        print("已有采集任务正在运行。", file=sys.stderr)
        return 2
    except (OSError, RuntimeError, ValueError, sqlite3.Error) as error:
        print(f"无法启动：{error}", file=sys.stderr)
        return 1
    if result["status"] != "success":
        print(result["error"], file=sys.stderr)
        return 1
    print(f"采集成功，新增 {result['added']}，更新 {result['updated']}。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
