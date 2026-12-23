from __future__ import annotations

from typing import Optional

from .cards import CardRenderer
from .collectors import CollectionReport, CollectorService
from .config import Settings
from .db import Database
from .generator import ContentGenerator
from .models import TITLE_LIMITS
from .publisher import PublisherUnavailable, SAUPublisher


class TrendPublisher:
    def __init__(
        self,
        settings: Settings,
        database: Optional[Database] = None,
        collector: Optional[CollectorService] = None,
        generator: Optional[ContentGenerator] = None,
        publisher: Optional[SAUPublisher] = None,
        renderer: Optional[CardRenderer] = None,
    ):
        self.settings = settings
        self.settings.ensure_directories()
        self.db = database or Database(settings.db_path)
        self.collector = collector or CollectorService(settings.sources_file, self.db)
        self.generator = generator or ContentGenerator(settings)
        self.publisher = publisher or SAUPublisher(settings)
        self.renderer = renderer or CardRenderer(settings)

    def close(self) -> None:
        self.collector.close()
        self.generator.close()
        self.db.close()

    def collect(self) -> CollectionReport:
        return self.collector.collect_all()

    def generate(self, news_id: str, platforms: list[str]) -> list[dict]:
        news = self.db.get_news(news_id)
        drafts = []
        for platform in platforms:
            content = self.generator.generate(news, platform)
            row = self.db.save_generated_draft(
                news_id=news_id,
                platform=platform,
                title=content.title,
                body=content.body,
                tags=list(content.tags),
                model=self.settings.llm_model,
            )
            drafts.append(dict(row))
        return drafts

    def generate_latest(self, limit: int, platforms: list[str]) -> list[dict]:
        generated = []
        for news in self.db.news_without_drafts(limit):
            generated.extend(self.generate(news["id"], platforms))
        return generated

    @staticmethod
    def parse_tags(value: str) -> list[str]:
        tags = []
        for raw in value.replace("，", ",").split(","):
            tag = raw.strip().lstrip("#").replace(" ", "")
            if tag and tag not in tags:
                tags.append(tag)
        if len(tags) > 6:
            raise ValueError("最多设置6个标签")
        return tags

    def update_content(
        self, draft_id: str, title: str, body: str, tags: str, account: str
    ) -> None:
        draft = self.db.get_draft(draft_id)
        title = title.strip()
        body = body.strip()
        if not title or not body:
            raise ValueError("标题和正文不能为空")
        if len(title) > TITLE_LIMITS[draft["platform"]]:
            raise ValueError(f"标题不能超过{TITLE_LIMITS[draft['platform']]}字")
        if len(body) > 1000:
            raise ValueError("正文不能超过1000字")
        self.db.update_content(draft_id, title, body, self.parse_tags(tags), account)

    def generate_cards(self, draft_id: str) -> list[str]:
        draft = self.db.get_draft(draft_id)
        if draft["status"] not in {"draft", "failed", "approved"}:
            raise ValueError("当前状态不允许修改素材")
        paths = self.renderer.render(draft, self.settings.media_dir / draft_id)
        self.db.set_media(draft_id, paths)
        return paths

    def set_media(self, draft_id: str, paths: list[str]) -> None:
        if len(paths) > 9:
            raise ValueError("最多保留9个素材文件")
        self.db.set_media(draft_id, paths)

    def approve(self, draft_id: str) -> None:
        draft = self.db.get_draft(draft_id)
        if not draft["title"].strip() or not draft["body"].strip():
            raise ValueError("标题和正文不能为空")
        if len(draft["title"]) > TITLE_LIMITS[draft["platform"]]:
            raise ValueError("标题超出平台限制")
        # Builds the command without running it; validates account, media and formats.
        self.publisher.build_command(draft)
        self.db.approve(draft_id)

    def publish(self, draft_id: str) -> None:
        draft = self.db.claim_for_publish(draft_id)
        if draft is None:
            raise ValueError("只有已审核或失败的草稿可以发布，且不能并发发布")
        try:
            result = self.publisher.publish(draft)
        except PublisherUnavailable as exc:
            self.db.finish_publish(draft_id, "failed", str(exc), None)
            return
        except Exception as exc:  # Preserve an indeterminate remote submission state.
            self.db.finish_publish(
                draft_id,
                "unknown",
                f"发布过程异常: {exc}；请先到平台后台核实，不要直接重发",
                None,
            )
            return
        self.db.finish_publish(draft_id, result.status, result.output, result.returncode)

    def resolve_unknown(self, draft_id: str, outcome: str) -> None:
        self.db.resolve_unknown(draft_id, outcome)
