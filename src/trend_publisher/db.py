from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from pathlib import Path
from typing import Iterable, Optional

from .models import PLATFORMS, NewsItem, utc_now

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS news_items (
    id TEXT PRIMARY KEY,
    title_hash TEXT NOT NULL UNIQUE,
    source TEXT NOT NULL,
    external_id TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    published_at TEXT,
    fetched_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_news_fetched ON news_items(fetched_at DESC);
CREATE TABLE IF NOT EXISTS drafts (
    id TEXT PRIMARY KEY,
    news_id TEXT NOT NULL REFERENCES news_items(id),
    platform TEXT NOT NULL CHECK(platform IN ('xiaohongshu', 'douyin')),
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '[]',
    account TEXT NOT NULL DEFAULT '',
    media TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK(status IN ('draft', 'approved', 'publishing', 'published', 'failed', 'unknown')),
    model TEXT NOT NULL DEFAULT '',
    last_error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    approved_at TEXT,
    published_at TEXT,
    UNIQUE(news_id, platform)
);
CREATE INDEX IF NOT EXISTS idx_drafts_updated ON drafts(updated_at DESC);
CREATE TABLE IF NOT EXISTS publish_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    draft_id TEXT NOT NULL REFERENCES drafts(id),
    status TEXT NOT NULL,
    returncode INTEGER,
    output TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL,
    finished_at TEXT
);
"""


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(str(path), check_same_thread=False, timeout=30)
        self._connection.row_factory = sqlite3.Row
        with self._connection:
            self._connection.execute("PRAGMA journal_mode=WAL")
            self._connection.execute("PRAGMA foreign_keys=ON")
            self._connection.executescript(SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def insert_news(self, items: Iterable[NewsItem]) -> tuple[int, int]:
        seen = 0
        added = 0
        with self._lock, self._connection:
            for item in items:
                seen += 1
                cursor = self._connection.execute(
                    """
                    INSERT OR IGNORE INTO news_items
                    (id, title_hash, source, external_id, title, url, summary,
                     published_at, fetched_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item.id,
                        item.title_hash,
                        item.source,
                        item.external_id,
                        item.title,
                        item.url,
                        item.summary,
                        item.published_at,
                        utc_now(),
                    ),
                )
                added += max(cursor.rowcount, 0)
        return added, seen

    def list_news(self, limit: int = 100) -> list[sqlite3.Row]:
        with self._lock:
            return list(
                self._connection.execute(
                    "SELECT * FROM news_items ORDER BY fetched_at DESC, id LIMIT ?", (limit,)
                )
            )

    def news_without_drafts(self, limit: int) -> list[sqlite3.Row]:
        with self._lock:
            return list(
                self._connection.execute(
                    """
                    SELECT n.* FROM news_items n
                    WHERE NOT EXISTS (SELECT 1 FROM drafts d WHERE d.news_id = n.id)
                    ORDER BY n.fetched_at DESC, n.id LIMIT ?
                    """,
                    (limit,),
                )
            )

    def get_news(self, news_id: str) -> sqlite3.Row:
        row = self._connection.execute("SELECT * FROM news_items WHERE id=?", (news_id,)).fetchone()
        if row is None:
            raise KeyError("新闻不存在")
        return row

    def get_draft(self, draft_id: str) -> sqlite3.Row:
        row = self._connection.execute(
            """
            SELECT d.*, n.title AS news_title, n.url AS news_url, n.source AS news_source,
                   n.summary AS news_summary
            FROM drafts d JOIN news_items n ON n.id=d.news_id WHERE d.id=?
            """,
            (draft_id,),
        ).fetchone()
        if row is None:
            raise KeyError("草稿不存在")
        return row

    def list_drafts(self, limit: int = 100) -> list[sqlite3.Row]:
        with self._lock:
            return list(
                self._connection.execute(
                    """
                    SELECT d.*, n.title AS news_title, n.url AS news_url, n.source AS news_source
                    FROM drafts d JOIN news_items n ON n.id=d.news_id
                    ORDER BY d.updated_at DESC, d.id LIMIT ?
                    """,
                    (limit,),
                )
            )

    def save_generated_draft(
        self, news_id: str, platform: str, title: str, body: str, tags: list[str], model: str
    ) -> sqlite3.Row:
        if platform not in PLATFORMS:
            raise ValueError("不支持的平台")
        now = utc_now()
        with self._lock, self._connection:
            existing = self._connection.execute(
                "SELECT * FROM drafts WHERE news_id=? AND platform=?", (news_id, platform)
            ).fetchone()
            if existing is None:
                draft_id = uuid.uuid4().hex
                self._connection.execute(
                    """
                    INSERT INTO drafts
                    (id, news_id, platform, title, body, tags, model, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        draft_id,
                        news_id,
                        platform,
                        title,
                        body,
                        json.dumps(tags, ensure_ascii=False),
                        model,
                        now,
                        now,
                    ),
                )
            elif existing["status"] in {"draft", "failed"}:
                draft_id = existing["id"]
                self._connection.execute(
                    """
                    UPDATE drafts SET title=?, body=?, tags=?, model=?, status='draft',
                        last_error='', updated_at=?, approved_at=NULL WHERE id=?
                    """,
                    (title, body, json.dumps(tags, ensure_ascii=False), model, now, draft_id),
                )
            else:
                raise ValueError("已审核或已发布的草稿不能被重新生成")
        return self.get_draft(draft_id)

    def update_content(
        self, draft_id: str, title: str, body: str, tags: list[str], account: str
    ) -> None:
        with self._lock, self._connection:
            cursor = self._connection.execute(
                """
                UPDATE drafts SET title=?, body=?, tags=?, account=?, status='draft',
                    approved_at=NULL, updated_at=?
                WHERE id=? AND status IN ('draft', 'failed', 'approved')
                """,
                (
                    title,
                    body,
                    json.dumps(tags, ensure_ascii=False),
                    account.strip(),
                    utc_now(),
                    draft_id,
                ),
            )
            if not cursor.rowcount:
                raise ValueError("当前状态不允许编辑")

    def set_media(self, draft_id: str, media: list[str]) -> None:
        with self._lock, self._connection:
            cursor = self._connection.execute(
                """
                UPDATE drafts SET media=?, status='draft', approved_at=NULL, updated_at=?
                WHERE id=? AND status IN ('draft', 'failed', 'approved')
                """,
                (json.dumps(media), utc_now(), draft_id),
            )
            if not cursor.rowcount:
                raise ValueError("当前状态不允许修改素材")

    def approve(self, draft_id: str) -> None:
        with self._lock, self._connection:
            cursor = self._connection.execute(
                """
                UPDATE drafts SET status='approved', approved_at=?, updated_at=?, last_error=''
                WHERE id=? AND status IN ('draft', 'failed', 'approved')
                """,
                (utc_now(), utc_now(), draft_id),
            )
            if not cursor.rowcount:
                raise ValueError("当前状态不允许审核")

    def claim_for_publish(self, draft_id: str) -> Optional[sqlite3.Row]:
        with self._lock, self._connection:
            cursor = self._connection.execute(
                """
                UPDATE drafts SET status='publishing', updated_at=?, last_error=''
                WHERE id=? AND status IN ('approved', 'failed')
                """,
                (utc_now(), draft_id),
            )
            if not cursor.rowcount:
                return None
            row = self.get_draft(draft_id)
            self._connection.execute(
                """
                INSERT INTO publish_attempts (draft_id, status, started_at)
                VALUES (?, 'running', ?)
                """,
                (draft_id, utc_now()),
            )
            return row

    def finish_publish(
        self, draft_id: str, status: str, output: str, returncode: Optional[int]
    ) -> None:
        if status not in {"published", "failed", "unknown"}:
            raise ValueError("无效的发布结果")
        now = utc_now()
        with self._lock, self._connection:
            self._connection.execute(
                """
                UPDATE drafts SET status=?, last_error=?, updated_at=?,
                    published_at=CASE WHEN ?='published' THEN ? ELSE published_at END
                WHERE id=? AND status='publishing'
                """,
                (status, "" if status == "published" else output, now, status, now, draft_id),
            )
            attempt = self._connection.execute(
                """
                SELECT id FROM publish_attempts
                WHERE draft_id=? AND status='running' ORDER BY id DESC LIMIT 1
                """,
                (draft_id,),
            ).fetchone()
            if attempt:
                self._connection.execute(
                    """
                    UPDATE publish_attempts SET status=?, output=?, returncode=?, finished_at=?
                    WHERE id=?
                    """,
                    (status, output, returncode, now, attempt["id"]),
                )

    def list_attempts(self, draft_id: str) -> list[sqlite3.Row]:
        with self._lock:
            return list(
                self._connection.execute(
                    "SELECT * FROM publish_attempts WHERE draft_id=? ORDER BY id DESC", (draft_id,)
                )
            )

    def resolve_unknown(self, draft_id: str, outcome: str) -> None:
        if outcome not in {"published", "not-published"}:
            raise ValueError("无效的人工核验结果")
        status = "published" if outcome == "published" else "failed"
        now = utc_now()
        with self._lock, self._connection:
            cursor = self._connection.execute(
                """
                UPDATE drafts SET status=?, last_error='', updated_at=?,
                    published_at=CASE WHEN ?='published' THEN ? ELSE published_at END
                WHERE id=? AND status='unknown'
                """,
                (status, now, outcome, now, draft_id),
            )
            if not cursor.rowcount:
                raise ValueError("只有结果未知的草稿可以人工核销")
            self._connection.execute(
                """
                UPDATE publish_attempts SET status=?, output=output || ?, finished_at=?
                WHERE draft_id=? AND status='unknown'
                """,
                (status, f"\n人工核验: {outcome}", now, draft_id),
            )

    def recover_interrupted(self) -> int:
        with self._lock, self._connection:
            cursor = self._connection.execute(
                """
                UPDATE drafts SET status='unknown', last_error=?, updated_at=?
                WHERE status='publishing'
                """,
                ("进程在发布确认前退出；请先到平台后台核实，不要直接重发", utc_now()),
            )
            self._connection.execute(
                """
                UPDATE publish_attempts SET status='unknown',
                    output='进程在发布确认前退出', finished_at=? WHERE status='running'
                """,
                (utc_now(),),
            )
            return cursor.rowcount

    def stats(self) -> dict[str, int]:
        with self._lock:
            news = self._connection.execute("SELECT COUNT(*) FROM news_items").fetchone()[0]
            rows = self._connection.execute(
                "SELECT status, COUNT(*) AS count FROM drafts GROUP BY status"
            ).fetchall()
        result = {"news": news, "drafts": sum(row["count"] for row in rows)}
        result.update({row["status"]: row["count"] for row in rows})
        return result
