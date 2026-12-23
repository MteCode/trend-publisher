from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Optional
from urllib.parse import urlencode

from fastapi import BackgroundTasks, FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .config import Settings
from .models import PLATFORM_LABELS
from .publisher import IMAGE_SUFFIXES, VIDEO_SUFFIXES
from .service import TrendPublisher

PACKAGE_DIR = Path(__file__).resolve().parent
STATUS_LABELS = {
    "draft": "待编辑",
    "approved": "已审核",
    "publishing": "发布中",
    "published": "已发布",
    "failed": "可重试",
    "unknown": "待人工核销",
}


def _redirect(path: str, message: str, error: bool = False) -> RedirectResponse:
    query = urlencode({"message": message, "error": int(error)})
    return RedirectResponse(f"{path}?{query}", status_code=303)


def create_app(
    settings: Optional[Settings] = None, service: Optional[TrendPublisher] = None
) -> FastAPI:
    settings = settings or Settings.from_env()
    service = service or TrendPublisher(settings)
    service.db.recover_interrupted()
    app = FastAPI(title="Trend Publisher", docs_url=None, redoc_url=None)
    app.state.service = service
    app.mount("/static", StaticFiles(directory=PACKAGE_DIR / "static"), name="static")
    templates = Jinja2Templates(directory=PACKAGE_DIR / "templates")
    templates.env.globals.update(platform_labels=PLATFORM_LABELS, status_labels=STATUS_LABELS)
    templates.env.filters["basename"] = lambda value: Path(value).name
    templates.env.filters["is_image"] = lambda value: Path(value).suffix.lower() in IMAGE_SUFFIXES

    def render(request: Request, name: str, **context):
        return templates.TemplateResponse(
            request,
            name,
            {
                "message": request.query_params.get("message", ""),
                "is_error": request.query_params.get("error") == "1",
                **context,
            },
        )

    @app.get("/")
    def dashboard(request: Request):
        return render(
            request,
            "index.html",
            stats=service.db.stats(),
            drafts=service.db.list_drafts(8),
            sources_file=settings.sources_file,
        )

    @app.get("/news")
    def news(request: Request):
        return render(request, "news.html", items=service.db.list_news())

    @app.get("/drafts")
    def drafts(request: Request):
        return render(request, "drafts.html", drafts=service.db.list_drafts())

    @app.get("/drafts/{draft_id}")
    def draft_detail(request: Request, draft_id: str):
        try:
            draft = service.db.get_draft(draft_id)
        except KeyError:
            return _redirect("/drafts", "草稿不存在", True)
        media = json.loads(draft["media"] or "[]")
        return render(
            request,
            "draft.html",
            draft=draft,
            tags=", ".join(json.loads(draft["tags"] or "[]")),
            media=media,
            attempts=service.db.list_attempts(draft_id),
        )

    @app.get("/media/{draft_id}/{filename}")
    def media(draft_id: str, filename: str):
        draft = service.db.get_draft(draft_id)
        path = (settings.media_dir / draft_id / filename).resolve()
        allowed = {str(Path(value).resolve()) for value in json.loads(draft["media"] or "[]")}
        if str(path) not in allowed or not path.is_file():
            return RedirectResponse("/drafts", status_code=303)
        return FileResponse(path)

    @app.post("/collect")
    def collect():
        try:
            report = service.collect()
            message = f"读取 {report.seen} 条，新增 {report.added} 条"
            if report.errors:
                message += "；部分源失败: " + "; ".join(
                    f"{name}: {error}" for name, error in report.errors.items()
                )
            return _redirect("/news", message, bool(report.errors))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            return _redirect("/", f"采集失败: {exc}", True)

    @app.post("/news/{news_id}/generate")
    def generate(news_id: str, platform: str = Form(...)):
        try:
            created = service.generate(news_id, [platform])
            return _redirect(f"/drafts/{created[0]['id']}", "草稿已生成，请编辑并审核")
        except (KeyError, ValueError, RuntimeError) as exc:
            return _redirect("/news", f"生成失败: {exc}", True)

    @app.post("/drafts/{draft_id}/content")
    def update_content(
        draft_id: str,
        title: str = Form(...),
        body: str = Form(...),
        tags: str = Form(""),
        account: str = Form(""),
    ):
        try:
            service.update_content(draft_id, title, body, tags, account)
            return _redirect(f"/drafts/{draft_id}", "内容已保存；请重新审核")
        except (KeyError, ValueError) as exc:
            return _redirect(f"/drafts/{draft_id}", f"保存失败: {exc}", True)

    @app.post("/drafts/{draft_id}/cards")
    def cards(draft_id: str):
        try:
            paths = service.generate_cards(draft_id)
            return _redirect(f"/drafts/{draft_id}", f"已生成 {len(paths)} 张图片卡片；请重新审核")
        except (KeyError, ValueError, OSError) as exc:
            return _redirect(f"/drafts/{draft_id}", f"生成图片失败: {exc}", True)

    @app.post("/drafts/{draft_id}/media")
    async def upload_media(draft_id: str, files: list[UploadFile] = File(...)):
        draft = service.db.get_draft(draft_id)
        existing = json.loads(draft["media"] or "[]")
        target_dir = settings.media_dir / draft_id
        target_dir.mkdir(parents=True, exist_ok=True)
        saved: list[Path] = []
        try:
            for upload in files:
                suffix = Path(upload.filename or "").suffix.lower()
                if suffix not in IMAGE_SUFFIXES | VIDEO_SUFFIXES:
                    raise ValueError(f"不支持的素材格式: {suffix or '无扩展名'}")
                path = target_dir / f"upload-{uuid.uuid4().hex}{suffix}"
                saved.append(path)
                size = 0
                with path.open("wb") as handle:
                    while chunk := await upload.read(1024 * 1024):
                        size += len(chunk)
                        if size > 100 * 1024 * 1024:
                            raise ValueError("单个素材不能超过100MB")
                        handle.write(chunk)
                if size == 0:
                    raise ValueError("不能上传空文件")
            service.set_media(draft_id, existing + [str(path.resolve()) for path in saved])
            return _redirect(f"/drafts/{draft_id}", f"已上传 {len(saved)} 个素材；请重新审核")
        except (ValueError, OSError) as exc:
            for path in saved:
                path.unlink(missing_ok=True)
            return _redirect(f"/drafts/{draft_id}", f"上传失败: {exc}", True)
        finally:
            for upload in files:
                await upload.close()

    @app.post("/drafts/{draft_id}/media/delete")
    def delete_media(draft_id: str, path: str = Form(...)):
        try:
            draft = service.db.get_draft(draft_id)
            media = json.loads(draft["media"] or "[]")
            if path not in media:
                raise ValueError("文件不属于当前草稿")
            service.set_media(draft_id, [value for value in media if value != path])
            target = Path(path).resolve()
            target.relative_to((settings.media_dir / draft_id).resolve())
            target.unlink(missing_ok=True)
            return _redirect(f"/drafts/{draft_id}", "素材已移除；请重新审核")
        except (KeyError, ValueError, OSError) as exc:
            return _redirect(f"/drafts/{draft_id}", f"移除失败: {exc}", True)

    @app.post("/drafts/{draft_id}/approve")
    def approve(draft_id: str):
        try:
            service.approve(draft_id)
            return _redirect(f"/drafts/{draft_id}", "审核完成，现在可以发布")
        except (KeyError, ValueError, RuntimeError) as exc:
            return _redirect(f"/drafts/{draft_id}", f"审核失败: {exc}", True)

    @app.post("/drafts/{draft_id}/publish")
    def publish(draft_id: str, background: BackgroundTasks, confirm: str = Form("")):
        if confirm != "yes":
            return _redirect(f"/drafts/{draft_id}", "请勾选发布确认", True)
        draft = service.db.get_draft(draft_id)
        if draft["status"] not in {"approved", "failed"}:
            return _redirect(f"/drafts/{draft_id}", "当前状态不能发布", True)
        background.add_task(service.publish, draft_id)
        return _redirect(f"/drafts/{draft_id}", "发布任务已启动；刷新页面查看结果")

    @app.post("/drafts/{draft_id}/resolve")
    def resolve(draft_id: str, outcome: str = Form(...)):
        try:
            service.resolve_unknown(draft_id, outcome)
            return _redirect(f"/drafts/{draft_id}", "人工核验结果已记录")
        except (KeyError, ValueError) as exc:
            return _redirect(f"/drafts/{draft_id}", f"核销失败: {exc}", True)

    @app.get("/api/health")
    def health():
        return {"status": "ok", **service.db.stats()}

    return app
