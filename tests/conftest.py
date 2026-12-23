from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from trend_publisher.config import Settings
from trend_publisher.db import Database
from trend_publisher.models import GeneratedContent, NewsItem
from trend_publisher.service import TrendPublisher


class FakeCollector:
    def close(self):
        pass


class FakeGenerator:
    def generate(self, news, platform):
        return GeneratedContent(
            title="测试新闻标题",
            body=f"依据来源整理的{platform}正文。",
            tags=("科技", "资讯"),
        )

    def close(self):
        pass


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    sources = tmp_path / "sources.json"
    sources.write_text(json.dumps({"newsnow": {}, "feeds": []}), encoding="utf-8")
    return Settings(
        data_dir=tmp_path / "data",
        sources_file=sources,
        llm_api_key="test-key",
        llm_model="test-model",
        sau_command=(sys.executable, "-c", "print('sau ok')"),
        publish_timeout_seconds=5,
    )


@pytest.fixture
def database(settings: Settings):
    database = Database(settings.db_path)
    yield database
    database.close()


@pytest.fixture
def news(database: Database):
    item = NewsItem.create(
        source="NewsNow/test",
        external_id="1",
        title="一条可核验的测试新闻",
        url="https://example.com/story/1?utm_source=test",
        summary="这是来源提供的测试摘要。",
        published_at="2026-01-01T00:00:00+00:00",
    )
    database.insert_news([item])
    return database.get_news(item.id)


@pytest.fixture
def service(settings: Settings, database: Database):
    application = TrendPublisher(
        settings,
        database=database,
        collector=FakeCollector(),
        generator=FakeGenerator(),
    )
    yield application
    application.generator.close()
