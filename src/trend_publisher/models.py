from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

TRACKING_PARAMETERS = {"from", "ref", "source", "spm", "utm_source", "utm_medium", "utm_campaign"}
PLATFORMS = ("xiaohongshu", "douyin")
PLATFORM_LABELS = {"xiaohongshu": "小红书", "douyin": "抖音"}
TITLE_LIMITS = {"xiaohongshu": 20, "douyin": 30}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_title(value: str) -> str:
    return re.sub(r"[\W_]+", "", value, flags=re.UNICODE).casefold()


def canonicalize_url(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    try:
        parts = urlsplit(value)
    except ValueError:
        return value
    if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
        return value
    query = [
        (key, val)
        for key, val in parse_qsl(parts.query, keep_blank_values=True)
        if key.lower() not in TRACKING_PARAMETERS and not key.lower().startswith("utm_")
    ]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), path, urlencode(query, doseq=True), "")
    )


@dataclass(frozen=True)
class NewsItem:
    id: str
    title_hash: str
    source: str
    external_id: str
    title: str
    url: str
    summary: str
    published_at: Optional[str]

    @classmethod
    def create(
        cls,
        *,
        source: str,
        title: str,
        url: str,
        summary: str = "",
        external_id: str = "",
        published_at: Optional[str] = None,
    ) -> "NewsItem":
        title = title.strip()
        if not title:
            raise ValueError("新闻标题不能为空")
        url = canonicalize_url(url)
        normalized_title = normalize_title(title) or title.casefold()
        identity = url or f"{source}:{external_id or normalized_title}"
        return cls(
            id=hashlib.sha256(identity.encode("utf-8")).hexdigest(),
            title_hash=hashlib.sha256(normalized_title.encode("utf-8")).hexdigest(),
            source=source,
            external_id=str(external_id),
            title=title,
            url=url,
            summary=summary.strip(),
            published_at=published_at,
        )


@dataclass(frozen=True)
class GeneratedContent:
    title: str
    body: str
    tags: tuple[str, ...]


@dataclass(frozen=True)
class PublishResult:
    status: str
    output: str
    returncode: Optional[int]
