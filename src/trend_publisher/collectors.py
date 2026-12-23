from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Optional

import feedparser
import httpx

from .db import Database
from .models import NewsItem


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def plain_text(value: str) -> str:
    parser = _TextExtractor()
    parser.feed(value or "")
    return " ".join("".join(parser.parts).split())


def _newsnow_date(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 10_000_000_000 else value
        return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat(timespec="seconds")
    return str(value)


def _feed_date(entry: Any) -> Optional[str]:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed:
        return datetime(*parsed[:6], tzinfo=timezone.utc).isoformat(timespec="seconds")
    return entry.get("published") or entry.get("updated")


@dataclass
class CollectionReport:
    added: int = 0
    seen: int = 0
    sources: dict[str, int] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)


class CollectorService:
    def __init__(
        self, sources_file: Path, database: Database, client: Optional[httpx.Client] = None
    ):
        self.sources_file = Path(sources_file)
        self.database = database
        self.client = client or httpx.Client(
            timeout=30,
            follow_redirects=True,
            headers={"User-Agent": "TrendPublisher/0.1 (+self-hosted news reader)"},
        )

    def close(self) -> None:
        self.client.close()

    def _config(self) -> dict[str, Any]:
        with self.sources_file.open("r", encoding="utf-8") as handle:
            config = json.load(handle)
        if not isinstance(config, dict):
            raise ValueError("sources.json 顶层必须是对象")
        return config

    def fetch_newsnow(self, base_url: str, source_id: str) -> list[NewsItem]:
        response = self.client.get(f"{base_url.rstrip('/')}/api/s", params={"id": source_id})
        response.raise_for_status()
        payload = response.json()
        items = payload.get("items")
        if not isinstance(items, list):
            raise ValueError(f"NewsNow/{source_id} 响应缺少 items")
        result = []
        for raw in items:
            title = str(raw.get("title", "")).strip()
            if not title:
                continue
            extra = raw.get("extra") or {}
            result.append(
                NewsItem.create(
                    source=f"NewsNow/{source_id}",
                    external_id=str(raw.get("id", "")),
                    title=title,
                    url=str(raw.get("url") or raw.get("mobileUrl") or ""),
                    summary=plain_text(str(extra.get("hover") or "")),
                    published_at=_newsnow_date(raw.get("pubDate")),
                )
            )
        return result

    def fetch_feed(self, name: str, url: str) -> list[NewsItem]:
        response = self.client.get(url)
        response.raise_for_status()
        parsed = feedparser.parse(response.content)
        if parsed.bozo and not parsed.entries:
            raise ValueError(f"RSS 解析失败: {parsed.bozo_exception}")
        result = []
        for entry in parsed.entries[:50]:
            title = str(entry.get("title", "")).strip()
            if not title:
                continue
            content = entry.get("content") or []
            content_text = content[0].get("value", "") if content else ""
            summary = entry.get("summary") or entry.get("description") or content_text
            result.append(
                NewsItem.create(
                    source=f"RSS/{name}",
                    external_id=str(entry.get("id") or entry.get("guid") or ""),
                    title=title,
                    url=str(entry.get("link") or ""),
                    summary=plain_text(str(summary))[:12000],
                    published_at=_feed_date(entry),
                )
            )
        return result

    def collect_all(self) -> CollectionReport:
        config = self._config()
        report = CollectionReport()
        jobs: list[tuple[str, str, str]] = []
        newsnow = config.get("newsnow") or {}
        base_url = str(newsnow.get("base_url", "")).strip()
        for source_id in newsnow.get("sources") or []:
            if base_url:
                jobs.append(("newsnow", str(source_id), base_url))
        for feed in config.get("feeds") or []:
            jobs.append(("feed", str(feed["name"]), str(feed["url"])))

        for kind, name, location in jobs:
            try:
                items = (
                    self.fetch_newsnow(location, name)
                    if kind == "newsnow"
                    else self.fetch_feed(name, location)
                )
                added, seen = self.database.insert_news(items)
                source_name = f"NewsNow/{name}" if kind == "newsnow" else f"RSS/{name}"
                report.sources[source_name] = added
                report.added += added
                report.seen += seen
            except (httpx.HTTPError, ValueError, KeyError, json.JSONDecodeError) as exc:
                source_name = f"NewsNow/{name}" if kind == "newsnow" else f"RSS/{name}"
                report.errors[source_name] = str(exc)
        return report
