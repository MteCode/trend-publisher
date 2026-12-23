from __future__ import annotations

import json

import httpx

from trend_publisher.collectors import CollectorService
from trend_publisher.models import NewsItem, canonicalize_url


def test_canonical_url_removes_tracking_and_fragment():
    assert canonicalize_url("HTTPS://Example.COM/a/?utm_source=x&id=2#top") == (
        "https://example.com/a?id=2"
    )


def test_newsnow_and_rss_parsing(database, settings):
    feed = """<?xml version="1.0"?><rss version="2.0"><channel><title>Test</title>
    <item><title>RSS 新闻</title><link>https://example.com/rss</link><guid>r1</guid>
    <description><![CDATA[<p>RSS <b>摘要</b></p>]]></description>
    <pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate></item></channel></rss>"""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/s":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "n1",
                            "title": "NewsNow 新闻",
                            "url": "https://example.com/news?utm_medium=x",
                            "pubDate": 1704067200000,
                            "extra": {"hover": "<p>热点摘要</p>"},
                        }
                    ]
                },
            )
        return httpx.Response(200, content=feed.encode())

    client = httpx.Client(transport=httpx.MockTransport(handler))
    collector = CollectorService(settings.sources_file, database, client)
    hot = collector.fetch_newsnow("https://newsnow.test", "ithome")
    rss = collector.fetch_feed("test", "https://rss.test/feed")
    assert hot[0].summary == "热点摘要"
    assert hot[0].published_at == "2024-01-01T00:00:00+00:00"
    assert hot[0].url == "https://example.com/news"
    assert rss[0].summary == "RSS 摘要"
    assert rss[0].published_at == "2024-01-01T00:00:00+00:00"
    collector.close()


def test_collect_preserves_success_when_another_source_fails(database, settings):
    settings.sources_file.write_text(
        json.dumps(
            {
                "newsnow": {"base_url": "https://newsnow.test", "sources": ["good", "bad"]},
                "feeds": [],
            }
        ),
        encoding="utf-8",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["id"] == "bad":
            return httpx.Response(503, text="unavailable")
        return httpx.Response(
            200, json={"items": [{"id": 1, "title": "可用来源", "url": "https://example.com/a"}]}
        )

    collector = CollectorService(
        settings.sources_file,
        database,
        httpx.Client(transport=httpx.MockTransport(handler)),
    )
    report = collector.collect_all()
    assert report.added == 1
    assert report.seen == 1
    assert "NewsNow/bad" in report.errors
    assert database.list_news()[0]["title"] == "可用来源"
    collector.close()


def test_duplicate_url_and_title_are_inserted_once(database):
    first = NewsItem.create(source="a", title="相同标题", url="https://example.com/a")
    same_url = NewsItem.create(source="b", title="相同标题", url="https://example.com/a?utm_source=b")
    same_title = NewsItem.create(source="c", title="相同标题", url="https://example.com/c")
    assert database.insert_news([first, same_url, same_title]) == (1, 3)
    assert database.insert_news([first]) == (0, 1)
