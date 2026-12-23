from __future__ import annotations

import json

from fastapi.testclient import TestClient

from trend_publisher.service import TrendPublisher
from trend_publisher.web import create_app


def test_dashboard_news_and_health(service: TrendPublisher, settings, news):
    client = TestClient(create_app(settings, service))
    response = client.get("/")
    assert response.status_code == 200
    assert "把热点变成可审核的内容" in response.text
    assert client.get("/news").status_code == 200
    health = client.get("/api/health").json()
    assert health["status"] == "ok" and health["news"] == 1


def test_web_generate_upload_review_and_publish(service: TrendPublisher, settings, news):
    client = TestClient(create_app(settings, service))
    response = client.post(
        f"/news/{news['id']}/generate", data={"platform": "xiaohongshu"}, follow_redirects=False
    )
    assert response.status_code == 303
    draft_id = response.headers["location"].split("/drafts/")[1].split("?")[0]
    image = settings.media_dir / draft_id / "card.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"image")
    service.update_content(draft_id, "页面标题", "页面正文", "科技,资讯", "creator")
    service.set_media(draft_id, [str(image)])
    assert client.get(f"/drafts/{draft_id}").status_code == 200
    assert client.get(f"/media/{draft_id}/card.png").content == b"image"
    response = client.post(f"/drafts/{draft_id}/approve", follow_redirects=False)
    assert response.status_code == 303
    response = client.post(
        f"/drafts/{draft_id}/publish", data={"confirm": "yes"}, follow_redirects=False
    )
    assert response.status_code == 303
    assert service.db.get_draft(draft_id)["status"] == "published"


def test_web_rejects_unsupported_upload(service: TrendPublisher, settings, news):
    draft = service.generate(news["id"], ["douyin"])[0]
    client = TestClient(create_app(settings, service))
    response = client.post(
        f"/drafts/{draft['id']}/media",
        files={"files": ("unsafe.svg", b"<svg/>", "image/svg+xml")},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "error=1" in response.headers["location"]
    assert json.loads(service.db.get_draft(draft["id"])["media"]) == []
    assert not list((settings.media_dir / draft["id"]).glob("upload-*"))
