from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Optional

from .config import Settings
from .models import PLATFORMS
from .service import TrendPublisher


def _platforms(values: Optional[list[str]]) -> list[str]:
    return values or list(PLATFORMS)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="trend-publisher", description="热点采集与人工审核发布系统"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("collect", help="采集 NewsNow 与 RSS/RSSHub 源")

    generate = sub.add_parser("generate", help="生成平台草稿，不发布")
    generate.add_argument("--news-id", help="指定新闻 ID")
    generate.add_argument("--latest", type=int, default=0, help="为最新 N 条无草稿新闻生成")
    generate.add_argument("--platform", action="append", choices=PLATFORMS)

    pipeline = sub.add_parser("pipeline", help="采集并生成草稿，不自动发布")
    pipeline.add_argument("--limit", type=int, default=3)
    pipeline.add_argument("--platform", action="append", choices=PLATFORMS)

    schedule = sub.add_parser("schedule", help="循环执行采集和草稿生成")
    schedule.add_argument("--interval", type=int, default=30, help="间隔分钟数")
    schedule.add_argument("--limit", type=int, default=3)
    schedule.add_argument("--platform", action="append", choices=PLATFORMS)

    publish = sub.add_parser("publish", help="发布已人工审核的草稿")
    publish.add_argument("--draft-id", required=True)

    check = sub.add_parser("check-account", help="调用 sau 检查账号登录态")
    check.add_argument("--platform", required=True, choices=PLATFORMS)
    check.add_argument("--account", required=True)

    serve = sub.add_parser("serve", help="启动本地 Web 工作台")
    serve.add_argument("--host")
    serve.add_argument("--port", type=int)
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    service = TrendPublisher(settings)
    try:
        if args.command == "serve":
            import uvicorn

            from .web import create_app

            uvicorn.run(
                create_app(settings=settings, service=service),
                host=args.host or settings.host,
                port=args.port or settings.port,
            )
            return 0
        if args.command == "collect":
            report = service.collect()
            print(json.dumps(report.__dict__, ensure_ascii=False, indent=2))
            return 1 if report.errors and not report.seen else 0
        if args.command == "generate":
            if bool(args.news_id) == bool(args.latest):
                raise ValueError("generate 必须且只能指定 --news-id 或 --latest N")
            drafts = (
                service.generate(args.news_id, _platforms(args.platform))
                if args.news_id
                else service.generate_latest(args.latest, _platforms(args.platform))
            )
            for draft in drafts:
                print(f"{draft['platform']}\t{draft['id']}\t{draft['title']}")
            return 0
        if args.command == "pipeline":
            report = service.collect()
            print(json.dumps(report.__dict__, ensure_ascii=False, indent=2))
            drafts = service.generate_latest(args.limit, _platforms(args.platform))
            for draft in drafts:
                print(f"{draft['platform']}\t{draft['id']}\t{draft['title']}")
            return 0
        if args.command == "schedule":
            if args.interval < 1 or args.limit < 1:
                raise ValueError("interval 和 limit 必须大于0")
            while True:
                report = service.collect()
                print(json.dumps(report.__dict__, ensure_ascii=False), flush=True)
                drafts = service.generate_latest(args.limit, _platforms(args.platform))
                print(f"生成 {len(drafts)} 份草稿；不会自动发布", flush=True)
                time.sleep(args.interval * 60)
        if args.command == "publish":
            service.publish(args.draft_id)
            draft = service.db.get_draft(args.draft_id)
            print(f"状态: {draft['status']}\n{draft['last_error']}")
            return 0 if draft["status"] == "published" else 2
        if args.command == "check-account":
            result = service.publisher.check_account(args.platform, args.account)
            print(result.output)
            return 0 if result.returncode == 0 else 1
        return 2
    except (KeyError, ValueError, RuntimeError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    finally:
        service.close()


if __name__ == "__main__":
    raise SystemExit(main())
