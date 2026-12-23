from __future__ import annotations

import sys
from dataclasses import replace

import pytest

from trend_publisher.db import Database
from trend_publisher.publisher import PublisherUnavailable, SAUPublisher
from trend_publisher.service import TrendPublisher


def _draft(database: Database, news):
    return database.save_generated_draft(
        news["id"], "xiaohongshu", "测试标题", "测试正文", ["科技", "资讯"], "test-model"
    )


def _image(settings, draft_id: str):
    directory = settings.media_dir / draft_id
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "image.png"
    path.write_bytes(b"test image")
    return path


def test_publisher_builds_note_command(settings, database, news):
    draft = _draft(database, news)
    image = _image(settings, draft["id"])
    database.update_content(draft["id"], draft["title"], draft["body"], ["科技"], "creator")
    database.set_media(draft["id"], [str(image)])
    command = SAUPublisher(settings).build_command(database.get_draft(draft["id"]))
    assert command[:2] == (sys.executable, "-c") or command[0] == sys.executable
    assert "upload-note" in command
    assert "--account" in command and "creator" in command
    assert str(image) in command


def test_publisher_rejects_media_outside_data_directory(settings, database, news, tmp_path):
    draft = _draft(database, news)
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"outside")
    database.update_content(draft["id"], draft["title"], draft["body"], [], "creator")
    database.set_media(draft["id"], [str(outside)])
    with pytest.raises(PublisherUnavailable, match="不在应用媒体目录"):
        SAUPublisher(settings).build_command(database.get_draft(draft["id"]))


def test_nonzero_publish_exit_is_unknown(settings, database, news):
    settings = replace(settings, sau_command=(sys.executable, "-c", "import sys; sys.exit(4)"))
    draft = _draft(database, news)
    image = _image(settings, draft["id"])
    database.update_content(draft["id"], draft["title"], draft["body"], [], "creator")
    database.set_media(draft["id"], [str(image)])
    result = SAUPublisher(settings).publish(database.get_draft(draft["id"]))
    assert result.status == "unknown"
    assert result.returncode == 4


def test_review_publish_and_unknown_resolution(service: TrendPublisher, settings, news):
    drafts = service.generate(news["id"], ["xiaohongshu"])
    draft_id = drafts[0]["id"]
    image = _image(settings, draft_id)
    service.update_content(draft_id, "审核后的标题", "审核后的正文", "科技,资讯", "creator")
    service.set_media(draft_id, [str(image)])
    service.approve(draft_id)
    assert service.db.get_draft(draft_id)["status"] == "approved"
    service.publish(draft_id)
    assert service.db.get_draft(draft_id)["status"] == "published"
    attempts = service.db.list_attempts(draft_id)
    assert len(attempts) == 1 and attempts[0]["status"] == "published"
    assert "sau ok" in attempts[0]["output"]

    other = service.db.save_generated_draft(
        news["id"], "douyin", "另一平台", "正文", ["科技"], "test-model"
    )
    service.publisher.settings = replace(
        settings, sau_command=(sys.executable, "-c", "import sys; sys.exit(4)")
    )
    service.update_content(other["id"], other["title"], other["body"], "科技", "creator")
    image = _image(settings, other["id"])
    service.set_media(other["id"], [str(image)])
    service.approve(other["id"])
    service.publish(other["id"])
    assert service.db.get_draft(other["id"])["status"] == "unknown"
    service.resolve_unknown(other["id"], "not-published")
    assert service.db.get_draft(other["id"])["status"] == "failed"


def test_editing_approved_content_requires_new_review(service, settings, news):
    draft = service.generate(news["id"], ["douyin"])[0]
    image = _image(settings, draft["id"])
    service.update_content(draft["id"], draft["title"], draft["body"], "科技", "creator")
    service.set_media(draft["id"], [str(image)])
    service.approve(draft["id"])
    service.update_content(draft["id"], "新标题", draft["body"], "科技", "creator")
    assert service.db.get_draft(draft["id"])["status"] == "draft"
