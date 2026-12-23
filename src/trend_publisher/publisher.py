from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from .config import Settings
from .models import PLATFORMS, PublishResult

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_SUFFIXES = {".mp4", ".mov"}


class PublisherUnavailable(RuntimeError):
    pass


class SAUPublisher:
    def __init__(self, settings: Settings):
        self.settings = settings

    def _media_paths(self, raw_media: str) -> list[Path]:
        root = self.settings.media_dir.resolve()
        paths = []
        for value in json.loads(raw_media or "[]"):
            path = Path(value).resolve()
            try:
                path.relative_to(root)
            except ValueError as exc:
                raise PublisherUnavailable("素材路径不在应用媒体目录内") from exc
            if not path.is_file():
                raise PublisherUnavailable(f"素材不存在: {path.name}")
            paths.append(path)
        return paths

    def build_command(self, draft: Any) -> list[str]:
        if draft["platform"] not in PLATFORMS:
            raise PublisherUnavailable("不支持的平台")
        if not draft["account"].strip():
            raise PublisherUnavailable("请先填写 social-auto-upload 账号别名")
        paths = self._media_paths(draft["media"])
        videos = [path for path in paths if path.suffix.lower() in VIDEO_SUFFIXES]
        images = [path for path in paths if path.suffix.lower() in IMAGE_SUFFIXES]
        if len(paths) != len(videos) + len(images):
            raise PublisherUnavailable("素材包含不支持的文件格式")
        if videos and (images or len(videos) != 1):
            raise PublisherUnavailable("每次发布只能选择一个视频，且不能与图片混用")
        if not images and not videos:
            raise PublisherUnavailable("请先生成图片卡片或上传图片/视频")
        if len(images) > 9:
            raise PublisherUnavailable("图文发布最多9张图片")
        tags = ",".join(json.loads(draft["tags"] or "[]"))
        command = [*self.settings.sau_command, draft["platform"]]
        if videos:
            command += [
                "upload-video",
                "--account",
                draft["account"],
                "--file",
                str(videos[0]),
                "--title",
                draft["title"],
                "--desc",
                draft["body"],
                "--tags",
                tags,
            ]
        else:
            command += [
                "upload-note",
                "--account",
                draft["account"],
                "--images",
                *[str(path) for path in images],
                "--title",
                draft["title"],
                "--note",
                draft["body"],
                "--tags",
                tags,
            ]
        return command

    def publish(self, draft: Any) -> PublishResult:
        command = self.build_command(draft)
        try:
            completed = subprocess.run(
                command,
                cwd=self.settings.sau_workdir,
                capture_output=True,
                text=True,
                timeout=self.settings.publish_timeout_seconds,
                check=False,
            )
        except FileNotFoundError as exc:
            raise PublisherUnavailable(
                "找不到 sau 命令，请安装 social-auto-upload 并配置 TP_SAU_COMMAND"
            ) from exc
        except subprocess.TimeoutExpired as exc:
            output = "\n".join(filter(None, [str(exc.stdout or ""), str(exc.stderr or "")]))
            return PublishResult(
                status="unknown",
                output=(output + "\n发布命令超时；请先到平台后台核实，不要直接重发")[-12000:],
                returncode=None,
            )
        output = "\n".join(part for part in (completed.stdout, completed.stderr) if part)[-12000:]
        if completed.returncode == 0:
            return PublishResult(status="published", output=output, returncode=0)
        return PublishResult(
            status="unknown",
            output=(output + "\n发布命令异常退出；结果未确认，请先到平台后台核实")[-12000:],
            returncode=completed.returncode,
        )

    def check_account(self, platform: str, account: str) -> PublishResult:
        if platform not in PLATFORMS or not account.strip():
            raise PublisherUnavailable("请提供平台和账号别名")
        command = [*self.settings.sau_command, platform, "check", "--account", account]
        try:
            completed = subprocess.run(
                command,
                cwd=self.settings.sau_workdir,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        except FileNotFoundError as exc:
            raise PublisherUnavailable("找不到 sau 命令") from exc
        except subprocess.TimeoutExpired:
            return PublishResult("unknown", "账号检查超时", None)
        output = "\n".join(part for part in (completed.stdout, completed.stderr) if part)[-12000:]
        return PublishResult(
            "success" if completed.returncode == 0 else "failed", output, completed.returncode
        )
